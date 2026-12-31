"""Switch Dahua administrable por la red local (página web del equipo, puerto 80).

Copyright Guillermo Scarantino. Licencia Apache 2.0.

El switch no habla DHIP ni el protocolo de las cámaras: su página usa consultas .cgi con
respuestas de texto separadas por "/" y "|". Probado con el DH-CS4010-8ET-110.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
import hashlib
import logging
import re
from typing import Any
import unicodedata
from urllib.parse import quote

import aiohttp
from yarl import URL

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .const import CONF_LOCAL_HOST, CONF_LOCAL_PASSWORD, DOMAIN
from .texts import config_error, shown

_LOGGER = logging.getLogger(__name__)

USER = "admin"  # el switch tiene un único usuario
TIMEOUT = 10
SCAN_INTERVAL = timedelta(seconds=15)  # también mantiene viva la sesión, como hace su página
NAME_LENGTH = 16  # nombre de un puerto: letras, números, espacio y "_"
POE_OFF_SECONDS = 8
POE_ON_ATTEMPTS = 10
POE_ON_DELAY = 3
# Estado del enlace -> Mbit/s (0 = desconectado; 1 = automático, sin dato).
SPEEDS = {0: 0, 2: 10, 3: 10, 4: 100, 5: 100, 6: 1000, 7: 2500, 8: 5000, 9: 10000}


class SwitchError(Exception):
    """El switch no contestó o rechazó el pedido."""


class SwitchAuthError(SwitchError):
    """Clave incorrecta o usuario bloqueado."""

    def __init__(self, message: str, remaining: int = 0) -> None:
        super().__init__(message)
        self.remaining = remaining


class SwitchUnreportedError(SwitchError):
    """El switch no informó todos los ajustes PoE del puerto: no se escribe nada."""


class SwitchBusyError(SwitchError):
    """No quedan sesiones libres en el switch."""


@dataclass
class PoePort:
    """Ajustes PoE de un puerto. Se escriben todos juntos: hay que conservarlos.

    None = el switch no lo informó.
    """

    watts: float
    enabled: bool | None
    long_distance: str | None = None
    watchdog: bool | None = None
    force: str | None = None
    enhanced: str | None = None


@dataclass
class SwitchPort:
    number: int
    name: str = ""
    speed: int | None = None
    received: float | None = None  # Mbit/s que entran al switch (los manda el equipo)
    sent: float | None = None  # Mbit/s que salen del switch (van al equipo)
    errors: int | None = None
    blocked: bool = False
    poe: PoePort | None = None

    @property
    def linked(self) -> bool:
        return self.speed != 0


@dataclass
class SwitchData:
    ports: dict[int, SwitchPort] = field(default_factory=dict)
    power: dict[str, float] = field(default_factory=dict)
    poe_permanent: bool | None = None
    mirrors: list[dict[str, Any]] = field(default_factory=list)
    booted: datetime | None = None


# --- Formato de las respuestas ---


def split_fields(text: str) -> list[str]:
    r"""Campos separados por "/"; una barra dentro de un nombre viene como "\/"."""
    return [item.replace("\0", "/") for item in text.replace("\\/", "\0").split("/")]


def rows(text: str) -> list[list[str]]:
    """Tabla "cantidad|fila|fila|": cada fila con sus campos."""
    return [split_fields(row) for row in text.strip().split("|")[1:] if row]


def _int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _at(items: list[str], index: int, default: str = "") -> str:
    return items[index] if len(items) > index else default


def clean_name(text: str) -> str:
    """El nombre como lo admite el switch: sin acentos ni signos."""
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Za-z0-9_ ]", "", plain).strip()[:NAME_LENGTH].strip()


def login_hash(password: str, realm: str, nonce: str, extended: str, algorithm: str) -> str:
    """Respuesta al desafío de ingreso, igual que su página: el MD5 va en mayúsculas.

    SHA-256 (otros modelos o versiones) está sin probar.
    """

    def digest(text: str) -> str:
        if algorithm == "sha256":
            return hashlib.sha256(text.encode()).hexdigest()
        return hashlib.md5(text.encode(), usedforsecurity=False).hexdigest().upper()

    answer = digest(f"{nonce}:{digest(f'{USER}:{password}:{realm}')}")
    if extended == "0":
        return answer
    return f"{answer}/{digest(f'{nonce}:' + digest(f'{USER}:{realm}:{password}'))}"


_ON_OFF = {"1": True, "0": False}


def parse_poe(text: str) -> dict[int, PoePort]:
    """Consumo (viene en décimas de W) y ajustes de cada puerto con PoE."""
    return {
        _int(row[0]): PoePort(
            watts=_int(row[2]) / 10,
            enabled=_ON_OFF.get(row[3]),
            long_distance=_at(row, 4) or None,
            watchdog=_ON_OFF.get(_at(row, 5)),
            force=_at(row, 6) or None,
            enhanced=_at(row, 7) or None,
        )
        for row in rows(text)
        if len(row) >= 4
    }


def parse_ports(config: str, stats: str, blocked: str, poe: str) -> dict[int, SwitchPort]:
    """Une las cuatro tablas por número de puerto físico."""
    ports: dict[int, SwitchPort] = {}
    for row in rows(config):
        if len(row) < 8 or row[1] != "0":  # 1 = grupo de puertos (agregación)
            continue
        number = _int(row[0])
        ports[number] = SwitchPort(number, row[3].strip(), SPEEDS.get(_int(row[7], -1)))
    for row in rows(stats):
        if len(row) < 4 or row[1] != "0" or (port := ports.get(_int(row[0]))) is None:
            continue
        if port.speed is not None:
            # Uso en centésimas de por ciento de la velocidad del enlace.
            port.received = round(_int(row[2]) * port.speed / 10000, 2)
            port.sent = round(_int(row[3]) * port.speed / 10000, 2)
        if len(row) >= 16:
            port.errors = ((_int(row[12]) + _int(row[14])) << 32) + _int(row[13]) + _int(row[15])
    for item in blocked.strip().split("/"):
        if (port := ports.get(_int(item, -1))) is not None:
            port.blocked = True
    for number, settings in parse_poe(poe).items():
        if (port := ports.get(number)) is not None:
            port.poe = settings
    return ports


class SwitchClient:
    """Una sola sesión con el switch: tiene pocas y bloquea tras varios ingresos fallidos."""

    def __init__(self, session: aiohttp.ClientSession, host: str, password: str, retry: bool) -> None:
        self._session = session
        self._base = f"http://{host}"
        self._password = password
        self._retry = retry  # repetir una vez un ingreso rechazado
        self._cookie: str | None = None
        self._lock = asyncio.Lock()
        self.port_count = 0
        self.has_poe = False

    # --- Transporte ---

    async def _async_send(
        self, method: str, path: str, params: str | None = None, raw: bool = False
    ) -> tuple[int, str, aiohttp.typedefs.LooseHeaders]:
        headers = {}
        if self._cookie:
            headers = {"Cookie": self._cookie, "X-Cookie": self._cookie}
        url, data = f"{self._base}/{path}", None
        if params is not None:
            encoded = f"params={params if raw else quote(params, safe='')}"
            if method == "POST":
                data = encoded.encode()
                headers["Content-Type"] = "application/x-www-form-urlencoded; charset=UTF-8"
            else:
                url += ("&" if "?" in url else "?") + encoded
        try:
            async with self._session.request(
                method,
                URL(url, encoded=True),
                headers=headers,
                data=data,
                allow_redirects=False,
                timeout=aiohttp.ClientTimeout(total=TIMEOUT),
            ) as answer:
                body = (await answer.read()).decode("utf-8", "replace")
                return answer.status, body, answer.headers
        except (aiohttp.ClientError, TimeoutError, OSError, ValueError) as err:
            raise SwitchError(f"sin respuesta del switch: {type(err).__name__}") from err

    async def _async_login(self, retry: bool) -> None:
        await self._async_logout()
        status, body, _ = await self._async_send("GET", "get_challenge.cgi", USER)
        challenge = body.strip().split("/")
        if status != 200 or len(challenge) < 3:
            raise SwitchError("el equipo no contestó como un switch Dahua")
        answer = login_hash(self._password, *challenge[:3], _at(challenge, 3))
        status, body, headers = await self._async_send("POST", "login.cgi", f"{USER}/{answer}")
        if status != 200:
            parts = body.strip().split("/")
            if len(parts) < 2 or not parts[0].strip().isdigit():
                raise SwitchError(f"el switch no aceptó el ingreso: HTTP {status}")
            if _at(parts, 2) == "1":
                raise SwitchBusyError("el switch no tiene sesiones libres")
            remaining = _int(parts[0])
            # El desafío es uno solo: si alguien abre la página en ese momento, el nuestro
            # deja de valer. Se repite una vez, nunca con pocos intentos por delante.
            if retry and remaining >= 3:
                await self._async_login(False)
                return
            if remaining:
                raise SwitchAuthError("clave del switch incorrecta", remaining)
            raise SwitchAuthError("usuario del switch bloqueado por varios ingresos fallidos")
        cookies = [item.split(";")[0].strip() for item in headers.getall("Set-Cookie", [])]
        if not cookies:
            raise SwitchError("el switch no abrió la sesión")
        self._cookie = "; ".join(cookies)

    async def _async_logout(self) -> None:
        if self._cookie is None:
            return
        try:
            await self._async_send("POST", "logout.cgi", self._cookie.replace("sessionID=", ""), raw=True)
        except SwitchError as err:
            _LOGGER.debug("No se pudo cerrar la sesión del switch: %s", err)
        self._cookie = None

    async def _async_request(self, method: str, path: str, params: str | None = None) -> str:
        """Pedido con sesión; si venció, ingresa otra vez y repite."""
        fresh = self._cookie is None
        if fresh:
            await self._async_login(self._retry)
        status, body, _ = await self._async_send(method, path, params)
        if status in (400, 401, 403) and not fresh:
            await self._async_login(self._retry)
            status, body, _ = await self._async_send(method, path, params)
        if status != 200:
            detail = body.strip()[:40]
            raise SwitchError(f"el switch rechazó el pedido: {detail or f'HTTP {status}'}")
        return body

    async def _async_many(self, names: tuple[str, ...], params: str) -> list[str]:
        """Varias lecturas en un solo pedido, una línea por respuesta."""
        requests = "/".join(f"{name}.cgi" for name in names)
        body = await self._async_request("GET", f"mutil_call.cgi?mutilreqs={requests}/", params)
        lines = body.replace("\r", "").split("\n")
        if len(lines) < len(names):
            raise SwitchError("respuesta incompleta del switch")
        return lines[: len(names)]

    # --- Lecturas ---

    async def async_open(self) -> dict[str, str]:
        """Ingresa y devuelve los datos del equipo."""
        async with self._lock:
            count = split_fields(await self._async_request("GET", "port_caps.cgi"))
            caps = split_fields(await self._async_request("GET", "device_caps.cgi"))
            info = split_fields((await self._async_request("GET", "get_device_info.cgi")).strip())
            self.port_count = _int(count[0]) or 32
            if _at(caps, 5) == "1":  # los grupos de puertos cuentan en las tablas
                groups = split_fields(await self._async_request("GET", "aggr_caps.cgi"))
                self.port_count += _int(_at(groups, 11))
            self.has_poe = _at(caps, 10) == "1"
        if not _at(info, 2):
            raise SwitchError("el switch no informó su número de serie")
        return {
            "name": info[0], "model": info[1], "serial": info[2],
            "mac": _at(info, 3), "version": _at(info, 4), "build": _at(info, 5),
        }

    async def async_read(self) -> SwitchData:
        async with self._lock:
            await self._async_request("POST", "keepalive.cgi", "1")
            params = f"0/{self.port_count}"
            info, config, stats = await self._async_many(
                ("get_device_info", "port_get_conf", "port_statistics"), params
            )
            blocked, poe, power = await self._async_request("GET", "loop_get_block.cgi"), "", ""
            if self.has_poe:
                poe = await self._async_request("GET", "get_power_port.cgi", params)
                power = await self._async_request("GET", "get_power_cfg.cgi")
            mirror = await self._async_request("GET", "get_mirror.cgi", params)
        data = SwitchData(ports=parse_ports(config, stats, blocked, poe))
        if not data.ports:
            raise SwitchError("el switch no informó sus puertos")
        values = power.strip().split("/")
        if len(values) >= 6:
            keys = ("total", "available", "overload", "used", "reserved", "remaining")
            data.power = {key: _int(value) / 10 for key, value in zip(keys, values, strict=False)}
            data.poe_permanent = _at(values, 6) == "1"
        data.mirrors = [
            {
                "source": row[1],
                "direction": {"0": "tx", "1": "rx", "2": "both"}.get(row[2], row[2]),
                "target": _int(row[3]),
            }
            for row in rows(mirror)
            if len(row) >= 4
        ]
        if seconds := _int(_at(split_fields(info), 6)):
            data.booted = dt_util.utcnow().replace(microsecond=0) - timedelta(seconds=seconds)
        return data

    # --- Órdenes ---

    async def async_set_poe(
        self, number: int, *, enabled: bool | None = None, watchdog: bool | None = None
    ) -> None:
        """Cambia un ajuste PoE. El switch recibe todos juntos: se leen los actuales antes."""
        async with self._lock:
            current = await self._async_poe(number)
            enabled = current.enabled if enabled is None else enabled
            watchdog = current.watchdog if watchdog is None else watchdog
            if None in (enabled, current.long_distance, watchdog, current.force, current.enhanced):
                raise SwitchUnreportedError("el switch no informó todos los ajustes PoE del puerto")
            if watchdog and current.force == "1":
                raise SwitchError("la vigilancia no se puede usar con el PoE forzado")
            await self._async_request(
                "POST",
                "set_power_port.cgi",
                f"{number}/{int(enabled)}/{current.long_distance}/{int(watchdog)}"
                f"/{current.force}/{current.enhanced}",
            )
            after = await self._async_poe(number)
            if (after.enabled, after.watchdog) != (enabled, watchdog):
                raise SwitchError("el switch no guardó el cambio")

    async def _async_poe(self, number: int) -> PoePort:
        text = await self._async_request("GET", "get_power_port.cgi", f"0/{self.port_count}")
        if (poe := parse_poe(text).get(number)) is None:
            raise SwitchError("el puerto no tiene PoE")
        return poe

    async def async_set_name(self, number: int, name: str) -> None:
        """Nombre de lo que está conectado en el puerto; queda guardado en el switch."""
        name = clean_name(name)
        async with self._lock:
            await self._async_request("POST", "port_set_description.cgi", f"{number}/0/{name}")
            text = await self._async_request("GET", "port_get_conf.cgi", f"0/{self.port_count}")
            port = parse_ports(text, "", "", "").get(number)
            if port is None or port.name != name:
                raise SwitchError("el switch no guardó el cambio")

    async def async_remove_mirror(self) -> None:
        async with self._lock:
            await self._async_request("POST", "remove_mirror.cgi", "1")

    async def async_reboot(self) -> None:
        async with self._lock:
            # Ingreso confirmado antes de la orden: al reiniciar puede cortar sin contestar.
            await self._async_request("POST", "keepalive.cgi", "1")
            try:
                status, body, _ = await self._async_send("POST", "reboot.cgi")
            except SwitchError as err:
                _LOGGER.debug("El switch cortó la conexión al reiniciar: %s", err)
            else:
                if status != 200:
                    raise SwitchError(f"el switch rechazó el pedido: {body.strip()[:40] or f'HTTP {status}'}")
            self._cookie = None

    async def async_close(self) -> None:
        async with self._lock:
            await self._async_logout()
            self._session.detach()  # el conector es compartido por HA: no se cierra


def new_client(hass: HomeAssistant, host: str, password: str, retry: bool = False) -> SwitchClient:
    # La sesión viaja en una cabecera propia: las cookies las maneja el cliente. Sin cierre
    # automático: al descargar la entrada todavía hay que devolver el PoE y salir del switch.
    session = async_create_clientsession(hass, auto_cleanup=False, cookie_jar=aiohttp.DummyCookieJar())
    return SwitchClient(session, host, password, retry)


class SwitchCoordinator(DataUpdateCoordinator[SwitchData]):
    """Un switch: lectura periódica y órdenes."""

    main_device_id: str | None = None

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(
            hass, _LOGGER, config_entry=entry, name=f"{DOMAIN} switch", update_interval=SCAN_INTERVAL
        )
        self.client = new_client(hass, entry.data[CONF_LOCAL_HOST], entry.data[CONF_LOCAL_PASSWORD], True)
        self.info: dict[str, str] = {}
        self.uid = ""
        self._restarts: dict[int, asyncio.Task[None]] = {}

    async def _async_setup(self) -> None:
        await self._async_guard(self._async_open())

    async def _async_open(self) -> None:
        self.info = await self.client.async_open()
        self.uid = f"switch_{self.info['serial']}"

    async def _async_guard(self, work: Awaitable[Any]) -> Any:
        try:
            return await work
        except SwitchAuthError as err:
            # Sin reintentos: con varios ingresos fallidos el switch bloquea el usuario.
            raise ConfigEntryAuthFailed(shown(self.hass, str(err))) from err
        except SwitchError as err:
            raise UpdateFailed(shown(self.hass, str(err))) from err

    async def _async_update_data(self) -> SwitchData:
        data: SwitchData = await self._async_guard(self.client.async_read())
        # La hora de arranque se calcula: se conserva mientras no cambie de verdad.
        before = self.data.booted if self.data else None
        if before and data.booted and abs(data.booted - before) < timedelta(minutes=2):
            data.booted = before
        return data

    async def _async_order(self, order: Callable[[], Awaitable[None]]) -> None:
        try:
            await order()
        except SwitchError as err:
            raise config_error(self.hass, err) from err
        finally:
            await self.async_refresh()  # sin la espera de 10 s de async_request_refresh

    async def async_set_poe(self, number: int, **changes: bool) -> None:
        await self._async_order(lambda: self.client.async_set_poe(number, **changes))

    async def async_set_name(self, number: int, name: str) -> None:
        await self._async_order(lambda: self.client.async_set_name(number, name))

    async def async_remove_mirror(self) -> None:
        await self._async_order(self.client.async_remove_mirror)

    async def async_reboot(self) -> None:
        await self._async_order(self.client.async_reboot)

    async def async_restart_poe(self, number: int) -> None:
        """Corta el PoE del puerto y lo vuelve a dar, aunque se cancele quien lo pidió."""
        if (task := self._restarts.get(number)) is None:
            task = self.hass.async_create_task(self._async_restart_poe(number), f"{DOMAIN} reiniciar PoE {number}")
            self._restarts[number] = task
            task.add_done_callback(lambda _: self._restarts.pop(number, None))
        await self._async_order(lambda: asyncio.shield(task))

    async def _async_restart_poe(self, number: int) -> None:
        refused = False
        try:
            await self.client.async_set_poe(number, enabled=False)
            await asyncio.sleep(POE_OFF_SECONDS)
        except SwitchUnreportedError:
            refused = True  # no se llegó a cortar
            raise
        finally:
            # También si el corte dio error: pudo haberse aplicado igual.
            for attempt in range(1, 0 if refused else POE_ON_ATTEMPTS + 1):
                try:
                    await self.client.async_set_poe(number, enabled=True)
                    break
                except SwitchAuthError:
                    raise
                except SwitchError as err:
                    if attempt == POE_ON_ATTEMPTS:
                        _LOGGER.error("El puerto %s del switch quedó sin PoE: %s", number, err)
                        raise
                    await asyncio.sleep(POE_ON_DELAY)

    async def async_stop(self) -> None:
        """Termina los reinicios de PoE pendientes y cierra la sesión."""
        if self._restarts:
            await asyncio.gather(*self._restarts.values(), return_exceptions=True)
        await self.client.async_close()

    async def async_handle_stop(self, _event: Event) -> None:
        """Home Assistant se apaga."""
        self.update_interval = None
        await self.async_stop()
