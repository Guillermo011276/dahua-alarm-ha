"""Entidades de una central por conexión local .

Copyright Guillermo Scarantino. Licencia Apache 2.0.

Por cada equipo de radio: puerta (si es magnético), alarma, tamper, en línea,
batería, señal y temperatura (si la informa). El panel por área está en panel.py.

Los nombres llevan "(Local)" mientras conviven con la entrada de DoLynk de la
misma central, para no confundir entidades.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from functools import partial
from dataclasses import dataclass
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfTemperature
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .. import catalog as cat
from ..binary_sensor import ALARM_DEVICE_CLASS, EXTERNAL_DEVICE_CLASS
from ..dynamic import Candidate, async_add_dynamic
from ..const import DOMAIN, MANUFACTURER, NO_TAMPER_TYPES, NO_TEMPERATURE_TYPES
from ..devices import child_info
from ..entity import NETWORK_OPTIONS, active_network
from .coordinator import LocalCoordinator, LocalZone

SUFFIX = " (Local)"

# Equipos con botón de pánico o SOS: avisan con un evento, sin cambiar su estado.
PRESS_TRAITS = {cat.PANIC, cat.INTERCOM, cat.KEYFOB, cat.KEYPAD}
PRESS_EVENTS = {"AlarmLocal", "RCEmergencyCall", "SOSAlert"}
PRESS_SECONDS = 10  # lo mismo que muestra DoLynk


def _model(coordinator: LocalCoordinator, zone: LocalZone) -> str:
    """Modelo que informa la central (ARD323-W2...)."""
    return str((coordinator.hub.devices.get(zone.address) or (0, {}))[1].get("Model") or "")


def _on(value: Any) -> bool | None:
    if value in ("on", 1, True, "1"):
        return True
    if value in ("off", 0, False, "0"):
        return False
    return None


def _hub_id(coordinator: LocalCoordinator) -> str:
    return f"local_{coordinator.hub.serial}"


def _hub_device(coordinator: LocalCoordinator) -> DeviceInfo:
    hub = coordinator.hub
    return DeviceInfo(
        identifiers={(DOMAIN, _hub_id(coordinator))},
        manufacturer=MANUFACTURER,
        model=hub.model,
        serial_number=hub.serial,
        sw_version=hub.version,
        translation_key="hub_local",
        translation_placeholders={"model": hub.model.replace("DHI-", "")},
    )


def _zone_status(coordinator: LocalCoordinator, zone: LocalZone) -> dict[str, Any] | None:
    if coordinator.data is None:
        return None
    # Entrada cableada: el estado viene en el equipo dueño (ExternalAlarm).
    return coordinator.data.statuses.get(zone.status_key)


def _zone_device(coordinator: LocalCoordinator, zone: LocalZone) -> DeviceInfo:
    """El vínculo con la central se crea al cargar la entrada (ver __init__._async_setup_local)."""
    return child_info(coordinator.hass, coordinator.main_device_id, DeviceInfo(
        identifiers={(DOMAIN, f"{_hub_id(coordinator)}_{zone.key}")},
        manufacturer=MANUFACTURER,
        model=None if zone.is_external else _model(coordinator, zone) or zone.kind,
        serial_number=None if zone.is_external else (zone.serial or None),
        name=f"{zone.name}{SUFFIX}",
    ))


class _ZoneEntity(CoordinatorEntity[LocalCoordinator]):
    _attr_has_entity_name = True

    def __init__(self, coordinator: LocalCoordinator, zone: LocalZone, key: str,
                 translation_key: str | None) -> None:
        super().__init__(coordinator)
        self.zone = zone
        self._attr_unique_id = f"{_hub_id(coordinator)}_{zone.key}_{key}"
        # Nombre y estados salen de las traducciones, con la misma clave que en DoLynk.
        self._attr_translation_key = translation_key
        self._attr_device_info = _zone_device(coordinator, zone)

    @property
    def status(self) -> dict[str, Any] | None:
        return _zone_status(self.coordinator, self.zone)

    @property
    def available(self) -> bool:
        return super().available and self.status is not None


def _has_tamper(zone: LocalZone, status: dict[str, Any]) -> bool:
    """Un equipo sin tamper lo informa vacío."""
    if cat.is_known(zone.kind):
        return "Tamper" in status and zone.kind not in NO_TAMPER_TYPES
    return status.get("Tamper") in ("on", "off")


def _has_temperature(zone: LocalZone, status: dict[str, Any]) -> bool:
    """Un equipo sin termómetro informa siempre 0 y no declara la alarma por temperatura."""
    if cat.is_known(zone.kind):
        return "AmbientTemperature" in status and zone.kind not in NO_TEMPERATURE_TYPES
    return "AmbientTemperature" in status and cat.THERMOMETER in zone.traits


@dataclass(frozen=True)
class _BinaryDef:
    key: str
    translation_key: str
    field: str
    device_class: BinarySensorDeviceClass | None
    category: EntityCategory | None = None
    applies: Callable[[LocalZone, dict[str, Any]], bool] = lambda zone, status: True
    value: Callable[[Any], bool | None] = _on


BINARY_DEFS = (
    _BinaryDef("door", "door", "DoorState", BinarySensorDeviceClass.DOOR,
               applies=lambda zone, status: zone.has_door and not zone.is_external),
    # Entrada cableada (zona con Level2 = 1): abierta/cerrada según ExternalAlarm del equipo dueño.
    _BinaryDef("external", "door", "ExternalAlarm", BinarySensorDeviceClass.DOOR,
               applies=lambda zone, status: zone.is_external),
    # Alarma y tamper en todos los equipos que los informan (como DoLynk: llavero y sirenas también).
    _BinaryDef("alarm", "alarm", "AlarmState", BinarySensorDeviceClass.SAFETY,
               applies=lambda zone, status: not zone.is_external and "AlarmState" in status),
    _BinaryDef("tamper", "tamper", "Tamper", BinarySensorDeviceClass.TAMPER, EntityCategory.DIAGNOSTIC,
               applies=lambda zone, status: not zone.is_external and _has_tamper(zone, status)),
    # Online: 2 = en línea (visto en las dos centrales con todos los equipos funcionando).
    _BinaryDef("online", "online", "Online", BinarySensorDeviceClass.CONNECTIVITY, EntityCategory.DIAGNOSTIC,
               value=lambda raw: None if raw is None else raw == 2),
)


class LocalBinarySensor(_ZoneEntity, BinarySensorEntity):
    def __init__(self, coordinator: LocalCoordinator, zone: LocalZone, definition: _BinaryDef) -> None:
        super().__init__(coordinator, zone, definition.key, definition.translation_key)
        self.definition = definition
        self._attr_device_class = definition.device_class
        self._attr_entity_category = definition.category
        if definition.key == "alarm" and not zone.has_door and zone.kind in ALARM_DEVICE_CLASS:
            # PIR, humo, agua...: el nombre es el de la clase (Movimiento, Humo...), como en DoLynk.
            self._attr_translation_key = None
            self._attr_device_class = ALARM_DEVICE_CLASS[zone.kind]
        self._pressed = False
        self._release: Callable[[], None] | None = None

    def _is_tamper_input(self) -> bool:
        """Entrada cableada configurada como tamper: dice Cerrado/Abierto, como los demás tamper."""
        if self.definition.key != "external":
            return False
        inputs = (self.coordinator.hub.devices.get(self.zone.address) or (0, {}))[1].get("ExternalSensor")
        return bool(isinstance(inputs, list) and inputs and isinstance(inputs[0], dict)
                    and inputs[0].get("InputType") == "Tamper")

    def _input_class(self) -> BinarySensorDeviceClass | None:
        """Entrada cableada de humo, gas, agua...: su clase, igual que por DoLynk. None si es una puerta."""
        if self.definition.key != "external":
            return None
        inputs = (self.coordinator.hub.devices.get(self.zone.address) or (0, {}))[1].get("ExternalSensor")
        kind = inputs[0].get("AlarmType") if isinstance(inputs, list) and inputs and isinstance(inputs[0], dict) else None
        return None if kind in (None, "Intrusion") else EXTERNAL_DEVICE_CLASS.get(kind)

    @property
    def translation_key(self) -> str | None:
        if self._is_tamper_input():
            return "tamper"
        return None if self._input_class() else self._attr_translation_key

    @property
    def device_class(self) -> BinarySensorDeviceClass | None:
        if self._is_tamper_input():
            return BinarySensorDeviceClass.TAMPER
        return self._input_class() or self._attr_device_class

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if self.definition.key == "alarm" and self.zone.traits & PRESS_TRAITS:
            self.async_on_remove(
                async_dispatcher_connect(self.hass, self.coordinator.event_signal, self._handle_press)
            )
            self.async_on_remove(self._cancel_release)

    @callback
    def _handle_press(self, event: dict[str, Any]) -> None:
        """Botón de pánico: la central manda el evento pero no cambia AlarmState."""
        from .events import event_zone  # events.py importa de este archivo

        if event.get("Code") not in PRESS_EVENTS or event.get("Action") == "Stop":
            return
        zone = event_zone(self.coordinator, event)
        if zone is None or zone.key != self.zone.key:
            return
        self._cancel_release()
        self._pressed = True
        self._release = async_call_later(self.hass, PRESS_SECONDS, self._end_press)
        self.async_write_ha_state()

    @callback
    def _end_press(self, _now: Any) -> None:
        self._release = None
        self._pressed = False
        self.async_write_ha_state()

    @callback
    def _cancel_release(self) -> None:
        if self._release is not None:
            self._release()
            self._release = None

    @property
    def is_on(self) -> bool | None:
        if self._pressed:
            return True
        status = self.status
        return None if status is None else self.definition.value(status.get(self.definition.field))

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        status = self.status
        if status is None:
            return None
        return {"valor_central": status.get(self.definition.field)}


@dataclass(frozen=True)
class _SensorDef:
    key: str
    translation_key: str
    field: str
    device_class: SensorDeviceClass | None
    unit: str | None
    category: EntityCategory | None = EntityCategory.DIAGNOSTIC
    applies: Callable[[LocalZone, dict[str, Any]], bool] = lambda zone, status: True
    enabled: bool = True


SENSOR_DEFS = (
    _SensorDef("battery", "battery", "Percent", SensorDeviceClass.BATTERY, PERCENTAGE,
               applies=lambda zone, status: "Percent" in status),
    # Como DoLynk: "Nivel de señal" (0-5) y la señal cruda (desactivada por defecto).
    _SensorDef("signal_level", "signal_level", "Intensity", None, None),
    _SensorDef("signal_raw", "signal_raw", "Signal", None, None, enabled=False),
    _SensorDef("temperature", "temperature", "AmbientTemperature", SensorDeviceClass.TEMPERATURE,
               UnitOfTemperature.CELSIUS, None,
               applies=lambda zone, status: _has_temperature(zone, status)),
)


class LocalSensor(_ZoneEntity, SensorEntity):
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator: LocalCoordinator, zone: LocalZone, definition: _SensorDef) -> None:
        super().__init__(coordinator, zone, definition.key, definition.translation_key)
        self.definition = definition
        self._attr_device_class = definition.device_class
        self._attr_native_unit_of_measurement = definition.unit
        self._attr_entity_category = definition.category
        self._attr_entity_registry_enabled_default = definition.enabled
        if definition.key == "signal_raw":
            self._attr_icon = "mdi:signal"

    @property
    def icon(self) -> str | None:
        """Las barritas según el nivel (0 a 5)."""
        if self.definition.key != "signal_level":
            return super().icon
        level = self.native_value
        if not isinstance(level, (int, float)):
            return "mdi:signal-cellular-outline"
        bars = 0 if level <= 0 else 1 if level <= 2 else 2 if level <= 3 else 3
        return f"mdi:signal-cellular-{bars or 'outline'}"

    @property
    def native_value(self) -> Any:
        status = self.status
        return None if status is None else status.get(self.definition.field)


class LocalModelSensor(_ZoneEntity, SensorEntity):
    """Modelo del equipo: HA no lo muestra en la ficha de los que cuelgan de otro."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_icon = "mdi:information-outline"

    def __init__(self, coordinator: LocalCoordinator, zone: LocalZone) -> None:
        super().__init__(coordinator, zone, "model", "equipment_model")
        self._attr_native_value = _model(coordinator, zone) or zone.kind or None
        row = (coordinator.hub.devices.get(zone.address) or (0, {}))[1]
        self._attr_extra_state_attributes = {
            "serial_number": zone.serial or None, "firmware": row.get("Version") or row.get("SoftwareVersion"),
        }


