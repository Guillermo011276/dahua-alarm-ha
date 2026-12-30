"""Servicio de consulta local de solo lectura (para relevar funciones de la central).

Copyright Guillermo Scarantino. Licencia Apache 2.0.

`dahua_alarm.local_query` llama a una función de lectura de una central local y
devuelve la respuesta tal cual. Solo acepta funciones de lectura (get…, list…,
factory.instance): nunca cambia nada en la central. Las claves y usuarios que
pudiera devolver se tapan.
"""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
import homeassistant.helpers.config_validation as cv
from homeassistant.helpers.service import async_register_admin_service

from ..const import CONF_CONNECTION, CAMERA_LAN_CONNECTIONS, CONNECTION_LOCAL, DOMAIN
from ..texts import shown
from .dhip import LocalError

SERVICE = "local_query"
_READ_PREFIXES = ("get", "list", "query")
# Escritura permitida solo con allow_write (para relevar el formato con valores actuales).
_WRITES = ("LowRateWPAN.setAccessoryParam", "AlarmRegion.setArmMode", "CloudUpgrader.check")
# Cámaras: órdenes y tablas de imagen, detección y movimiento (nunca red ni usuarios).
_CAMERA_WRITES = ("ptz.start", "ptz.stop", "ptz.setPreset", "ptz.gotoPreset", "ptz.removePreset", "configManager.setConfig")
_CAMERA_TABLES = (
    "MotionDetect", "SmartMotionDetect", "AELensMask", "LightGlobal", "VideoInOptions", "VideoImageControl",
    "VideoInBacklight", "AudioDetect", "Encode", "Record", "VideoWidget", "VideoAnalyseRule",
)
_HIDDEN = ("password", "passwd", "pwd", "secret", "key", "token", "user")

SCHEMA = vol.Schema(
    {
        vol.Optional("entry_id"): cv.string,
        vol.Required("method"): cv.string,
        vol.Optional("params"): vol.Any(dict, list, None),
        vol.Optional("object"): vol.Coerce(int),
        vol.Optional("instance"): cv.string,
        vol.Optional("instance_params"): vol.Any(dict, None),
        vol.Optional("allow_write", default=False): cv.boolean,
    }
)


def _is_read(method: str) -> bool:
    name = method.rsplit(".", 1)[-1]
    return method == "local.notifications" or method.endswith("factory.instance") or name.startswith(_READ_PREFIXES)


def _is_camera_write(method: str, params: Any) -> bool:
    if method not in _CAMERA_WRITES:
        return False
    if method != "configManager.setConfig":
        return True
    name = str((params or {}).get("name") or "") if isinstance(params, dict) else ""
    return name.split("[")[0].split(".")[0] in _CAMERA_TABLES


def _hide(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            k: ("**oculto**" if any(h in str(k).lower() for h in _HIDDEN) and not isinstance(v, (dict, list)) else _hide(v))
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [_hide(v) for v in value]
    return value


def async_register(hass: HomeAssistant) -> None:
    """Registra el servicio una sola vez (lo comparten todas las centrales locales)."""
    if hass.services.has_service(DOMAIN, SERVICE):
        return

    async def handle(call: ServiceCall) -> ServiceResponse:
        method = call.data["method"]
        instance = call.data.get("instance")
        selected = hass.config_entries.async_get_entry(call.data.get("entry_id") or "")
        if selected is not None and selected.data.get(CONF_CONNECTION) in CAMERA_LAN_CONNECTIONS:
            return await _async_camera_query(selected, call)
        for name in (method, instance):
            if name and not _is_read(name) and not (call.data["allow_write"] and name in _WRITES):
                raise HomeAssistantError(shown(hass, f"{name}: solo se permiten funciones de lectura"))
        entries = [
            e
            for e in hass.config_entries.async_loaded_entries(DOMAIN)
            if e.data.get(CONF_CONNECTION) == CONNECTION_LOCAL
            and (not call.data.get("entry_id") or e.entry_id == call.data["entry_id"])
        ]
        if not entries:
            raise HomeAssistantError(shown(hass, "no hay una central local cargada con ese entry_id"))
        coordinator = entries[0].runtime_data
        if method == "local.notifications":
            # Avisos sueltos que mandó la central (no son eventos de alarma).
            return {"entry_id": entries[0].entry_id, "notifications": _hide(list(getattr(coordinator, "notifications", [])))}
        client = coordinator.client
        if client is None:
            raise HomeAssistantError(shown(hass, "la central local no está conectada"))
        result: dict[str, Any] = {"entry_id": entries[0].entry_id}
        object_id = call.data.get("object")
        try:
            if instance:
                created = await client.async_call(instance, call.data.get("instance_params"))
                result["instance"] = _hide(created)
                object_id = created.get("result") if isinstance(created.get("result"), int) else object_id
            reply = await client.async_call(method, call.data.get("params"), object_id=object_id)
            result.update(ok=True, reply=_hide(reply))
        except (LocalError, OSError, TimeoutError) as err:
            result.update(ok=False, error=str(err) or "sin respuesta", code=getattr(err, "code", None))
        result["object"] = object_id
        return result

    async def _async_camera_query(entry: Any, call: ServiceCall) -> ServiceResponse:
        method, instance, params = call.data["method"], call.data.get("instance"), call.data.get("params")
        local = entry.runtime_data.local
        if method == "local.state":
            return {"entry_id": entry.entry_id, **_hide(local.diagnostics())}
        if instance and not _is_read(instance):
            raise HomeAssistantError(shown(hass, f"{instance}: solo se permiten funciones de lectura"))
        if not _is_read(method) and not (call.data["allow_write"] and _is_camera_write(method, params)):
            raise HomeAssistantError(shown(hass, f"{method}: solo se permiten funciones de lectura"))
        result: dict[str, Any] = {"entry_id": entry.entry_id}
        object_id = call.data.get("object")
        try:
            if instance:
                created = await local.async_call(instance, call.data.get("instance_params"))
                result["instance"] = _hide(created)
                object_id = created.get("result") if isinstance(created.get("result"), int) else object_id
            result.update(ok=True, reply=_hide(await local.async_call(method, params, object_id)))
        except (LocalError, OSError, TimeoutError) as err:
            result.update(ok=False, error=str(err) or "sin respuesta", code=getattr(err, "code", None))
        result["object"] = object_id
        return result

    # Solo administradores: con allow_write puede desactivar un detector o tapar la cámara.
    async_register_admin_service(
        hass, DOMAIN, SERVICE, handle, schema=SCHEMA, supports_response=SupportsResponse.ONLY
    )
