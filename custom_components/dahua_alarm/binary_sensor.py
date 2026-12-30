"""Sensores binarios por accesorio: puerta, alarma, tamper y conexión."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from functools import partial
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .catalog import cloud_has_door
from .const import DOOR_TYPES, NO_DOOR_TYPES, NO_TAMPER_TYPES
from .coordinator import DahuaAlarmCoordinator
from .accessory import external_sensor, has_external_input, is_door_plus
from .dynamic import Candidate, async_add_dynamic
from .entity import DahuaAccessoryEntity, hub_device_info, hub_status_value
from .hub_settings import hub_fault_candidates


def _on_off(value: Any) -> bool:
    return str(value).lower() in ("on", "off")


def _int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


@dataclass(frozen=True, kw_only=True)
class DahuaBinaryDescription(BinarySensorEntityDescription):
    """Descripción de un sensor binario."""

    field_name: str
    exists_fn: Callable[[Any], bool]
    is_on_fn: Callable[[Any], bool | None]


BINARY_SENSORS: tuple[DahuaBinaryDescription, ...] = (
    DahuaBinaryDescription(
        key="door",
        translation_key="door",
        field_name="doorState",
        device_class=BinarySensorDeviceClass.DOOR,
        exists_fn=_on_off,
        # "on" = abierta.
        is_on_fn=lambda value: str(value).lower() == "on" if _on_off(value) else None,
    ),
    DahuaBinaryDescription(
        key="alarm",
        translation_key="alarm",
        field_name="alarmState",
        device_class=BinarySensorDeviceClass.SAFETY,
        exists_fn=lambda value: _int(value) is not None,
        is_on_fn=lambda value: None if _int(value) is None else _int(value) == 1,
    ),
    DahuaBinaryDescription(
        key="tamper",
        translation_key="tamper",
        field_name="tamper",
        device_class=BinarySensorDeviceClass.TAMPER,
        entity_category=EntityCategory.DIAGNOSTIC,
        exists_fn=_on_off,
        # Por confirmar con equipos reales si "on" significa tamper activado.
        is_on_fn=lambda value: str(value).lower() == "on" if _on_off(value) else None,
    ),
    DahuaBinaryDescription(
        key="online",
        translation_key="online",
        field_name="online",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        entity_category=EntityCategory.DIAGNOSTIC,
        exists_fn=lambda value: _int(value) is not None,
        # 1 = fuera de línea, 2 = en línea.
        is_on_fn=lambda value: None if _int(value) is None else _int(value) == 2,
    ),
)


# Device class of the "alarm" sensor by accessory type (getAccessoryInfo "type").
# Types not listed keep SAFETY. Only DoorMagnetism has been tested with a real device.
ALARM_DEVICE_CLASS: dict[str, BinarySensorDeviceClass] = {
    "PassiveInfrared": BinarySensorDeviceClass.MOTION,
    "PIRCam": BinarySensorDeviceClass.MOTION,
    "ActiveInfrared": BinarySensorDeviceClass.MOTION,
    "Infrared": BinarySensorDeviceClass.MOTION,
    "CurtainSensor": BinarySensorDeviceClass.MOTION,
    "DoubleMethod": BinarySensorDeviceClass.MOTION,
    "ThreeMethod": BinarySensorDeviceClass.MOTION,
    "MobileSensor": BinarySensorDeviceClass.MOTION,
    "SmokingSensor": BinarySensorDeviceClass.SMOKE,
    "FireAlarm": BinarySensorDeviceClass.SMOKE,
    "GasSensor": BinarySensorDeviceClass.GAS,
    "GasConcentration": BinarySensorDeviceClass.GAS,
    "WaterSensor": BinarySensorDeviceClass.MOISTURE,
    "LiquidLevel": BinarySensorDeviceClass.MOISTURE,
    "ShockSensor": BinarySensorDeviceClass.VIBRATION,
    "TempSensor": BinarySensorDeviceClass.HEAT,
    "Temp1500": BinarySensorDeviceClass.HEAT,
    "TempDS18B20": BinarySensorDeviceClass.HEAT,
}


def _accessory_info(coordinator: DahuaAlarmCoordinator, device_id: str, accessory_id: str) -> dict[str, Any]:
    hub = coordinator.hubs.get(device_id)
    return hub.accessories.get(accessory_id, {}) if hub is not None else {}


def _has_door_state(info: dict[str, Any], status: dict[str, Any] | None = None) -> bool:
    """True for accessories with a door contact.

    DoLynk informa doorState en todos los equipos, tengan o no contacto. En los tipos
    que no están en las listas se decide por sus otros datos (ver catalog.cloud_has_door).
    """
    kind = str(info.get("type") or "")
    if kind in DOOR_TYPES:
        return True
    if kind in NO_DOOR_TYPES:
        return False
    return is_door_plus(info) or cloud_has_door(info)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    from .const import CONF_CONNECTION, CAMERA_CONNECTIONS, CONNECTION_LOCAL, CONNECTION_SWITCH

    if entry.data.get(CONF_CONNECTION) == CONNECTION_SWITCH:
        from .netswitch_entities import async_add_switch_entities

        async_add_switch_entities(entry, async_add_entities, "binary_sensor")
        return
    if entry.data.get(CONF_CONNECTION) in CAMERA_CONNECTIONS:
        from .ipc_entities import async_add_camera_entities

        async_add_camera_entities(entry, async_add_entities, "binary_sensor")
        return
    if entry.data.get(CONF_CONNECTION) == CONNECTION_LOCAL:
        from .local.entities import async_setup_binary_sensors

        await async_setup_binary_sensors(hass, entry, async_add_entities)
        return
    coordinator: DahuaAlarmCoordinator = entry.runtime_data
    # Removes "door"/"tamper" entities of accessories that do not have them.
    missing: set[str] = set()
    for device_id, state in (coordinator.data or {}).items():
        for accessory_id, status in state.accessories.items():
            info = _accessory_info(coordinator, device_id, accessory_id)
            if info and not _has_door_state(info, status):
                missing.add(f"{device_id}_{accessory_id}_door")
            if str(info.get("type") or "") in NO_TAMPER_TYPES:
                missing.add(f"{device_id}_{accessory_id}_tamper")
    registry = er.async_get(hass)
    for item in er.async_entries_for_config_entry(registry, entry.entry_id):
        if item.domain == "binary_sensor" and item.unique_id in missing:
            registry.async_remove(item.entity_id)
    async_add_dynamic(entry, coordinator, async_add_entities, partial(_candidates, coordinator))


def _candidates(coordinator: DahuaAlarmCoordinator) -> Iterator[Candidate]:
    """Sensores que corresponden a lo que informan hoy las centrales."""
    for device_id, state in (coordinator.data or {}).items():
        for accessory_id, status in state.accessories.items():
            info = _accessory_info(coordinator, device_id, accessory_id)
            for description in BINARY_SENSORS:
                if description.key == "door" and not _has_door_state(info, status):
                    continue
                # Equipos sin tamper físico (botón de pánico): la API informa "off" igual.
                if description.key == "tamper" and str(info.get("type") or "") in NO_TAMPER_TYPES:
                    continue
                if description.exists_fn(status.get(description.field_name)):
                    yield (
                        f"{device_id}_{accessory_id}_{description.key}",
                        partial(DahuaBinarySensor, coordinator, device_id, accessory_id, description),
                    )
    for device_id, hub in coordinator.hubs.items():
        for accessory_id, info in hub.accessories.items():
            if has_external_input(info):
                base = f"{device_id}_{accessory_id}_external"
                yield f"{base}_input", partial(DahuaExternalInputSensor, coordinator, device_id, accessory_id)
                yield f"{base}_online", partial(DahuaExternalOnlineSensor, coordinator, device_id, accessory_id)
        for item in HUB_BINARY:
            yield f"{device_id}_{item[0]}", partial(DahuaHubBinarySensor, coordinator, device_id, *item)
    yield from hub_fault_candidates(coordinator)


class DahuaBinarySensor(DahuaAccessoryEntity, BinarySensorEntity):
    """Sensor binario de un accesorio."""

    entity_description: DahuaBinaryDescription

    def __init__(
        self,
        coordinator: DahuaAlarmCoordinator,
        device_id: str,
        accessory_id: str,
        description: DahuaBinaryDescription,
    ) -> None:
        super().__init__(coordinator, device_id, accessory_id, description.key)
        self.entity_description = description
        if description.key == "alarm" and self._alarm_kind() in ALARM_DEVICE_CLASS:
            # PIR, humo, agua...: nombre según la clase (Movimiento, Humo...), no "Alarma".
            self._attr_translation_key = None

    @property
    def device_class(self) -> BinarySensorDeviceClass | None:
        if self.entity_description.key == "alarm":
            return ALARM_DEVICE_CLASS.get(self._alarm_kind(), self.entity_description.device_class)
        return self.entity_description.device_class

    def _alarm_kind(self) -> str:
        """Tipo para la clase del sensor de alarma.

        Un detector de puerta (p. ej. el Plus, informado como ShockSensor) sigue
        siendo "Alarma", no "Vibración".
        """
        if _has_door_state(self.info, self._status):
            return ""
        return str(self.info.get("type") or "")

    @property
    def is_on(self) -> bool | None:
        status = self._status or {}
        value = self.entity_description.is_on_fn(
            status.get(self.entity_description.field_name)
        )
        if self.entity_description.key == "alarm" and self.coordinator.is_event_alarm(
            self._device_id, self._accessory_id
        ):
            # El estado de la API no siempre refleja un disparo: se usa el mensaje.
            return True
        return value


# (clave, nombre, campo del estado de la central, función is_on, clase, activa por defecto)
HUB_BINARY: tuple[
    tuple[str, str, tuple[str, ...], Callable[[Any], bool], BinarySensorDeviceClass | None, bool],
    ...,
] = (
    ("hub_ethernet", "Ethernet", ("net", "networkState"), lambda v: v == "Connect",
     BinarySensorDeviceClass.CONNECTIVITY, True),
    ("hub_wifi", "Wi-Fi", ("net", "wirelessNetworkState"), lambda v: v == "Connect",
     BinarySensorDeviceClass.CONNECTIVITY, True),
    ("hub_gsm", "GSM", ("net", "mobileNetworkState"), lambda v: v == "Connect",
     BinarySensorDeviceClass.CONNECTIVITY, True),
    ("hub_external_power", "External power", ("power", "powerType"), lambda v: v in (0, 2),
     BinarySensorDeviceClass.POWER, True),
    # simInfos trae una entrada por slot; "exist" = tarjeta en el slot.
    ("hub_sim", "SIM", ("net", "simInfos"),
     lambda v: any(isinstance(x, dict) and x.get("positionStatus") == "exist" for x in v or []),
     None, True),
    # basic.tamper: 0 = sin alarma, 1 = alarma de manipulación de la central.
    ("hub_tamper", "Tamper", ("basic", "tamper"), lambda v: v == 1,
     BinarySensorDeviceClass.TAMPER, True),
)


class DahuaHubBinarySensor(CoordinatorEntity[DahuaAlarmCoordinator], BinarySensorEntity):
    """Sensor binario de la central, no de un accesorio."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self,
        coordinator: DahuaAlarmCoordinator,
        device_id: str,
        key: str,
        name: str,
        path: tuple[str, ...],
        is_on_fn: Callable[[Any], bool],
        device_class: BinarySensorDeviceClass | None,
        enabled: bool,
    ) -> None:
        super().__init__(coordinator)
        self._device_id = device_id
        self._path = path
        self._is_on_fn = is_on_fn
        self._attr_unique_id = f"{device_id}_{key}"
        # Nombre (y, en algunos, textos de estado) traducidos según el idioma de HA.
        self._attr_translation_key = key
        self._attr_device_class = device_class
        self._attr_entity_registry_enabled_default = enabled
        self._attr_device_info = hub_device_info(coordinator, device_id)

    @property
    def is_on(self) -> bool | None:
        value = hub_status_value(self.coordinator, self._device_id, self._path)
        if value is None:
            return None
        return self._is_on_fn(value)

    @property
    def available(self) -> bool:
        return super().available and (
            hub_status_value(self.coordinator, self._device_id, self._path) is not None
        )