def _zones_with_status(coordinator: LocalCoordinator):
    for zone in coordinator.hub.zones.values():
        yield zone, (_zone_status(coordinator, zone) or {})


class LocalHubSensor(CoordinatorEntity[LocalCoordinator], SensorEntity):
    """Batería y señal móvil de la central."""

    _attr_has_entity_name = True
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: LocalCoordinator, key: str, group: str, field: str,
                 device_class: SensorDeviceClass | None, unit: str | None, icon: str | None = None) -> None:
        super().__init__(coordinator)
        self._group, self._field = group, field
        self._attr_unique_id = f"{_hub_id(coordinator)}_{key}"
        self._attr_translation_key = key
        self._attr_device_class = device_class
        self._attr_native_unit_of_measurement = unit
        self._attr_icon = icon
        self._attr_device_info = _hub_device(coordinator)

    @property
    def native_value(self) -> Any:
        return (self.coordinator.hub.extra.get(self._group) or {}).get(self._field)


HUB_SENSORS = (
    ("hub_battery", "battery", "Percent", SensorDeviceClass.BATTERY, PERCENTAGE, None),
    ("hub_cellular_signal", "cellular", "Intensity", None, None, "mdi:signal-4g"),
)


def _dev(coordinator: LocalCoordinator, *path: str) -> Any:
    """Campo del estado de la central (UnifiedInfoCollect.getDevStatus)."""
    value: Any = coordinator.hub.extra.get("dev") or {}
    for part in path:
        if not isinstance(value, dict):
            return None
        value = value.get(part)
    return value


