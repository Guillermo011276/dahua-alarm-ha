"""Configuración de cada equipo por conexión local (interruptores, listas y números).

Copyright Guillermo Scarantino. Licencia Apache 2.0.

Los ajustes salen de dos tablas de configuración de la central:
- "SmartDevList" (fila del equipo, por dirección de radio): LED, potencia,
  sensibilidad, timbre, entrada auxiliar, alarma por temperatura, SOS, modo del
  llavero, volumen y duración de la sirena...
- "Alarm" (fila de la zona): sirena al disparar, grabación, zona 24 h, modos de
  armado en los que actúa, demoras de entrada y salida.

Usan las mismas claves de traducción que las entidades de DoLynk, así los nombres
y las opciones salen iguales en español y en inglés. Cada ajuste se crea solo si
el equipo informa el campo (y, si corresponde, su capacidad en "Caps").

Escritura: los ajustes del equipo se mandan con LowRateWPAN.setAccessoryParam; los de la
zona y los de la central, con configManager.setConfig. Siempre se relee para confirmar.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
import logging
from typing import Any

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.components.select import SelectEntity
from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .. import catalog as cat
from ..texts import config_error
from .coordinator import LocalCoordinator, LocalHub, LocalZone
from .dhip import LocalError
from .entities import _hub_device, _hub_id, _zone_device

_LOGGER = logging.getLogger(__name__)

DEV = "SmartDevList"
ZONE = "Alarm"

LEVELS = {1: "low", 2: "medium", 3: "high"}


def _get(row: dict[str, Any], path: tuple[Any, ...]) -> Any:
    value: Any = row
    for part in path:
        if isinstance(part, int):
            if not isinstance(value, list) or len(value) <= part:
                return None
            value = value[part]
        else:
            if not isinstance(value, dict) or part not in value:
                return None
            value = value[part]
    return value


def _same(saved: Any, wanted: Any) -> bool:
    """La central puede devolver las listas en otro orden: es el mismo valor."""
    if isinstance(saved, list) and isinstance(wanted, list):
        return sorted(map(str, saved)) == sorted(map(str, wanted))
    return saved == wanted


def _set(row: dict[str, Any], path: tuple[Any, ...], value: Any) -> None:
    target: Any = row
    for part in path[:-1]:
        target = target[part]
    old = target.get(path[-1]) if isinstance(target, dict) else None
    # Se respeta el tipo que usa la central (1/0 o true/false).
    if isinstance(value, bool) and isinstance(old, int) and not isinstance(old, bool):
        value = int(value)
    target[path[-1]] = value


@dataclass(frozen=True, kw_only=True)
class Setting:
    key: str  # misma clave de traducción que en DoLynk
    table: str  # DEV o ZONE
    aux: bool = False  # va en el dispositivo de la entrada cableada (si el equipo tiene una)
    path: tuple[Any, ...]
    trait: str | None = None  # rasgo del equipo al que pertenece (catalog.py); None = cualquiera
    applies: Callable[[LocalZone, dict[str, Any]], bool] = lambda zone, dev: True  # condición del momento
    cap: tuple[str, ...] | None = None  # capacidad en Caps que tiene que estar en true
    category: EntityCategory | None = EntityCategory.CONFIG


@dataclass(frozen=True, kw_only=True)
class SwitchSetting(Setting):
    to_bool: Callable[[Any], bool | None] = lambda raw: None if raw is None else bool(raw)
    from_bool: Callable[[bool, Any], Any] = lambda on, old: on


@dataclass(frozen=True, kw_only=True)
class SelectSetting(Setting):
    options: dict[Any, str] = field(default_factory=dict)  # valor de la central -> opción


@dataclass(frozen=True, kw_only=True)
class NumberSetting(Setting):
    min_value: float
    max_value: float
    step: float = 1
    unit: str | None = UnitOfTime.SECONDS


def _keypad_lock_on(zone: LocalZone, dev: dict[str, Any]) -> bool:
    return bool(_get(dev, ("LockInfo", "LockLoginEnable")))


# Áreas cuya sirena suena: -1 = todas, -2 = ninguna.
_SIREN_AREAS: dict[str, Any] = {
    "to_bool": lambda raw: any(area != -2 for area in raw) if isinstance(raw, list) else None,
    # Si ya suena en algunas áreas, prenderla no las cambia por "todas".
    "from_bool": lambda on, old: [-2] if not on
    else old if isinstance(old, list) and any(area != -2 for area in old) else [-1],
}


def _keypad_buttons() -> list[Any]:
    """Botones de incendio, emergencia y médico del teclado: activo y su sirena."""
    result = []
    for index, (kind, key) in enumerate((("Fire", "fire"), ("Emergency", "emergency"), ("Medical", "medical"))):
        def applies(zone: LocalZone, dev: dict[str, Any], i: int = index, k: str = kind) -> bool:
            return _get(dev, ("Button", i, "Type")) == k

        result.append(SwitchSetting(key=f"keypad_button_{key}", table=DEV, path=("Button", index, "Enable"),
                                    trait=cat.KEYPAD, applies=applies))
        result.append(SwitchSetting(key=f"keypad_button_{key}_siren", table=DEV,
                                    path=("Button", index, "SirenLinkage"), trait=cat.KEYPAD, applies=applies,
                                    **_SIREN_AREAS))
    return result


def _panic_first(zone: LocalZone, dev: dict[str, Any]) -> bool:
    return _get(dev, ("Button", 0, "Type")) == "Panic"


def _aux_on(zone: LocalZone, dev: dict[str, Any]) -> bool:
    """Entrada cableada activa. El Plus deja ExtAlarmEnable en false: vale el Enable de la entrada."""
    return bool(_get(dev, ("ExternalSensor", 0, "Enable")) if cat.DOOR_SENSOR in zone.traits else dev.get("ExtAlarmEnable"))


def _aux_is(field: str, value: str) -> Callable[[LocalZone, dict[str, Any]], bool]:
    """Entrada cableada activa y en ese modo (llave, pulso)."""
    return lambda zone, dev: _aux_on(zone, dev) and _get(dev, ("ExternalSensor", 0, field)) == value


def _photo_path(name: str) -> Callable[[LocalZone, dict[str, Any]], bool]:
    """Cámara con PIR que manda las fotos por esa vía (cambia las resoluciones posibles)."""
    return lambda zone, dev: str(_get(dev, ("ImageInfo", "TransmissionPath")) or "Wifi") == name


def _arm_modes(zone: LocalZone, dev: dict[str, Any]) -> bool:
    return not (dev.get("_InternalInfo_") or {}).get("NotSupportAtHomeConfig")


def _profile(name: str) -> dict[str, Any]:
    def to_bool(raw: Any) -> bool | None:
        return None if not isinstance(raw, list) else name in raw

    def from_bool(on: bool, old: Any) -> list[str]:
        items = [p for p in (old or []) if p != name]
        return items + [name] if on else items

    return {"to_bool": to_bool, "from_bool": from_bool}


SWITCHES: tuple[SwitchSetting, ...] = (
    SwitchSetting(key="led", table=DEV, path=("LedEnable",)),
    SwitchSetting(key="chime", table=DEV, path=("Chime",), cap=("SupportChime",)),
    SwitchSetting(key="external_input", table=DEV, path=("ExtAlarmEnable",), trait=cat.INPUT,
                  applies=lambda z, d: cat.DOOR_SENSOR not in z.traits),
    # Magnético Plus.
    SwitchSetting(key="external_input_plus", table=DEV, path=("ExternalSensor", 0, "Enable"), trait=cat.DOOR_SENSOR),
    SwitchSetting(key="door_sensor", table=DEV, path=("DoorSensor", "Enable"), trait=cat.DOOR_SENSOR),
    SwitchSetting(key="shock_sensor", table=DEV, path=("ShockSensor", "Enable"), trait=cat.SHOCK),
    SwitchSetting(key="shock_ignore_simple", table=DEV, path=("ShockSensor", "IgnoreSimpleImpact"),
                  trait=cat.SHOCK),
    SwitchSetting(key="shock_siren", table=DEV, path=("ShockSensor", "SirenLinkage"), trait=cat.SHOCK,
                  **_SIREN_AREAS),
    SwitchSetting(key="tilt_sensor", table=DEV, path=("TiltSensor", "Enable"), trait=cat.TILT),
    SwitchSetting(key="tilt_siren", table=DEV, path=("TiltSensor", "SirenLinkage"), trait=cat.TILT,
                  **_SIREN_AREAS),
    # Teclado.
    SwitchSetting(key="keypad_beep", table=DEV, path=("BeepIndication",), trait=cat.KEYPAD),
    SwitchSetting(key="keypad_arm_without_code", table=DEV, path=("ArmingWithoutPassword",), trait=cat.KEYPAD),
    SwitchSetting(key="keypad_card_reader", table=DEV, path=("CardReader", "Enable"), trait=cat.KEYPAD),
    SwitchSetting(key="keypad_lock", table=DEV, path=("LockInfo", "LockLoginEnable"), trait=cat.KEYPAD),
    *_keypad_buttons(),
    SwitchSetting(key="over_temperature_alarm", table=DEV, path=("OverTemperatureAlarm", "Enable"),
                  cap=("SupportOverTemperatureAlarm",)),
    SwitchSetting(key="sos", table=DEV, path=("SOSEnable",), trait=cat.KEYFOB),
    SwitchSetting(key="siren_alarm_led", table=DEV, path=("AlarmLedIndication",), trait=cat.SIREN),
    SwitchSetting(key="siren_exp_power_check", table=DEV, path=("ExPowerCheck",), trait=cat.SIREN),
    # Sirena con intercomunicador (no informa SupportChime, pero tiene timbre).
    SwitchSetting(key="chime", table=DEV, path=("Chime",), trait=cat.INTERCOM,
                  applies=lambda z, d: not _caps_ok(d, ("SupportChime",))),
    SwitchSetting(key="siren_beep", table=DEV, path=("BeepIndication",), trait=cat.INTERCOM),
    # Los dos sonidos por separado: solo en local.
    SwitchSetting(key="siren_beep_arming", table=DEV, path=("SetArmModeIndication", "Enable"),
                  cap=("SupportSeparateBeepIndication",), trait=cat.INTERCOM),
    SwitchSetting(key="siren_beep_delay", table=DEV, path=("EntryExitDelayIndication", "Enable"),
                  cap=("SupportSeparateBeepIndication",), trait=cat.INTERCOM),
    SwitchSetting(key="siren_arm_led", table=DEV, path=("LedIndication",), trait=cat.INTERCOM),
    SwitchSetting(key="siren_talkback", table=DEV, path=("TalkbackInfo", "Enable"), cap=("SupportTalkback",)),
    SwitchSetting(key="siren_panic", table=DEV, path=("Button", 0, "Enable"), trait=cat.INTERCOM, applies=_panic_first),
    SwitchSetting(key="siren_panic_siren", table=DEV, path=("Button", 0, "SirenLinkage"),
                  trait=cat.INTERCOM, applies=_panic_first, **_SIREN_AREAS),
    SwitchSetting(key="siren_panic_record", table=DEV, path=("Button", 0, "RecordEnable"),
                  trait=cat.INTERCOM, applies=_panic_first),
    SwitchSetting(key="siren_linkage", table=ZONE, path=("EventHandler", "AlarmBellEnable"), trait=cat.ZONE),
    SwitchSetting(key="record", table=ZONE, path=("EventHandler", "RecordEnable"), trait=cat.ZONE),
    SwitchSetting(
        key="zone_24h", table=ZONE, path=("DefenceAreaType",), trait=cat.ZONE,
        to_bool=lambda raw: None if raw is None else raw == "Fullday",
        from_bool=lambda on, old: "Fullday" if on else "Intime",
    ),
    SwitchSetting(key="home_mode", table=ZONE, path=("ArmProfiles",), trait=cat.ZONE, applies=_arm_modes, **_profile("AtHome")),
    # Demora de la zona (en DoLynk: "Retardo en modo En casa").
    SwitchSetting(key="home_mode_delay", table=ZONE, path=("DelayEnable",), trait=cat.ZONE, applies=_arm_modes),
    SwitchSetting(key="away_mode", table=ZONE, path=("ArmProfiles",), trait=cat.ZONE, applies=_arm_modes, **_profile("Outdoor")),
)

SELECTS: tuple[SelectSetting, ...] = (
    SelectSetting(key="accessory_state", table=DEV, path=("State",),
                  options={0: "enabled", 1: "tamper_disabled", 2: "disabled"}),
    SelectSetting(key="transmit_power", table=DEV, path=("RSSI",), options={0: "auto", 1: "low", 3: "high"}),
    SelectSetting(key="sensitivity", table=DEV, path=("Sensitivity",), options={1: "low", 2: "medium", 3: "high"},
                  trait=cat.SENSITIVITY),
    SelectSetting(key="operation_mode", table=DEV, path=("OperationMode",),
                  options={"SOS": "sos", "Control": "control"}, trait=cat.KEYFOB),
    SelectSetting(key="siren_volume", table=DEV, path=("Volume",),
                  options={0: "off", 1: "low", 2: "medium", 3: "high"}, trait=cat.SIREN),
    SelectSetting(key="siren_beep_volume", table=DEV, path=("BeepVolume",),
                  options={1: "low", 2: "medium", 3: "high"}, trait=cat.INTERCOM),
    # Magnético Plus y teclado (mismas opciones que en DoLynk).
    SelectSetting(key="shock_sensitivity", table=DEV, path=("ShockSensor", "Sensitivity"), options=LEVELS,
                  trait=cat.SHOCK),
    SelectSetting(key="tilt_delay", table=DEV, path=("TiltSensor", "TiltAlarmDelay"),
                  options={v: str(v) for v in (1, 2, 3, 5, 10, 15, 20, 30, 45, 60)}, trait=cat.TILT),
    SelectSetting(key="tilt_angle", table=DEV, path=("TiltSensor", "TiltAngle"),
                  options={v: str(v) for v in (5, 10, 15, 20, 25)}, trait=cat.TILT),
    SelectSetting(key="keypad_backlight", table=DEV, path=("LedBrightnessLevel",), options={0: "off", **LEVELS},
                  trait=cat.KEYPAD),
    SelectSetting(key="keypad_volume", table=DEV, path=("Volume",), options={0: "off", **LEVELS}, trait=cat.KEYPAD),
    SelectSetting(key="keypad_lock_time", table=DEV, path=("LockInfo", "LoginFailLockTime"),
                  options={m * 60: str(m) for m in (3, 5, 10, 20, 30, 60, 90, 180)}, trait=cat.KEYPAD, applies=_keypad_lock_on),
    # Botón de pánico (mismas opciones que en DoLynk).
    SelectSetting(key="panic_operation_mode", table=DEV, path=("OperationMode",),
                  options={"Panic": "panic", "Control": "control", "MuteFireAlarm": "mute_fire_alarm"},
                  trait=cat.PANIC),
    SelectSetting(key="panic_alarm_type", table=DEV, path=("AlarmType",),
                  options={"Intrusion": "intrusion", "Fire": "fire", "Medical": "medical", "Panic": "panic",
                           "Gas": "gas"},
                  trait=cat.PANIC, applies=lambda z, d: d.get("OperationMode") == "Panic"),
    SelectSetting(key="panic_led_brightness", table=DEV, path=("LedBrightnessLevel",),
                  options={0: "off", 1: "low", 3: "high"}, trait=cat.PANIC),
    SelectSetting(key="panic_anti_mispress", table=DEV, path=("AntiMispress",),
                  options={1: "off", 2: "long_press", 3: "double_press"}, trait=cat.PANIC),
    # Cámara con PIR (mismas opciones que en DoLynk).
    SelectSetting(key="pircam_resolution", table=DEV, path=("ImageInfo", "ResolutionName"),
                  options={r: r for r in ("1600x1200", "1280x960", "640x480", "320x240")},
                  trait=cat.CAMERA, applies=_photo_path("Wifi")),
    SelectSetting(key="pircam_resolution", table=DEV, path=("ImageInfo", "ResolutionName"),
                  options={r: r for r in ("640x480", "320x240", "160x120")},
                  trait=cat.CAMERA, applies=_photo_path("Sub-1G")),
    SelectSetting(key="pircam_transmission_path", table=DEV, path=("ImageInfo", "TransmissionPath"),
                  options={"Wifi": "wifi", "Sub-1G": "sub_1g"}, cap=("SupportTransmissionPath",),
                  trait=cat.CAMERA),
    SelectSetting(key="pircam_airfly_mode", table=DEV, path=("AirflyMode",),
                  options={"ClassA": "class_a", "ClassB": "class_b"}, cap=("SupportAirflyMode",),
                  trait=cat.CAMERA),
    SelectSetting(key="pircam_trigger_interval", table=DEV, path=("TriggerAlarmInterval",),
                  options={10: "10", 30: "30", 60: "60", 120: "120"}, trait=cat.CAMERA),
    SelectSetting(key="wiring_type", table=DEV, path=("ExternalSensor", 0, "Type"),
                  options={"NC": "nc", "NO": "no", "PULSE": "pulse"}, aux=True,
                  applies=_aux_on),
    SelectSetting(key="input_type", table=DEV, path=("ExternalSensor", 0, "InputType"),
                  options={"Sensor": "sensor", "Tamper": "tamper", "Keyswitch": "keyswitch"}, aux=True,
                  applies=_aux_on),
    SelectSetting(key="alarm_type", table=DEV, path=("ExternalSensor", 0, "AlarmType"),
                  options={"Intrusion": "intrusion", "Fire": "fire", "Medical": "medical", "Panic": "panic",
                           "Gas": "gas", "WaterLeakage": "water_leakage"}, aux=True,
                  applies=_aux_on),
    # Entrada cableada como llave.
    SelectSetting(key="keyswitch_mode", table=DEV, path=("ExternalSensor", 0, "KeyswitchInfo", "ControlMode"),
                  options={"ByOpenTimes": "open_times", "ByKeyswitchStatus": "keyswitch_status"}, aux=True,
                  applies=_aux_is("InputType", "Keyswitch")),
    SelectSetting(key="keyswitch_action", table=DEV, path=("ExternalSensor", 0, "KeyswitchInfo", "ControlType"),
                  options={0: "arm_disarm", 1: "home_disarm", 2: "arm", 3: "home", 4: "disarm"}, aux=True,
                  applies=_aux_is("InputType", "Keyswitch")),
)

NUMBERS: tuple[NumberSetting, ...] = (
    NumberSetting(key="keypad_lock_times", table=DEV, path=("LockInfo", "LockLoginTimes"), min_value=3, max_value=10,
                  unit=None, trait=cat.KEYPAD, applies=_keypad_lock_on),
    # Demoras de la zona: EnableDelay al armar (salida), DisableDelay al entrar (entrada).
    NumberSetting(key="entry_delay", table=ZONE, path=("DisableDelay",), min_value=0, max_value=120,
                  trait=cat.ZONE),
    NumberSetting(key="exit_delay", table=ZONE, path=("EnableDelay",), min_value=0, max_value=120,
                  trait=cat.ZONE),
    NumberSetting(key="siren_alarm_duration", table=DEV, path=("Duration",), min_value=1, max_value=3600,
                  trait=cat.SIREN, applies=lambda z, d: cat.INTERCOM not in z.traits),
    NumberSetting(key="siren_alarm_duration", table=DEV, path=("Duration",), min_value=5, max_value=180,
                  trait=cat.INTERCOM),
    NumberSetting(key="pircam_snapshot_number", table=DEV, path=("ImageInfo", "SnapshotNumber"),
                  min_value=0, max_value=20, unit=None, trait=cat.CAMERA),
    NumberSetting(key="pircam_snapshot_times", table=DEV, path=("ImageInfo", "SnapshotTimes"),
                  min_value=0, max_value=10, unit=None, trait=cat.CAMERA),
    NumberSetting(key="pircam_manual_snapshots", table=DEV, path=("ManualSnapshotNumber",),
                  min_value=1, max_value=20, unit=None, trait=cat.CAMERA),
    # Entrada cableada por pulsos.
    NumberSetting(key="pulse_period", table=DEV, path=("ExternalSensor", 0, "PulseInfo", "Period"),
                  min_value=1, max_value=255, aux=True, applies=_aux_is("Type", "PULSE")),
    NumberSetting(key="pulse_times", table=DEV, path=("ExternalSensor", 0, "PulseInfo", "Times"),
                  min_value=1, max_value=255, unit=None, aux=True, applies=_aux_is("Type", "PULSE")),
    NumberSetting(key="pulse_sensitivity", table=DEV, path=("ExternalSensor", 0, "PulseInfo", "Sensitivity"),
                  min_value=1, max_value=10000, unit=UnitOfTime.MILLISECONDS, aux=True,
                  applies=_aux_is("Type", "PULSE")),
)

# La central rechaza cambiarlos por la red local: se muestran, no se editan (van desde DMSS).
LIMITS: tuple[NumberSetting, ...] = (
    NumberSetting(key="over_temperature_upper", table=DEV, path=("OverTemperatureAlarm", "UpperLimit"),
                  min_value=-10, max_value=55, unit="°C", cap=("SupportOverTemperatureAlarm",)),
    NumberSetting(key="over_temperature_lower", table=DEV, path=("OverTemperatureAlarm", "LowerLimit"),
                  min_value=-10, max_value=55, unit="°C", cap=("SupportOverTemperatureAlarm",)),
)


def _aux_zone(coordinator: LocalCoordinator, zone: LocalZone) -> LocalZone | None:
    """Zona de la entrada cableada de este equipo, si la tiene."""
    for other in coordinator.hub.zones.values():
        if other.is_external and other.address == zone.address:
            return other
    return None


class _SettingEntity(CoordinatorEntity[LocalCoordinator]):
    _attr_has_entity_name = True

    def __init__(self, coordinator: LocalCoordinator, zone: LocalZone, setting: Setting) -> None:
        super().__init__(coordinator)
        self.zone = zone
        self.setting = setting
        self._attr_unique_id = f"{_hub_id(coordinator)}_{zone.key}_{setting.key}"
        self._attr_translation_key = setting.key
        self._attr_entity_category = setting.category
        aux_zone = _aux_zone(coordinator, zone) if setting.aux else None
        self._attr_device_info = _zone_device(coordinator, aux_zone or zone)

    def _row(self) -> tuple[int, dict[str, Any]] | None:
        hub = self.coordinator.hub
        if hub is None:
            return None
        if self.setting.table == DEV:
            return hub.devices.get(self.zone.address)
        row = hub.zone_rows.get(self.zone.index)
        return None if row is None else (self.zone.index, row)

    @property
    def raw(self) -> Any:
        found = self._row()
        return None if found is None else _get(found[1], self.setting.path)

    @property
    def available(self) -> bool:
        return super().available and self.raw is not None

    async def _async_write(self, convert: Callable[[Any], Any]) -> None:
        found = self._row()
        if found is None:
            raise config_error(self.hass, "la central no informó este ajuste")
        index, _row = found
        path = self.setting.path

        def mutate(row: dict[str, Any]) -> None:
            _set(row, path, convert(_get(row, path)))

        def applied(row: dict[str, Any]) -> bool:
            return _same(_get(row, path), convert(_get(row, path)))

        try:
            if self.setting.table == DEV:
                saved = await self.coordinator.async_write_device(self.zone.address, path[0], mutate, applied)
            else:
                saved = await self.coordinator.async_write_row(self.setting.table, index, mutate)
        except (LocalError, OSError, TimeoutError) as err:
            raise config_error(self.hass, err if str(err) else "sin respuesta de la central") from err
        self.async_write_ha_state()
        if not applied(saved):
            _LOGGER.warning("%s: la central no aplicó el cambio (%s)", self.entity_id, _get(saved, path))
            raise config_error(self.hass, "la central no aplicó el cambio")


class LocalSettingSwitch(_SettingEntity, SwitchEntity):
    setting: SwitchSetting

    @property
    def is_on(self) -> bool | None:
        return self.setting.to_bool(self.raw)

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._async_write(lambda old: self.setting.from_bool(True, old))

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._async_write(lambda old: self.setting.from_bool(False, old))


class LocalSettingSelect(_SettingEntity, SelectEntity):
    setting: SelectSetting

    @property
    def options(self) -> list[str]:
        return list(self.setting.options.values())

    @property
    def current_option(self) -> str | None:
        raw = self.raw
        for value, option in self.setting.options.items():
            if str(value) == str(raw):
                return option
        return None

    async def async_select_option(self, option: str) -> None:
        for value, name in self.setting.options.items():
            if name == option:
                await self._async_write(lambda old, v=value: v)
                return


class LocalSettingNumber(_SettingEntity, NumberEntity):
    setting: NumberSetting
    _attr_mode = NumberMode.BOX

    def __init__(self, coordinator: LocalCoordinator, zone: LocalZone, setting: NumberSetting) -> None:
        super().__init__(coordinator, zone, setting)
        self._attr_native_min_value = setting.min_value
        self._attr_native_max_value = setting.max_value
        self._attr_native_step = setting.step
        self._attr_native_unit_of_measurement = setting.unit

    @property
    def native_value(self) -> float | None:
        raw = self.raw
        return raw if isinstance(raw, (int, float)) and not isinstance(raw, bool) else None

    async def async_set_native_value(self, value: float) -> None:
        await self._async_write(lambda old: int(value))


class LocalLimitSensor(_SettingEntity, SensorEntity):
    """Límite de temperatura: por la red local, solo lectura."""

    setting: NumberSetting
    _attr_device_class = SensorDeviceClass.TEMPERATURE

    def __init__(self, coordinator: LocalCoordinator, zone: LocalZone, setting: NumberSetting) -> None:
        super().__init__(coordinator, zone, setting)
        self._attr_entity_category = EntityCategory.DIAGNOSTIC
        self._attr_native_unit_of_measurement = setting.unit

    @property
    def native_value(self) -> float | None:
        raw = self.raw
        return raw if isinstance(raw, (int, float)) and not isinstance(raw, bool) else None


CONTROL_LABELS = {"es": ("Todas las áreas", "Ninguna"), "en": ("All areas", "None")}


class LocalControlAreasSelect(_SettingEntity, SelectEntity):
    """Áreas que controla el llavero (SmartDevList.SubSystems: -1 = todas)."""

    def __init__(self, coordinator: LocalCoordinator, zone: LocalZone, labels: tuple[str, str]) -> None:
        super().__init__(coordinator, zone, Setting(key="control_areas", table=DEV, path=("SubSystems",)))
        self._all, self._none = labels
        self._choices: dict[str, list[int]] = {self._all: [-1], self._none: []}
        for index, name in coordinator.hub.areas.items():
            self._choices[name] = [index]

    @property
    def options(self) -> list[str]:
        return list(self._choices)

    @property
    def current_option(self) -> str | None:
        raw = self.raw
        if not isinstance(raw, list):
            return None
        for option, value in self._choices.items():
            if raw == value:
                return option
        return self._none if not [x for x in raw if x >= 0] and -1 not in raw else None

    async def async_select_option(self, option: str) -> None:
        if option in self._choices:
            await self._async_write(lambda old, v=self._choices[option]: v)


# ---- configuración de la central (tablas propias de la central) ----


@dataclass(frozen=True, kw_only=True)
class HubSetting:
    key: str  # clave de traducción (la de DoLynk si la tiene)
    table: str
    path: tuple[Any, ...]
    name: str | None = None  # nombre propio cuando DoLynk no tiene esta función
    talkback: bool = False  # solo si la central tiene un equipo con intercomunicador


HUB_SWITCHES: tuple[HubSetting, ...] = (
    HubSetting(key="fn_led_global", table="LightGlobal", path=(0, "Enable")),
    HubSetting(key="fn_attenuation_mode", table="DeviceWorkMode", path=("AttenuationMode",)),
    HubSetting(key="fn_system_status_check", table="AreaArmMode", path=("SystemStatusCheck", "Enable")),
    HubSetting(key="fn_main_power_fault", table="PowerFault", path=(0, "Enable")),
    HubSetting(key="fn_chassis_intrusion", table="ChassisIntrusion", path=("Enable",)),
    HubSetting(key="fn_cloud_platform", table="CloudPlatform", path=("Enable",)),
    HubSetting(key="fn_network_failure", table="SystemStatusCheck", path=("WiredAndWifiNetworkFailure", "Enable")),
    HubSetting(key="fn_mobile_network_failure", table="SystemStatusCheck", path=("MobileNetworkFailure", "Enable")),
    HubSetting(key="fn_rf_jamming", table="SystemStatusCheck", path=("RFJamming", "Enable")),
    HubSetting(key="fn_disable_beep", table="DisableBeepLinkage", path=("Enable",)),
    HubSetting(key="tamper_alarm", table="ChassisIntrusion", path=("Enable",)),
    HubSetting(key="tamper_siren", table="ChassisIntrusion", path=("EventHandler", "AlarmBellEnable")),
    HubSetting(key="tamper_siren_disarmed", table="ChassisIntrusion",
               path=("EventHandler", "DisarmLinkageAlarmBellEnable")),
    # Solo en local (DoLynk no las informa).
    HubSetting(key="fn_arming_with_fault", table="AreaArmMode", path=("SystemStatusCheck", "ArmingWithFault", "Enable")),
    HubSetting(key="fn_wired_network_failure", table="SystemStatusCheck", path=("WiredNetworkFailure", "Enable")),
    HubSetting(key="fn_wifi_network_failure", table="SystemStatusCheck", path=("WifiNetworkFailure", "Enable")),
    HubSetting(key="fn_arc_offline", table="SystemStatusCheck", path=("ARCOffline", "Enable")),
    HubSetting(key="fn_external_watchdog", table="SystemStatusCheck", path=("ExternalWatchDog", "Enable")),
    HubSetting(key="fn_maintenance_mode", table="DeviceWorkMode", path=("MaintenanceMode", "Enable")),
    # Envío SIA DC-09 a la receptora 1 (solo el interruptor: IP, puerto y cuenta no se tocan).
    HubSetting(key="sia_report", table="SIAAlarmCenter", path=(0, "Enable")),
    # Parlante propio de la central (tabla solo de la 3800; en la 3000 no existe y no se crean).
    HubSetting(key="hub_alarm_sound", table="Sound", path=("AlarmSoundEnable",)),
    HubSetting(key="hub_voice_prompts", table="Sound", path=("SoundTipsPlayEnable",)),
    HubSetting(key="talkback_service", table="_TalkbackInfo_", path=("Enable",), talkback=True),
)

HUB_NUMBERS: tuple[tuple[HubSetting, float, float, str | None], ...] = (
    (HubSetting(key="heartbeat_interval", table="Heartbeat", path=("Interval",)), 12, 300, UnitOfTime.SECONDS),
    (HubSetting(key="heartbeat_offline_times", table="Heartbeat", path=("OfflineTimes",)), 3, 60, None),
    (HubSetting(key="power_delay", table="PowerFault", path=(0, "DelayTime")), 0, 18000, UnitOfTime.SECONDS),
    (HubSetting(key="watchdog_fail_times", table="SystemStatusCheck", path=("ExternalWatchDog", "FailTimes")),
     1, 100, None),
    (HubSetting(key="hub_sound_volume", table="Sound", path=("AlarmSoundVolume",)), 0, 100, PERCENTAGE),
    (HubSetting(key="talkback_time_limit", table="_TalkbackInfo_", path=("TimeLimit",), talkback=True),
     1, 10, UnitOfTime.MINUTES),
)


class _HubSettingEntity(CoordinatorEntity[LocalCoordinator]):
    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: LocalCoordinator, setting: HubSetting) -> None:
        super().__init__(coordinator)
        self.hub_setting = setting
        self._attr_unique_id = f"{_hub_id(coordinator)}_{setting.key}"
        self._attr_translation_key = setting.key
        self._attr_device_info = _hub_device(coordinator)

    @property
    def raw(self) -> Any:
        table = self.coordinator.hub.config.get(self.hub_setting.table)
        return _get(table, self.hub_setting.path) if table is not None else None

    @property
    def available(self) -> bool:
        return super().available and self.raw is not None

    async def _async_write(self, value: Any) -> None:
        path = self.hub_setting.path

        def mutate(table: Any) -> None:
            _set(table, path, value)

        try:
            await self.coordinator.async_write_table(self.hub_setting.table, mutate)
        except (LocalError, OSError, TimeoutError) as err:
            raise config_error(self.hass, err if str(err) else "sin respuesta de la central") from err
        self.async_write_ha_state()
        if self.raw != value:
            _LOGGER.warning("%s: la central no aplicó el cambio", self.entity_id)
            raise config_error(self.hass, "la central no aplicó el cambio")


class LocalHubSwitch(_HubSettingEntity, SwitchEntity):
    @property
    def is_on(self) -> bool | None:
        raw = self.raw
        return None if raw is None else bool(raw)

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._async_write(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._async_write(False)


class LocalHubNumber(_HubSettingEntity, NumberEntity):
    _attr_mode = NumberMode.BOX

    def __init__(self, coordinator: LocalCoordinator, setting: HubSetting, low: float, high: float,
                 unit: str | None) -> None:
        super().__init__(coordinator, setting)
        self._attr_native_min_value = low
        self._attr_native_max_value = high
        self._attr_native_unit_of_measurement = unit

    @property
    def native_value(self) -> float | None:
        raw = self.raw
        return raw if isinstance(raw, (int, float)) and not isinstance(raw, bool) else None

    async def async_set_native_value(self, value: float) -> None:
        await self._async_write(int(value))


def _caps_ok(dev: dict[str, Any], cap: tuple[str, ...] | None) -> bool:
    if cap is None:
        return True
    return bool(_get(dev.get("Caps") or {}, cap))


def _allowed(zone: LocalZone, setting: Setting) -> bool:
    """El ajuste es de un rasgo del equipo, o una excepción de su tipo (ver catalog.py)."""
    if setting.trait is None or setting.trait in zone.traits:
        return True
    known = cat.KINDS.get(zone.kind)
    return known is not None and setting.key in known.local_extra


def _settings_for(hub: LocalHub, settings) -> Iterator[tuple[LocalZone, Setting]]:
    """Ajustes que hoy aplican a cada equipo."""
    for zone in hub.zones.values():
        if zone.is_external:
            continue
        dev = (hub.devices.get(zone.address) or (None, {}))[1]
        zone_row = hub.zone_rows.get(zone.index) or {}
        for setting in settings:
            if (
                _get(dev if setting.table == DEV else zone_row, setting.path) is not None
                and _allowed(zone, setting)
                and _caps_ok(dev, setting.cap)
                and setting.applies(zone, dev)
            ):
                yield zone, setting


def applicable_settings(hub: LocalHub) -> list[tuple[Any, ...]]:
    """Qué ajustes existen: si cambia, la entrada se recarga (como en la conexión por DoLynk)."""
    return [
        (zone.key, setting.key, setting.table, tuple(getattr(setting, "options", ())))
        for zone, setting in _settings_for(hub, (*SWITCHES, *SELECTS, *NUMBERS, *LIMITS))
    ]


def _add(hass: HomeAssistant, entry: ConfigEntry, add: AddEntitiesCallback, domain: str, entities: list) -> None:
    """Crea las entidades y borra las de ajustes de un equipo presente que ya no aplican."""
    coordinator: LocalCoordinator = entry.runtime_data
    hub = coordinator.hub
    wanted = {entity.unique_id for entity in entities}
    present = tuple(
        f"{_hub_id(coordinator)}_{zone.key}_"
        for zone in hub.zones.values()
        if not zone.is_external and zone.serial and zone.address in hub.devices and zone.serial not in hub.partial
    )
    registry = er.async_get(hass)
    for item in er.async_entries_for_config_entry(registry, entry.entry_id):
        if present and item.domain == domain and item.unique_id.startswith(present) and item.unique_id not in wanted:
            registry.async_remove(item.entity_id)
    add(entities)


def _build(coordinator: LocalCoordinator, settings, cls) -> list:
    return [cls(coordinator, zone, setting) for zone, setting in _settings_for(coordinator.hub, settings)]


def _hub_entities(coordinator: LocalCoordinator, entities: list) -> list:
    has_talkback = any(_caps_ok(dev, ("SupportTalkback",)) for _index, dev in coordinator.hub.devices.values())
    return [e for e in entities if e.raw is not None and (has_talkback or not e.hub_setting.talkback)]


async def async_setup_switches(hass: HomeAssistant, entry: ConfigEntry, add: AddEntitiesCallback) -> None:
    coordinator = entry.runtime_data
    entities = _build(coordinator, SWITCHES, LocalSettingSwitch)
    entities += _hub_entities(coordinator, [LocalHubSwitch(coordinator, s) for s in HUB_SWITCHES])
    _add(hass, entry, add, "switch", entities)


async def async_setup_selects(hass: HomeAssistant, entry: ConfigEntry, add: AddEntitiesCallback) -> None:
    coordinator = entry.runtime_data
    entities = _build(coordinator, SELECTS, LocalSettingSelect)
    language = (hass.config.language or "en").split("-")[0]
    labels = CONTROL_LABELS.get(language, CONTROL_LABELS["en"])
    for zone in coordinator.hub.zones.values():
        dev = (coordinator.hub.devices.get(zone.address) or (None, {}))[1]
        if zone.traits & {cat.KEYFOB, cat.KEYPAD} and isinstance(dev.get("SubSystems"), list):
            entities.append(LocalControlAreasSelect(coordinator, zone, labels))
    _add(hass, entry, add, "select", entities)


async def async_setup_limits(hass: HomeAssistant, entry: ConfigEntry, add: AddEntitiesCallback) -> None:
    add(_build(entry.runtime_data, LIMITS, LocalLimitSensor))


async def async_setup_numbers(hass: HomeAssistant, entry: ConfigEntry, add: AddEntitiesCallback) -> None:
    coordinator = entry.runtime_data
    entities = _build(coordinator, NUMBERS, LocalSettingNumber)
    entities += _hub_entities(
        coordinator, [LocalHubNumber(coordinator, s, low, high, unit) for s, low, high, unit in HUB_NUMBERS]
    )
    _add(hass, entry, add, "number", entities)
