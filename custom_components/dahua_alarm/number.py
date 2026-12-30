"""Numeric accessory settings (entry/exit delay, temperature limits, pulses)."""

from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .accessory import NUMBER_FIELDS, NumberField, fields_for, has_external_input
from .coordinator import DahuaAlarmCoordinator
from .entity import DahuaConfigEntity, remove_stale_entities, whole
from .hub_settings import hub_number_entities


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    from .const import CAMERA_CONNECTIONS, CONF_CONNECTION, CONNECTION_LOCAL

    if entry.data.get(CONF_CONNECTION) in CAMERA_CONNECTIONS:
        from .ipc_entities import async_add_camera_entities

        async_add_camera_entities(entry, async_add_entities, "number")
        return
    if entry.data.get(CONF_CONNECTION) == CONNECTION_LOCAL:
        from .local.settings import async_setup_numbers

        await async_setup_numbers(hass, entry, async_add_entities)
        return
    coordinator: DahuaAlarmCoordinator = entry.runtime_data
    entities: list[NumberEntity] = []
    for device_id, hub in coordinator.hubs.items():
        for accessory_id, info in hub.accessories.items():
            for config in fields_for(info, NUMBER_FIELDS):
                if config.external and not has_external_input(info):
                    continue
                entities.append(DahuaConfigNumber(coordinator, device_id, accessory_id, config))
    entities.extend(hub_number_entities(coordinator))
    remove_stale_entities(hass, entry, coordinator, "number", {entity.unique_id for entity in entities})
    async_add_entities(entities)


class DahuaConfigNumber(DahuaConfigEntity, NumberEntity):
    """Numeric setting of an accessory."""

    _config: NumberField
    _attr_mode = NumberMode.BOX

    def __init__(self, coordinator, device_id, accessory_id, config: NumberField) -> None:
        super().__init__(coordinator, device_id, accessory_id, config)
        self._attr_native_min_value = config.min_value
        self._attr_native_max_value = config.max_value
        self._attr_native_step = config.step
        self._attr_native_unit_of_measurement = config.unit

    @property
    def native_value(self) -> float | None:
        return whole(self.config_value)

    async def async_set_native_value(self, value: float) -> None:
        await self.async_apply(int(value) if float(value).is_integer() else value)
