"""Entidades del switch administrable: el switch y un dispositivo por puerto.

Copyright Guillermo Scarantino. Licencia Apache 2.0.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.components.button import ButtonDeviceClass, ButtonEntity
from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.components.switch import SwitchDeviceClass, SwitchEntity
from homeassistant.components.text import TextEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory, UnitOfDataRate, UnitOfPower
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, MANUFACTURER
from .devices import async_register_child, async_register_main, child_info
from .netswitch import NAME_LENGTH, SwitchCoordinator, SwitchData, SwitchPort


def switch_device(coordinator: SwitchCoordinator) -> DeviceInfo:
    info = coordinator.info
    return DeviceInfo(
        identifiers={(DOMAIN, coordinator.uid)},
        manufacturer=MANUFACTURER,
        model=info["model"],
        serial_number=info["serial"],
        sw_version=info["version"],
        name=info["name"] or info["model"],
        configuration_url=f"http://{coordinator.config_entry.data['local_host']}",
    )


def port_device(coordinator: SwitchCoordinator, port: SwitchPort) -> DeviceInfo:
    return DeviceInfo(
        identifiers={(DOMAIN, f"{coordinator.uid}_port_{port.number}")},
        manufacturer=MANUFACTURER,
        translation_key="switch_port",
        translation_placeholders={"port": str(port.number)},
    )


@callback
def async_register_devices(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """El switch primero: los puertos cuelgan de él."""
    coordinator: SwitchCoordinator = entry.runtime_data
    coordinator.main_device_id = main = async_register_main(hass, entry.entry_id, switch_device(coordinator))
    for port in coordinator.data.ports.values():
        async_register_child(hass, entry.entry_id, main, port_device(coordinator, port))


@dataclass(frozen=True, kw_only=True)
class SwitchSensor(SensorEntityDescription):
    """value recibe SwitchData (dato del switch) o SwitchPort (dato de un puerto)."""

    value: Callable[[Any], Any]


@dataclass(frozen=True, kw_only=True)
class SwitchBinary(BinarySensorEntityDescription):
    value: Callable[[SwitchPort], bool | None]


DIAGNOSTIC = EntityCategory.DIAGNOSTIC
MEASUREMENT = SensorStateClass.MEASUREMENT


def _watts(key: str, field: str, **extra: Any) -> SwitchSensor:
    return SwitchSensor(
        key=key, value=lambda data: data.power.get(field), device_class=SensorDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.WATT, state_class=MEASUREMENT,
        suggested_display_precision=1, **extra,
    )


def _rate(key: str, value: Callable[[SwitchPort], Any], decimals: int, **extra: Any) -> SwitchSensor:
    return SwitchSensor(
        key=key, value=value, device_class=SensorDeviceClass.DATA_RATE,
        native_unit_of_measurement=UnitOfDataRate.MEGABITS_PER_SECOND, state_class=MEASUREMENT,
        suggested_display_precision=decimals, **extra,
    )


POWER_SENSORS = (
    _watts("sw_poe_used", "used"),
    _watts("sw_poe_remaining", "remaining", entity_category=DIAGNOSTIC),
    _watts("sw_poe_available", "available", entity_category=DIAGNOSTIC, entity_registry_enabled_default=False),
    _watts("sw_poe_total", "total", entity_category=DIAGNOSTIC, entity_registry_enabled_default=False),
)
BOOTED = SwitchSensor(
    key="sw_booted", value=lambda data: data.booted, device_class=SensorDeviceClass.TIMESTAMP,
    entity_category=DIAGNOSTIC,
)
PORT_SENSORS = (
    _rate("sw_speed", lambda port: port.speed, 0, entity_category=DIAGNOSTIC),
    _rate("sw_received", lambda port: port.received, 2),
    _rate("sw_sent", lambda port: port.sent, 2),
    SwitchSensor(
        key="sw_errors", value=lambda port: port.errors, state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=DIAGNOSTIC, entity_registry_enabled_default=False,
    ),
)
PORT_POWER = SwitchSensor(
    key="sw_poe_power", value=lambda port: port.poe.watts if port.poe else None,
    device_class=SensorDeviceClass.POWER, native_unit_of_measurement=UnitOfPower.WATT, state_class=MEASUREMENT,
    suggested_display_precision=1,
)
PORT_BINARIES = (
    SwitchBinary(
        key="sw_linked", value=lambda port: port.linked, device_class=BinarySensorDeviceClass.CONNECTIVITY
    ),
    SwitchBinary(
        key="sw_blocked", value=lambda port: port.blocked, device_class=BinarySensorDeviceClass.PROBLEM,
        entity_category=DIAGNOSTIC,
    ),
)


class NetSwitchEntity(CoordinatorEntity[SwitchCoordinator]):
    """Base: del switch entero si no se indica un puerto."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: SwitchCoordinator, key: str, port: SwitchPort | None = None) -> None:
        super().__init__(coordinator)
        self._number = port.number if port else None
        place = f"_port_{port.number}" if port else ""
        self._attr_unique_id = f"{coordinator.uid}{place}_{key}"
        self._attr_translation_key = key
        self._attr_device_info = (
            child_info(coordinator.hass, coordinator.main_device_id, port_device(coordinator, port))
            if port else switch_device(coordinator)
        )

    @property
    def source(self) -> SwitchData | SwitchPort | None:
        if self._number is None:
            return self.coordinator.data
        return self.coordinator.data.ports.get(self._number)

    @property
    def available(self) -> bool:
        return super().available and self.source is not None


