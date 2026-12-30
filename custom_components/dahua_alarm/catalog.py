"""Tabla única de equipos: qué es cada uno y qué ajustes le corresponden.

Copyright Guillermo Scarantino. Licencia Apache 2.0.

Cada ajuste pertenece a un "rasgo" (zona de detección, cámara, sirena, teclado...). Un equipo
recibe los ajustes de sus rasgos, siempre que además informe el campo. Los rasgos salen de dos
lugares, que se suman:
- KINDS: los tipos relevados con equipos reales, más sus excepciones.
- detect(): lo que declara el propio equipo. Es lo que permite que un tipo que no está en
  KINDS aparezca con sus ajustes sin tocar el código.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

# Rasgos.
ZONE = "zone"  # zona de detección: demoras, 24 h, modos en los que actúa
SENSITIVITY = "sensitivity"
INPUT = "input"  # entrada cableada con interruptor propio
DOOR = "door"
DOOR_SENSOR = "door_sensor"  # contacto con ajustes propios (magnético Plus)
SHOCK = "shock"
TILT = "tilt"
CAMERA = "camera"
KEYFOB = "keyfob"
PANIC = "panic"
KEYPAD = "keypad"
SIREN = "siren"
INTERCOM = "intercom"
THERMOMETER = "thermometer"


@dataclass(frozen=True)
class Kind:
    """Un tipo relevado."""

    traits: frozenset[str]
    # Ajustes que no salen de sus rasgos y se conservan en la conexión local.
    local_extra: frozenset[str] = frozenset()


def _kind(*traits: str, extra: Iterable[str] = ()) -> Kind:
    return Kind(frozenset(traits), frozenset(extra))


_DELAYS = ("entry_delay", "exit_delay", "zone_24h", "siren_linkage", "record", "sensitivity")
_MODES = ("home_mode", "home_mode_delay", "away_mode")
_DETECTOR = _kind(ZONE, SENSITIVITY, INPUT)

KINDS: dict[str, Kind] = {
    "DoorMagnetism": _kind(ZONE, SENSITIVITY, INPUT, DOOR),
    "DoorDetector": _kind(ZONE, SENSITIVITY, INPUT, DOOR),
    "DoorDetectorPlus": _kind(ZONE, SENSITIVITY, INPUT, DOOR),
    **{
        name: _DETECTOR
        for name in (
            "PassiveInfrared", "ActiveInfrared", "Infrared", "CurtainSensor", "DoubleMethod", "ThreeMethod",
            "MobileSensor", "SmokingSensor", "FireAlarm", "GasSensor", "GasConcentration", "WaterSensor",
            "LiquidLevel", "ShockSensor", "TempSensor", "Temp1500", "TempDS18B20",
        )
    },
    "PIRCam": _kind(ZONE, SENSITIVITY, INPUT, CAMERA),
    "RemoteControl": _kind(KEYFOB, INPUT, extra=_DELAYS),
    "UrgencyButton": _kind(PANIC, INPUT, extra=(*_DELAYS, *_MODES)),
    "LCDKeypad": _kind(KEYPAD, INPUT, extra=(*_DELAYS, *_MODES)),
    "Keypad": _kind(KEYPAD, INPUT, extra=(*_DELAYS, *_MODES)),
    "AlarmBell": _kind(SIREN),
    "IntercomSiren": _kind(SIREN, INTERCOM),
}


def detect(row: dict[str, Any], info: dict[str, Any] | None = None) -> frozenset[str]:
    """Rasgos que declara un equipo por la conexión local.

    `row` es su fila de SmartDevList; `info`, la respuesta de getAccessoryInfo si se pidió.
    No alcanza con que un campo exista: la ARC3000H rellena todas las filas con volumen, SOS,
    duración, etc. Solo se miran campos que ese relleno no trae.
    """
    data = {**row, **(info or {})}
    caps = {**(row.get("Caps") or {}), **((info or {}).get("Caps") or {})}
    identity = str(data.get("DeviceIdentification") or "")
    modes = caps.get("SupOperationMode")
    checks = {
        ZONE: bool(data.get("ArmingInfo")) or bool(row.get("DefenceAreaType"))
        or bool(caps.get("SupportDefenceAreaTypeList")),
        SENSITIVITY: _yes(caps.get("SupportSensitivityTest")),
        INPUT: _yes(caps.get("SupportExternalSensor")),
        DOOR: identity.startswith("DoorDetector") or data.get("DoorStatus") in ("on", "off"),
        DOOR_SENSOR: isinstance(data.get("DoorSensor"), dict),
        SHOCK: isinstance(data.get("ShockSensor"), dict),
        TILT: isinstance(data.get("TiltSensor"), dict),
        CAMERA: isinstance(data.get("ImageInfo"), dict),
        KEYFOB: isinstance(modes, list) and "SOS" in modes,
        PANIC: "AntiMispress" in data and not isinstance(modes, list),
        KEYPAD: isinstance(data.get("LockInfo"), dict),
        SIREN: identity.endswith("Siren"),
        INTERCOM: _yes(caps.get("SupportTalkback")),
        THERMOMETER: _yes(caps.get("SupportOverTemperatureAlarm")),
    }
    return frozenset(trait for trait, present in checks.items() if present)


def _yes(value: Any) -> bool:
    """Las capacidades vienen como true/false o como 1 (sí) y 2 (no)."""
    return value is True or value == 1


def is_known(kind: str) -> bool:
    return kind in KINDS


# Equipos con una función propia: nunca tienen contacto de puerta.
_ROLES = frozenset({CAMERA, KEYFOB, PANIC, KEYPAD, SIREN})


def traits_of(kind: str, detected: frozenset[str]) -> frozenset[str]:
    """Todos los rasgos de un equipo: los de su tipo más los que declara."""
    known = KINDS.get(kind)
    traits = detected | known.traits if known is not None else detected
    return traits - {DOOR} if traits & _ROLES else traits


# ---- conexión por DoLynk ----
#
# Leer es igual para todos los equipos; para escribir, cada familia tiene su interfaz.

SET_ACCESSORY_PATHS = {
    "DoorMagnetism": "/open-api/api-iot/device/alarm/wirelessDoorDetector/setAccessoryInfo",
    # Magnético Plus (ARD324-W2): DoLynk lo informa con otro "type" (ShockSensor);
    # se reconoce por sus campos (ver accessory.config_family).
    "DoorDetectorPlus": "/open-api/api-iot/device/alarm/wirelessDoorDetectorPlus/setAccessoryInfo",
    "PassiveInfrared": "/open-api/api-iot/device/alarm/PIR/setAccessoryInfo",
    # Tipo a confirmar con el llavero real (ver bitácora 07/12).
    "RemoteControl": "/open-api/api-iot/device/alarm/remoteControl/setAccessoryInfo",
    # Sirena exterior (ARA13-W2 y similares). La sirena interior usa
    # alarm/indoorAlarmBell/setAccessoryInfo, con campos distintos (no implementada).
    "AlarmBell": "/open-api/api-iot/device/alarm/outdoorAlarmBell/setAccessoryInfo",
    # Cámara con PIR (ARD1731-W2): ruta api-aiot, accessoryId aparte y accessoryInfos
    # como objeto (ver accessory.pircam_payload). Interfaz "Indoor PIR Camera".
    "PIRCam": "/open-api/api-aiot/alarm/pirCamera/setAccessoryInfo",
    # Teclado LCD (ARK30C-RW2 / ARK30T-W2): interfaz "Configuring Accessory Information
    # (Wireless Keypad)", leída en DoLynk el 19/12/2026.
    "LCDKeypad": "/open-api/api-iot/device/alarm/wirelessKeyboard/setAccessoryInfo",
    # Botón de pánico (ARD821-W2, type UrgencyButton): interfaz "Configuring Panic
    # Button (Single)", leída en DoLynk el 20/12/2026.
    "UrgencyButton": "/open-api/api-iot/device/alarm/panicButton/setAccessoryInfo",
    # Sirena con intercomunicador (ARA14-W2, solo ARC3800H): interfaz "Setting Parameters
    # of IntercomSiren", leída en DoLynk el 23/12/2026. accessoryInfos como objeto.
    "IntercomSiren": "/open-api/api-aiot/alarm/intercomSiren/setAccessoryInfo",
    # Por la documentación de DoLynk (23/12/2026), sin equipo para probarlas.
    "DoubleMethod": "/open-api/api-iot/device/alarm/doubleMethod/setAccessoryInfo",
    "GlassSensor": "/open-api/api-iot/device/alarm/glassBreak/setAccessoryInfo",
    "WaterSensor": "/open-api/api-iot/device/alarm/waterImmersion/setAccessoryInfo",
    "InputModule1": "/open-api/api-iot/device/alarm/inputModule1/setAccessoryInfo",
    "InputModule2": "/open-api/api-iot/device/alarm/inputModule2/setAccessoryInfo",
    "DoublePanicButton": "/open-api/api-iot/device/alarm/doublePanicButton/setAccessoryInfo",
    "IndoorSiren": "/open-api/api-iot/device/alarm/indoorAlarmBell/setAccessoryInfo",
}

# Familia por modelo, para equipos cuyo "type" no figura en la documentación de DoLynk.
# Solo se usa si el "type" que informa no es uno de los de arriba.
MODEL_FAMILIES = {
    "ARD2231": "DoubleMethod",
    "ARD512": "GlassSensor",
    "ARD912": "WaterSensor",
    "ARD822": "DoublePanicButton",
    "ARA12": "IndoorSiren",
    "ARM310": "InputModule1",
    "ARM320": "InputModule2",
}
# Interfaces con accessoryId aparte y accessoryInfos como objeto (no lista).
OBJECT_FAMILIES = {"PIRCam", "IntercomSiren"}

# Settings (keys de accessory.py) que acepta el endpoint de cada tipo. Los campos que
# la API informa pero el endpoint no acepta no se crean como entidades.
ACCESSORY_SETTING_KEYS = {
    "PIRCam": {
        "accessory_state", "led", "zone_24h", "siren_linkage", "over_temperature_alarm",
        "over_temperature_upper", "over_temperature_lower", "home_mode", "home_mode_delay",
        "transmit_power", "sensitivity", "entry_delay", "exit_delay",
        "pircam_resolution", "pircam_snapshot_number", "pircam_snapshot_times",
        "pircam_trigger_interval", "pircam_manual_snapshots",
        "pircam_transmission_path", "pircam_airfly_mode",
    },
    # Interfaz "Configuring Door Detector Plus" (leída en DoLynk el 19/12/2026).
    # No acepta externalAlarmEnable ni la sensibilidad suelta (va dentro de shockSensor).
    "DoorDetectorPlus": {
        "accessory_state", "transmit_power", "led", "chime", "zone_24h", "siren_linkage",
        "record", "over_temperature_alarm", "over_temperature_upper", "over_temperature_lower",
        "home_mode", "home_mode_delay", "away_mode", "away_mode_delay", "entry_delay", "exit_delay",
        "external_input_plus", "wiring_type", "input_type", "alarm_type", "keyswitch_mode",
        "keyswitch_action", "pulse_period", "pulse_times", "pulse_sensitivity",
        "door_sensor", "shock_sensor", "shock_ignore_simple", "shock_siren", "shock_sensitivity",
        "tilt_sensor", "tilt_siren", "tilt_delay", "tilt_angle",
    },
    # Teclado: no acepta LED, SOS, sirena general, timbre ni duración de alarma
    # (la lectura los informa igual). Las áreas que controla van aparte (select.py).
    "LCDKeypad": {
        "accessory_state", "transmit_power", "over_temperature_alarm",
        "over_temperature_upper", "over_temperature_lower",
        "keypad_backlight", "keypad_volume", "keypad_beep", "keypad_arm_without_code",
        "keypad_card_reader", "keypad_lock", "keypad_lock_times", "keypad_lock_time",
        "keypad_button_fire", "keypad_button_fire_siren",
        "keypad_button_emergency", "keypad_button_emergency_siren",
        "keypad_button_medical", "keypad_button_medical_siren",
    },
    # Botón de pánico: no acepta LED on/off, potencia, 24 h, pitidos ni áreas.
    "UrgencyButton": {
        "accessory_state", "siren_linkage", "panic_operation_mode", "panic_alarm_type",
        "panic_led_brightness", "panic_anti_mispress",
    },
    "AlarmBell": {
        "accessory_state", "led", "transmit_power", "over_temperature_alarm",
        "over_temperature_upper", "over_temperature_lower",
        "siren_volume", "siren_alarm_led", "siren_exp_power_check", "siren_alarm_duration",
    },
    # Sirena con intercomunicador: los ajustes que muestra DMSS. La API acepta además
    # sensibilidad, demoras y zona 24 h, que en una sirena no aplican.
    "IntercomSiren": {
        "accessory_state", "led", "chime", "transmit_power", "over_temperature_alarm",
        "over_temperature_upper", "over_temperature_lower",
        "siren_volume", "siren_beep_volume", "siren_beep", "siren_arm_led", "siren_alarm_led",
        "siren_exp_power_check", "siren_alarm_duration", "siren_talkback",
        "siren_panic", "siren_panic_siren", "siren_panic_record",
    },
    "DoublePanicButton": {
        "accessory_state", "siren_linkage", "panic_operation_mode", "panic_alarm_type",
        "panic_led_brightness", "panic_anti_mispress",
    },
    "IndoorSiren": {
        "accessory_state", "led", "transmit_power", "over_temperature_alarm",
        "over_temperature_upper", "over_temperature_lower",
        "siren_volume", "siren_beep", "siren_alarm_duration",
    },
}


def cloud_family(info: dict[str, Any]) -> str:
    """Familia que decide la interfaz de escritura: por tipo y, si no se conoce, por modelo."""
    kind = str(info.get("type"))
    if kind in SET_ACCESSORY_PATHS:
        return kind
    model = str(info.get("model") or "").upper()
    return next((family for prefix, family in MODEL_FAMILIES.items() if model.startswith(prefix)), kind)


def cloud_has_door(info: dict[str, Any]) -> bool:
    """Contacto de puerta por la nube, para tipos que no están en DOOR_TYPES ni en NO_DOOR_TYPES.

    doorState no sirve: lo informan todos. Los que tienen contacto traen timbre y entrada cableada.
    """
    return bool(info.get("externalSensors")) and info.get("chime") is not None


def cloud_has_thermometer(info: dict[str, Any]) -> bool:
    """Los equipos sin termómetro informan siempre 0."""
    return is_known(str(info.get("type"))) or _yes((info.get("caps") or {}).get("supportOverTemperatureAlarm"))