class LocalHubValueSensor(CoordinatorEntity[LocalCoordinator], SensorEntity):
    """Sensor de la central con la misma clave de traducción que en DoLynk."""

    _attr_has_entity_name = True
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: LocalCoordinator, key: str, path: tuple[str, ...],
                 device_class: SensorDeviceClass | None, unit: str | None) -> None:
        super().__init__(coordinator)
        self._path = path
        self._attr_unique_id = f"{_hub_id(coordinator)}_{key}"
        self._attr_translation_key = key
        self._attr_device_class = device_class
        self._attr_native_unit_of_measurement = unit
        self._attr_device_info = _hub_device(coordinator)

    @property
    def native_value(self) -> Any:
        return _dev(self.coordinator, *self._path)


# (clave de traducción, camino en getDevStatus, clase, unidad)
HUB_VALUE_SENSORS = (
    ("hub_wifi_signal", ("Net", "WifiSignal"), SensorDeviceClass.SIGNAL_STRENGTH, "dBm"),
    ("hub_wifi_level", ("Net", "WifiIntensity"), None, None),
    ("hub_gsm_signal", ("Net", "CellulSignal"), None, None),
    ("hub_rf_noise_floor", ("WirelessNoiseFloor", "RFNoiseFloor"), SensorDeviceClass.SIGNAL_STRENGTH, "dBm"),
    ("hub_rf_hd_noise_floor", ("WirelessNoiseFloor", "RFHDNoiseFloor"), SensorDeviceClass.SIGNAL_STRENGTH, "dBm"),
)


