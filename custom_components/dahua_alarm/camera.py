"""Plataforma camera: solo para entradas de cámara (ver ipc_entities.py)."""

from __future__ import annotations

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_platform
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .ipc_entities import async_add_camera_entities


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    entity_platform.async_get_current_platform().async_register_entity_service(
        "ptz_goto",
        {
            vol.Optional("pan"): vol.All(vol.Coerce(float), vol.Range(0, 360)),
            vol.Optional("tilt"): vol.All(vol.Coerce(float), vol.Range(-90, 90)),
            vol.Optional("zoom"): vol.All(vol.Coerce(float), vol.Range(1, 100)),
        },
        "async_ptz_goto",
    )
    async_add_camera_entities(entry, async_add_entities, "camera")
