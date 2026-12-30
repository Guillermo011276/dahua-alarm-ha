"""Dispositivos que cuelgan de un equipo principal: accesorios de la central, canales del
grabador, puertos del switch.

Copyright Guillermo Scarantino. Licencia Apache 2.0.

Home Assistant los muestra debajo del principal, que queda siempre primero. En versiones que
todavía no tienen dispositivos hijos, quedan vinculados como antes.
"""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import DeviceInfo

_DETACHED = "dahua_alarm_detached"
# Lo único que admite un dispositivo hijo (sin modelo ni versión).
_CHILD_KEYS = ("identifiers", "name", "translation_key", "translation_placeholders")


def info_fields(info: DeviceInfo) -> dict[str, Any]:
    """Los datos de la ficha.

    Desde HA 2026.12 no es un diccionario: leerla como si lo fuera anda, pero cada lectura
    recorre todos los módulos cargados para avisar que está en desuso, y HA se traba.
    """
    return info.as_dict() if hasattr(info, "as_dict") else dict(info)


def child_info(hass: HomeAssistant, parent_id: str | None, info: DeviceInfo) -> DeviceInfo:
    if parent_id is None or not hasattr(dr.async_get(hass), "async_get_or_create_child"):
        return info
    found = {key: value for key, value in info_fields(info).items() if key in _CHILD_KEYS}
    return dr.ChildDeviceInfo(**found, parent_device_id=parent_id)  # type: ignore[return-value]


@callback
def async_register_main(hass: HomeAssistant, entry_id: str, info: DeviceInfo) -> str:
    """El equipo principal, antes que los que cuelgan de él. Devuelve su id."""
    return dr.async_get(hass).async_get_or_create(config_entry_id=entry_id, **info_fields(info)).id


@callback
def async_detach_children(hass: HomeAssistant, entry_id: str, main_id: str) -> None:
    """HA no deja mover de entrada a un equipo del que cuelgan otros.

    Se sueltan y se vuelven a crear en la entrada nueva, con su área y su nombre.
    """
    registry = dr.async_get(hass)
    if not (children := getattr(dr, "async_child_entries_for_config_entry", None)):
        return
    for child in children(registry, entry_id):
        if child.parent_device_id == main_id:
            saved = {"area_id": child.area_id, "name_by_user": child.name_by_user, "labels": child.labels}
            hass.data.setdefault(_DETACHED, {})[frozenset(child.identifiers)] = saved
            registry.async_remove_device(child.id)


@callback
def async_register_child(hass: HomeAssistant, entry_id: str, parent_id: str, info: DeviceInfo) -> None:
    registry = dr.async_get(hass)
    found = info_fields(child_info(hass, parent_id, info))
    if "parent_device_id" in found:
        child = registry.async_get_or_create_child(config_entry_id=entry_id, **found)
        if saved := hass.data.get(_DETACHED, {}).pop(frozenset(child.identifiers), None):
            registry.async_update_child_device(child.id, **saved)
    else:
        registry.async_get_or_create(config_entry_id=entry_id, via_device_id=parent_id, **found)


@callback
def async_entry_devices(hass: HomeAssistant, entry_id: str) -> list[Any]:
    """Todos los de la entrada, también los que cuelgan de otro."""
    registry = dr.async_get(hass)
    found = {device.id: device for device in dr.async_entries_for_config_entry(registry, entry_id)}
    if children := getattr(dr, "async_child_entries_for_config_entry", None):
        found |= {device.id: device for device in children(registry, entry_id)}
    return list(found.values())