class LocalHubNetworkSensor(CoordinatorEntity[LocalCoordinator], SensorEntity):
    """Red que está usando la central (Ethernet, Wi-Fi o móvil), igual que en DoLynk."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = NETWORK_OPTIONS
    _attr_translation_key = "hub_active_network"

    def __init__(self, coordinator: LocalCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{_hub_id(coordinator)}_hub_active_network"
        self._attr_device_info = _hub_device(coordinator)

    @property
    def native_value(self) -> str | None:
        return active_network(_dev(self.coordinator, "Net", "IntoNetwork"))


class LocalHubBinary(CoordinatorEntity[LocalCoordinator], BinarySensorEntity):
    """Red, alimentación, SIM y tamper de la central (mismas claves que DoLynk)."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: LocalCoordinator, key: str, getter: Callable[[LocalCoordinator], bool | None],
                 device_class: BinarySensorDeviceClass | None) -> None:
        super().__init__(coordinator)
        self._getter = getter
        self._attr_unique_id = f"{_hub_id(coordinator)}_{key}"
        self._attr_translation_key = key
        self._attr_device_class = device_class
        self._attr_device_info = _hub_device(coordinator)

    @property
    def is_on(self) -> bool | None:
        return self._getter(self.coordinator)


def _state_on(*path: str) -> Callable[[LocalCoordinator], bool | None]:
    def get(coordinator: LocalCoordinator) -> bool | None:
        value = _dev(coordinator, *path)
        return None if value is None else value == "Connect"
    return get