class _ValueEntity(NetSwitchEntity):
    entity_description: SwitchSensor | SwitchBinary

    def __init__(
        self, coordinator: SwitchCoordinator, description: SwitchSensor | SwitchBinary,
        port: SwitchPort | None = None,
    ) -> None:
        super().__init__(coordinator, description.key, port)
        self.entity_description = description

    @property
    def _value(self) -> Any:
        return None if self.source is None else self.entity_description.value(self.source)


class NetSwitchSensor(_ValueEntity, SensorEntity):
    @property
    def native_value(self) -> Any:
        return self._value


class NetSwitchBinary(_ValueEntity, BinarySensorEntity):
    @property
    def is_on(self) -> bool | None:
        return self._value


class NetSwitchMirror(NetSwitchEntity, BinarySensorEntity):
    """Espejado de puertos: copia el tráfico de unos puertos a otro."""

    _attr_entity_category = DIAGNOSTIC

    def __init__(self, coordinator: SwitchCoordinator) -> None:
        super().__init__(coordinator, "sw_mirror")

    @property
    def is_on(self) -> bool:
        return bool(self.coordinator.data.mirrors)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"mirrors": self.coordinator.data.mirrors}


class NetSwitchPoe(NetSwitchEntity, SwitchEntity):
    """PoE del puerto, o la vigilancia que reinicia sola al equipo si deja de responder."""

    _attr_device_class = SwitchDeviceClass.SWITCH

    def __init__(self, coordinator: SwitchCoordinator, port: SwitchPort, field: str) -> None:
        super().__init__(coordinator, "sw_poe" if field == "enabled" else "sw_poe_watchdog", port)
        self._field = field
        self._attr_entity_category = None if field == "enabled" else EntityCategory.CONFIG

    @property
    def is_on(self) -> bool | None:
        poe = self.source.poe if self.source else None
        return getattr(poe, self._field) if poe else None

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_poe(self._number, **{self._field: True})

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_poe(self._number, **{self._field: False})


class NetSwitchName(NetSwitchEntity, TextEntity):
    """Qué hay conectado en el puerto. Es el nombre que guarda el switch."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_native_max = NAME_LENGTH

    def __init__(self, coordinator: SwitchCoordinator, port: SwitchPort) -> None:
        super().__init__(coordinator, "sw_name", port)

    @property
    def native_value(self) -> str | None:
        return self.source.name if self.source else None

    async def async_set_value(self, value: str) -> None:
        await self.coordinator.async_set_name(self._number, value)


class NetSwitchButton(NetSwitchEntity, ButtonEntity):
    def __init__(
        self, coordinator: SwitchCoordinator, key: str, action: Callable[[], Awaitable[None]],
        port: SwitchPort | None = None, usable: Callable[[Any], bool] = lambda _: True,
        category: EntityCategory | None = EntityCategory.CONFIG, device_class: ButtonDeviceClass | None = None,
    ) -> None:
        super().__init__(coordinator, key, port)
        self._action = action
        self._usable = usable
        self._attr_entity_category = category
        self._attr_device_class = device_class

    @property
    def available(self) -> bool:
        return super().available and self._usable(self.source)

    async def async_press(self) -> None:
        await self._action()


def switch_entities(coordinator: SwitchCoordinator, platform: str) -> list[Entity]:
    """Entidades de cada plataforma. Solo tienen control de PoE los puertos con PoE."""
    c, data = coordinator, coordinator.data
    ports = list(data.ports.values())
    powered = [port for port in ports if port.poe]
    if platform == "sensor":
        return [
            *(NetSwitchSensor(c, item) for item in (*(POWER_SENSORS if data.power else ()), BOOTED)),
            *(NetSwitchSensor(c, item, port) for port in ports for item in PORT_SENSORS),
            *(NetSwitchSensor(c, PORT_POWER, port) for port in powered),
        ]
    if platform == "binary_sensor":
        return [
            NetSwitchMirror(c),
            *(NetSwitchBinary(c, item, port) for port in ports for item in PORT_BINARIES),
        ]
    if platform == "switch":
        return [NetSwitchPoe(c, port, field) for port in powered for field in ("enabled", "watchdog")]
    if platform == "text":
        return [NetSwitchName(c, port) for port in ports]
    if platform == "button":
        return [
            NetSwitchButton(c, "restart", c.async_reboot, device_class=ButtonDeviceClass.RESTART),
            NetSwitchButton(
                c, "sw_remove_mirror", c.async_remove_mirror, usable=lambda data: bool(data.mirrors)
            ),
            *(
                NetSwitchButton(
                    c, "sw_restart_poe", lambda number=port.number: c.async_restart_poe(number), port,
                    usable=lambda port: bool(port.poe and port.poe.enabled), category=None,
                    device_class=ButtonDeviceClass.RESTART,
                )
                for port in powered
            ),
        ]
    return []


@callback
def async_add_switch_entities(entry: ConfigEntry, add: AddEntitiesCallback, platform: str) -> None:
    add(switch_entities(entry.runtime_data, platform))
