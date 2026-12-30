"""Consulta periódica (polling) de las centrales compartidas en DoLynk."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .accessory import accessory_layout, config_family, has_external_input, is_door_plus, merge_changes, supports_talkback
from .api import DolynkAuthError, DolynkClient, DolynkError, gather_limited
from .cache import HubCache
from .emergency import Emergencies
from .texts import shown
from .ipc import async_camera_details, is_camera
from .const import (
    AREA_CHECK_INTERVAL,
    CONF_DEVICE_IDS,
    CONF_SCAN_INTERVAL,
    CONFIG_APPLY_DELAY,
    CONFIG_CONFIRM_TIMEOUT,
    PENDING_CHANGE_TIMEOUT,
    DEFAULT_SCAN_INTERVAL,
    DISCOVERY_INTERVAL,
    DISCOVERY_INTERVAL_EMPTY,
    DOMAIN,
    HUB_FUNCTIONS,
    PIRCAM_SNAPSHOT_MIN_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)


def change_applied(actual: Any, expected: Any) -> bool:
    """True si lo que devuelve DoLynk ya contiene el cambio enviado.

    Los objetos pueden traer campos de más (la lectura informa más que la
    escritura); las listas se comparan elemento por elemento.
    """
    if isinstance(expected, dict):
        return isinstance(actual, dict) and all(
            change_applied(actual.get(key), value) for key, value in expected.items()
        )
    if isinstance(expected, list):
        return (
            isinstance(actual, list)
            and len(actual) == len(expected)
            and all(change_applied(a, e) for a, e in zip(actual, expected))
        )
    return actual == expected

# Si una central falla varias consultas seguidas y luego vuelve a responder,
# se releen sus accesorios y áreas (como hace DMSS al reconectarse).
FAILURES_BEFORE_REDISCOVERY = 3
REDISCOVERY_COOLDOWN = 60


@dataclass
class HubInfo:
    """Datos fijos de una central: se actualizan cada DISCOVERY_INTERVAL."""

    device_id: str
    name: str
    model: str | None = None
    version: str | None = None
    accessories: dict[str, dict[str, Any]] = field(default_factory=dict)
    areas: dict[int, str] = field(default_factory=dict)
    # Accesorios con los que se crearon las entidades (ver accessory_layout).
    layout: dict[str, tuple[bool, str]] = field(default_factory=dict)
    # Configuración de la central (funciones, heartbeat, corte de energía, sirena del tamper).
    functions: dict[str, bool] = field(default_factory=dict)
    heartbeat: dict[str, Any] = field(default_factory=dict)
    power_delay: int | None = None
    tamper_siren: dict[str, Any] = field(default_factory=dict)
    talkback: dict[str, Any] = field(default_factory=dict)  # servicio de intercomunicador
    sia_report: bool | None = None  # envío a la receptora 1 (getArcConfig)
    # No se pudieron leer los accesorios: no se borra ni se guarda nada con estos datos.
    incomplete: bool = False

    def settings(self) -> set[str]:
        """Ajustes que informó la central: deciden qué entidades existen."""
        found = {f"fn_{name}" for name in self.functions}
        for group in ("heartbeat", "tamper_siren", "talkback"):
            found |= {f"{group}_{name}" for name, value in getattr(self, group).items() if value is not None}
        return found | {name for name in ("power_delay", "sia_report") if getattr(self, name) is not None}


@dataclass
class HubState:
    """Estado variable de una central: se actualiza en cada consulta."""

    accessories: dict[str, dict[str, Any]] = field(default_factory=dict)
    arm_modes: dict[int, str] = field(default_factory=dict)
    hub_status: dict[str, Any] = field(default_factory=dict)
    # Fallas del estado del sistema (getSystemStatus).
    system_status: dict[str, Any] = field(default_factory=dict)


def parse_device_ids(value: str | None) -> list[str]:
    """Convierte 'SN1, SN2' en una lista limpia."""
    if not value:
        return []
    return [item.strip() for item in value.replace(";", ",").split(",") if item.strip()]


def parse_areas(infos: list[dict[str, Any]]) -> dict[int, str]:
    """Áreas habilitadas que informa getAreaInfos: {id: nombre}."""
    areas: dict[int, str] = {}
    for index, area in enumerate(infos, start=1):
        area_id = area.get("areaId") or area.get("id") or index
        try:
            area_id = int(area_id)
        except (TypeError, ValueError):
            area_id = index
        if str(area.get("enable", "true")).lower() in ("false", "0", "off"):
            continue
        areas[area_id] = area.get("name") or f"Área {area_id}"
    return areas


class DahuaAlarmCoordinator(DataUpdateCoordinator[dict[str, HubState]]):
    """Descubre las centrales y consulta su estado."""

    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, client: DolynkClient
    ) -> None:
        interval = int(entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL))
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(seconds=interval),
        )
        self.client = client
        self.manual_ids = parse_device_ids(entry.options.get(CONF_DEVICE_IDS))
        self.hubs: dict[str, HubInfo] = {}
        self.main_devices: dict[str, str] = {}  # central -> su dispositivo en HA
        self.cache = HubCache(hass, entry.entry_id)
        # Modo de áreas recién confirmado de cada central: {central: (hora, modos)}.
        self._fast_modes: dict[str, tuple[float, dict[int, str]]] = {}
        self._last_discovery = 0.0
        self._last_area_check = 0.0
        self._discovered_once = False
        self._failures: dict[str, int] = {}
        self._rediscover_pending = False
        # Centrales elegidas a mano que ya no figuran en la lista de DoLynk.
        self._not_listed: set[str] = set()
        # Estado que llega por mensajes (ver events.py): disparos momentáneos por
        # accesorio {(central, accesorio): vence} y áreas disparadas {(central, área)}.
        self.event_alarms: dict[tuple[str, str], float] = {}
        self.triggered_areas: set[tuple[str, int]] = set()
        self.emergencies = Emergencies(hass, self.async_update_listeners)
        # Última foto de cada cámara con PIR: {(central, accesorio): (url, hora UTC)}.
        self.pircam_snapshots: dict[tuple[str, str], tuple[str, datetime]] = {}
        self._pircam_last_request: dict[tuple[str, str], float] = {}
        # Cambios de configuración enviados que DoLynk todavía no muestra: la nube
        # tarda hasta ~1 min en devolver el valor nuevo (visto con el ARD324 Plus).
        # Mientras tanto se mantiene el valor enviado para que el control no "rebote".
        self._pending_changes: dict[tuple[str, str], list[tuple[dict[str, Any], float]]] = {}
        # La central descarta sin error un cambio que llega mientras todavía aplica
        # otro (visto con el teclado, cambios a ~6-12 s): se mandan de a uno por
        # central y se espera a que DoLynk devuelva cada uno.
        self._config_locks: dict[str, asyncio.Lock] = {}

    def is_event_alarm(self, device_id: str, accessory_id: str) -> bool:
        """True si el accesorio informó un disparo hace instantes (por mensaje)."""
        until = self.event_alarms.get((device_id, accessory_id))
        return until is not None and until > time.monotonic()

    def async_set_modes(self, device_id: str, modes: dict[int, str]) -> None:
        """Modo de áreas recién confirmado: gana sobre una lectura completa empezada antes."""
        state = (self.data or {}).get(device_id)
        if state is None:
            return
        state.arm_modes.update(modes)
        self._fast_modes[device_id] = (time.monotonic(), dict(state.arm_modes))
        self.async_update_listeners()

    def ensure_disarmed(self, device_id: str) -> None:
        """Dahua no acepta cambios de configuración con un área armada: se avisa antes."""
        state = (self.data or {}).get(device_id)
        armed = [area for area, mode in (state.arm_modes if state else {}).items() if mode != "D"]
        if armed:
            raise HomeAssistantError(
                "No se puede cambiar la configuración con la alarma armada: desarmá primero"
                if self.hass.config.language.startswith("es")
                else "Settings cannot be changed while an area is armed: disarm first"
            )

    def is_area_triggered(self, device_id: str, area_id: int) -> bool:
        """True si el área tuvo un disparo y todavía no se desarmó."""
        return (device_id, area_id) in self.triggered_areas

    async def _async_poll_plus_inputs(self) -> None:
        """Estado de la entrada cableada de los magnéticos Plus (ARD324-W2).

        El Plus no la informa en getAccessoryStatus (externalAlarm queda en 0): la
        informa en getAccessoryInfo, externalSensors[].status. Se relee en cada consulta,
        solo en centrales con un Plus con la entrada activa, y se copia solo ese "status"
        (no se pisa la configuración ni los cambios pendientes).
        """
        hubs = [
            (device_id, hub)
            for device_id, hub in self.hubs.items()
            if any(is_door_plus(info) and has_external_input(info) for info in hub.accessories.values())
        ]
        if not hubs:
            return
        results = await asyncio.gather(
            *(self.client.async_get_accessory_info(device_id) for device_id, _ in hubs),
            return_exceptions=True,
        )
        for (device_id, hub), infos in zip(hubs, results):
            if isinstance(infos, BaseException):
                continue
            for fresh in infos:
                accessory_id = str(fresh.get("id") or "")
                current = hub.accessories.get(accessory_id)
                if current is None or not is_door_plus(current):
                    continue
                new_sensors = fresh.get("externalSensors")
                old_sensors = current.get("externalSensors")
                if not isinstance(new_sensors, list) or not isinstance(old_sensors, list):
                    continue
                merged = [
                    {**old, "status": new.get("status")} if isinstance(old, dict) and isinstance(new, dict) else old
                    for old, new in zip(old_sensors, new_sensors)
                ] + old_sensors[len(new_sensors):]
                if merged != old_sensors:
                    hub.accessories[accessory_id] = {**current, "externalSensors": merged}

    async def _async_update_data(self) -> dict[str, HubState]:
        wait = DISCOVERY_INTERVAL if self.hubs else DISCOVERY_INTERVAL_EMPTY
        now = time.monotonic()
        if not self._discovered_once and await self._async_load_cache():
            # Arranque con lo guardado: los datos fijos se releen en la próxima consulta.
            self._last_discovery = now - DISCOVERY_INTERVAL
            self._last_area_check = now
        elif not self._discovered_once or now - self._last_discovery > wait:
            await self._async_discover()
            self._last_area_check = time.monotonic()
        elif self._rediscover_pending and now - self._last_discovery > REDISCOVERY_COOLDOWN:
            # Una central que venía fallando volvió a responder: se releen sus datos fijos.
            _LOGGER.info("Una central volvió a responder; se releen sus accesorios y áreas")
            await self._async_discover()
            self._last_area_check = time.monotonic()
        elif now - self._last_area_check > AREA_CHECK_INTERVAL:
            await self._async_check_areas()
        else:
            # Los otros casos ya releen los accesorios completos.
            await self._async_poll_plus_inputs()

        result: dict[str, HubState] = {}
        errors: list[str] = []
        for device_id in self.hubs:
            try:
                result[device_id] = await self._async_read_hub(device_id)
            except DolynkError as err:
                if isinstance(err, DolynkAuthError):
                    self._ask_credentials()
                errors.append(f"{device_id}: {err}")
                self._failures[device_id] = self._failures.get(device_id, 0) + 1
                if self._failures[device_id] == FAILURES_BEFORE_REDISCOVERY:
                    self._rediscover_pending = True
                previous = (self.data or {}).get(device_id)
                if previous is not None and self._failures[device_id] < FAILURES_BEFORE_REDISCOVERY:
                    # Un error suelto de DoLynk (visto al armar, 20/12) no deja todo
                    # "no disponible": se conserva la última lectura.
                    result[device_id] = previous
            else:
                if self._failures.pop(device_id, 0) >= FAILURES_BEFORE_REDISCOVERY:
                    self._rediscover_pending = True
        if errors and not result:
            raise UpdateFailed(shown(self.hass, "; ".join(errors)))
        for error in errors:
            _LOGGER.warning("No se pudo leer la central %s", error)
        # Áreas desarmadas: se olvidan los disparos recibidos por mensaje.
        self.triggered_areas = {
            (device_id, area_id)
            for device_id, area_id in self.triggered_areas
            if device_id in result and result[device_id].arm_modes.get(area_id) not in (None, "D")
        }
        return result

    def _ask_credentials(self) -> None:
        """Pide las claves nuevas en HA. Se sigue intentando, por si el rechazo fue pasajero."""
        if self.config_entry is not None:
            self.config_entry.async_start_reauth_if_available(self.hass)

    async def _async_load_cache(self) -> bool:
        """Toma las centrales de la última vez. False si no sirven y hay que preguntarle a DoLynk."""
        owned = set() if self.manual_ids else self._hubs_owned_elsewhere()
        hubs = {
            data["device_id"]: HubInfo(**data)
            for data in await self.cache.async_load()
            if data["device_id"] not in owned
        }
        if not hubs or (self.manual_ids and set(hubs) != set(self.manual_ids)):
            return False
        for hub in hubs.values():
            hub.layout = accessory_layout(hub.accessories)
        self.hubs = hubs
        self._discovered_once = True
        return True

    async def _async_reload(self) -> None:
        """Recarga la entrada para crear o borrar entidades, con los datos nuevos ya guardados."""
        await self.cache.async_save(self.hubs.values())
        if self.config_entry is not None:
            self.hass.config_entries.async_schedule_reload(self.config_entry.entry_id)

    def _hubs_owned_elsewhere(self) -> set[str]:
        """Centrales que ya tienen una entrada propia (elegida en el paso «Agregar central»)."""
        owned: set[str] = set()
        for entry in self.hass.config_entries.async_entries(DOMAIN):
            if self.config_entry is not None and entry.entry_id == self.config_entry.entry_id:
                continue
            owned.update(parse_device_ids(entry.options.get(CONF_DEVICE_IDS)))
        return owned

    async def _async_discover(self) -> None:
        """Busca las centrales y sus datos fijos (accesorios y áreas)."""
        self._last_discovery = time.monotonic()
        try:
            if self.manual_ids:
                # Se toman nombre, modelo y versión de la lista de DoLynk.
                listed = {
                    str(device["deviceId"]): device
                    for device in await self.client.async_get_devices()
                    if device.get("deviceId")
                }
                candidates = [
                    listed.get(device_id, {"deviceId": device_id})
                    for device_id in self.manual_ids
                ]
                # Una central elegida que no figura en la lista dejó de estar compartida
                # (antes se la conservaba en silencio y el aviso nunca salía, 20/12).
                self._not_listed = {d for d in self.manual_ids if d not in listed}
            else:
                # Sin centrales elegidas, esta entrada toma las que no tienen entrada propia.
                owned = self._hubs_owned_elsewhere()
                candidates = [
                    device
                    for device in await self.client.async_get_devices()
                    if str(device["deviceId"]) not in owned
                ]
                # Las cámaras también contestan getAreaArmMode: se descartan por categoría.
                try:
                    details = await async_camera_details(
                        self.client, [str(device["deviceId"]) for device in candidates]
                    )
                except DolynkError as err:
                    _LOGGER.debug("Categoría de los equipos no disponible: %s", err)
                    details = {}
                candidates = [
                    device
                    for device in candidates
                    if not is_camera(details.get(str(device["deviceId"]), {}))
                ]
        except DolynkError as err:
            if not self._discovered_once:
                if isinstance(err, DolynkAuthError):
                    self._ask_credentials()
                raise UpdateFailed(shown(self.hass, f"No se pudo listar los equipos: {err}")) from err
            _LOGGER.warning("No se pudo actualizar la lista de equipos: %s", err)
            return

        hubs: dict[str, HubInfo] = {}
        for device in candidates:
            device_id = str(device["deviceId"])
            try:
                # Una central informa siempre el modo de sus áreas. Un DVR contesta sin
                # error, pero vacío: se confirma con la lista de áreas y se descarta.
                if (
                    not await self.client.async_get_area_arm_mode(device_id)
                    and device_id not in self.hubs
                    and not await self.client.async_get_area_infos(device_id)
                ):
                    _LOGGER.info("%s no es una central de alarma: no se carga", device_id)
                    continue
            except DolynkError as err:
                _LOGGER.debug("%s no responde como central de alarma: %s", device_id, err)
                if device_id in self.hubs:
                    # Central ya conocida que no responde ahora: se conserva para que
                    # vuelva a tomarse al reconectarse, sin descartar sus entidades.
                    hubs[device_id] = self.hubs[device_id]
                continue
            hub = HubInfo(
                device_id=device_id,
                name=device.get("deviceName") or f"Central {device_id}",
                model=device.get("deviceModel"),
                version=device.get("deviceVersion"),
            )
            await self._async_load_static(hub, self.hubs.get(device_id))
            hubs[device_id] = hub

        _LOGGER.info(
            "DoLynk: %s equipo(s) compartido(s), %s central(es) de alarma: %s",
            len(candidates),
            len(hubs),
            ", ".join(f"{h.name} ({h.device_id}, {len(h.accessories)} accesorios)" for h in hubs.values())
            or "ninguna",
        )

        changed = set(hubs) != set(self.hubs) or any(
            # Se creó, borró o renombró un área (solo si la central informó sus áreas).
            (hub.areas and hub.areas != self.hubs[device_id].areas)
            or (hub.layout and hub.layout != self.hubs[device_id].layout)
            or (self.hubs[device_id].incomplete and not hub.incomplete)
            or hub.settings() - self.hubs[device_id].settings()
            for device_id, hub in hubs.items()
            if device_id in self.hubs
        )
        self._update_not_shared_issues(hubs)
        # Sin los accesorios de alguna central se vuelve a intentar en un minuto.
        self._rediscover_pending = any(hub.incomplete for hub in hubs.values())
        self.hubs = hubs
        if changed and self._discovered_once:
            # Cambiaron las centrales o sus áreas: se recarga para crear o borrar entidades.
            _LOGGER.info("Cambió la lista de centrales o de áreas; se recarga la integración")
            await self._async_reload()
        else:
            await self.cache.async_save(self.hubs.values())
        self._discovered_once = True

    @property
    def not_listed(self) -> set[str]:
        """Centrales elegidas para esta entrada que ya no figuran en DoLynk."""
        return self._not_listed

    def _update_not_shared_issues(self, hubs: dict[str, HubInfo]) -> None:
        """Avisa en Reparaciones si una central que estaba compartida dejó de estarlo."""
        missing: dict[str, str] = {}
        if self._discovered_once:
            missing.update(
                {device_id: hub.name for device_id, hub in self.hubs.items() if device_id not in hubs}
            )
        for device_id in self._not_listed:
            # Central elegida para esta entrada que no figura en DoLynk: se avisa
            # siempre, también justo después de reiniciar HA.
            known = self.hubs.get(device_id) or hubs.get(device_id)
            title = self.config_entry.title if self.config_entry is not None else ""
            missing[device_id] = known.name if known else (title or device_id)
        for device_id, name in missing.items():
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                f"hub_not_shared_{device_id}",
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key="hub_not_shared",
                translation_placeholders={"name": name},
            )
        for device_id in hubs:
            if device_id in self._not_listed:
                continue
            # Si vuelve a estar compartida, el aviso se borra solo.
            ir.async_delete_issue(self.hass, DOMAIN, f"hub_not_shared_{device_id}")

    async def _async_load_static(self, hub: HubInfo, known: HubInfo | None = None) -> None:
        """Nombres y tipos de accesorios, y nombres de áreas.

        Lo que DoLynk no conteste se conserva de `known` (la lectura anterior).
        """

        async def accessories() -> None:
            try:
                for info in await self.client.async_get_accessory_info(hub.device_id):
                    if info.get("id"):
                        hub.accessories[str(info["id"])] = info
            except DolynkError as err:
                _LOGGER.warning("No se pudo leer los accesorios de %s: %s", hub.device_id, err)
                hub.accessories = dict(known.accessories) if known else {}
                hub.incomplete = not hub.accessories

        async def areas() -> None:
            try:
                hub.areas.update(
                    parse_areas(await self.client.async_get_area_infos(hub.device_id))
                )
            except DolynkError as err:
                _LOGGER.warning("No se pudo leer las áreas de %s: %s", hub.device_id, err)
                hub.areas = dict(known.areas) if known else {}

        await asyncio.gather(accessories(), areas())
        hub.layout = accessory_layout(hub.accessories)
        await self._async_load_settings(hub, known)

    async def _async_load_settings(self, hub: HubInfo, known: HubInfo | None = None) -> None:
        """Lee la configuración de la central (funciones, heartbeat, corte de 220 V, sirena)."""

        async def function(config: str) -> None:
            try:
                hub.functions[config] = await self.client.async_get_hub_function(hub.device_id, config)
            except DolynkError as err:
                _LOGGER.debug("Función %s de %s no disponible: %s", config, hub.device_id, err)
                if known and config in known.functions:
                    hub.functions[config] = known.functions[config]

        async def setting(name: str, reader: Callable[[str], Awaitable[Any]]) -> None:
            try:
                setattr(hub, name, await reader(hub.device_id))
            except DolynkError as err:
                _LOGGER.debug("%s de %s no disponible: %s", name, hub.device_id, err)
                if known:
                    setattr(hub, name, getattr(known, name))

        readers = {
            "heartbeat": self.client.async_get_heartbeat,
            "power_delay": self.client.async_get_power_delay,
            "tamper_siren": self.client.async_get_tamper_siren,
            "sia_report": self.client.async_get_sia_report,
        }
        # Solo si la central tiene un equipo con intercomunicador.
        if any(supports_talkback(info) for info in hub.accessories.values()):
            readers["talkback"] = self.client.async_get_talkback
        await gather_limited(
            *(function(config) for config in HUB_FUNCTIONS),
            *(setting(name, reader) for name, reader in readers.items()),
        )

    async def async_set_hub_setting(self, device_id: str, change: Callable[[], Awaitable[None]]) -> None:
        """Aplica un cambio en la central y vuelve a leer su configuración."""
        self.ensure_disarmed(device_id)
        hub = self.hubs[device_id]
        await change()
        await asyncio.sleep(CONFIG_APPLY_DELAY)
        await self._async_load_settings(hub)
        self.async_update_listeners()

    async def _async_check_areas(self) -> None:
        """Revisa rápido si cambiaron las áreas; si cambiaron, recarga la integración."""
        self._last_area_check = time.monotonic()
        if await self._async_refresh_accessories():
            return
        for device_id, hub in self.hubs.items():
            try:
                areas = parse_areas(await self.client.async_get_area_infos(device_id))
            except DolynkError as err:
                _LOGGER.debug("No se pudo revisar las áreas de %s: %s", device_id, err)
                continue
            # Sin áreas informadas no se decide nada (evita borrar por un error).
            if areas and areas != hub.areas:
                _LOGGER.info(
                    "Cambiaron las áreas de %s (%s → %s); se recarga la integración",
                    device_id,
                    sorted(hub.areas),
                    sorted(areas),
                )
                hub.areas = areas
                await self._async_reload()
                return

    async def _async_read_hub(self, device_id: str) -> HubState:
        state = HubState()
        started = time.monotonic()

        async def optional(name: str, call: Awaitable[dict[str, Any]]) -> dict[str, Any]:
            try:
                return await call
            except DolynkError as err:
                _LOGGER.debug("%s de %s no disponible: %s", name, device_id, err)
                return {}

        state.hub_status, state.system_status, statuses, modes = await asyncio.gather(
            optional("Estado de la central", self.client.async_get_hub_status(device_id)),
            optional("Estado del sistema", self.client.async_get_system_status(device_id)),
            self.client.async_get_accessory_status(device_id),
            self.client.async_get_area_arm_mode(device_id),
        )
        for status in statuses:
            if status.get("id"):
                state.accessories[str(status["id"])] = status
        for mode in modes:
            try:
                state.arm_modes[int(mode["areaId"])] = str(mode.get("mode"))
            except (KeyError, TypeError, ValueError):
                continue
        modes_at, fast_modes = self._fast_modes.get(device_id, (0.0, {}))
        if modes_at > started:
            state.arm_modes.update(fast_modes)
        hub = self.hubs.get(device_id)
        if hub is not None and not hub.areas:
            # Solo si la central no informó ninguna área: se usan las del estado.
            # getAreaArmMode devuelve todas las áreas posibles (32 en el ARC3000H),
            # aunque no estén creadas, así que no se mezclan con las de getAreaInfos.
            for area_id in state.arm_modes:
                hub.areas.setdefault(area_id, f"Área {area_id}")
        return state

    async def _async_refresh_accessories(self) -> bool:
        """Relee la configuración de los accesorios (también los cambios hechos en DMSS).

        Devuelve True si se programó una recarga porque se agregó, borró o
        renombró un accesorio, o se activó o desactivó una entrada cableada.
        """
        for device_id, hub in self.hubs.items():
            try:
                infos = await self.client.async_get_accessory_info(device_id)
            except DolynkError as err:
                _LOGGER.debug("No se pudo releer los accesorios de %s: %s", device_id, err)
                continue
            fresh = {str(info["id"]): info for info in infos if info.get("id")}
            if not fresh:
                continue
            self._apply_pending(device_id, fresh)
            hub.accessories = fresh
            if hub.layout and accessory_layout(fresh) != hub.layout:
                _LOGGER.info("Cambiaron los accesorios de %s; se recarga la integración", device_id)
                await self._async_reload()
                return True
        return False

    def _apply_pending(self, device_id: str, fresh: dict[str, dict[str, Any]]) -> None:
        """Mantiene los cambios recién enviados hasta que DoLynk los muestre (o venzan)."""
        now = time.monotonic()
        for (dev, accessory_id), items in list(self._pending_changes.items()):
            if dev != device_id:
                continue
            info = fresh.get(accessory_id)
            items = [(changes, until) for changes, until in items if until > now]
            if info is None or not items:
                self._pending_changes.pop((dev, accessory_id), None)
                continue
            items = [(changes, until) for changes, until in items if not change_applied(info, changes)]
            if not items:
                # DoLynk ya muestra los valores enviados.
                self._pending_changes.pop((dev, accessory_id), None)
                continue
            merged = info
            for changes, _ in items:
                merged = merge_changes(merged, changes)
            fresh[accessory_id] = merged
            self._pending_changes[(dev, accessory_id)] = items

    async def async_pircam_snapshot(self, device_id: str, accessory_id: str) -> bool:
        """Pide una foto a la cámara con PIR. Devuelve False si se pidió hace menos de 30 s."""
        key = (device_id, accessory_id)
        now = time.monotonic()
        if now - self._pircam_last_request.get(key, -PIRCAM_SNAPSHOT_MIN_INTERVAL) < PIRCAM_SNAPSHOT_MIN_INTERVAL:
            return False
        self._pircam_last_request[key] = now
        info = self.hubs[device_id].accessories.get(accessory_id, {})
        url = await self.client.async_get_pircam_snapshot(
            device_id, accessory_id, info.get("channel", 0)
        )
        if url:
            self.pircam_snapshots[key] = (url, datetime.now(timezone.utc))
            self.async_update_listeners()
        return True

    async def async_accessory_test(self, device_id: str, accessory_id: str, payload: dict[str, Any]) -> None:
        """Prueba de un accesorio: captura, RF-HD o sirena (se manda sola, como pide Dahua)."""
        self.ensure_disarmed(device_id)
        info = self.hubs[device_id].accessories.get(accessory_id, {})
        await self.client.async_set_accessory_info(
            device_id, info.get("type"), accessory_id, payload
        )

    async def async_set_accessory_info(
        self, device_id: str, accessory_id: str, changes: dict[str, Any]
    ) -> None:
        """Cambia la configuración de un accesorio y la vuelve a leer de la central."""
        self.ensure_disarmed(device_id)
        hub = self.hubs[device_id]
        info = hub.accessories.get(accessory_id, {})
        # El valor se muestra enseguida: la central puede tardar ~30 s en responder
        # (visto con el ARD324 Plus) y DoLynk algo más en devolverlo.
        key = (device_id, accessory_id)
        pending = (changes, time.monotonic() + PENDING_CHANGE_TIMEOUT)
        self._pending_changes.setdefault(key, []).append(pending)
        hub.accessories[accessory_id] = merge_changes(info, changes)
        self.async_update_listeners()
        lock = self._config_locks.setdefault(device_id, asyncio.Lock())
        async with lock:
            try:
                for attempt in range(2):
                    # Se arma con la configuración actual (incluye los cambios anteriores).
                    current = self.hubs[device_id].accessories.get(accessory_id, info)
                    await self.client.async_set_accessory_info(
                        device_id, config_family(current), accessory_id, changes
                    )
                    if await self._async_wait_applied(device_id, accessory_id, changes):
                        break
                    _LOGGER.info(
                        "La central no aplicó el cambio de %s (intento %s)", accessory_id, attempt + 1
                    )
                else:
                    # Sin error pero sin efecto (p. ej. un valor que no admite): se vuelve al real.
                    raise DolynkError("la central no aplicó el cambio")
            except Exception:
                items = self._pending_changes.get(key, [])
                if pending in items:
                    items.remove(pending)
                if not items:
                    self._pending_changes.pop(key, None)
                # Se deshace solo este cambio: mientras esperaba su turno pudo haber entrado otro.
                now_hub = self.hubs.get(device_id)
                if now_hub is not None:
                    now_info = dict(now_hub.accessories.get(accessory_id, info))
                    for name in changes:
                        now_info[name] = info.get(name)
                    now_hub.accessories[accessory_id] = now_info
                self.async_update_listeners()
                raise
        if not await self._async_refresh_accessories():
            self.async_update_listeners()

    async def _async_wait_applied(
        self, device_id: str, accessory_id: str, changes: dict[str, Any]
    ) -> bool:
        """Espera a que DoLynk devuelva el cambio (hasta CONFIG_CONFIRM_TIMEOUT)."""
        deadline = time.monotonic() + CONFIG_CONFIRM_TIMEOUT
        await asyncio.sleep(CONFIG_APPLY_DELAY)
        while True:
            try:
                infos = await self.client.async_get_accessory_info(device_id)
            except DolynkError as err:
                _LOGGER.debug("No se pudo verificar el cambio de %s: %s", accessory_id, err)
                infos = []
            for item in infos:
                if str(item.get("id")) == accessory_id and change_applied(item, changes):
                    return True
            if time.monotonic() >= deadline:
                return False
            await asyncio.sleep(CONFIG_APPLY_DELAY)
