"""Textos editables: el nombre de cada puerto del switch y de cada canal del grabador."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import CAMERA_CONNECTIONS, CONF_CONNECTION
from .netswitch_entities import async_add_switch_entities


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    if entry.data.get(CONF_CONNECTION) in CAMERA_CONNECTIONS:
        from .ipc_entities import async_add_camera_entities

        async_add_camera_entities(entry, async_add_entities, "text")
        return
    async_add_switch_entities(entry, async_add_entities, "text")
