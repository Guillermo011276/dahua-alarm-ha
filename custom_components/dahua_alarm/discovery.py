"""Búsqueda de equipos Dahua en la red, sin usuario ni clave.

Copyright Guillermo Scarantino. Licencia Apache 2.0.

Home Assistant avisa de un equipo nuevo por la dirección de fábrica (MAC), que dice la marca
pero no qué equipo es. Acá se le pregunta con el mensaje de búsqueda de Dahua (UDP 37810) y, si
no contesta, se mira qué puertos atiende. Solo se ofrece lo que después se puede agregar.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterable
from dataclasses import dataclass
import ipaddress
import json
import logging
import struct
from typing import Any

import aiohttp

from homeassistant.components import network
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .recorder import is_recorder

_LOGGER = logging.getLogger(__name__)

SEARCH_PORT = 37810
SEARCH_GROUP = "239.255.255.251"
SEARCH_SECONDS = 3
PORT_TIMEOUT = 3
MAX_NETWORKS = 4
HUB_PORT, CAMERA_PORT, VIDEO_PORT = 5000, 37777, 554

HUB, CAMERA, SWITCH, INTERCOM, MONITOR = "hub", "camera", "switch", "intercom", "monitor"
RECORDER = "recorder"
# En este orden se muestran al agregar.
KIND_NAMES = {
    "es": {
        HUB: "Alarma", CAMERA: "Cámara", RECORDER: "Grabador", INTERCOM: "Portero", MONITOR: "Monitor", SWITCH: "Switch",
    },
    "en": {
        HUB: "Alarm", CAMERA: "Camera", RECORDER: "Recorder", INTERCOM: "Door phone", MONITOR: "Monitor",
        SWITCH: "Switch",
    },
}
# Prefijos de fábrica de Dahua (los mismos de manifest.json).
PREFIXES = (
    "08EDED", "14A78B", "24526A", "30DDAA", "38AF29", "3CE36B", "3CEF8C", "407AA4", "4C11BF", "4C99E8",
    "5CF51A", "64FD29", "6C1C71", "74C929", "8CE9B4", "9002A9", "98F9CC", "9C1463", "A0BD1D", "B44C3B",
    "BC325F", "C0395A", "C4AAC4", "D4430E", "E02EFE", "E0508B", "E4246C", "F4B1C2", "F8CE07", "FC5F49",
    "FCB69D",
)


@dataclass(frozen=True)
class Found:
    """Un equipo que esta integración puede manejar."""

    host: str
    kind: str
    model: str = ""
    serial: str = ""
    name: str = ""

    def label(self, language: str = "en") -> str:
        """Qué es, modelo, nombre guardado en el equipo y dirección."""
        kind = KIND_NAMES.get(language, KIND_NAMES["en"]).get(self.kind, "")
        names = [item for item in (kind, self.model, self.name) if item and item != self.serial]
        return f"{' · '.join(dict.fromkeys(names)) or 'Dahua'} ({self.host})"


def search_packet() -> bytes:
    body = json.dumps({"method": "DHDiscover.search", "params": {"mac": "", "uni": 1}}).encode()
    return struct.pack("<I4s6I", 32, b"DHIP", 0, 0, len(body), 0, len(body), 0) + body


def parse_answer(data: bytes) -> dict[str, Any]:
    """Datos del equipo que contestó, o {} si el mensaje no sirve."""
    if len(data) <= 32 or data[4:8] != b"DHIP":
        return {}
    try:
        message = json.loads(data[32:].rstrip(b"\x00\r\n ").decode(errors="replace"))
        info = message["params"]["deviceInfo"]
    except (ValueError, KeyError, TypeError):
        return {}
    return info if isinstance(info, dict) else {}


class _Search(asyncio.DatagramProtocol):
    def __init__(self, wanted: set[str]) -> None:
        self.answers: dict[str, dict[str, Any]] = {}
        self.done = asyncio.Event()
        self._wanted = wanted

    def datagram_received(self, data: bytes, addr: tuple[Any, ...]) -> None:
        if info := parse_answer(data):
            self.answers[addr[0]] = info
            if self._wanted and self._wanted <= self.answers.keys():
                self.done.set()

    def error_received(self, exc: Exception) -> None:
        _LOGGER.debug("Búsqueda: %s", exc)


async def async_search(hosts: Iterable[str], everyone: bool = False) -> dict[str, dict[str, Any]]:
    """Pregunta a cada dirección y, con everyone, a toda la red local."""
    targets = set(hosts)
    loop = asyncio.get_running_loop()
    try:
        transport, search = await loop.create_datagram_endpoint(
            lambda: _Search(set() if everyone else targets), local_addr=("0.0.0.0", 0)
        )
    except OSError as err:
        _LOGGER.debug("No se pudo buscar en la red: %s", err)
        return {}
    try:
        for number, host in enumerate((*targets, *((SEARCH_GROUP,) if everyone else ())), 1):
            transport.sendto(search_packet(), (host, SEARCH_PORT))
            if number % 64 == 0:
                await asyncio.sleep(0.05)  # de a poco: son hasta mil direcciones
        try:
            await asyncio.wait_for(search.done.wait(), SEARCH_SECONDS)
        except TimeoutError:
            pass
    finally:
        transport.close()
    return search.answers


def kind_of(info: dict[str, Any]) -> str | None:
    """Qué es, según lo que contestó. None: no se puede manejar."""
    model = str(info.get("DeviceType") or "").upper().removeprefix("DHI-").removeprefix("DH-")
    device_class = str(info.get("DeviceClass") or "").upper()
    if model.startswith("ARC") or device_class in ("ARC", "AHD"):
        return HUB
    if "SWITCH" in device_class or device_class == "SW":
        return SWITCH
    if device_class == "VTO" or model.startswith("VTO"):
        return INTERCOM
    if device_class == "VTH" or model.startswith("VTH"):
        return MONITOR
    # SD: domos y cámaras con movimiento (por ejemplo, la Picoo P3F).
    if device_class in ("IPC", "SD") or model.startswith(("IPC", "SD")):
        return CAMERA
    if is_recorder(device_class, model):
        return RECORDER
    return None


async def _async_port_open(host: str, port: int) -> bool:
    try:
        _, writer = await asyncio.wait_for(asyncio.open_connection(host, port), PORT_TIMEOUT)
    except (OSError, TimeoutError):
        return False
    writer.close()
    return True


async def _async_is_switch(hass: HomeAssistant, host: str) -> bool:
    """La página de los switches entrega un desafío de ingreso de 3 o 4 campos."""
    try:
        async with async_get_clientsession(hass).get(
            f"http://{host}/get_challenge.cgi?params=admin",
            allow_redirects=False,
            timeout=aiohttp.ClientTimeout(total=PORT_TIMEOUT),
        ) as answer:
            text = (await answer.content.read(300)).decode(errors="replace").strip()
            return answer.status == 200 and "<" not in text and len(text.split("/")) in (3, 4)
    except (aiohttp.ClientError, TimeoutError, OSError, ValueError):
        return False


async def async_identify(
    hass: HomeAssistant, host: str, info: dict[str, Any] | None = None
) -> Found | None:
    """Qué equipo hay en esa dirección, o None si no es uno que se pueda agregar."""
    if info is None:
        info = (await async_search([host])).get(host) or {}
    kind = kind_of(info)
    ports: tuple[bool, ...] = ()
    if kind is None and await _async_is_switch(hass, host):
        kind = SWITCH
    if kind is None and not info:
        ports = tuple(
            await asyncio.gather(*(_async_port_open(host, p) for p in (HUB_PORT, CAMERA_PORT, VIDEO_PORT)))
        )
        # Las centrales atienden el 5000 y no dan video; las cámaras, el 37777 y video. Los
        # porteros y monitores atienden los dos: sin más datos no se ofrecen.
        kind = {(True, False, False): HUB, (False, True, True): CAMERA}.get(ports)
    _LOGGER.debug(
        "Equipo en %s: %s (modelo %s, clase %s, puertos %s)",
        host, kind, info.get("DeviceType"), info.get("DeviceClass"), ports,
    )
    if kind is None:
        return None
    return Found(
        host, kind, str(info.get("DeviceType") or ""), str(info.get("SerialNo") or ""),
        str(info.get("MachineName") or ""),
    )


def known_hosts(hass: HomeAssistant) -> set[str]:
    """Direcciones con MAC de Dahua que Home Assistant ya vio en la red."""
    try:
        from homeassistant.components.dhcp.helpers import async_discovered_service_info

        seen = async_discovered_service_info(hass)
    except (ImportError, KeyError):  # la detección por DHCP no está cargada
        return set()
    return {item.ip for item in seen if item.macaddress.replace(":", "").upper().startswith(PREFIXES)}


def neighbors(hosts: Iterable[str]) -> set[str]:
    """Todas las direcciones de las redes donde ya se sabe que hay equipos Dahua.

    La búsqueda general no pasa de una red a otra (por ejemplo, la de cámaras): ahí hay que
    preguntarle a cada dirección.
    """
    networks = set()
    for host in hosts:
        try:
            address = ipaddress.IPv4Address(host)
        except ValueError:
            continue
        if address.is_private and not address.is_loopback:
            networks.add(ipaddress.IPv4Network(f"{host}/24", strict=False))
    return {str(item) for network in sorted(networks)[:MAX_NETWORKS] for item in network.hosts()}


def parse_network(text: str) -> str | None:
    """La dirección escrita por el usuario, o None si no sirve.

    Vale cualquiera de la red a revisar: 192.168.20.15, 192.168.20.0, 192.168.20.x o 192.168.20.
    """
    parts = text.strip().partition("/")[0].rstrip(".").split(".")
    if len(parts) == 3:
        parts.append("0")
    elif len(parts) == 4 and parts[3].lower() in ("x", "*"):
        parts[3] = "0"
    try:
        address = ipaddress.IPv4Address(".".join(parts))
    except ValueError:
        return None
    return str(address) if address.is_private and not address.is_unspecified else None


async def async_own_hosts(hass: HomeAssistant) -> set[str]:
    """Direcciones de Home Assistant en las redes que tiene habilitadas."""
    try:
        sources = await network.async_get_enabled_source_ips(hass)
    except (KeyError, OSError, RuntimeError) as err:
        _LOGGER.debug("No se pudo leer la red de Home Assistant: %s", err)
        return set()
    return {str(source) for source in sources if source.version == 4 and not source.is_loopback}


async def async_scan(hass: HomeAssistant, skip: set[str], only: str | None = None) -> list[Found]:
    """Todos los equipos que se pueden agregar, sin los de skip.

    Con only se revisa solamente la red de esa dirección. Sin only, la de Home Assistant y las
    redes donde ya se conoce algún equipo Dahua.
    """
    if only:
        around = neighbors({only})
        hosts = (known_hosts(hass) & around) - skip
        answers = await async_search(around - skip)
    else:
        hosts = known_hosts(hass) - skip
        own = neighbors(await async_own_hosts(hass))
        answers = await async_search(hosts | own | neighbors(hosts | skip), everyone=True)
    pending = sorted((hosts | answers.keys()) - skip)
    found = await asyncio.gather(*(async_identify(hass, host, answers.get(host) or {}) for host in pending))
    return [item for item in found if item is not None]
