"""Accessory settings that are on/off (LED, chime, 24 h zone, wired input...)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .accessory import SWITCH_FIELDS, fields_for, has_external_input
from .coordinator import DahuaAlarmCoordinator
from .entity import DahuaConfigEntity, remove_stale_entities
from .hub_settings import hub_switch_entities


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    from .const import CONF_CONNECTION, CAMERA_CONNECTIONS, CONNECTION_LOCAL, CONNECTION_SWITCH

    if entry.data.get(CONF_CONNECTION) == CONNECTION_SWITCH:
        from .netswitch_entities import async_add_switch_entities

        async_add_switch_entities(entry, async_add_entities, "switch")
        return
    if entry.data.get(CONF_CONNECTION) in CAMERA_CONNECTIONS:
        from .ipc_entities import async_add_camera_entities

        async_add_camera_entities(entry, async_add_entities, "switch")
        return
    if entry.data.get(CONF_CONNECTION) == CONNECTION_LOCAL:
        from .local.settings import async_setup_switches

        await async_setup_switches(hass, entry, async_add_entities)
        return
    coordinator: DahuaAlarmCoordinator = entry.runtime_data
    entities: list[SwitchEntity] = []
    for device_id, hub in coordinator.hubs.items():
        for accessory_id, info in hub.accessories.items():
            for config in fields_for(info, SWITCH_FIELDS):
                if config.external and not has_external_input(info):
                    continue
                entities.append(DahuaConfigSwitch(coordinator, device_id, accessory_id, config))
    entities.extend(hub_switch_entities(coordinator))
    remove_stale_entities(hass, entry, coordinator, "switch", {entity.unique_id for entity in entities})
    async_add_entities(entities)


class DahuaConfigSwitch(DahuaConfigEntity, SwitchEntity):
    """On/off setting of an accessory."""

    @property
    def is_on(self) -> bool | None:
        value = self.config_value
        return None if value is None else bool(value)

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.async_apply(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.async_apply(False)
