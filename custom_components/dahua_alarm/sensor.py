"""Sensores por accesorio: batería, temperatura, señal y tensión."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from functools import partial
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    PERCENTAGE,
    EntityCategory,
    UnitOfElectricPotential,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .catalog import cloud_has_thermometer
from .const import NO_TEMPERATURE_TYPES
from .coordinator import DahuaAlarmCoordinator
from .dynamic import Candidate, async_add_dynamic
from .entity import (
    NETWORK_OPTIONS,
    DahuaAccessoryEntity,
    active_network,
    hub_device_info,
    hub_status_value,
    whole,
)


def _number(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


@dataclass(frozen=True, kw_only=True)
class DahuaSensorDescription(SensorEntityDescription):
    """Descripción de un sensor: de qué campo sale y cuándo existe."""

    field_name: str
    exists_fn: Callable[[Any], bool] = lambda value: _number(value) is not None


SENSORS: tuple[DahuaSensorDescription, ...] = (
    DahuaSensorDescription(
        key="battery",
        translation_key="battery",
        field_name="percent",
        device_class=SensorDeviceClass.BATTERY,
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    DahuaSensorDescription(
        key="temperature",
        translation_key="temperature",
        field_name="ambientTemperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    DahuaSensorDescription(
        key="signal_level",
        translation_key="signal_level",
        field_name="intensity",
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    DahuaSensorDescription(
        key="signal",
        translation_key="signal",
        field_name="signal",
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
    ),
    DahuaSensorDescription(
        key="voltage",
        translation_key="voltage",
        field_name="volt",
        device_class=SensorDeviceClass.VOLTAGE,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        # Muchos accesorios informan 0 V; solo se crea si trae un valor real.
        exists_fn=lambda value: (_number(value) or 0) > 0,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    from .const import CONF_CONNECTION, CAMERA_CONNECTIONS, CONNECTION_LOCAL, CONNECTION_SWITCH

    if entry.data.get(CONF_CONNECTION) == CONNECTION_SWITCH:
        from .netswitch_entities import async_add_switch_entities

        async_add_switch_entities(entry, async_add_entities, "sensor")
        return
    if entry.data.get(CONF_CONNECTION) in CAMERA_CONNECTIONS:
        from .ipc_entities import async_add_camera_entities

        async_add_camera_entities(entry, async_add_entities, "sensor")
        return
    if entry.data.get(CONF_CONNECTION) == CONNECTION_LOCAL:
        from .local.entities import async_setup_sensors

        await async_setup_sensors(hass, entry, async_add_entities)
        from .local.settings import async_setup_limits

        await async_setup_limits(hass, entry, async_add_entities)
        return
    coordinator: DahuaAlarmCoordinator = entry.runtime_data
    # Borra la temperatura creada antes para equipos que no la tienen (botón de pánico).
    no_temperature = {
        f"{device_id}_{accessory_id}_temperature"
        for device_id, hub in coordinator.hubs.items()
        for accessory_id, info in hub.accessories.items()
        if str(info.get("type") or "") in NO_TEMPERATURE_TYPES
    }
    registry = er.async_get(hass)
    for item in er.async_entries_for_config_entry(registry, entry.entry_id):
        if item.domain == "sensor" and item.unique_id in no_temperature:
            registry.async_remove(item.entity_id)
    async_add_dynamic(entry, coordinator, async_add_entities, partial(_candidates, coordinator))


def _candidates(coordinator: DahuaAlarmCoordinator) -> Iterator[Candidate]:
    """Sensores que corresponden a lo que informan hoy las centrales."""
    for device_id, state in (coordinator.data or {}).items():
        hub = coordinator.hubs.get(device_id)
        for accessory_id, status in state.accessories.items():
            info = hub.accessories.get(accessory_id, {}) if hub is not None else {}
            yield f"{device_id}_{accessory_id}_model", partial(DahuaModelSensor, coordinator, device_id, accessory_id)
            for description in SENSORS:
                if description.key == "temperature" and (
                    str(info.get("type") or "") in NO_TEMPERATURE_TYPES or (info and not cloud_has_thermometer(info))
                ):
                    continue
                if description.exists_fn(status.get(description.field_name)):
                    yield (
                        f"{device_id}_{accessory_id}_{description.key}",
                        partial(DahuaSensor, coordinator, device_id, accessory_id, description),
                    )
    for device_id, hub in coordinator.hubs.items():
        for accessory_id, info in hub.accessories.items():
            if info.get("bypassMode") in BYPASS_OPTIONS:
                yield (
                    f"{device_id}_{accessory_id}_bypass",
                    partial(DahuaBypassSensor, coordinator, device_id, accessory_id),
                )
        for item in HUB_SENSORS:
            yield f"{device_id}_{item[0]}", partial(DahuaHubSensor, coordinator, device_id, *item)
        for item in HUB_LEVEL_SENSORS:
            if hub_status_value(coordinator, device_id, item[2]) is not None:
                yield f"{device_id}_{item[0]}", partial(DahuaHubSensor, coordinator, device_id, *item)
        if hub_status_value(coordinator, device_id, ("net", "intoNetwork")) is not None:
            yield f"{device_id}_hub_active_network", partial(DahuaHubNetworkSensor, coordinator, device_id)


class DahuaSensor(DahuaAccessoryEntity, SensorEntity):
    """Sensor numérico de un accesorio."""

    entity_description: DahuaSensorDescription

    def __init__(
        self,
        coordinator: DahuaAlarmCoordinator,
        device_id: str,
        accessory_id: str,
        description: DahuaSensorDescription,
    ) -> None:
        super().__init__(coordinator, device_id, accessory_id, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> float | None:
        status = self._status or {}
        value = status.get(self.entity_description.field_name)
        return _number(value) if self.entity_description.key == "temperature" else whole(value)


class DahuaModelSensor(DahuaAccessoryEntity, SensorEntity):
    """Modelo del accesorio: HA no lo muestra en la ficha de los que cuelgan de otro."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_icon = "mdi:information-outline"
    _attr_translation_key = "equipment_model"

    def __init__(self, coordinator: DahuaAlarmCoordinator, device_id: str, accessory_id: str) -> None:
        super().__init__(coordinator, device_id, accessory_id, "model")

    @property
    def native_value(self) -> str | None:
        return self.info.get("model") or self.info.get("type") or None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        firmware = self.info.get("version") or (self._status or {}).get("version")
        return {"serial_number": self._accessory_id, "firmware": firmware}


