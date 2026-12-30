"""Relevamiento local de una central (solo lectura).

Copyright Guillermo Scarantino. Licencia Apache 2.0.

Se usa desde el diagnóstico descargable: se conecta, lista los servicios y
funciones que ofrece la central y lee sus tablas de configuración y el estado de
áreas y accesorios. Solo llama funciones de lectura (get, list, caps). Nada se
escribe en la central. Claves, códigos y datos de acceso se tapan.
"""

from __future__ import annotations

import re
import time
from typing import Any

from .connect import async_open
from .dhip import BaseLocalClient, LocalError

# Campos que nunca salen en el diagnóstico.
_SECRET = re.compile(r"pass|pwd|psk|secret|token|key$|^key|cipher|code$|pin$|cert", re.I)

# Funciones de lectura a probar, con las formas de parámetros más probables.
_READS: tuple[tuple[str, tuple[Any, ...]], ...] = (
    ("magicBox.getDeviceType", (None,)),
    ("magicBox.getSerialNo", (None,)),
    ("magicBox.getSoftwareVersion", (None,)),
    ("magicBox.getHardwareVersion", (None,)),
    ("magicBox.getSystemInfo", (None,)),
    ("AlarmRegion.getCaps", (None,)),
    ("AlarmRegion.getArmMode", (None, {"Areas": [1]})),
    ("AlarmRegion.getZoneArmMode", (None,)),
    ("AlarmRegion.getAccessoryInfo", (None,)),
    ("AlarmRegion.getChannelsState", ({"Condition": {"Type": "Alarm"}}, {"Condition": {"Type": "AlarmOut"}})),
    ("LowRateWPAN.getAccessoryInfo", (None,)),
    ("LowRateWPAN.getAccessoryStatus", (None,)),
    ("LowRateWPAN.getWirelessDevStatus", (None,)),
    ("alarm.getAlarmCaps", (None,)),
    ("alarm.getInSlots", (None,)),
    ("alarm.getOutSlots", (None,)),
    ("alarm.getOutState", (None,)),
)

# Servicios de usuarios y claves: no se listan ni se leen.
_SKIP_SERVICES = re.compile(r"user|account|password|security", re.I)


def _names(value: Any) -> list[str]:
    """Nombres de tablas: la forma de la respuesta cambia según el firmware."""
    found: set[str] = set()
    stack = [value]
    while stack:
        item = stack.pop()
        if isinstance(item, dict):
            stack.extend(item.values())
        elif isinstance(item, list):
            stack.extend(item)
        elif isinstance(item, str) and re.fullmatch(r"[A-Za-z][\w.-]{0,63}", item):
            found.add(item)
    return sorted(found, key=str.lower)


def _hide(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: ("**oculto**" if _SECRET.search(str(k)) else _hide(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [_hide(v) for v in value]
    return value


async def _try(client: BaseLocalClient, method: str, params: Any) -> dict[str, Any]:
    try:
        reply = await client.async_call(method, params)
        return {"ok": True, "params": _hide(reply.get("params")), "result": reply.get("result")}
    except LocalError as err:
        return {"ok": False, "error": str(err), "code": err.code}
    except (OSError, TimeoutError) as err:
        return {"ok": False, "error": f"{type(err).__name__}: {err}"}


async def async_probe(
    host: str, port: int, user: str, password: str, transport: str | None = None
) -> dict[str, Any]:
    """Devuelve todo lo que la central muestra por la conexión local."""
    started = time.monotonic()
    out: dict[str, Any] = {"host": host, "port": port}
    try:
        client = await async_open(host, port, user, password, transport)
        login: dict[str, Any] = {}
    except LocalError as err:
        return {**out, "login": {"ok": False, "error": str(err), "code": err.code}}
    except (OSError, TimeoutError) as err:
        return {**out, "login": {"ok": False, "error": f"{type(err).__name__}: {err}"}}
    out["transport"] = client.transport
    out["port"] = client.port
    out["login"] = {"ok": True, "keepalive": client.keepalive, "params": _hide(login)}
    try:
        # Servicios y funciones disponibles.
        services_reply = await _try(client, "system.listService", None)
        out["services"] = services_reply
        names = ((services_reply.get("params") or {}).get("service")) or []
        methods: dict[str, Any] = {}
        for name in names:
            if not isinstance(name, str) or _SKIP_SERVICES.search(name):
                continue
            listed = await _try(client, f"{name}.listMethod", None)
            methods[name] = (listed.get("params") or {}).get("method") if listed["ok"] else listed
        out["methods"] = methods

        # Lecturas directas de alarma.
        reads: dict[str, Any] = {}
        for method, shapes in _READS:
            for params in shapes:
                result = await _try(client, method, params)
                reads[f"{method} {params!r}"] = result
                if result["ok"]:
                    break
        out["reads"] = reads

        # Tablas de configuración (solo lectura).
        members = await _try(client, "configManager.getMemberNames", {"name": ""})
        out["config_members"] = members
        tables: dict[str, Any] = {}
        for name in _names(members.get("params")):
            if _SKIP_SERVICES.search(name):
                continue
            table = await _try(client, "configManager.getConfig", {"name": name})
            tables[name] = (table.get("params") or {}).get("table") if table["ok"] else table
        out["config_tables"] = tables
    finally:
        await client.async_close()
    out["seconds"] = round(time.monotonic() - started, 1)
    return out
