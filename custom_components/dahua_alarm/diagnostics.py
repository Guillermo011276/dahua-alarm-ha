"""Diagnostics: raw DoLynk data of every hub and accessory.

Lets a user (or a developer) see exactly which fields a new accessory reports,
without using DoLynk API Debug. Keys and secrets from the config entry are redacted.
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntry

from .const import (
    CONF_CONNECTION,
    CONF_LOCAL_HOST,
    CONF_LOCAL_PASSWORD,
    CONF_LOCAL_PORT,
    CONF_LOCAL_TRANSPORT,
    CONF_LOCAL_USER,
    CAMERA_CONNECTIONS,
    CONNECTION_LOCAL,
    CONNECTION_SWITCH,
    DEFAULT_LOCAL_PORT,
    DOMAIN,
)
from .catalog import is_known
from .local.probe import async_probe
from .local.query import _hide

LOCAL_PROBE_TIMEOUT = 120

TO_REDACT = {
    "access_key",
    "secret_key",
    "accessKey",
    "secretKey",
    "hub_password",
    "product_id",
    "local_host",
    "local_user",
    "camera_host",
    "camera_user",
    "password",
    "code",
    "token",
    "local_password",
    "camera_password",
}


def _hub_dump(coordinator: Any, device_id: str) -> dict[str, Any]:
    hub = coordinator.hubs.get(device_id)
    state = (coordinator.data or {}).get(device_id)
    if hub is None:
        return {}
    data = asdict(hub)
    data["layout"] = {k: list(v) for k, v in (hub.layout or {}).items()}
    data["status"] = asdict(state) if state is not None else None
    return data


_SERIAL = re.compile(r"(?<![A-Za-z0-9])(?=[A-Z0-9]*[A-Z])(?=[A-Z0-9]*[0-9])[A-Z0-9]{12,}(?![A-Za-z0-9])")
_IP = re.compile(r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w.])")
_PERSONAL = {"iccid", "imsi", "imei", "phonenumber", "phone", "email", "mac", "ssid", "username", "sip"}
_SECRET = ("password", "passwd", "pwd", "secret", "token", "cardno", "cardname", "usercode")


def _mask(data: Any) -> Any:
    """Tapa series, IP, SIM y teléfonos: el archivo se suele adjuntar en un reporte público.

    Cada serie se reemplaza siempre por la misma marca, para poder distinguir los equipos.
    """
    seen: dict[str, str] = {}

    def serial(match: re.Match[str]) -> str:
        return seen.setdefault(match[0], f"serie-{len(seen) + 1}")

    def walk(value: Any, key: str = "") -> Any:
        if isinstance(value, dict):
            return {walk(k) if isinstance(k, str) else k: walk(v, str(k)) for k, v in value.items()}
        if isinstance(value, (list, tuple, set)):
            return [walk(item, key) for item in value]
        private = key.lower() in _PERSONAL or any(word in key.lower() for word in _SECRET)
        if private and not isinstance(value, bool) and value not in (None, ""):
            return "**oculto**"
        return _IP.sub("x.x.x.x", _SERIAL.sub(serial, value)) if isinstance(value, str) else value

    return walk(data)


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: ConfigEntry) -> dict[str, Any]:
    return _mask(await _async_entry_diagnostics(hass, entry))


async def _async_entry_diagnostics(hass: HomeAssistant, entry: ConfigEntry) -> dict[str, Any]:
    if entry.data.get(CONF_CONNECTION) in CAMERA_CONNECTIONS:
        return {
            "entry": {
                "data": async_redact_data(dict(entry.data), TO_REDACT),
                "options": async_redact_data(dict(entry.options), TO_REDACT),
            },
            "camera": await entry.runtime_data.async_diagnostics(),
        }
    if entry.data.get(CONF_CONNECTION) == CONNECTION_SWITCH:
        coordinator = entry.runtime_data
        return {
            "entry": {"data": async_redact_data(dict(entry.data), TO_REDACT)},
            "info": {key: coordinator.info.get(key) for key in ("model", "version", "build")},
            "switch": asdict(coordinator.data),
        }
    if entry.data.get(CONF_CONNECTION) != CONNECTION_LOCAL:
        coordinator = entry.runtime_data
        return {
            "entry": {
                "data": async_redact_data(dict(entry.data), TO_REDACT),
                "options": async_redact_data(dict(entry.options), TO_REDACT),
            },
            "hubs": {device_id: _hub_dump(coordinator, device_id) for device_id in coordinator.hubs},
        }
    # Central local: relevamiento de solo lectura al descargar el diagnóstico.
    data = entry.data
    try:
        local = await asyncio.wait_for(
            async_probe(
                data[CONF_LOCAL_HOST],
                int(data.get(CONF_LOCAL_PORT) or DEFAULT_LOCAL_PORT),
                data.get(CONF_LOCAL_USER) or "admin",
                data.get(CONF_LOCAL_PASSWORD) or "",
                data.get(CONF_LOCAL_TRANSPORT),
            ),
            LOCAL_PROBE_TIMEOUT,
        )
    except TimeoutError:
        local = {"error": f"el relevamiento local pasó de {LOCAL_PROBE_TIMEOUT} s"}
    return {
        "entry": {"data": async_redact_data(dict(data), TO_REDACT)},
        "local": local,
    }


def _local_device(coordinator: Any, device: DeviceEntry) -> dict[str, Any]:
    """Todo lo que la central informa de un equipo, para sumar uno nuevo a catalog.py."""
    hub = coordinator.hub if coordinator is not None else None
    for zone in hub.zones.values() if hub is not None else ():
        if (DOMAIN, f"local_{hub.serial}_{zone.key}") in device.identifiers:
            return _hide({
                "type": zone.kind,
                "known": is_known(zone.kind),
                "traits": sorted(zone.traits),
                "device": (hub.devices.get(zone.address) or (0, {}))[1],
                "zone": hub.zone_rows.get(zone.index),
                "status": (coordinator.data.statuses if coordinator.data else {}).get(zone.status_key),
            })
    return {}


async def async_get_device_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry, device: DeviceEntry
) -> dict[str, Any]:
    found = await _async_device_diagnostics(entry, device)
    # Cámara, portero, monitor, grabador, switch o la propia central: todo está en la entrada.
    return _mask(found) if found else await async_get_config_entry_diagnostics(hass, entry)


async def _async_device_diagnostics(entry: ConfigEntry, device: DeviceEntry) -> dict[str, Any]:
    coordinator = entry.runtime_data
    if entry.data.get(CONF_CONNECTION) == CONNECTION_LOCAL:
        return _local_device(coordinator, device)
    if coordinator is None or not hasattr(coordinator, "hubs"):
        return {}
    for domain, identifier in device.identifiers:
        if domain != DOMAIN:
            continue
        if identifier in coordinator.hubs:
            return {"hub": _hub_dump(coordinator, identifier)}
        for device_id, hub in coordinator.hubs.items():
            for accessory_id, info in hub.accessories.items():
                if identifier in (f"{device_id}_{accessory_id}", f"{device_id}_{accessory_id}_ext"):
                    state = (coordinator.data or {}).get(device_id)
                    status = state.accessories.get(accessory_id) if state else None
                    return {
                        "hub_id": device_id,
                        "accessory_id": accessory_id,
                        "info": info,
                        "status": status,
                    }
    return {}
