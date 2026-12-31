"""Accessory settings: how each DMSS option is read and written through DoLynk.

Pure helpers (no Home Assistant imports) shared by the coordinator and the
switch, select, number and sensor platforms.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from .catalog import ACCESSORY_SETTING_KEYS, SET_ACCESSORY_PATHS, cloud_family


def external_sensor(info: dict[str, Any]) -> dict[str, Any] | None:
    """First wired input of an accessory (externalSensors[0]), if any."""
    sensors = info.get("externalSensors")
    if isinstance(sensors, list) and sensors and isinstance(sensors[0], dict):
        return sensors[0]
    return None


# Campos propios del magnético Plus (ARD324-W2).
PLUS_FIELDS = ("doorSensor", "shockSensor", "tiltSensor")


def is_door_plus(info: dict[str, Any]) -> bool:
    """Magnético Plus: DoLynk no lo informa como "DoorDetectorPlus" sino con otro
    tipo (ShockSensor), así que se reconoce por sus campos o por el modelo."""
    if str(info.get("type")) == "DoorDetectorPlus":
        return True
    if any(isinstance(info.get(field), dict) for field in PLUS_FIELDS):
        return True
    return str(info.get("model") or "").upper().startswith("ARD324")


def config_family(info: dict[str, Any]) -> str:
    """Familia que decide el endpoint y los ajustes (no siempre coincide con "type")."""
    if is_door_plus(info):
        return "DoorDetectorPlus"
    return cloud_family(info)


def has_external_input(info: dict[str, Any]) -> bool:
    """True if the wired input of the accessory is enabled in the hub."""
    sensor = external_sensor(info)
    if sensor is None:
        return False
    if is_door_plus(info) or "externalAlarmEnable" not in info:
        # El Plus informa externalAlarmEnable siempre en false: lo que vale es el
        # enable de la propia entrada (lo que cambia DMSS y el switch de HA).
        return bool(sensor.get("enable"))
    return bool(info.get("externalAlarmEnable"))


def is_configurable(info: dict[str, Any]) -> bool:
    """True if DoLynk has a settings endpoint for this accessory type."""
    return config_family(info) in SET_ACCESSORY_PATHS


def applicable_keys(info: dict[str, Any]) -> tuple[str, ...]:
    """Settings that apply to this accessory now (a change reloads the integration)."""
    return tuple(
        config.key
        for config in (*SWITCH_FIELDS, *SELECT_FIELDS, *NUMBER_FIELDS)
        if config.applies_fn(info)
    )


def accessory_layout(accessories: dict[str, dict[str, Any]]) -> dict[str, tuple[bool, str, tuple[str, ...]]]:
    """What decides which devices and entities exist: ids, names and wired inputs.

    If it changes (accessory added, removed or renamed, wired input enabled or
    disabled), the integration is reloaded.
    """
    return {
        accessory_id: (
            has_external_input(info),
            str(info.get("name") or ""),
            applicable_keys(info),
        )
        for accessory_id, info in accessories.items()
    }


def merge_changes(info: dict[str, Any], changes: dict[str, Any]) -> dict[str, Any]:
    """Applies a settings change to a copy of the accessory info (optimistic update)."""
    merged = dict(info)
    for key, value in changes.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = {**merged[key], **value}
        else:
            merged[key] = value
    return merged


@dataclass(frozen=True, kw_only=True)
class ConfigField:
    """One setting: how to read it from getAccessoryInfo and what to send to change it."""

    key: str
    getter: Callable[[dict[str, Any]], Any]
    builder: Callable[[dict[str, Any], Any], dict[str, Any]]
    # True: the setting belongs to the wired input (its own device in HA).
    external: bool = False
    # When the setting applies (for example, pulse options only in pulse mode).
    applies_fn: Callable[[dict[str, Any]], bool] = lambda info: True
    # Settings that any accessory accepts (generic setAccessoryInfo).
    generic: bool = False


def simple(field: str) -> dict[str, Any]:
    """Top-level field."""
    return {
        "getter": lambda info: info.get(field),
        "builder": lambda info, value: {field: value},
    }


def nested(field: str, sub: str) -> dict[str, Any]:
    """Field inside an object, for example sirenLinkage.enable."""

    def getter(info: dict[str, Any]) -> Any:
        obj = info.get(field)
        return obj.get(sub) if isinstance(obj, dict) else None

    def builder(info: dict[str, Any], value: Any) -> dict[str, Any]:
        obj = info.get(field)
        return {field: {**(obj if isinstance(obj, dict) else {}), sub: value}}

    return {"getter": getter, "builder": builder}


def deep(*path: str) -> dict[str, Any]:
    """Field several levels down, e.g. shockSensor.sirenLinkage.enable.

    Se manda el objeto de primer nivel completo con el valor cambiado.
    """

    def getter(info: dict[str, Any]) -> Any:
        obj: Any = info
        for key in path:
            if not isinstance(obj, dict):
                return None
            obj = obj.get(key)
        return obj

    def builder(info: dict[str, Any], value: Any) -> dict[str, Any]:
        def put(obj: Any, keys: tuple[str, ...]) -> dict[str, Any]:
            base = dict(obj) if isinstance(obj, dict) else {}
            if len(keys) == 1:
                base[keys[0]] = value
            else:
                base[keys[0]] = put(base.get(keys[0]), keys[1:])
            return base

        top = path[0]
        return {top: put(info.get(top), path[1:])}

    return {"getter": getter, "builder": builder}


def arming(mode: str, sub: str) -> dict[str, Any]:
    """Field of one arming mode inside armingInfo (ArmingAtHome or ArmedOut)."""

    def getter(info: dict[str, Any]) -> Any:
        for item in info.get("armingInfo") or []:
            if isinstance(item, dict) and item.get("type") == mode:
                return item.get(sub)
        return None

    def builder(info: dict[str, Any], value: Any) -> dict[str, Any]:
        items = []
        for item in info.get("armingInfo") or []:
            if isinstance(item, dict) and item.get("type") == mode:
                item = {**item, sub: value}
            items.append(item)
        return {"armingInfo": items}

    return {"getter": getter, "builder": builder}


def external(sub: str, parent: str | None = None) -> dict[str, Any]:
    """Field of the wired input (externalSensors[0]), optionally inside an object."""

    def getter(info: dict[str, Any]) -> Any:
        sensor = external_sensor(info) or {}
        if parent is None:
            return sensor.get(sub)
        obj = sensor.get(parent)
        return obj.get(sub) if isinstance(obj, dict) else None

    def builder(info: dict[str, Any], value: Any) -> dict[str, Any]:
        sensors = list(info.get("externalSensors") or [])
        first = dict(sensors[0]) if sensors else {}
        if parent is None:
            first[sub] = value
        else:
            obj = first.get(parent)
            first[parent] = {**(obj if isinstance(obj, dict) else {}), sub: value}
        # The door detector endpoint rejects inputType "Sensor" (it only accepts
        # Tamper and Keyswitch); the hub keeps Sensor when it is left out.
        if first.get("inputType") == "Sensor":
            first.pop("inputType")
        return {"externalSensors": [first, *sensors[1:]]}

    return {"getter": getter, "builder": builder, "external": True}


def _input_type_is(value: str) -> Callable[[dict[str, Any]], bool]:
    return lambda info: (external_sensor(info) or {}).get("inputType") == value


def _wiring_is(value: str) -> Callable[[dict[str, Any]], bool]:
    return lambda info: (external_sensor(info) or {}).get("type") == value


def _is_siren(info: dict[str, Any]) -> bool:
    """Sirena exterior (AlarmBell) o interior."""
    return config_family(info) in ("AlarmBell", "IndoorSiren")


def _has_siren_beep(info: dict[str, Any]) -> bool:
    return is_intercom_siren(info) or config_family(info) == "IndoorSiren"


def is_intercom_siren(info: dict[str, Any]) -> bool:
    """Sirena con intercomunicador (ARA14-W2, solo ARC3800H)."""
    return str(info.get("type")) == "IntercomSiren"


def _any_siren(info: dict[str, Any]) -> bool:
    return _is_siren(info) or is_intercom_siren(info)


def supports_talkback(info: dict[str, Any]) -> bool:
    """True si el equipo tiene intercomunicador."""
    return is_intercom_siren(info) or bool((info.get("caps") or {}).get("supportTalkback"))


def siren_panic(sub: str) -> dict[str, Any]:
    """Botón de pánico de la sirena (buttons[], type Panic): enable, sirenLinkage o recordEnable."""

    def read(item: dict[str, Any], name: str) -> Any:
        value = item.get(name)
        return value.get("enable") if isinstance(value, dict) else value

    def getter(info: dict[str, Any]) -> Any:
        for item in info.get("buttons") or []:
            if isinstance(item, dict) and item.get("type") == "Panic":
                return read(item, sub)
        return None

    def builder(info: dict[str, Any], value: Any) -> dict[str, Any]:
        items = []
        for item in info.get("buttons") or []:
            if not isinstance(item, dict):
                continue
            values = {name: read(item, name) for name in ("enable", "sirenLinkage", "recordEnable")}
            if item.get("type") == "Panic":
                values[sub] = value
            # Lo que la central no informó no se manda: no se inventa un valor.
            clean: dict[str, Any] = {"type": item.get("type")}
            if values["enable"] is not None:
                clean["enable"] = bool(values["enable"])
            if values["sirenLinkage"] is not None:
                clean["sirenLinkage"] = {"enable": bool(values["sirenLinkage"])}
            if values["recordEnable"] is not None:
                clean["recordEnable"] = bool(values["recordEnable"])
            if isinstance(item.get("recordChannels"), list):
                clean["recordChannels"] = item["recordChannels"]
            items.append(clean)
        return {"buttons": items}

    return {"getter": getter, "builder": builder}


def has_user_controls(info: dict[str, Any]) -> bool:
    """Remote controls and keypads (SOS button, controlled areas).

    The API also reports sosEnable and controlAreaIds for detectors, with default
    values that the DMSS app does not show for them.
    """
    kind = str(info.get("type") or "")
    return kind == "RemoteControl" or is_keypad(info)


def is_pircam(info: dict[str, Any]) -> bool:
    """Cámara con PIR (ARD1731-W2 y similares): se reconoce por los datos de la foto."""
    return str(info.get("type")) == "PIRCam" or isinstance(info.get("imageInfo"), dict)


def is_keypad(info: dict[str, Any]) -> bool:
    """Teclado (LCDKeypad: ARK30C-RW2, ARK30T-W2)."""
    return "Keypad" in str(info.get("type") or "") or isinstance(info.get("lockInfo"), dict)


def _keypad_lock_on(info: dict[str, Any]) -> bool:
    return is_keypad(info) and bool((info.get("lockInfo") or {}).get("enable"))


def keypad_button(button_type: str, siren: bool = False) -> dict[str, Any]:
    """Botón de emergencia del teclado (Fire, Emergency, Medical): activo o su sirena.

    Se manda la lista completa de botones solo con los campos que acepta la
    interfaz (type, enable, sirenLinkage).
    """

    def getter(info: dict[str, Any]) -> Any:
        for item in info.get("buttons") or []:
            if isinstance(item, dict) and item.get("type") == button_type:
                if siren:
                    link = item.get("sirenLinkage")
                    return link.get("enable") if isinstance(link, dict) else None
                return item.get("enable")
        return None

    def builder(info: dict[str, Any], value: Any) -> dict[str, Any]:
        items = []
        for item in info.get("buttons") or []:
            if not isinstance(item, dict):
                continue
            link = item.get("sirenLinkage") if isinstance(item.get("sirenLinkage"), dict) else {}
            # Lo que la central no informó no se manda.
            clean: dict[str, Any] = {"type": item.get("type")}
            if item.get("enable") is not None:
                clean["enable"] = item["enable"]
            if link.get("enable") is not None:
                clean["sirenLinkage"] = {"enable": link["enable"]}
            if item.get("type") == button_type:
                if siren:
                    clean["sirenLinkage"] = {"enable": value}
                else:
                    clean["enable"] = value
            items.append(clean)
        return {"buttons": items}

    return {"getter": getter, "builder": builder}


def is_panic_button(info: dict[str, Any]) -> bool:
    """Botón de pánico (ARD821-W2): DoLynk lo informa como UrgencyButton."""
    return str(info.get("type")) == "UrgencyButton" or config_family(info) == "DoublePanicButton"


def _panic_mode_is_panic(info: dict[str, Any]) -> bool:
    return is_panic_button(info) and str(info.get("operationMode")) == "Panic"


def _pircam_on(transmission: str) -> Callable[[dict[str, Any]], bool]:
    """Cámara con PIR que manda las fotos por esa vía (Wifi o Sub-1G)."""
    return lambda info: is_pircam(info) and str(info.get("transmissionPath") or "Wifi") == transmission


def image_info(sub: str) -> dict[str, Any]:
    """Campo de imageInfo de la cámara con PIR. Se manda solo el campo que cambia."""

    def getter(info: dict[str, Any]) -> Any:
        obj = info.get("imageInfo")
        return obj.get(sub) if isinstance(obj, dict) else None

    def builder(info: dict[str, Any], value: Any) -> dict[str, Any]:
        return {"imageInfo": {sub: value}}

    return {"getter": getter, "builder": builder}


SUB_1G_RESOLUTIONS = ("640x480", "320x240", "160x120")


def _transmission_builder(info: dict[str, Any], value: Any) -> dict[str, Any]:
    """Por Sub-1G la cámara no manda más de 640x480: sin bajar la resolución ignora el cambio."""
    changes: dict[str, Any] = {"transmissionPath": value}
    if value == "Sub-1G" and image_info("resolutionName")["getter"](info) not in SUB_1G_RESOLUTIONS:
        changes["imageInfo"] = {"resolutionName": SUB_1G_RESOLUTIONS[0]}
    return changes


def pircam_payload(changes: dict[str, Any]) -> dict[str, Any]:
    """Adapta un cambio al formato de la interfaz pirCamera/setAccessoryInfo.

    Diferencias con el resto: armingInfo es un objeto (solo modo En casa, sin
    "type"), la sensibilidad se escribe "sensentivity" y no se mandan valores vacíos.
    """
    payload: dict[str, Any] = {}
    for key, value in changes.items():
        if key == "armingInfo" and isinstance(value, list):
            home = next(
                (item for item in value if isinstance(item, dict) and item.get("type") == "ArmingAtHome"),
                None,
            )
            if home is not None:
                payload["armingInfo"] = {k: v for k, v in home.items() if k != "type" and v is not None}
        elif key == "transmissionPath":
            # Se lee suelto, pero se manda dentro de imageInfo.
            payload["imageInfo"] = {**payload.get("imageInfo", {}), "transmissionPath": value}
        elif key == "sensitivity":
            payload["sensentivity"] = value
        elif isinstance(value, dict):
            payload[key] = payload.get(key, {}) | {k: v for k, v in value.items() if v is not None and k != "transmission"}
        elif value is not None:
            payload[key] = value
    return payload


SWITCH_FIELDS: tuple[ConfigField, ...] = (
    ConfigField(key="external_input", **simple("externalAlarmEnable")),
    # Plus: la entrada cableada se activa con externalSensors[0].enable.
    ConfigField(
        key="external_input_plus",
        applies_fn=is_door_plus,
        **{**external("enable"), "external": False},
    ),
    ConfigField(key="door_sensor", applies_fn=is_door_plus, **deep("doorSensor", "enable")),
    ConfigField(key="shock_sensor", applies_fn=is_door_plus, **deep("shockSensor", "enable")),
    ConfigField(
        key="shock_ignore_simple",
        applies_fn=is_door_plus,
        **deep("shockSensor", "ignoreSimpleImpact"),
    ),
    ConfigField(
        key="shock_siren", applies_fn=is_door_plus, **deep("shockSensor", "sirenLinkage", "enable")
    ),
    ConfigField(key="tilt_sensor", applies_fn=is_door_plus, **deep("tiltSensor", "enable")),
    ConfigField(
        key="tilt_siren", applies_fn=is_door_plus, **deep("tiltSensor", "sirenLinkage", "enable")
    ),
    ConfigField(key="led", **simple("ledEnable")),
    ConfigField(key="sos", applies_fn=has_user_controls, **simple("sosEnable")),
    ConfigField(key="chime", **simple("chime")),
    ConfigField(key="zone_24h", **simple("defenceStatus24H")),
    ConfigField(key="siren_linkage", **nested("sirenLinkage", "enable")),
    ConfigField(key="record", **simple("recordEnable")),
    ConfigField(key="over_temperature_alarm", **nested("overTemperatureAlarm", "enable")),
    ConfigField(key="home_mode", **arming("ArmingAtHome", "enable")),
    ConfigField(key="home_mode_delay", **arming("ArmingAtHome", "delayEnable")),
    ConfigField(key="away_mode", **arming("ArmedOut", "enable")),
    ConfigField(key="away_mode_delay", **arming("ArmedOut", "delayEnable")),
    ConfigField(key="siren_alarm_led", applies_fn=_any_siren, **simple("alarmLedIndicationEnable")),
    # Teclado.
    ConfigField(key="keypad_beep", applies_fn=is_keypad, **simple("beepIndicationEnable")),
    ConfigField(key="keypad_arm_without_code", applies_fn=is_keypad, **simple("armingWithoutCodeEnable")),
    ConfigField(
        key="keypad_card_reader",
        applies_fn=is_keypad,
        getter=lambda info: (info.get("cardReader") or {}).get("enable"),
        builder=lambda info, value: {"cardReader": {"enable": value}},
    ),
    ConfigField(key="keypad_lock", applies_fn=is_keypad, **nested("lockInfo", "enable")),
    ConfigField(key="keypad_button_fire", applies_fn=is_keypad, **keypad_button("Fire")),
    ConfigField(key="keypad_button_fire_siren", applies_fn=is_keypad, **keypad_button("Fire", True)),
    ConfigField(key="keypad_button_emergency", applies_fn=is_keypad, **keypad_button("Emergency")),
    ConfigField(
        key="keypad_button_emergency_siren", applies_fn=is_keypad, **keypad_button("Emergency", True)
    ),
    ConfigField(key="keypad_button_medical", applies_fn=is_keypad, **keypad_button("Medical")),
    ConfigField(
        key="keypad_button_medical_siren", applies_fn=is_keypad, **keypad_button("Medical", True)
    ),
    ConfigField(key="siren_exp_power_check", applies_fn=_any_siren, **simple("exPowerCheck")),
    # Sirena con intercomunicador.
    ConfigField(key="siren_beep", applies_fn=_has_siren_beep, **simple("beepIndicationEnable")),
    ConfigField(
        key="siren_arm_led",
        applies_fn=is_intercom_siren,
        getter=lambda info: info.get("ledIndication"),
        builder=lambda info, value: {"ledIndication": int(value)},
    ),
    ConfigField(key="siren_talkback", applies_fn=is_intercom_siren, **nested("talkbackInfo", "enable")),
    ConfigField(key="siren_panic", applies_fn=is_intercom_siren, **siren_panic("enable")),
    ConfigField(key="siren_panic_siren", applies_fn=is_intercom_siren, **siren_panic("sirenLinkage")),
    ConfigField(key="siren_panic_record", applies_fn=is_intercom_siren, **siren_panic("recordEnable")),
)


@dataclass(frozen=True, kw_only=True)
class SelectField(ConfigField):
    """Setting with a fixed list of values: {value in DoLynk: option in HA}."""

    options: dict[Any, str]


SELECT_FIELDS: tuple[SelectField, ...] = (
    SelectField(
        key="accessory_state",
        generic=True,
        options={0: "enabled", 1: "tamper_disabled", 2: "disabled"},
        **simple("state"),
    ),
    SelectField(
        key="transmit_power",
        options={0: "auto", 1: "low", 3: "high"},
        **simple("powerRegulation"),
    ),
    SelectField(
        key="sensitivity",
        options={1: "low", 2: "medium", 3: "high"},
        **simple("sensitivity"),
    ),
    SelectField(
        key="shock_sensitivity",
        options={1: "low", 2: "medium", 3: "high"},
        applies_fn=is_door_plus,
        **deep("shockSensor", "sensitivity"),
    ),
    SelectField(
        key="operation_mode",
        options={"SOS": "sos", "Control": "control"},
        **simple("operationMode"),
    ),
    SelectField(
        key="wiring_type",
        options={"NC": "nc", "NO": "no", "Pulse": "pulse"},
        **external("type"),
    ),
    SelectField(
        key="input_type",
        options={"Sensor": "sensor", "Tamper": "tamper", "Keyswitch": "keyswitch"},
        **external("inputType"),
    ),
    SelectField(
        key="alarm_type",
        options={
            "Intrusion": "intrusion",
            "Fire": "fire",
            "Medical": "medical",
            "Panic": "panic",
            "Gas": "gas",
            "WaterLeakage": "water_leakage",
        },
        applies_fn=_input_type_is("Sensor"),
        **external("alarmType"),
    ),
    SelectField(
        key="keyswitch_mode",
        options={"ByOpenTimes": "open_times", "ByKeyswitchStatus": "keyswitch_status"},
        applies_fn=_input_type_is("Keyswitch"),
        **external("controlMode", "keyswitchInfo"),
    ),
    SelectField(
        key="keyswitch_action",
        options={0: "arm_disarm", 1: "home_disarm", 2: "arm", 3: "home", 4: "disarm"},
        applies_fn=_input_type_is("Keyswitch"),
        **external("controlType", "keyswitchInfo"),
    ),
    # Resolución de la foto: depende de la vía de transmisión (documentación DoLynk).
    SelectField(
        key="pircam_resolution",
        options={"1600x1200": "1600x1200", "1280x960": "1280x960", "640x480": "640x480", "320x240": "320x240"},
        applies_fn=_pircam_on("Wifi"),
        **image_info("resolutionName"),
    ),
    SelectField(
        key="pircam_resolution",
        options={"640x480": "640x480", "320x240": "320x240", "160x120": "160x120"},
        applies_fn=_pircam_on("Sub-1G"),
        **image_info("resolutionName"),
    ),
    # Con firmware nuevo (V1.000.0000010) y la ARC3800H: vía de las fotos y modo de radio.
    # El firmware anterior no informa airflyMode y no deja cambiar ninguno de los dos.
    SelectField(
        key="pircam_transmission_path",
        options={"Wifi": "wifi", "Sub-1G": "sub_1g"},
        applies_fn=lambda info: is_pircam(info) and bool(info.get("airflyMode")),
        getter=lambda info: info.get("transmissionPath"),
        builder=_transmission_builder,
    ),
    SelectField(
        key="pircam_airfly_mode",
        options={"ClassA": "class_a", "ClassB": "class_b"},
        applies_fn=is_pircam,
        **simple("airflyMode"),
    ),
    # Intervalo entre disparos: DMSS solo ofrece 10, 30, 60 y 120 s (otro valor se ignora).
    SelectField(
        key="pircam_trigger_interval",
        options={10: "10", 30: "30", 60: "60", 120: "120"},
        applies_fn=is_pircam,
        **simple("triggerAlarmInterval"),
    ),
    SelectField(
        key="keypad_backlight",
        options={0: "off", 1: "low", 2: "medium", 3: "high"},
        applies_fn=is_keypad,
        **simple("ledBrightnessLevel"),
    ),
    SelectField(
        key="keypad_volume",
        options={0: "off", 1: "low", 2: "medium", 3: "high"},
        applies_fn=is_keypad,
        **simple("volume"),
    ),
    # Tiempo de bloqueo del teclado: la API usa segundos y DMSS ofrece solo estos
    # valores en minutos (3, 5, 10, 20, 30, 60, 90, 180).
    SelectField(
        key="keypad_lock_time",
        options={m * 60: str(m) for m in (3, 5, 10, 20, 30, 60, 90, 180)},
        applies_fn=_keypad_lock_on,
        **nested("lockInfo", "lockTime"),
    ),
    # Magnético Plus: valores que permite DMSS (20/12/2026).
    SelectField(
        key="tilt_delay",
        options={v: str(v) for v in (1, 2, 3, 5, 10, 15, 20, 30, 45, 60)},
        applies_fn=is_door_plus,
        **deep("tiltSensor", "tiltAlarmDelay"),
    ),
    SelectField(
        key="tilt_angle",
        options={v: str(v) for v in (5, 10, 15, 20, 25)},
        applies_fn=is_door_plus,
        **deep("tiltSensor", "titleAngle"),
    ),
    # Botón de pánico.
    SelectField(
        key="panic_operation_mode",
        options={"Panic": "panic", "Control": "control", "MuteFireAlarm": "mute_fire_alarm"},
        applies_fn=is_panic_button,
        **simple("operationMode"),
    ),
    SelectField(
        key="panic_alarm_type",
        options={
            "Intrusion": "intrusion",
            "Fire": "fire",
            "Medical": "medical",
            "Panic": "panic",
            "Gas": "gas",
        },
        applies_fn=_panic_mode_is_panic,
        **simple("alarmType"),
    ),
    SelectField(
        key="panic_led_brightness",
        options={0: "off", 1: "low", 3: "high"},
        applies_fn=is_panic_button,
        **simple("ledBrightnessLevel"),
    ),
    SelectField(
        key="panic_anti_mispress",
        options={1: "off", 2: "long_press", 3: "double_press"},
        applies_fn=is_panic_button,
        **simple("antiMispress"),
    ),
    SelectField(
        key="siren_volume",
        options={0: "off", 1: "low", 2: "medium", 3: "high"},
        applies_fn=_any_siren,
        **simple("volume"),
    ),
    SelectField(
        key="siren_beep_volume",
        options={1: "low", 2: "medium", 3: "high"},
        applies_fn=is_intercom_siren,
        **simple("beepVolume"),
    ),
)


@dataclass(frozen=True, kw_only=True)
class NumberField(ConfigField):
    """Numeric setting with its limits."""

    min_value: float
    max_value: float
    step: float = 1
    unit: str | None = None


NUMBER_FIELDS: tuple[NumberField, ...] = (
    NumberField(key="entry_delay", min_value=0, max_value=120, unit="s", **simple("entryDelay")),
    NumberField(key="exit_delay", min_value=0, max_value=120, unit="s", **simple("exitDelay")),
    NumberField(
        key="over_temperature_upper",
        min_value=-10,
        max_value=55,
        unit="°C",
        applies_fn=lambda info: bool((info.get("overTemperatureAlarm") or {}).get("enable")),
        **nested("overTemperatureAlarm", "upperLimit"),
    ),
    NumberField(
        key="over_temperature_lower",
        min_value=-10,
        max_value=55,
        unit="°C",
        applies_fn=lambda info: bool((info.get("overTemperatureAlarm") or {}).get("enable")),
        **nested("overTemperatureAlarm", "lowerLimit"),
    ),
    NumberField(
        key="pulse_period",
        min_value=1,
        max_value=255,
        unit="s",
        applies_fn=_wiring_is("Pulse"),
        **external("period", "pulseInfo"),
    ),
    NumberField(
        key="pulse_times",
        min_value=1,
        max_value=255,
        applies_fn=_wiring_is("Pulse"),
        **external("times", "pulseInfo"),
    ),
    NumberField(
        key="pulse_sensitivity",
        min_value=1,
        max_value=10000,
        unit="ms",
        applies_fn=_wiring_is("Pulse"),
        **external("sensitivity", "pulseInfo"),
    ),
    # Cámara con PIR. Fotos por disparo: hasta 10 en 1600x1200 y 20 en las demás
    # (la central rechaza el exceso y HA muestra el motivo).
    NumberField(
        key="pircam_snapshot_number",
        min_value=0,
        max_value=20,
        applies_fn=is_pircam,
        **image_info("snapshotNumber"),
    ),
    NumberField(
        key="pircam_snapshot_times",
        min_value=0,
        max_value=10,
        applies_fn=is_pircam,
        **image_info("snapshotTimes"),
    ),
    NumberField(
        key="pircam_manual_snapshots",
        min_value=1,
        max_value=20,
        applies_fn=is_pircam,
        **simple("manualSnapshotNumber"),
    ),
    # Bloqueo del teclado por claves erróneas: DMSS ofrece de 3 a 10 intentos.
    NumberField(
        key="keypad_lock_times",
        min_value=3,
        max_value=10,
        applies_fn=_keypad_lock_on,
        **nested("lockInfo", "times"),
    ),
    # Rango no informado en la documentación de DoLynk (solo unidad y valor por defecto
    # de 120 s): 1-3600 es una suposición, a confirmar con la primera escritura.
    NumberField(
        key="siren_alarm_duration",
        min_value=1,
        max_value=3600,
        unit="s",
        applies_fn=_is_siren,
        **simple("alarmDuring"),
    ),
    NumberField(
        key="siren_alarm_duration",
        min_value=5,
        max_value=180,
        unit="s",
        applies_fn=is_intercom_siren,
        **simple("alarmDuring"),
    ),
)


def fields_for(info: dict[str, Any], fields: tuple[ConfigField, ...]) -> list[ConfigField]:
    """Settings that this accessory has and that can be changed."""
    result = []
    allowed = ACCESSORY_SETTING_KEYS.get(config_family(info))
    for config in fields:
        if allowed is not None and config.key not in allowed:
            continue
        if config.getter(info) is None:
            continue
        if not config.applies_fn(info):
            continue
        if not config.generic and not is_configurable(info):
            continue
        if config.external and external_sensor(info) is None:
            continue
        result.append(config)
    return result