# (clave, nombre, campo del estado de la central, unidad)
HUB_SENSORS: tuple[tuple[str, str, tuple[str, ...], str | None], ...] = (
    ("hub_battery", "Battery", ("power", "batteryPercent"), PERCENTAGE),
    ("hub_wifi_signal", "Wi-Fi signal", ("net", "wirelessNetworkSignal"), "dBm"),
    ("hub_gsm_signal", "GSM signal", ("net", "mobileNetworkSignal"), None),
)


# Solo si la central los informa (barras 0-5, como en la conexión local).
HUB_LEVEL_SENSORS: tuple[tuple[str, str, tuple[str, ...], str | None], ...] = (
    ("hub_wifi_level", "Wi-Fi signal level", ("net", "wirelessNetworkIntensity"), None),
    ("hub_cellular_signal", "4G signal", ("net", "mobileNetworkIntensity"), None),
)


class DahuaHubSensor(CoordinatorEntity[DahuaAlarmCoordinator], SensorEntity):
    """Sensor de la central, no de un accesorio."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(
        self,
        coordinator: DahuaAlarmCoordinator,
        device_id: str,
        key: str,
        name: str,
        path: tuple[str, ...],
        unit: str | None,
    ) -> None:
        super().__init__(coordinator)
        self._device_id = device_id
        self._path = path
        self._attr_unique_id = f"{device_id}_{key}"
        # Nombre traducido (es/en) según el idioma de HA.
        self._attr_translation_key = key
        self._attr_native_unit_of_measurement = unit
        if unit == PERCENTAGE:
            self._attr_device_class = SensorDeviceClass.BATTERY
        elif unit == "dBm":
            self._attr_device_class = SensorDeviceClass.SIGNAL_STRENGTH
        self._attr_device_info = hub_device_info(coordinator, device_id)

    @property
    def native_value(self) -> float | None:
        return whole(hub_status_value(self.coordinator, self._device_id, self._path))

    @property
    def available(self) -> bool:
        return super().available and self.native_value is not None


class DahuaHubNetworkSensor(CoordinatorEntity[DahuaAlarmCoordinator], SensorEntity):
    """Red que está usando la central (Ethernet, Wi-Fi o móvil)."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = NETWORK_OPTIONS
    _attr_translation_key = "hub_active_network"

    def __init__(self, coordinator: DahuaAlarmCoordinator, device_id: str) -> None:
        super().__init__(coordinator)
        self._device_id = device_id
        self._attr_unique_id = f"{device_id}_hub_active_network"
        self._attr_device_info = hub_device_info(coordinator, device_id)

    @property
    def native_value(self) -> str | None:
        return active_network(hub_status_value(self.coordinator, self._device_id, ("net", "intoNetwork")))


BYPASS_OPTIONS = {"Active": "active", "DisableTamper": "disable_tamper", "Bypassed": "bypassed"}


class DahuaBypassSensor(DahuaAccessoryEntity, SensorEntity):
    """Omisión del accesorio (como en DMSS)."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_options = list(BYPASS_OPTIONS.values())
    _attr_translation_key = "bypass"

    def __init__(self, coordinator, device_id, accessory_id) -> None:
        super().__init__(coordinator, device_id, accessory_id, "bypass")

    @property
    def native_value(self) -> str | None:
        return BYPASS_OPTIONS.get(str(self.info.get("bypassMode")))
