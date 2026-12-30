"""Entidades propias del grabador y de sus canales (el resto son las de cualquier cámara).

Copyright Guillermo Scarantino. Licencia Apache 2.0.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.components.switch import SwitchEntity
from homeassistant.components.text import TextEntity
from homeassistant.const import PERCENTAGE, STATE_ON, EntityCategory, UnitOfInformation
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.restore_state import RestoreEntity

from .const import DOMAIN
from .ipc_entities import CameraBase
from .local.dhip import LocalError
from .recorder import TITLE_LENGTH, ChannelCoordinator, RecorderCoordinator
from .texts import config_error

# Lo que queda activo en un canal cuando la misma cámara ya está agregada directa.
ONLY_IF_MISSING = ("_detect_line", "_detect_region", "_rule_")
# Un XVR ofrece mover cualquier cámara analógica: es del protocolo, no de la cámara.
MOVES = ("_ptz_up", "_ptz_down", "_ptz_left", "_ptz_right", "_ptz_reset", "_save_preset", "_preset")
ALWAYS = ("_online", "_nvr_recording", "_nvr_record_mode", "_nvr_camera", "_nvr_name")


@dataclass(frozen=True)
class InfoType:
    key: str
    unit: str | None = None
    device_class: SensorDeviceClass | None = None
    options: tuple[str, ...] = ()
    measured: bool = True


INFO = (
    InfoType("disk", device_class=SensorDeviceClass.ENUM, options=("normal", "empty", "abnormal"), measured=False),
    InfoType("disk_used", PERCENTAGE),
    InfoType("disk_total", UnitOfInformation.TERABYTES, SensorDeviceClass.DATA_SIZE, measured=False),
    InfoType("cpu", PERCENTAGE),
    InfoType("memory", PERCENTAGE),
    InfoType("connected"),
    InfoType("recording"),
    InfoType("oldest", device_class=SensorDeviceClass.TIMESTAMP, measured=False),
)


class RecorderSensor(CameraBase, SensorEntity):
    """Disco, procesador, memoria y resumen de los canales."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: RecorderCoordinator, kind: InfoType) -> None:
        super().__init__(coordinator, f"nvr_{kind.key}")
        self._kind = kind
        self._attr_native_unit_of_measurement = kind.unit
        self._attr_device_class = kind.device_class
        if kind.options:
            self._attr_options = list(kind.options)
        if kind.measured:
            self._attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self) -> Any:
        return self.coordinator.info.get(self._kind.key)


class ChannelRecording(CameraBase, BinarySensorEntity):
    """El grabador está grabando esta cámara."""

    _attr_device_class = BinarySensorDeviceClass.RUNNING

    def __init__(self, coordinator: ChannelCoordinator) -> None:
        super().__init__(coordinator, "nvr_recording")

    @property
    def available(self) -> bool:
        return self.coordinator.last_update_success and self.coordinator.recording is not None

    @property
    def is_on(self) -> bool | None:
        return self.coordinator.recording


class ChannelModel(CameraBase, SensorEntity):
    """Qué cámara hay en el canal. Un dispositivo hijo no puede mostrar su propio modelo."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: ChannelCoordinator) -> None:
        super().__init__(coordinator, "nvr_camera")

    @property
    def native_value(self) -> str | None:
        return self.coordinator.data.details.get("deviceModel")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        details = self.coordinator.data.details
        return {"serial_number": details.get("serial"), "firmware": details.get("deviceVersion")}


class ChannelName(CameraBase, TextEntity):
    """Nombre del canal: es el que guarda y muestra el grabador."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_native_max = TITLE_LENGTH

    def __init__(self, coordinator: ChannelCoordinator) -> None:
        super().__init__(coordinator, "nvr_name")

    @property
    def native_value(self) -> str | None:
        return self.coordinator.recorder.titles.get(self.coordinator.channel)

    async def async_set_value(self, value: str) -> None:
        await self.coordinator.async_rename(value.strip())


class ClockSwitch(CameraBase, SwitchEntity, RestoreEntity):
    """Mantener el grabador en hora con Home Assistant. Lo hace la integración: el equipo no lo guarda."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: RecorderCoordinator) -> None:
        super().__init__(coordinator, "nvr_sync_clock")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        self.coordinator.sync_clock = last is not None and last.state == STATE_ON

    @property
    def available(self) -> bool:
        return True  # si no, al apagar Home Assistant sin conexión se perdería la elección

    @property
    def is_on(self) -> bool:
        return self.coordinator.sync_clock

    async def async_turn_on(self, **kwargs: Any) -> None:
        try:
            await self.coordinator.async_set_clock()
        except (LocalError, TimeoutError, OSError) as err:
            raise config_error(self.hass, err) from err
        self.coordinator.sync_clock = True
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        self.coordinator.sync_clock = False
        self.async_write_ha_state()


def extra_entities(coordinator: Any, platform: str) -> list[Entity]:
    data = coordinator.data
    if isinstance(coordinator, RecorderCoordinator) and platform == "sensor":
        return [RecorderSensor(coordinator, kind) for kind in INFO if data.supports(f"info_{kind.key}")]
    if isinstance(coordinator, RecorderCoordinator) and platform == "switch":
        return [ClockSwitch(coordinator)]
    if isinstance(coordinator, ChannelCoordinator) and platform == "binary_sensor":
        return [ChannelRecording(coordinator)]
    if isinstance(coordinator, ChannelCoordinator) and platform == "sensor":
        # Una cámara analógica no informa qué modelo es.
        return [] if coordinator.analog else [ChannelModel(coordinator)]
    if isinstance(coordinator, ChannelCoordinator) and platform == "text":
        return [ChannelName(coordinator)]
    return []


def quiet(coordinator: ChannelCoordinator, entity: Entity) -> Entity:
    """La misma cámara ya está directa: acá lo que ella ya tiene queda, pero deshabilitado."""
    if coordinator.analog and str(entity.unique_id).endswith(MOVES):
        entity._attr_entity_registry_enabled_default = False
        return entity
    if not coordinator.direct or str(entity.unique_id).endswith(ALWAYS):
        return entity
    key = str(entity.unique_id).removeprefix(coordinator.uid)
    if key.startswith(ONLY_IF_MISSING):
        # Cruce de línea, intrusión y reglas: muchas cámaras no las tienen y el grabador sí.
        registry = er.async_get(coordinator.hass)
        other = f"local_{coordinator.serial}{key}"
        if not any(registry.async_get_entity_id(kind, DOMAIN, other) for kind in ("binary_sensor", "switch")):
            return entity
    entity._attr_entity_registry_enabled_default = False
    return entity