def _sim(coordinator: LocalCoordinator) -> bool | None:
    sims = _dev(coordinator, "Net", "SimInfo")
    if not isinstance(sims, list):
        return None
    return any(isinstance(x, dict) and x.get("PositionStatus") == "Exist" for x in sims)


def _power(coordinator: LocalCoordinator) -> bool | None:
    value = _dev(coordinator, "Power", "PowerType")
    return None if value is None else value in (0, 2)


def _tamper(coordinator: LocalCoordinator) -> bool | None:
    value = _dev(coordinator, "Basic", "Tamper")
    return None if value is None else value == 1


HUB_BINARIES = (
    ("hub_ethernet", _state_on("Net", "EthState"), BinarySensorDeviceClass.CONNECTIVITY, ("Net", "EthState")),
    ("hub_wifi", _state_on("Net", "WifiState"), BinarySensorDeviceClass.CONNECTIVITY, ("Net", "WifiState")),
    ("hub_gsm", _state_on("Net", "CellularState"), BinarySensorDeviceClass.CONNECTIVITY, ("Net", "CellularState")),
    ("hub_external_power", _power, BinarySensorDeviceClass.POWER, ("Power", "PowerType")),
    ("hub_sim", _sim, None, ("Net", "SimInfo")),
    ("hub_tamper", _tamper, BinarySensorDeviceClass.TAMPER, ("Basic", "Tamper")),
)

# Chequeo del sistema: qué condiciones impiden armar (AreaArmMode.SystemStatusCheck.PreventionOfArming).
# Clave de la central -> clave de traducción (las mismas que DoLynk; las que DoLynk no informa, nuevas).
PREVENTION_FLAGS = {
    "TamperCondition": "fault_tamper_condition",
    "PrimePowerSourceFault": "fault_primary_power_source_fault",
    "AlternativePowerLoss": "fault_alternative_power_loss",
    "AlternativePowerLow": "fault_alternative_power_low",
    "AlarmServerConnectFault": "fault_alarm_server_connect_fault",
    "SiaConnectFault": "fault_sia_connect_fault",
    "ATSFault": "fault_ats_fault",
    "ATPPrimaryFault": "fault_atp_primary_fault",
    "ATPSecondaryFault": "fault_atp_alternative_fault",
    "HubOnApMode": "fault_hub_on_ap_mode",
    "MobileNetworkFailure": "fault_mobile_network_failure",
    "Net3GConnectFault": "fault_net_3g_connect_fault",
    "NetEthConnectFault": "fault_net_eth_connect_fault",
    "NetWifiConnectFault": "fault_net_wifi_connect_fault",
    "WifiNetworkFailure": "fault_wifi_network_failure",
    "WiredNetworkFailure": "fault_wired_network_failure",
}


def _prevention(coordinator: LocalCoordinator) -> dict[str, Any]:
    table = coordinator.hub.config.get("AreaArmMode") or {}
    check = table.get("SystemStatusCheck") if isinstance(table, dict) else None
    flags = check.get("PreventionOfArming") if isinstance(check, dict) else None
    return flags if isinstance(flags, dict) else {}


