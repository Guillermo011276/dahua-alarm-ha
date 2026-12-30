"""Pase de los identificadores locales de número de zona a número de serie (0.19.2).

Copyright Guillermo Scarantino. Licencia Apache 2.0.

Hasta la 0.19.1 un equipo local se identificaba por su número de zona. Si se volvía a
emparejar en otro orden, heredaba las entidades de otro. Acá se cambia solo el
identificador interno: entity_id, nombres, historial y automatizaciones no cambian.
"""

from __future__ import annotations

import logging
import re

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr, entity_registry as er

from ..const import DOMAIN
from ..devices import async_entry_devices
from .coordinator import LocalHub, zone_key

_LOGGER = logging.getLogger(__name__)


@callback
def async_migrate_zone_ids(hass: HomeAssistant, entry: ConfigEntry, hub: LocalHub) -> None:
    """Se puede correr siempre: si no queda nada con el número de zona, no hace nada."""
    base = f"local_{hub.serial}"
    pattern = re.compile(rf"{re.escape(base)}_zone(\d+)")
    devices = dr.async_get(hass)
    entities = er.async_get(hass)
    for device in async_entry_devices(hass, entry.entry_id):
        child = hasattr(device, "parent_device_id")
        old = next(
            (ident for domain, ident in device.identifiers if domain == DOMAIN and pattern.fullmatch(ident)), None
        )
        if old is None:
            continue
        index = int(pattern.fullmatch(old)[1])
        zone = hub.zones.get(index)
        # Manda el número de serie con el que HA conoció al equipo: si la zona hoy la
        # ocupa otro, las entidades siguen siendo del original.
        known = None if child else device.serial_number
        serial = known or (zone.serial if zone is not None else "")
        if not serial:
            continue
        level2 = zone.level2 if zone is not None and not known else 0
        new = f"{base}_{zone_key(serial, index, level2)}"
        if any(
            (DOMAIN, new) in other.identifiers
            for other in async_entry_devices(hass, entry.entry_id)
        ):
            _LOGGER.warning("No se pasa %s a número de serie: %s ya existe", old, new)
            continue
        # Por identificador y no por dispositivo: los ajustes de la entrada cableada son del
        # equipo pero figuran en el dispositivo de la entrada.
        for item in er.async_entries_for_config_entry(entities, entry.entry_id):
            if not item.unique_id.startswith(f"{old}_"):
                continue
            unique_id = new + item.unique_id[len(old):]
            if entities.async_get_entity_id(item.domain, DOMAIN, unique_id):
                _LOGGER.warning("No se pasa %s a número de serie: ya existe", item.entity_id)
                continue
            entities.async_update_entity(item.entity_id, new_unique_id=unique_id)
        update = devices.async_update_child_device if child else devices.async_update_device
        update(
            device.id, new_identifiers=(device.identifiers - {(DOMAIN, old)}) | {(DOMAIN, new)}
        )
        _LOGGER.info("Equipo local %s: identificado por número de serie", device.name)