# Clase del sensor de la entrada cableada según su tipo de alarma.
EXTERNAL_DEVICE_CLASS = {
    "Intrusion": BinarySensorDeviceClass.OPENING,
    "Fire": BinarySensorDeviceClass.SMOKE,
    "Gas": BinarySensorDeviceClass.GAS,
    "WaterLeakage": BinarySensorDeviceClass.MOISTURE,
    "Medical": BinarySensorDeviceClass.SAFETY,
    "Panic": BinarySensorDeviceClass.SAFETY,
}


class DahuaExternalInputSensor(DahuaAccessoryEntity, BinarySensorEntity):
    """Entrada cableada de un accesorio (por ejemplo, un magnético cableado)."""

    _attr_name = None

    def __init__(self, coordinator, device_id, accessory_id) -> None:
        super().__init__(coordinator, device_id, accessory_id, "external_input", external=True)

    @property
    def translation_key(self) -> str | None:
        # Entrada usada como tamper: muestra Cerrado/Abierto, igual que el resto de los tamper.
        sensor = external_sensor(self.info) or {}
        return "external_tamper" if sensor.get("inputType") == "Tamper" else None

    @property
    def device_class(self) -> BinarySensorDeviceClass | None:
        sensor = external_sensor(self.info) or {}
        if sensor.get("inputType") == "Tamper":
            return BinarySensorDeviceClass.TAMPER
        return EXTERNAL_DEVICE_CLASS.get(sensor.get("alarmType"), BinarySensorDeviceClass.OPENING)

    @property
    def is_on(self) -> bool | None:
        if is_door_plus(self.info):
            # El Plus informa la entrada en getAccessoryInfo (externalSensors[].status);
            # externalAlarm de getAccessoryStatus queda siempre en 0 (visto 20/12/2026).
            value = _int((external_sensor(self.info) or {}).get("status"))
        else:
            value = _int((self._status or {}).get("externalAlarm"))
        return None if value is None else value == 1

    @property
    def available(self) -> bool:
        return super().available and has_external_input(self.info)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        sensor = external_sensor(self.info) or {}
        return {
            "wiring_type": sensor.get("type"),
            "input_type": sensor.get("inputType"),
            "alarm_type": sensor.get("alarmType"),
        }


class DahuaExternalOnlineSensor(DahuaAccessoryEntity, BinarySensorEntity):
    """"En línea" de la entrada cableada (es la del equipo dueño), igual que en la conexión local."""

    _attr_translation_key = "online"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator, device_id, accessory_id) -> None:
        super().__init__(coordinator, device_id, accessory_id, "external_online", external=True)

    @property
    def is_on(self) -> bool | None:
        value = _int((self._status or {}).get("online"))
        return None if value is None else value == 2

    @property
    def available(self) -> bool:
        return super().available and has_external_input(self.info)
