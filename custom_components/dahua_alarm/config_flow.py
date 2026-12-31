"""Flujo de configuración y opciones de la integración Dahua All-in-One."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
import logging
from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import section
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.service_info.dhcp import DhcpServiceInfo
from homeassistant.helpers.selector import (
    AreaSelector,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import DolynkAuthError, DolynkClient, DolynkError
from .coordinator import parse_device_ids
from .firmware import async_get_manager
from .ipc import async_camera_details, is_camera
from .local.connect import async_open
from .local.dhip import LocalAuthError, LocalClosedError, LocalError
from .local.dvrip import DvripClient
from . import discovery
from .intercom import TITLES, connection_for
from .recorder import TITLE as RECORDER_TITLE, is_recorder
from .netswitch import SwitchAuthError, SwitchBusyError, SwitchError, new_client
from .const import (
    CAMERA_LAN_CONNECTIONS,
    CONF_ACCESS_KEY,
    CONF_ARM_UNANSWERED,
    CONF_CODE,
    CONF_FIRMWARE_CHECK,
    FIRMWARE_CHECKS,
    CONF_CONNECTION,
    CONNECTION_CAMERA,
    CONNECTION_CAMERA_LOCAL,
    CONNECTION_LOCAL,
    CONNECTION_RECORDER,
    CONNECTION_SWITCH,
    DATA_AREAS,
    DEFAULT_CAMERA_PORT,
    CONF_DEVICE_IDS,
    CONF_FORCE_ARM,
    CONF_FORCE_ARM_AUTOMATION,
    CONF_HUB_PASSWORD,
    CONF_LOCAL_HOST,
    CONF_LOCAL_PASSWORD,
    CONF_LOCAL_PORT,
    CONF_LOCAL_TRANSPORT,
    CONF_LOCAL_USER,
    DEFAULT_LOCAL_PORT,
    CONF_PRODUCT_ID,
    CONF_REGION,
    CONF_SCAN_INTERVAL,
    CONF_SECRET_KEY,
    DEFAULT_ARM_UNANSWERED,
    DEFAULT_FORCE_ARM_AUTOMATION,
    DEFAULT_REGION,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    LOCAL_CONNECTIONS,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
    REGIONS,
)

STEP_USER_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_ACCESS_KEY): str,
        vol.Required(CONF_SECRET_KEY): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD)),
        vol.Required(CONF_PRODUCT_ID): str,
        vol.Required(CONF_REGION, default=DEFAULT_REGION): vol.In(list(REGIONS)),
    }
)

_LOGGER = logging.getLogger(__name__)
CONF_NETWORK = "network"
CONF_SWITCHES = "switches"
AT_ONCE = 8  # equipos a los que se ingresa a la vez
MAX_NAMED = 12  # equipos a los que se les pregunta nombre y área en un mismo alta


async def _async_port_open(host: str, port: int) -> bool:
    try:
        _, writer = await asyncio.wait_for(asyncio.open_connection(host, port), 5)
    except (OSError, TimeoutError):
        return False
    writer.close()
    return True


async def _async_is_local_camera(host: str, port: int) -> bool:
    """Las centrales atienden el 5000; las cámaras, solo el 37777."""
    if port == DEFAULT_CAMERA_PORT:
        return True
    return (
        port == DEFAULT_LOCAL_PORT
        and not await _async_port_open(host, port)
        and await _async_port_open(host, DEFAULT_CAMERA_PORT)
    )


async def _async_firmware_field(hass: HomeAssistant) -> dict[Any, Any]:
    """Cada cuánto buscar firmware nuevo: un solo valor para toda la integración."""
    manager = async_get_manager(hass)
    await manager.async_load()
    return {
        vol.Optional(CONF_FIRMWARE_CHECK, default=manager.check): SelectSelector(
            SelectSelectorConfig(options=list(FIRMWARE_CHECKS), translation_key="firmware_check")
        )
    }


async def _async_save_firmware(hass: HomeAssistant, user_input: Mapping[str, Any]) -> None:
    """No va en las opciones del equipo: es de todos, y así no se recargan los demás."""
    if choice := user_input.get(CONF_FIRMWARE_CHECK):
        await async_get_manager(hass).async_set_check(choice)


class DahuaAlarmConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Pide las credenciales de DoLynk y valida que funcionen."""

    VERSION = 1
    MINOR_VERSION = 2

    def __init__(self) -> None:
        self._host = ""  # equipo encontrado en la red: solo falta la clave
        self._found: dict[str, discovery.Found] = {}
        self._pending: list[str] = []  # equipos elegidos juntos que faltan agregar
        self._switches: list[str] = []  # switches elegidos: van primero, con su propia clave
        self._failed: dict[str, str] = {}  # dirección → motivo
        self._ready: list[dict[str, Any]] = []  # ya comprobados: falta elegir el área

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> DahuaAlarmOptionsFlow:
        return DahuaAlarmOptionsFlow()

    def _cloud_entries(self) -> list[config_entries.ConfigEntry]:
        return [
            entry
            for entry in self._async_current_entries()
            if entry.data.get(CONF_CONNECTION) not in LOCAL_CONNECTIONS
        ]

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Elegir cómo se conecta el equipo: por DoLynk o directo en la red local."""
        return self.async_show_menu(step_id="user", menu_options=["scan", "address", "cloud"])

    async def async_step_address(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Por IP: se averigua qué equipo es y se pide solo lo que hace falta para ese."""
        if user_input is not None:
            self._host = user_input[CONF_LOCAL_HOST].strip()
            found = await discovery.async_identify(self.hass, self._host)
            return await self._async_step_found(found or discovery.Found(self._host, discovery.HUB))
        return self.async_show_form(
            step_id="address", data_schema=vol.Schema({vol.Required(CONF_LOCAL_HOST): str})
        )

    async def async_step_integration_discovery(
        self, discovery_info: dict[str, Any]
    ) -> config_entries.ConfigFlowResult:
        """Equipo nuevo que encontró la búsqueda de cada arranque."""
        return await self._async_offer(discovery_info["found"])

    async def async_step_dhcp(self, discovery_info: DhcpServiceInfo) -> config_entries.ConfigFlowResult:
        """Home Assistant vio en la red un equipo con MAC de Dahua."""
        host = discovery_info.ip
        if host in self._used_hosts():
            return self.async_abort(reason="already_configured")
        # Por ahora con la MAC: evita dos avisos a la vez por el mismo equipo.
        await self.async_set_unique_id(discovery_info.macaddress)
        self._abort_if_unique_id_configured()
        found = await discovery.async_identify(self.hass, host)
        if found is None:
            return self.async_abort(reason="not_supported")
        return await self._async_offer(found)

    async def _async_offer(self, found: discovery.Found) -> config_entries.ConfigFlowResult:
        host = found.host
        if found.kind in (discovery.CAMERA, discovery.INTERCOM, discovery.RECORDER) and self._other_integration_has(host):
            return self.async_abort(reason="already_configured")
        if found.serial:
            prefix = "switch" if found.kind == discovery.SWITCH else "local"
            if entry := await self.async_set_unique_id(f"{prefix}_{found.serial}"):
                await self._async_follow(entry, host)
                return self.async_abort(reason="already_configured")
        self.context["title_placeholders"] = {"name": found.label(self.hass.config.language)}
        return await self._async_step_found(found)

    async def _async_follow(self, entry: config_entries.ConfigEntry, host: str) -> None:
        """Equipo ya agregado que cambió de IP: se guarda la nueva si en la anterior no hay nadie.

        Una central con cable y Wi-Fi tiene dos direcciones a la vez: ahí no se toca.
        """
        old = entry.data.get(CONF_LOCAL_HOST)
        if not old or old == host:
            return
        port = 80 if entry.data.get(CONF_CONNECTION) == CONNECTION_SWITCH else entry.data.get(CONF_LOCAL_PORT)
        if await _async_port_open(old, int(port or DEFAULT_LOCAL_PORT)):
            return
        _LOGGER.info("%s cambió de dirección: %s -> %s", entry.title, old, host)
        self.hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_LOCAL_HOST: host})
        self.hass.config_entries.async_schedule_reload(entry.entry_id)

    async def _async_step_found(self, found: discovery.Found) -> config_entries.ConfigFlowResult:
        self._host = found.host
        if found.kind == discovery.SWITCH:
            return await self.async_step_switch()
        return await self.async_step_local()

    def _used_hosts(self) -> set[str]:
        return {str(entry.data.get(CONF_LOCAL_HOST) or "") for entry in self._async_current_entries()} - {""}

    def _other_integration_has(self, host: str) -> bool:
        """La cámara ya está en otra integración: no se ofrece sola (a mano sí se puede agregar)."""
        return any(
            entry.domain != DOMAIN and host in entry.data.values()
            for entry in self.hass.config_entries.async_entries(include_ignore=False, include_disabled=False)
        )

    async def async_step_scan(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """En qué red buscar: vacío es la de Home Assistant."""
        errors: dict[str, str] = {}
        if user_input is not None:
            text = str(user_input.get(CONF_NETWORK) or "").strip()
            only = discovery.parse_network(text) if text else None
            if text and only is None:
                errors[CONF_NETWORK] = "invalid_network"
            else:
                found = await discovery.async_scan(self.hass, self._used_hosts(), only)
                if found:
                    self._found = {item.host: item for item in found}
                    return await self.async_step_devices()
                errors["base"] = "no_devices_found"
        return self.async_show_form(
            step_id="scan",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema({vol.Optional(CONF_NETWORK): str}), user_input or {}
            ),
            errors=errors,
        )

    async def async_step_devices(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Elegir uno o varios. Los switches van en otra lista porque solo piden clave."""
        errors: dict[str, str] = {}
        if user_input is not None:
            self._pending = [host for host in user_input.get(CONF_LOCAL_HOST, []) if host in self._found]
            self._switches = [host for host in user_input.get(CONF_SWITCHES, []) if host in self._found]
            if self._pending or self._switches:
                return await self._async_next()
            errors["base"] = "nothing_selected"
        order = list(discovery.KIND_NAMES["en"])
        fields: dict[str, list[SelectOptionDict]] = {CONF_LOCAL_HOST: [], CONF_SWITCHES: []}
        for item in sorted(self._found.values(), key=lambda item: order.index(item.kind)):
            fields[CONF_SWITCHES if item.kind == discovery.SWITCH else CONF_LOCAL_HOST].append(
                SelectOptionDict(value=item.host, label=item.label(self.hass.config.language))
            )
        return self.async_show_form(
            step_id="devices",
            data_schema=vol.Schema(
                {
                    vol.Optional(field, default=[]): SelectSelector(
                        SelectSelectorConfig(options=options, mode=SelectSelectorMode.LIST, multiple=True)
                    )
                    for field, options in fields.items()
                    if options
                }
            ),
            errors=errors,
        )

    async def _async_next(self) -> config_entries.ConfigFlowResult:
        """Lo que falta de lo elegido: cada switch y después los demás equipos juntos."""
        if self._switches:
            self._host = self._switches[0]
            return await self.async_step_switch()
        if len(self._pending) == 1:
            return await self._async_step_found(self._found[self._pending[0]])
        return await self.async_step_several()

    async def async_step_several(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Usuario y clave una sola vez para todos los equipos elegidos."""
        if user_input is not None:
            user, password = user_input[CONF_LOCAL_USER].strip(), user_input[CONF_LOCAL_PASSWORD]
            ready: list[dict[str, Any]] = []
            self._failed = {}
            turn = asyncio.Semaphore(AT_ONCE)

            async def login(host: str) -> tuple[dict[str, Any], str | None]:
                kind = self._found[host].kind
                port = DEFAULT_CAMERA_PORT if kind in (discovery.CAMERA, discovery.RECORDER) else DEFAULT_LOCAL_PORT
                async with turn:
                    return await self._async_login(host, port, user, password)

            # Un solo intento por equipo: con varios fallidos bloquean el usuario.
            answers = await asyncio.gather(*(login(host) for host in self._pending))
            for host, (item, error) in zip(self._pending, answers, strict=True):
                if error is not None:
                    self._failed[host] = error
                elif self.hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, item["unique_id"]) is None:
                    ready.append(item)
            self._pending = list(self._failed)
            if ready:
                self._ready = ready
                return await self.async_step_areas()
            if not self._failed:
                return self.async_abort(reason="already_configured")
        return self._show_several(user_input)

    async def async_step_areas(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Nombre y área de todos los equipos juntos. Home Assistant solo los pregunta para uno por alta."""
        rows = {f"device_{number}": item for number, item in enumerate(self._ready[:MAX_NAMED], 1)}
        found = {key: self._found[item["data"][CONF_LOCAL_HOST]] for key, item in rows.items()}
        names = {
            key: f"{device.name if device.name != device.serial else ''}".strip() or f"{device.model} {device.host}"
            for key, device in found.items()
        }
        names = {key: f"{name} (Local)" for key, name in names.items()}
        if user_input is None:
            return self.async_show_form(
                step_id="areas",
                data_schema=vol.Schema(
                    {
                        vol.Required(key): section(
                            vol.Schema({vol.Required("name", default=names[key]): str, vol.Optional("area_id"): AreaSelector()}),
                            {"collapsed": False},
                        )
                        for key in rows
                    }
                ),
                description_placeholders={
                    f"device_{number}": found[key].label(self.hass.config.language) if (key := f"device_{number}") in found else ""
                    for number in range(1, MAX_NAMED + 1)
                },
            )
        chosen = self.hass.data.setdefault(DATA_AREAS, {})
        for key, item in rows.items():
            row = user_input.get(key) or {}
            name = str(row.get("name") or "").strip()
            chosen[item["unique_id"]] = {"area_id": row.get("area_id"), "name": name if name != names[key] else None}
        ready, self._ready = self._ready, []
        # Si falta alguno, los que andan se agregan igual y se vuelve a pedir la clave del resto.
        last = None if self._failed else ready.pop()
        turn = asyncio.Semaphore(AT_ONCE)

        async def add(item: dict[str, Any]) -> None:
            async with turn:
                await self.hass.config_entries.flow.async_init(
                    DOMAIN, context={"source": config_entries.SOURCE_IMPORT}, data={"ready": item}
                )

        await asyncio.gather(*(add(item) for item in ready))
        if last is None:
            return self._show_several()
        await self.async_set_unique_id(last["unique_id"], raise_on_progress=False)
        self._abort_if_unique_id_configured()
        return self.async_create_entry(title=last["title"], data=last["data"])

    def _show_several(self, user_input: dict[str, Any] | None = None) -> config_entries.ConfigFlowResult:
        errors: dict[str, str] = {}
        if self._failed:
            reasons = set(self._failed.values())
            errors["base"] = reasons.pop() if len(reasons) == 1 else "some_failed"
        return self.async_show_form(
            step_id="several",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_LOCAL_USER, default=(user_input or {}).get(CONF_LOCAL_USER, "admin")): str,
                    vol.Required(CONF_LOCAL_PASSWORD): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.PASSWORD)
                    ),
                }
            ),
            description_placeholders={
                "devices": "\n".join(f"- {self._found[host].label(self.hass.config.language)}" for host in self._pending)
            },
            errors=errors,
        )

    async def _async_login(
        self, host: str, port: int, user: str, password: str
    ) -> tuple[dict[str, Any], str | None]:
        """Entra al equipo y arma su entrada, o da el motivo por el que no se pudo."""
        client = None
        try:
            camera = await _async_is_local_camera(host, port)
            if camera:
                client = DvripClient(host, DEFAULT_CAMERA_PORT)
                await client.async_connect(user, password)
            else:
                client = await async_open(host, port, user, password)
            serial = str(((await client.async_call("magicBox.getSerialNo")).get("params") or {}).get("sn") or "")
            try:
                model = str(((await client.async_call("magicBox.getDeviceType")).get("params") or {}).get("type") or "")
            except LocalError:
                model = ""
            try:
                device_class = str(((await client.async_call("magicBox.getDeviceClass")).get("params") or {}).get("type") or "")
            except LocalError:
                device_class = ""
        except LocalAuthError as err:
            _LOGGER.warning("El equipo en %s rechazó el ingreso local: %s", host, err)
            return {}, "invalid_auth_local"
        except LocalClosedError as err:
            _LOGGER.warning("El equipo en %s:%s cortó la conexión local: %s", host, port, err)
            return {}, "closed_local"
        except (LocalError, OSError, TimeoutError) as err:
            _LOGGER.warning("No se pudo conectar con el equipo en %s:%s: %s", host, port, err)
            return {}, "cannot_connect_local"
        finally:
            if client is not None:
                await client.async_close()
        if discovery.kind_of({"DeviceType": model, "DeviceClass": device_class}) is None and device_class:
            _LOGGER.warning("Equipo sin soporte en %s: %s (%s)", host, model, device_class)
            return {}, "not_supported"
        if is_recorder(device_class, model):
            return {
                "unique_id": f"local_{serial or host}",
                "title": f"{RECORDER_TITLE} · {model or device_class} {serial or host}",
                "data": {
                    CONF_CONNECTION: CONNECTION_RECORDER,
                    CONF_LOCAL_HOST: host,
                    CONF_LOCAL_PORT: client.port if client.legacy else DEFAULT_CAMERA_PORT,
                    CONF_LOCAL_USER: user,
                    CONF_LOCAL_PASSWORD: password,
                    **({CONF_LOCAL_TRANSPORT: client.transport} if client.legacy else {}),
                },
            }, None
        phone = connection_for(device_class, model)
        data = {
            CONF_CONNECTION: phone or (CONNECTION_CAMERA_LOCAL if camera else CONNECTION_LOCAL),
            CONF_LOCAL_HOST: host,
            CONF_LOCAL_PORT: client.port,
            CONF_LOCAL_USER: user,
            CONF_LOCAL_PASSWORD: password,
        }
        if not camera:
            data[CONF_LOCAL_TRANSPORT] = client.transport
        kind, name = ("Camera", model or "Cámara") if camera else ("Alarm", model or "Central")
        if phone:
            return {
                "unique_id": f"local_{serial or host}",
                "title": f"{TITLES[phone]} · {model} {serial or host}",
                "data": data,
            }, None
        return {
            "unique_id": f"local_{serial or host}",
            "title": f"Dahua {kind} (Local) · {name} {serial or host}",
            "data": data,
        }, None

    async def async_step_import(self, import_data: dict[str, Any]) -> config_entries.ConfigFlowResult:
        """Equipo ya comprobado en el alta de varios."""
        ready = import_data["ready"]
        await self.async_set_unique_id(ready["unique_id"], raise_on_progress=False)
        self._abort_if_unique_id_configured()
        return self.async_create_entry(title=ready["title"], data=ready["data"])

    async def async_step_local(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Central o cámara en la red local: IP, usuario y clave del equipo."""
        errors: dict[str, str] = {}
        if user_input is not None:
            item, error = await self._async_login(
                user_input[CONF_LOCAL_HOST].strip(),
                int(user_input[CONF_LOCAL_PORT]),
                user_input[CONF_LOCAL_USER].strip(),
                user_input[CONF_LOCAL_PASSWORD],
            )
            if error is None:
                await self.async_set_unique_id(item["unique_id"], raise_on_progress=False)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(title=item["title"], data=item["data"])
            errors["base"] = error
        defaults = user_input or {}
        return self.async_show_form(
            step_id="local",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_LOCAL_HOST, default=defaults.get(CONF_LOCAL_HOST, self._host)): str,
                    vol.Required(
                        CONF_LOCAL_PORT, default=defaults.get(CONF_LOCAL_PORT, DEFAULT_LOCAL_PORT)
                    ): vol.All(vol.Coerce(int), vol.Range(min=1, max=65535)),
                    vol.Required(CONF_LOCAL_USER, default=defaults.get(CONF_LOCAL_USER, "admin")): str,
                    vol.Required(CONF_LOCAL_PASSWORD): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.PASSWORD)
                    ),
                }
            ),
            errors=errors,
        )

    async def async_step_switch(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Switch administrable: IP y clave de su página web."""
        errors: dict[str, str] = {}
        if user_input is not None:
            host, password = user_input[CONF_LOCAL_HOST].strip(), user_input[CONF_LOCAL_PASSWORD]
            info, error = await self._async_try_switch(host, password)
            if error is None:
                ready = {
                    "unique_id": f"switch_{info['serial']}",
                    "title": f"Dahua Switch (Local) · {info['name'] or info['model']}",
                    "data": {
                        CONF_CONNECTION: CONNECTION_SWITCH,
                        CONF_LOCAL_HOST: host,
                        CONF_LOCAL_PASSWORD: password,
                    },
                }
                self._switches = self._switches[1:]
                if self._switches or self._pending:
                    # Queda más por agregar: este se guarda ya y el alta sigue con el resto.
                    await self.hass.config_entries.flow.async_init(
                        DOMAIN, context={"source": config_entries.SOURCE_IMPORT}, data={"ready": ready}
                    )
                    return await self._async_next()
                await self.async_set_unique_id(ready["unique_id"], raise_on_progress=False)
                self._abort_if_unique_id_configured(updates={CONF_LOCAL_HOST: host})
                return self.async_create_entry(title=ready["title"], data=ready["data"])
            errors["base"] = error
        return self.async_show_form(
            step_id="switch",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_LOCAL_HOST, default=(user_input or {}).get(CONF_LOCAL_HOST, self._host)): str,
                    vol.Required(CONF_LOCAL_PASSWORD): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.PASSWORD)
                    ),
                }
            ),
            errors=errors,
        )

    async def _async_try_switch(self, host: str, password: str) -> tuple[dict[str, str], str | None]:
        """Datos del switch, o el motivo por el que no se pudo entrar."""
        client = new_client(self.hass, host, password)
        try:
            return await client.async_open(), None
        except SwitchAuthError as err:
            _LOGGER.warning("El switch rechazó el ingreso: %s (intentos restantes: %s)", err, err.remaining)
            return {}, "invalid_auth_local" if err.remaining else "switch_locked"
        except SwitchBusyError:
            return {}, "switch_busy"
        except SwitchError as err:
            _LOGGER.warning("No se pudo conectar con el switch en %s: %s", host, err)
            return {}, "cannot_connect_switch"
        finally:
            await client.async_close()

    async def async_step_cloud(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Central por DoLynk."""
        errors: dict[str, str] = {}

        if user_input is None and self._cloud_entries():
            # La cuenta ya está cargada: en vez de pedir las claves otra vez,
            # solo se elige la central que falta (una entrada por central).
            return await self.async_step_add_hub()

        if user_input is not None:
            # Quita espacios o saltos de línea que quedan al copiar y pegar.
            user_input = {
                k: (v.strip() if isinstance(v, str) else v)
                for k, v in user_input.items()
            }
            # El AccessKey identifica la cuenta; el SecretKey nunca se usa como ID.
            await self.async_set_unique_id(user_input[CONF_ACCESS_KEY])
            self._abort_if_unique_id_configured()

            client = DolynkClient(
                async_get_clientsession(self.hass),
                REGIONS[user_input[CONF_REGION]],
                user_input[CONF_ACCESS_KEY],
                user_input[CONF_SECRET_KEY],
                user_input[CONF_PRODUCT_ID],
            )
            try:
                await client.async_get_token()
            except DolynkAuthError as err:
                _LOGGER.warning("DoLynk rechazo el token: %s", err)
                errors["base"] = "invalid_auth"
            except DolynkError as err:
                _LOGGER.warning("No se pudo conectar con DoLynk: %s", err)
                errors["base"] = "cannot_connect"
            else:
                return self.async_create_entry(
                    title="Dahua Alarm (DoLynk)", data=user_input
                )

        return self.async_show_form(
            step_id="cloud", data_schema=STEP_USER_SCHEMA, errors=errors
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> config_entries.ConfigFlowResult:
        """El equipo o DoLynk rechazó las claves guardadas."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Pide solo la clave nueva; se conservan las entidades y las opciones."""
        entry = self._get_reauth_entry()
        local = entry.data.get(CONF_CONNECTION) in LOCAL_CONNECTIONS
        field = CONF_LOCAL_PASSWORD if local else CONF_SECRET_KEY
        errors: dict[str, str] = {}
        if user_input is not None:
            value = user_input[field] if local else user_input[field].strip()
            data = {**entry.data, field: value}
            error = await (self._async_try_local(data) if local else self._async_try_cloud(data))
            if error is None:
                return self.async_update_reload_and_abort(entry, data=data)
            errors["base"] = error
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(
                {vol.Required(field): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))}
            ),
            description_placeholders={"title": entry.title},
            errors=errors,
        )

    async def _async_try_cloud(self, data: dict[str, Any]) -> str | None:
        client = DolynkClient(
            async_get_clientsession(self.hass),
            REGIONS[data.get(CONF_REGION, DEFAULT_REGION)],
            data[CONF_ACCESS_KEY],
            data[CONF_SECRET_KEY],
            data[CONF_PRODUCT_ID],
        )
        try:
            await client.async_get_token()
        except DolynkAuthError:
            return "invalid_auth"
        except DolynkError:
            return "cannot_connect"
        return None

    async def _async_try_local(self, data: dict[str, Any]) -> str | None:
        if data[CONF_CONNECTION] == CONNECTION_SWITCH:
            return (await self._async_try_switch(data[CONF_LOCAL_HOST], data[CONF_LOCAL_PASSWORD]))[1]
        host, user, password = data[CONF_LOCAL_HOST], data[CONF_LOCAL_USER], data[CONF_LOCAL_PASSWORD]
        client = None
        try:
            # Igual que al cargar la entrada: los grabadores van por el 37777, salvo los viejos (HTTP).
            if data[CONF_CONNECTION] == CONNECTION_CAMERA_LOCAL or (
                data[CONF_CONNECTION] == CONNECTION_RECORDER and data.get(CONF_LOCAL_TRANSPORT) != "http"
            ):
                client = DvripClient(host, int(data.get(CONF_LOCAL_PORT) or DEFAULT_CAMERA_PORT))
                await client.async_connect(user, password)
            else:
                port = int(data.get(CONF_LOCAL_PORT) or DEFAULT_LOCAL_PORT)
                client = await async_open(host, port, user, password, data.get(CONF_LOCAL_TRANSPORT))
        except LocalAuthError:
            return "invalid_auth_local"
        except (LocalError, OSError, TimeoutError):
            return "cannot_connect_local"
        finally:
            if client is not None:
                await client.async_close()
        return None

    async def async_step_add_hub(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Agrega otra central o una cámara de la misma cuenta como entrada propia."""
        entries = self._cloud_entries()
        # Solo las claves de la cuenta (sin el tipo de la entrada de donde se toman).
        account = {key: value for key, value in entries[0].data.items() if key != CONF_CONNECTION}

        client = DolynkClient(
            async_get_clientsession(self.hass),
            REGIONS[account.get(CONF_REGION, DEFAULT_REGION)],
            account[CONF_ACCESS_KEY],
            account[CONF_SECRET_KEY],
            account[CONF_PRODUCT_ID],
        )
        try:
            devices = await client.async_get_devices()
        except DolynkError as err:
            _LOGGER.warning("No se pudo listar las centrales de DoLynk: %s", err)
            return self.async_abort(reason="cannot_connect")

        names = {
            str(device["deviceId"]): device.get("deviceName") or str(device["deviceId"])
            for device in devices
            if device.get("deviceId")
        }
        used = {hub for entry in entries for hub in parse_device_ids(entry.options.get(CONF_DEVICE_IDS))}
        choices: dict[str, str] = {}
        try:
            details = await async_camera_details(client, [hub for hub in names if hub not in used])
        except DolynkError as err:
            _LOGGER.warning("No se pudo leer el detalle de los equipos: %s", err)
            details = {}
        cameras = {device_id for device_id, item in details.items() if is_camera(item)}
        for hub, name in names.items():
            if hub in used:
                continue
            if hub in cameras:
                camera_name = details[hub].get("deviceName") or name
                choices[hub] = f"{camera_name} ({details[hub].get('deviceModel') or hub})"
                continue
            try:
                # Solo las centrales de alarma responden (se descartan DVR, cámaras, etc.).
                await client.async_get_area_arm_mode(hub)
            except DolynkError:
                continue
            choices[hub] = name
        if not choices:
            return self.async_abort(reason="no_hubs_left")

        if user_input is not None:
            hub = user_input[CONF_DEVICE_IDS]
            await self.async_set_unique_id(f"{account[CONF_ACCESS_KEY]}_{hub}")
            self._abort_if_unique_id_configured()
            if hub in cameras:
                return self.async_create_entry(
                    title=f"Dahua Camera (DoLynk) · {choices[hub]}",
                    data={**account, CONF_CONNECTION: CONNECTION_CAMERA},
                    options={CONF_DEVICE_IDS: hub},
                )
            return self.async_create_entry(
                title=f"Dahua Alarm (DoLynk) · {choices[hub]}",
                data=dict(account),
                options={CONF_DEVICE_IDS: hub},
            )

        return self.async_show_form(
            step_id="add_hub",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_DEVICE_IDS): SelectSelector(
                        SelectSelectorConfig(
                            options=[
                                SelectOptionDict(value=hub, label=name)
                                for hub, name in choices.items()
                            ],
                            mode=SelectSelectorMode.DROPDOWN,
                        )
                    )
                }
            ),
        )


class DahuaAlarmOptionsFlow(config_entries.OptionsFlow):
    """Intervalo, centrales, y datos para armar y desarmar."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        if self.config_entry.data.get(CONF_CONNECTION) in (CONNECTION_LOCAL, *CAMERA_LAN_CONNECTIONS):
            return await self.async_step_local(user_input)
        if self.config_entry.data.get(CONF_CONNECTION) == CONNECTION_CAMERA:
            return await self.async_step_camera(user_input)
        if self.config_entry.data.get(CONF_CONNECTION) == CONNECTION_SWITCH:
            return await self.async_step_switch(user_input)
        errors: dict[str, str] = {}
        if user_input is not None:
            for key in (CONF_DEVICE_IDS, CONF_HUB_PASSWORD, CONF_CODE):
                user_input[key] = (user_input.get(key) or "").strip()
            # Por seguridad, armar/desarmar desde HA exige un código propio.
            if user_input[CONF_HUB_PASSWORD] and not user_input[CONF_CODE]:
                errors[CONF_CODE] = "code_required"
            else:
                return self.async_create_entry(data=user_input)

        options = {**self.config_entry.options, **(user_input or {})}
        password = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_SCAN_INTERVAL,
                    default=options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
                ): vol.All(
                    vol.Coerce(int), vol.Range(min=MIN_SCAN_INTERVAL, max=MAX_SCAN_INTERVAL)
                ),
                vol.Optional(
                    CONF_DEVICE_IDS,
                    description={"suggested_value": options.get(CONF_DEVICE_IDS, "")},
                ): str,
                vol.Optional(
                    CONF_HUB_PASSWORD,
                    description={"suggested_value": options.get(CONF_HUB_PASSWORD, "")},
                ): password,
                vol.Optional(
                    CONF_CODE,
                    description={"suggested_value": options.get(CONF_CODE, "")},
                ): password,
                vol.Optional(
                    CONF_FORCE_ARM, default=options.get(CONF_FORCE_ARM, False)
                ): bool,
                vol.Optional(
                    CONF_FORCE_ARM_AUTOMATION,
                    default=options.get(
                        CONF_FORCE_ARM_AUTOMATION, DEFAULT_FORCE_ARM_AUTOMATION
                    ),
                ): bool,
                vol.Optional(
                    CONF_ARM_UNANSWERED, default=options.get(CONF_ARM_UNANSWERED, DEFAULT_ARM_UNANSWERED)
                ): bool,
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema, errors=errors)

    async def async_step_local(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Central o cámara local: cambiar IP, puerto, usuario o clave."""
        data = dict(self.config_entry.data)
        camera = data.get(CONF_CONNECTION) in CAMERA_LAN_CONNECTIONS
        if user_input is not None:
            data.update(
                {
                    CONF_LOCAL_HOST: user_input[CONF_LOCAL_HOST].strip(),
                    CONF_LOCAL_PORT: int(user_input[CONF_LOCAL_PORT]),
                    CONF_LOCAL_USER: user_input[CONF_LOCAL_USER].strip(),
                }
            )
            if user_input.get(CONF_LOCAL_PASSWORD):
                data[CONF_LOCAL_PASSWORD] = user_input[CONF_LOCAL_PASSWORD]
            # Con otra IP o puerto se vuelve a detectar el transporte al cargar (solo la central).
            if not camera and (data[CONF_LOCAL_HOST], data[CONF_LOCAL_PORT]) != (
                self.config_entry.data.get(CONF_LOCAL_HOST),
                self.config_entry.data.get(CONF_LOCAL_PORT),
            ):
                data.pop(CONF_LOCAL_TRANSPORT, None)
            self.hass.config_entries.async_update_entry(self.config_entry, data=data)
            await _async_save_firmware(self.hass, user_input)
            options = {}
            if not camera:
                options = {
                    CONF_CODE: (user_input.get(CONF_CODE) or "").strip(),
                    CONF_FORCE_ARM: bool(user_input.get(CONF_FORCE_ARM, False)),
                    CONF_FORCE_ARM_AUTOMATION: bool(
                        user_input.get(CONF_FORCE_ARM_AUTOMATION, DEFAULT_FORCE_ARM_AUTOMATION)
                    ),
                    CONF_ARM_UNANSWERED: bool(user_input.get(CONF_ARM_UNANSWERED, DEFAULT_ARM_UNANSWERED)),
                }
            return self.async_create_entry(data=options)
        options = self.config_entry.options
        arming: dict[Any, Any] = {}
        if not camera:
            # Sin código, los paneles locales son de solo lectura.
            arming = {
                vol.Optional(
                    CONF_CODE, description={"suggested_value": options.get(CONF_CODE, "")}
                ): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD)),
                vol.Optional(CONF_FORCE_ARM, default=options.get(CONF_FORCE_ARM, False)): bool,
                vol.Optional(
                    CONF_FORCE_ARM_AUTOMATION,
                    default=options.get(CONF_FORCE_ARM_AUTOMATION, DEFAULT_FORCE_ARM_AUTOMATION),
                ): bool,
                vol.Optional(
                    CONF_ARM_UNANSWERED, default=options.get(CONF_ARM_UNANSWERED, DEFAULT_ARM_UNANSWERED)
                ): bool,
            }
        return self.async_show_form(
            step_id="local",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_LOCAL_HOST, default=data.get(CONF_LOCAL_HOST, "")): str,
                    vol.Required(
                        CONF_LOCAL_PORT, default=data.get(CONF_LOCAL_PORT, DEFAULT_LOCAL_PORT)
                    ): vol.All(vol.Coerce(int), vol.Range(min=1, max=65535)),
                    vol.Required(CONF_LOCAL_USER, default=data.get(CONF_LOCAL_USER, "admin")): str,
                    vol.Optional(CONF_LOCAL_PASSWORD): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.PASSWORD)
                    ),
                    **arming,
                    **await _async_firmware_field(self.hass),
                }
            ),
        )

    async def async_step_camera(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Cámara por DoLynk: intervalo de consulta."""
        options = dict(self.config_entry.options)
        if user_input is not None:
            return self.async_create_entry(data={**options, **user_input})
        return self.async_show_form(
            step_id="camera",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_SCAN_INTERVAL,
                        default=options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
                    ): vol.All(
                        vol.Coerce(int), vol.Range(min=MIN_SCAN_INTERVAL, max=MAX_SCAN_INTERVAL)
                    ),
                }
            ),
        )

    async def async_step_switch(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Switch: cambiar IP o clave."""
        data = dict(self.config_entry.data)
        if user_input is not None:
            data[CONF_LOCAL_HOST] = user_input[CONF_LOCAL_HOST].strip()
            if user_input.get(CONF_LOCAL_PASSWORD):
                data[CONF_LOCAL_PASSWORD] = user_input[CONF_LOCAL_PASSWORD]
            self.hass.config_entries.async_update_entry(self.config_entry, data=data)
            await _async_save_firmware(self.hass, user_input)
            return self.async_create_entry(data={})
        return self.async_show_form(
            step_id="switch",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_LOCAL_HOST, default=data[CONF_LOCAL_HOST]): str,
                    vol.Optional(CONF_LOCAL_PASSWORD): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.PASSWORD)
                    ),
                    **await _async_firmware_field(self.hass),
                }
            ),
        )