class LocalPreventionSensor(CoordinatorEntity[LocalCoordinator], BinarySensorEntity):
    """"Impide armar: ..." (configuración del chequeo del sistema, solo lectura)."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: LocalCoordinator, flag: str, key: str) -> None:
        super().__init__(coordinator)
        self._flag = flag
        self._attr_unique_id = f"{_hub_id(coordinator)}_{key}"
        self._attr_translation_key = key
        self._attr_device_info = _hub_device(coordinator)

    @property
    def is_on(self) -> bool | None:
        value = _prevention(self.coordinator).get(self._flag)
        return None if value is None else bool(value)


BYPASS_OPTIONS = {"Active": "active", "Bypass": "bypassed", "Isolate": "disable_tamper"}


class LocalBypassSensor(_ZoneEntity, SensorEntity):
    """Omisión del equipo (SmartDevList.BypassMode), como el sensor "Omisión" de DoLynk."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ["active", "disable_tamper", "bypassed"]
    _attr_translation_key = "bypass"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: LocalCoordinator, zone: LocalZone) -> None:
        super().__init__(coordinator, zone, "bypass", "bypass")

    def _raw(self) -> Any:
        found = self.coordinator.hub.devices.get(self.zone.address)
        return None if found is None else found[1].get("BypassMode")

    @property
    def available(self) -> bool:
        return super().available and self._raw() is not None

    @property
    def native_value(self) -> str | None:
        raw = self._raw()
        return BYPASS_OPTIONS.get(str(raw))


def _binary_candidates(coordinator: LocalCoordinator) -> Iterator[Candidate]:
    hub_id = _hub_id(coordinator)
    for zone, status in _zones_with_status(coordinator):
        for definition in BINARY_DEFS:
            if definition.applies(zone, status):
                yield f"{hub_id}_{zone.key}_{definition.key}", partial(LocalBinarySensor, coordinator, zone, definition)
    for key, getter, device_class, path in HUB_BINARIES:
        if _dev(coordinator, *path) is not None:
            yield f"{hub_id}_{key}", partial(LocalHubBinary, coordinator, key, getter, device_class)
    for flag, key in PREVENTION_FLAGS.items():
        if flag in _prevention(coordinator):
            yield f"{hub_id}_{key}", partial(LocalPreventionSensor, coordinator, flag, key)


async def async_setup_binary_sensors(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: LocalCoordinator = entry.runtime_data
    async_add_dynamic(entry, coordinator, async_add_entities, partial(_binary_candidates, coordinator))


def _sensor_candidates(coordinator: LocalCoordinator) -> Iterator[Candidate]:
    hub_id = _hub_id(coordinator)
    for zone, status in _zones_with_status(coordinator):
        if zone.is_external:
            continue
        yield f"{hub_id}_{zone.key}_model", partial(LocalModelSensor, coordinator, zone)
        for definition in SENSOR_DEFS:
            if definition.applies(zone, status):
                yield f"{hub_id}_{zone.key}_{definition.key}", partial(LocalSensor, coordinator, zone, definition)
        if "BypassMode" in (coordinator.hub.devices.get(zone.address) or (0, {}))[1]:
            yield f"{hub_id}_{zone.key}_bypass", partial(LocalBypassSensor, coordinator, zone)
    for key, group, field_name, device_class, unit, icon in HUB_SENSORS:
        if field_name in (coordinator.hub.extra.get(group) or {}):
            yield f"{hub_id}_{key}", partial(LocalHubSensor, coordinator, key, group, field_name, device_class, unit, icon)
    for key, path, device_class, unit in HUB_VALUE_SENSORS:
        if _dev(coordinator, *path) is not None:
            yield f"{hub_id}_{key}", partial(LocalHubValueSensor, coordinator, key, path, device_class, unit)
    if _dev(coordinator, "Net", "IntoNetwork") is not None:
        yield f"{hub_id}_hub_active_network", partial(LocalHubNetworkSensor, coordinator)


async def async_setup_sensors(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: LocalCoordinator = entry.runtime_data
    async_add_dynamic(entry, coordinator, async_add_entities, partial(_sensor_candidates, coordinator))
