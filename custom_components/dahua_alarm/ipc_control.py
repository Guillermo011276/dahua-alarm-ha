"""Ajustes y órdenes de una cámara por la conexión local (sin pasar por DoLynk).

Copyright Guillermo Scarantino. Licencia Apache 2.0.

Cada ajuste es un campo de una tabla de configuración de la cámara. La equivalencia con
los interruptores de DoLynk se obtuvo comparando las tablas antes y después de cada
cambio (DH-H3A, 22/12/2026). Todo cambio se relee: si la cámara no lo tomó, se avisa con
LocalError. Lo que la cámara no informa, no se ofrece.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass
import re
from typing import Any

from .ipc_local import CameraLocal
from .local.dhip import LocalClosedError, LocalError
from .local.dvrip import LocalTimeoutError

_PTZ = "ptz.factory.instance"
PTZ_SPEED = 5
SPEAKER, SWITCH_ON, SWITCH_OFF, MANUAL = 2, 1, 2, 2
_SENSITIVITY = {1: (19, "Low"), 2: (39, "Middle"), 3: (59, "Middle"), 4: (79, "High"), 5: (100, "High")}

Table = Any
Reader = Callable[[Table], bool]
Writer = Callable[[Table, bool], None]


def _walk(table: Table, path: tuple[str | int, ...]) -> tuple[Any, str | int]:
    for step in path[:-1]:
        table = table[step]
    table[path[-1]]  # noqa: B018 - si el campo no existe, la función no está
    return table, path[-1]


def _field(*path: str | int) -> tuple[Reader, Writer]:
    """Un solo campo verdadero/falso."""

    def read(table: Table) -> bool:
        parent, key = _walk(table, path)
        return bool(parent[key])

    def write(table: Table, value: bool) -> None:
        parent, key = _walk(table, path)
        parent[key] = value

    return read, write


def _read_wdr(table: Table) -> bool:
    return table[0][0]["Mode"] == "WideDynamic"


def _write_wdr(table: Table, value: bool) -> None:
    for item in table[0]:
        item["Mode"] = "WideDynamic" if value else "Off"


def _audio_tracks(table: Table) -> list[dict[str, Any]]:
    return [
        track
        for group in ("MainFormat", "ExtraFormat")
        for track in table[0].get(group) or []
        if "AudioEnable" in track
    ]


def _read_audio(table: Table) -> bool:
    return bool(_audio_tracks(table)[0]["AudioEnable"])


def _write_audio(table: Table, value: bool) -> None:
    for track in _audio_tracks(table):
        track["AudioEnable"] = value


def _read_record(table: Table) -> bool:
    """Graba siempre si el segundo tramo horario de todos los días está activo."""
    return all(day[1].split(" ", 1)[0] == "1" for day in table[0]["TimeSection"][:7])


def _write_record(table: Table, value: bool) -> None:
    for day in table[0]["TimeSection"]:
        day[1] = f"{int(value)} {day[1].split(' ', 1)[1]}"


def _read_flip(table: Table) -> bool:
    return bool(table[0]["Flip"])


def _write_flip(table: Table, value: bool) -> None:
    mirrored = _read_mirror(table)
    table[0]["Flip"], table[0]["Mirror"] = value, value != mirrored


def _read_mirror(table: Table) -> bool:
    """Espejo. Invertir la imagen usa los dos campos: hay espejo cuando no coinciden."""
    return bool(table[0]["Mirror"]) != bool(table[0]["Flip"])


def _write_mirror(table: Table, value: bool) -> None:
    table[0]["Mirror"] = value != bool(table[0]["Flip"])


def _title(name: str) -> tuple[Reader, Writer]:
    """Texto sobre la imagen: en lo que se graba y en lo que se mira."""

    def write(table: Table, value: bool) -> None:
        for key in ("EncodeBlend", "PreviewBlend"):
            if key in table[0][name]:
                table[0][name][key] = value

    return _field(0, name, "EncodeBlend")[0], write


# La sirena y la alarma sonora al detectar son el mismo ajuste en la cámara.
_VOICE = ("MotionDetect", *_field(0, "EventHandler", "VoiceEnable"))

# Función → (tabla, leer, escribir). "flip" es la imagen invertida.
SETTINGS: dict[str, tuple[str, Reader, Writer]] = {
    "motionDetect": ("MotionDetect", *_field(0, "Enable")),
    "smdHuman": ("SmartMotionDetect", *_field(0, "ObjectTypes", "Human")),
    "smdAnimal": ("SmartMotionDetect", *_field(0, "ObjectTypes", "Animal")),
    "smdVehicle": ("SmartMotionDetect", *_field(0, "ObjectTypes", "Vehicle")),
    "smartTrack": ("SmartMotionDetect", *_field(0, "SmartTrack")),
    "linkageSiren": _VOICE,
    "linkDevAlarm": _VOICE,
    "abAlarmSound": ("AudioDetect", *_field(0, "IntensityDetect")),
    "closeCamera": ("AELensMask", *_field(0, "Status")),
    "wideDynamic": ("VideoInBacklight", _read_wdr, _write_wdr),
    "audioEncodeControl": ("Encode", _read_audio, _write_audio),
    "localRecord": ("Record", _read_record, _write_record),
    "flip": ("VideoImageControl", _read_flip, _write_flip),
    "mirror": ("VideoImageControl", _read_mirror, _write_mirror),
    "noiseFilter": ("AudioInDenoise", *_field(0, "enable")),
    "timeTitle": ("VideoWidget", *_title("TimeTitle")),
    "nameTitle": ("VideoWidget", *_title("ChannelTitle")),
}
_MISSING = (KeyError, IndexError, TypeError, AttributeError, ValueError, StopIteration)
# Reglas inteligentes (tabla VideoAnalyseRule) → aviso que se ofrece.
RULES = {"CrossLineDetection": "line", "CrossRegionDetection": "region"}

_BRIGHTNESS = ("NearLight", "MiddleLight", "FarLight")
_FULL = 100


@dataclass(frozen=True)
class Choice:
    """Ajuste con lista de opciones: valor de la cámara → opción que se muestra."""

    table: str
    options: dict[str, str]
    rows: Callable[[Table], list[dict[str, Any]]]  # una fila por perfil (día, noche, general)
    field: str = "Mode"

    def read(self, table: Table) -> str | None:
        return self.options.get(self.rows(table)[0][self.field])

    def write(self, table: Table, option: str) -> None:
        raw = next(key for key, name in self.options.items() if name == option)
        if self.table == "Lighting_V2" and _light_first(table, self.rows(table)[0]["LightType"], raw):
            return
        for row in self.rows(table):
            row[self.field] = raw
            if self.field == "LightingMode" and isinstance(row.get("SchemeSchedule"), dict):
                row["SchemeSchedule"]["Enable"] = False  # el horario pisaría lo elegido


def _profiles(table: Table) -> list[dict[str, Any]]:
    return [row for row in table[0] if isinstance(row, dict)]


class RebootDay(Choice):
    """Reinicio programado: el día y el permiso son dos campos y tienen que ir juntos."""

    def read(self, table: Table) -> str | None:
        return super().read(table) if table["AutoRebootEnable"] else "never"

    def write(self, table: Table, option: str) -> None:
        super().write(table, option)
        table["AutoRebootEnable"] = option != "never"


REBOOT_DAYS = {
    -1: "never", 7: "daily", 1: "monday", 2: "tuesday", 3: "wednesday", 4: "thursday", 5: "friday", 6: "saturday",
    0: "sunday",
}


class AudioCodec(Choice):
    """Formato del audio. Cada uno va con su frecuencia de muestreo."""

    def write(self, table: Table, option: str) -> None:
        if self.read(table) == option:
            return
        super().write(table, option)
        for row in self.rows(table):
            if row["Compression"] in _FREQUENCIES:
                row["Frequency"] = _FREQUENCIES[row["Compression"]]


_FREQUENCIES = {"AAC": 16000, "G.711A": 8000, "G.711Mu": 8000}


def _light_rows(kind: str) -> Callable[[Table], list[dict[str, Any]]]:
    """Filas de una luz, por su tipo: el orden cambia según el modelo."""
    return lambda table: [row for profile in table[0] for row in profile if row.get("LightType") == kind]


def _light_first(table: Table, kind: str, mode: str) -> bool:
    """DH-P3F: trae una fila de la misma luz por cada modo (automático y manual).

    No guarda un cambio de Mode: se pone primera la fila del modo pedido, que es la que se lee.
    Devuelve False si la cámara no es de esas.
    """
    places: list[tuple[list[Any], list[int], int]] = []
    for profile in table[0]:
        found = [i for i, row in enumerate(profile) if row.get("LightType") == kind]
        modes = [profile[i].get("Mode") for i in found]
        if len(set(modes)) < 2 or mode not in modes:
            return False
        places.append((profile, found, modes.index(mode)))
    for profile, found, chosen in places:
        first, other = found[0], found[chosen]
        profile[first], profile[other] = profile[other], profile[first]
    return bool(places)


def _main_video(table: Table) -> list[dict[str, Any]]:
    """Video principal: una fila por tipo de grabación (normal, movimiento, alarma)."""
    return [row["Video"] for row in table[0]["MainFormat"] if isinstance(row.get("Video"), dict)]


def _sub_video(table: Table) -> list[dict[str, Any]]:
    """Video liviano: la primera fila. Las otras son de videos que casi ninguna cámara tiene."""
    return [table[0]["ExtraFormat"][0]["Video"]]


VIDEO_FORMAT = "cam_video_format"
AUDIO_CODEC = "cam_audio_codec"
# Posición en esta lista = número que guarda la cámara (documentación de la API HTTP de Dahua).
TIME_ZONES = tuple(f"GMT{item}" for item in (
    "+00:00", "+01:00", "+02:00", "+03:00", "+03:30", "+04:00", "+04:30", "+05:00", "+05:30", "+05:45", "+06:00",
    "+06:30", "+07:00", "+08:00", "+09:00", "+09:30", "+10:00", "+11:00", "+12:00", "+13:00", "-01:00", "-02:00",
    "-03:00", "-03:30", "-04:00", "-05:00", "-06:00", "-07:00", "-08:00", "-09:00", "-10:00", "-11:00", "-12:00",
))
# Resoluciones que las cámaras nombran sin decir la medida.
_SIZES = {"1080P": "1920x1080", "720P": "1280x720", "D1": "704x576", "VGA": "640x480", "CIF": "352x288", "QVGA": "320x240"}
_SIZES_NTSC = {"D1": "704x480", "CIF": "352x240"}


class Resolution(Choice):
    """Tamaño de la imagen. Las opciones son las que declara cada cámara."""

    def read(self, table: Table) -> str | None:
        row = self.rows(table)[0]
        return f"{row['Width']}x{row['Height']}"

    def write(self, table: Table, option: str) -> None:
        width, height = map(int, option.split("x"))
        name = next((key for key, size in (*_SIZES.items(), *_SIZES_NTSC.items()) if size == option), option)
        for row in self.rows(table):
            row["Width"], row["Height"] = width, height
            if "CustomResolutionName" in row:
                row["CustomResolutionName"] = name


def resolutions(definition: dict[str, Any], stream: int) -> list[str]:
    """Las que la cámara declara para ese video (0: principal, 1: baja resolución)."""
    sizes = _SIZES | (_SIZES_NTSC if definition.get("DefaultVideoStandard") == "NTSC" else {})
    try:
        names = [str(name).upper() for name in definition["EncodingResolutionLimit"][stream]]
    except _MISSING:
        return []
    found = [sizes.get(name, name.lower()) for name in names]
    return list(dict.fromkeys(size for size in found if re.fullmatch(r"\d+x\d+", size)))


_RATE_CONTROL = {"CBR": "cbr", "VBR": "vbr"}
_LIGHT_MODES = {"Auto": "auto", "Manual": "on", "Off": "off"}
WHITE, INFRARED = "WhiteLight", "InfraredLight"
SCHEME_WHITE = "white"
CHOICES: dict[str, Choice] = {
    "cam_light_scheme": Choice(
        "LightingScheme",
        {"AIMode": "smart", "InfraredMode": "infrared", "WhiteMode": SCHEME_WHITE},
        _profiles,
        "LightingMode",
    ),
    "cam_white_mode": Choice("Lighting_V2", _LIGHT_MODES, _light_rows(WHITE)),
    "cam_infrared_mode": Choice("Lighting_V2", _LIGHT_MODES, _light_rows(INFRARED)),
    "cam_day_night": Choice(
        "VideoInDayNight", {"Brightness": "auto", "Color": "color", "BlackWhite": "black_white"}, _profiles
    ),
    "cam_smart_sensitivity": Choice(
        "SmartMotionDetect", {"Low": "low", "Middle": "medium", "High": "high"}, lambda table: [table[0]], "Sensitivity"
    ),
    VIDEO_FORMAT: Choice("Encode", {"H.264": "h264", "H.265": "h265"}, _main_video, "Compression"),
}
# Solo en una cámara directa: en un grabador o un portero, estas tablas son del equipo.
DIRECT_CHOICES: dict[str, Choice] = {
    "cam_main_resolution": Resolution("Encode", {}, _main_video),
    "cam_sub_resolution": Resolution("Encode", {}, _sub_video),
    "cam_main_bitrate_control": Choice("Encode", _RATE_CONTROL, _main_video, "BitRateControl"),
    "cam_sub_bitrate_control": Choice("Encode", _RATE_CONTROL, _sub_video, "BitRateControl"),
    AUDIO_CODEC: AudioCodec(
        "Encode", {"AAC": "aac", "G.711A": "g711a", "G.711Mu": "g711mu", "PCM": "pcm"},
        lambda table: [track["Audio"] for track in _audio_tracks(table)], "Compression",
    ),
    "cam_reboot_day": RebootDay("AutoMaintain", REBOOT_DAYS, lambda table: [table], "AutoRebootDay"),
    "cam_time_zone": Choice("NTP", dict(enumerate(TIME_ZONES)), lambda table: [table], "TimeZone"),
}


@dataclass(frozen=True)
class Number:
    """Ajuste numérico: dónde está y entre qué valores."""

    table: str
    path: tuple[str | int, ...]
    minimum: int = 0
    maximum: int = 100

    def read(self, table: Table) -> int:
        parent, key = _walk(table, self.path)
        return int(parent[key])

    def write(self, table: Table, value: int) -> None:
        parent, key = _walk(table, self.path)
        parent[key] = value


GOP_MAX = 150


@dataclass(frozen=True)
class VideoNumber:
    """Cuadros por segundo o bitrate de un video.

    La cámara no informa entre qué valores: los de acá solo ordenan el control y decide ella.
    """

    rows: Callable[[Table], list[dict[str, Any]]]
    field: str
    minimum: int
    maximum: int
    table: str = "Encode"

    def read(self, table: Table) -> int:
        return int(self.rows(table)[0][self.field])

    def write(self, table: Table, value: int) -> None:
        for row in self.rows(table):
            if self.field == "FPS" and row.get("GOP") and row["FPS"]:
                # El cuadro completo sigue saliendo cada la misma cantidad de segundos.
                row["GOP"] = min(GOP_MAX, max(1, round(row["GOP"] * value / row["FPS"])))
            row[self.field] = value


VIDEO_NUMBERS = {
    "cam_main_fps": VideoNumber(_main_video, "FPS", 1, 30),
    "cam_main_bitrate": VideoNumber(_main_video, "BitRate", 32, 8192),
    "cam_sub_fps": VideoNumber(_sub_video, "FPS", 1, 30),
    "cam_sub_bitrate": VideoNumber(_sub_video, "BitRate", 32, 4096),
}
DIRECT_NUMBERS = {
    **VIDEO_NUMBERS,
    "cam_reboot_hour": Number("AutoMaintain", ("AutoRebootHour",), 0, 23),
    "cam_reboot_minute": Number("AutoMaintain", ("AutoRebootMinute",), 0, 59),
}
IMAGE_NUMBERS = {
    "cam_brightness": Number("VideoColor", (0, 0, "Brightness")),
    "cam_contrast": Number("VideoColor", (0, 0, "Contrast")),
    "cam_saturation": Number("VideoColor", (0, 0, "Saturation")),
    "cam_gamma": Number("VideoColor", (0, 0, "Gamma")),
    "cam_hue": Number("VideoColor", (0, 0, "Hue")),
}
MICROPHONE_VOLUME = "volume_microphone"
# Lo que no tiene sentido en una cámara que declara no tener micrófono.
MICROPHONE_SETTINGS = ("audioEncodeControl", "noiseFilter", "abAlarmSound")
SPEAKER_VOLUME = "volume_speaker"
AUDIO_NUMBERS = {
    MICROPHONE_VOLUME: Number("AudioInputVolume", (0,)),
    SPEAKER_VOLUME: Number("AudioOutputVolume", (0,)),
}
# Qué parte de la zona tiene que cambiar para avisar (la sensibilidad es cuánto tiene que cambiar).
DETECTION_NUMBERS = {"cam_motion_threshold": Number("MotionDetect", (0, "MotionDetectWindow", 0, "Threshold"))}


def light_level(table: Table) -> int:
    """Brillo de la luz blanca (0-100). KeyError si la luz no existe."""
    row = _light_rows(WHITE)(table)[0]
    return int(next(row[name] for name in _BRIGHTNESS if row.get(name))[0]["Light"])


def _light_modes(definition: dict[str, Any], video: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Lo que declara de sus luces y los modos de cada una. Vacío si no tiene.

    Está en uno de dos lugares, a veces incompleto en el primero, y con tres formatos.
    """
    for lights in (definition.get("LightingControl"), video.get("LightingControl")):
        if not isinstance(lights, dict) or not lights.get("Support"):
            continue
        if modes := lights.get("ModeListComplex"):
            return lights, modes
        if modes := lights.get("ModeList"):
            return lights, {lights.get("LightType"): modes}
        if modes := lights.get("Modes"):  # HDW1239T1P-LED, firmware 2.800
            return lights, {kind: modes for kind in lights.get("LightTypeComplex") or []}
    return {}, {}


def offered(definition: dict[str, Any], video: dict[str, Any]) -> tuple[dict[str, list[str]], set[str]]:
    """Listas (con sus opciones) y ajustes de imagen que la cámara declara tener.

    Que la tabla exista no alcanza: hay cámaras sin luces que igual traen la tabla llena.
    """
    choices: dict[str, list[str]] = {}

    def add(key: str, raw: Any) -> None:
        # Firmware 2.800: "AdjustBrightness" es el modo manual (en la tabla se guarda "Manual").
        admitted = {"Manual" if value == "AdjustBrightness" else value for value in raw or []}
        found = [name for value, name in CHOICES[key].options.items() if value in admitted]
        if len(found) > 1:
            choices[key] = found

    lights, modes = _light_modes(definition, video)
    if modes:
        add("cam_white_mode", modes.get(WHITE))
        add("cam_infrared_mode", modes.get(INFRARED))
        scheme = video.get("LightingMixSolution") or lights.get("MixLightSolution") or {}
        if scheme.get("Support"):
            add("cam_light_scheme", scheme.get("LightingScheme"))
    choices["cam_smart_sensitivity"] = list(CHOICES["cam_smart_sensitivity"].options.values())  # si tiene la tabla
    if not video:
        # No contesta qué ajustes de imagen tiene (DH-P3F, DH-H3A): alcanza con que traiga la tabla.
        choices["cam_day_night"] = list(CHOICES["cam_day_night"].options.values())
        return choices, {*IMAGE_NUMBERS, *DETECTION_NUMBERS} - {"cam_hue"}  # el tono, solo si lo declara
    day_night = video.get("VideoInDayNight") or {}
    if day_night.get("Support"):
        add("cam_day_night", day_night.get("Modes"))
    color = video.get("VideoInColor") or {}
    return choices, {
        key for key, item in IMAGE_NUMBERS.items() if color.get("Support") and color.get(item.path[-1])
    } | set(DETECTION_NUMBERS)


SILENT_MAX = 2  # ajustes seguidos sin contestar, sin ninguno leído: no vale la pena seguir


def _codecs(encode: Table) -> dict[str, str]:
    """Formato (H.264, H.265...) del video principal y del liviano."""
    found: dict[str, str] = {}
    for key, group in (("main", "MainFormat"), ("sub", "ExtraFormat")):
        try:
            found[key] = str(encode[0][group][0]["Video"]["Compression"]).upper()
        except _MISSING:
            continue
    return found


def _warnings(tables: dict[str, Table]) -> set[str]:
    """Avisos que la cámara tiene activados: reglas inteligentes y cámara tapada."""
    found: set[str] = set()
    try:
        rules = tables["VideoAnalyseRule"][0]
        for rule in rules if isinstance(rules, list) else []:
            if isinstance(rule, dict) and rule.get("Enable") and rule.get("Type") in RULES:
                found.add(RULES[rule["Type"]])
    except _MISSING:
        pass
    try:
        if tables["BlindDetect"][0].get("Enable"):
            found.add("blind")
    except _MISSING:
        pass
    return found


def _rules(table: Table) -> dict[int, tuple[str, bool]]:
    """Reglas dibujadas en la cámara (cruce de línea, intrusión, merodeo...): lugar → nombre y si está activa."""
    try:
        return {
            index: (str(rule.get("Name") or rule["Type"]), bool(rule.get("Enable")))
            for index, rule in enumerate(table[0])
            if isinstance(rule, dict) and rule.get("Type") and rule.get("Class", "Normal") == "Normal"
        }
    except _MISSING:
        return {}


def sensitivity_level(value: int) -> int:
    """Sensibilidad de la cámara (0-100) al nivel 1-5 que muestra la app."""
    return min(5, max(1, -(-(value + 1) // 20)))


def same_setting(key: str) -> list[str]:
    """Funciones que cambian juntas con esta (comparten el campo de la cámara)."""
    return [key, *(k for k, item in SETTINGS.items() if k != key and item is SETTINGS.get(key))]


class CameraControl:
    """Lee y cambia los ajustes de la cámara, y la mueve, por la conexión local."""

    settings = {**SETTINGS, "ntp": ("NTP", *_field("Enable"))}
    number_fields = {**IMAGE_NUMBERS, **DETECTION_NUMBERS, **AUDIO_NUMBERS, **DIRECT_NUMBERS}
    no_microphone = False  # solo si la cámara lo declara
    choice_fields = {**CHOICES, **DIRECT_CHOICES}
    extra_tables: tuple[str, ...] = ("Encode", "VideoAnalyseRule", "BlindDetect")
    channel = 0  # en un grabador, el número de canal
    has_lenses = True  # puede tener más de un lente (en un grabador, cada lente es un canal)

    def __init__(self, local: CameraLocal) -> None:
        self._local = local
        self._lock = asyncio.Lock()  # leer-cambiar-guardar de a uno
        self._ptz_lock = asyncio.Lock()
        self.codecs: dict[str, str] = {}  # "main" y "sub": formato del video
        self.warnings: set[str] = set()  # avisos propios que la cámara tiene configurados
        self.rules: dict[int, tuple[str, bool]] = {}
        self.choices: dict[str, str | None] = {}
        self.options: dict[str, list[str]] = {}  # opciones que admite cada lista
        self.numbers: dict[str, int] = {}
        self.limits: dict[str, tuple[int, int]] = {}
        self.ntp_server: str | None = None
        self._fps_max = 30
        self.light: int | None = None  # brillo cargado de la luz blanca, si tiene
        self._offered: tuple[dict[str, list[str]], set[str]] | None = None
        self._mirrors = False
        self.has_talk = False  # declara salida de audio: se le puede hablar
        self.lenses: list[str] = []  # nombre de los otros lentes, si tiene más de uno
        self.lens_codecs: list[dict[str, str]] = []

    @property
    def ready(self) -> bool:
        return self._local.connected

    async def _call(self, method: str, params: Any, object_id: int | None = None) -> Any:
        reply = await self._local.async_call(method, params, object_id)
        if reply.get("result") is False:
            raise LocalError(f"{method}: la cámara no aceptó la orden")
        return reply

    # --- Ajustes ---

    async def _table(self, name: str) -> Table:
        reply = await self._call("configManager.getConfig", {"name": name})
        table = (reply.get("params") or {}).get("table")
        if table is None:
            raise LocalError(f"{name}: la cámara no tiene esta configuración")
        return table

    async def async_read(self) -> tuple[dict[str, bool], int | None]:
        """Todos los ajustes que la cámara informa y el nivel de sensibilidad."""
        tables: dict[str, Table] = {}
        failure: LocalError | None = None
        silent = 0
        if self._offered is None:
            definition = await self._declared("magicBox.getProductDefinition", None, "definition")
            video = await self._declared("devVideoInput.getCapsEx", {"channel": self.channel}, "caps")
            options, found = offered(definition, video)
            # Hay cámaras sin micrófono que igual traen las tablas: no se ofrece si declaran cero.
            # En un grabador ese dato es del grabador, no de sus cámaras: ahí no se mira.
            self.no_microphone = MICROPHONE_VOLUME in self.number_fields and definition.get("AudioInputChannels") == 0
            self.has_talk = self.has_lenses and str(definition.get("AudioOutputChannels") or 0) != "0"
            if self.has_lenses:  # cámara directa: en un grabador, el formato se cambia en la cámara
                options[VIDEO_FORMAT] = list(CHOICES[VIDEO_FORMAT].options.values())
                options |= {key: list(item.options.values()) for key, item in DIRECT_CHOICES.items()}
                options[AUDIO_CODEC] = [] if self.no_microphone else await self._async_audio_codecs()
                options["cam_main_resolution"] = resolutions(definition, 0)
                options["cam_sub_resolution"] = resolutions(definition, 1)
                options = {key: names for key, names in options.items() if len(names) > 1}
                found |= set(DIRECT_NUMBERS)
                if definition.get("DefaultVideoStandard") == "PAL":
                    self._fps_max = 25
            if self.has_lenses and str(definition.get("VideoInputChannels")) not in ("None", "0", "1"):
                self.lenses = await self._async_lenses()
            if not self.no_microphone:
                found.add(MICROPHONE_VOLUME)  # si trae la tabla
            if SPEAKER_VOLUME in self.number_fields and await self.async_has_speaker():
                found.add(SPEAKER_VOLUME)  # hay cámaras sin parlante que igual traen la tabla
            self._offered = options, found & set(self.number_fields)
            # La DH-P3F guarda el espejo y la imagen no cambia: solo se ofrece si lo declara.
            self._mirrors = bool((video.get("VideoImageControl") or {}).get("Mirror"))
        self.options, numbers = self._offered
        names = [item[0] for item in self.settings.values()]
        names += [self.choice_fields[key].table for key in self.options]
        names += [self.number_fields[key].table for key in numbers]
        for name in dict.fromkeys((*names, *self.extra_tables)):
            try:
                async with self._lock:
                    tables[name] = await self._table(name)
            except LocalClosedError:
                raise
            except LocalError as err:
                failure = err
                silent += isinstance(err, LocalTimeoutError)
                if silent >= SILENT_MAX and not tables:
                    # Contestó quién es (respuestas cortas) y se calla con las largas.
                    raise LocalTimeoutError(
                        "no llegan las respuestas largas; si se entra por VPN, bajar su MTU a 1280"
                    ) from err
        if failure is not None and not tables:
            raise failure  # no es que no tenga ajustes: la sesión no sirve
        self.codecs = _codecs(tables.get("Encode"))
        if self.lenses and isinstance(encode := tables.get("Encode"), list):
            self.lens_codecs = [_codecs([row]) for row in encode[1:]]
        self.warnings = _warnings(tables)
        self.rules = _rules(tables.get("VideoAnalyseRule"))
        self._read_extras(tables, numbers)
        values: dict[str, bool] = {}
        for key, (name, read, _write) in self.settings.items():
            if (key == "mirror" and not self._mirrors) or (self.no_microphone and key in MICROPHONE_SETTINGS):
                continue
            try:
                values[key] = read(tables[name])
            except _MISSING:
                continue
        try:
            level = sensitivity_level(int(tables["MotionDetect"][0]["MotionDetectWindow"][0]["Sensitive"]))
        except _MISSING:
            level = None
        return values, level

    async def _async_audio_codecs(self) -> list[str]:
        """Formatos de audio que la cámara declara admitir."""
        where = {"channel": 0, "stream": 0}
        try:
            created = (await self._call("devAudioEncode.factory.instance", where))["result"]
            found = (await self._call("devAudioEncode.getCaps", where, created))["params"]["caps"]["SourceType"]
            return [name for raw, name in DIRECT_CHOICES[AUDIO_CODEC].options.items() if raw in found]
        except LocalClosedError:
            raise
        except (LocalError, *_MISSING):
            return []

    async def _async_lenses(self) -> list[str]:
        """Nombre del segundo lente en adelante. El primero es la cámara misma."""
        try:
            titles = await self._table("ChannelTitle")
            return [str(item.get("Name") or "").strip() for item in titles[1:]]
        except LocalClosedError:
            raise
        except (LocalError, *_MISSING):
            return []

    async def _declared(self, method: str, params: Any, key: str) -> dict[str, Any]:
        """Lo que la cámara declara de sí misma, o {} si no contesta esa pregunta."""
        try:
            found = (await self._call(method, params)).get("params") or {}
            found = found.get(key) or found
        except LocalClosedError:
            raise
        except (LocalError, AttributeError):
            return {}
        return found if isinstance(found, dict) else {}

    def _read_extras(self, tables: dict[str, Table], numbers: set[str]) -> None:
        """Luces, día/noche, imagen, video y hora."""
        self.choices, self.numbers, self.limits, self.light = {}, {}, {}, None
        for key in self.options:
            try:
                self.choices[key] = self.choice_fields[key].read(tables[self.choice_fields[key].table])
            except _MISSING:
                continue
        for key in numbers:
            try:
                field = self.number_fields[key]
                value = self.numbers[key] = field.read(tables[field.table])
            except _MISSING:
                continue
            maximum = self._fps_max if key.endswith("_fps") else field.maximum
            self.limits[key] = field.minimum, max(maximum, value) if key in VIDEO_NUMBERS else maximum
        server = tables["NTP"].get("Address") if isinstance(tables.get("NTP"), dict) else None
        self.ntp_server = server if isinstance(server, str) else None
        try:
            if "on" in self.options.get("cam_white_mode", ()):
                self.light = light_level(tables["Lighting_V2"])
        except _MISSING:
            pass

    async def async_choose(self, key: str, option: str) -> None:
        choice = self.choice_fields[key]
        await self._async_change(
            choice.table, lambda table: choice.write(table, option), lambda table: choice.read(table) == option
        )
        if key == VIDEO_FORMAT:  # el video en vivo y el botón para hablar dependen de esto: sin esperar la relectura
            self.codecs["main"] = next(raw for raw, name in choice.options.items() if name == option)

    async def async_set_number(self, key: str, value: int) -> None:
        field = self.number_fields[key]
        seen: list[int] = []

        def done(table: Table) -> bool:
            seen.append(field.read(table))
            return seen[-1] == value

        try:
            await self._async_change(field.table, lambda table: field.write(table, value), done)
        except LocalError as err:
            if key not in VIDEO_NUMBERS or not seen or seen[-1] == self.numbers.get(key):
                raise
            self.numbers[key] = seen[-1]  # fuera de lo que admite: guardó lo más parecido
            raise LocalError(f"la cámara no admite ese valor y dejó: {seen[-1]}") from err

    async def async_set_ntp(self, enable: bool, zone: str | None = None) -> None:
        """Hora automática. Con la zona equivocada, prenderla dejaría mal la hora: van juntas."""

        def write(table: Table) -> None:
            table["Enable"] = enable
            if zone in TIME_ZONES and "TimeZone" in table:
                table["TimeZone"] = TIME_ZONES.index(zone)

        def done(table: Table) -> bool:
            wanted = deepcopy(table)
            write(wanted)
            return wanted == table

        await self._async_change("NTP", write, done)

    async def async_set_ntp_server(self, server: str) -> None:
        def write(table: Table) -> None:
            table["Address"] = server

        await self._async_change("NTP", write, lambda table: table["Address"] == server)

    async def async_light(self, mode: str, level: int | None = None) -> None:
        """Luz blanca: modo y, si se pide, brillo."""
        choice = CHOICES["cam_white_mode"]

        def write(table: Table) -> None:
            choice.write(table, mode)
            for row in choice.rows(table) if level is not None else ():
                next(row[name] for name in _BRIGHTNESS if row.get(name))[0]["Light"] = level

        await self._async_change(
            "Lighting_V2",
            write,
            lambda table: choice.read(table) == mode and (level is None or light_level(table) == level),
        )

    async def _async_change(
        self, name: str, change: Callable[[Table], None], done: Callable[[Table], bool]
    ) -> None:
        """Cambia una tabla y comprueba con done que la cámara lo haya guardado.

        No se compara la tabla entera: algunos equipos acomodan solos otros campos.
        """
        async with self._lock:
            table = await self._table(name)
            wanted = deepcopy(table)
            try:
                change(wanted)
            except _MISSING as err:
                raise LocalError(f"{name}: formato no conocido en esta cámara") from err
            if wanted == table:
                return
            await self._save(name, wanted)
            for wait in (0.1, 0.5, 1.0):
                await asyncio.sleep(wait)
                try:
                    if done(await self._table(name)):
                        return
                except _MISSING:
                    continue
            raise LocalError(f"{name}: la cámara no guardó el cambio")

    async def _save(self, name: str, table: Table) -> None:
        await self._call("configManager.setConfig", {"name": name, "table": table, "options": []})

    async def async_set(self, key: str, value: bool) -> None:
        if key not in self.settings:
            raise LocalError(f"{key}: no está disponible por la red local")
        name, read, write = self.settings[key]
        await self._async_change(name, lambda table: write(table, value), lambda table: read(table) == value)

    async def async_set_rule(self, index: int, enable: bool) -> None:
        """Un solo campo: la tabla de reglas es muy grande para mandarla entera."""
        table = "VideoAnalyseRule"
        async with self._lock:
            await self._call(
                "configManager.setConfig",
                {"name": f"{table}[{self.channel}][{index}].Enable", "table": enable, "options": []},
            )
            for wait in (0.1, 0.5, 1.0):
                await asyncio.sleep(wait)
                self._forget(table)
                found = _rules([(await self._table(table))[0]]).get(index)
                if found is not None and found[1] == enable:
                    return
        raise LocalError(f"{table}: la cámara no guardó el cambio")

    def _forget(self, name: str) -> None:
        """Una cámara no guarda lecturas; un grabador, sí."""

    async def async_set_sensitivity(self, level: int) -> None:
        value, name = _SENSITIVITY[level]

        def windows(table: Table) -> None:
            for window in table[0]["MotionDetectWindow"]:
                window["Sensitive"] = value

        def smart(table: Table) -> None:
            table[0]["Sensitivity"] = name

        await self._async_change(
            "MotionDetect", windows, lambda table: table[0]["MotionDetectWindow"][0]["Sensitive"] == value
        )
        try:
            await self._async_change("SmartMotionDetect", smart, lambda table: table[0]["Sensitivity"] == name)
        except LocalClosedError:
            raise
        except LocalError:
            pass  # sin detección inteligente: alcanza con la de movimiento

    # --- Movimiento y posiciones ---

    async def _ptz(self, method: str, params: dict[str, Any] | None = None) -> Any:
        created = await self._call(_PTZ, {"channel": self.channel})
        return await self._call(f"ptz.{method}", {"channel": self.channel, **(params or {})}, created["result"])

    async def async_ptz(self, method: str) -> Any:
        """Una lectura del movimiento."""
        return await self._ptz(method)

    async def async_ptz_order(self, code: str, arg1: int = 0, arg2: int = 0, arg3: int = 0) -> None:
        """Una orden que termina sola: ir a una posición, iniciar o parar un recorrido."""
        async with self._ptz_lock:
            await self._ptz("start", {"code": code, "arg1": arg1, "arg2": arg2, "arg3": arg3, "arg4": 0})

    async def async_ptz_caps(self) -> dict[str, Any]:
        return await self._declared("ptz.getCurrentProtocolCaps", {"channel": self.channel}, "caps")

    async def async_table(self, name: str) -> Table:
        async with self._lock:
            return await self._table(name)

    async def async_set_field(self, name: str, key: str, value: Any) -> None:
        def write(table: Table) -> None:
            table[0][key] = value

        await self._async_change(name, write, lambda table: table[0][key] == value)

    async def async_move(self, code: str, duration: float, speed: int = PTZ_SPEED) -> None:
        """Mueve la cantidad de segundos pedida. Siempre manda la orden de parar."""
        args = (0, 1) if code.startswith(("Zoom", "Focus")) else (speed, speed)
        params = {"code": code, "arg1": args[0], "arg2": args[1], "arg3": 0, "arg4": 0}
        async with self._ptz_lock:
            await self._ptz("start", params)
            try:
                await asyncio.sleep(duration)
            finally:
                await asyncio.shield(self._ptz("stop", params))

    async def async_presets(self) -> dict[int, str]:
        reply = await self._ptz("getPresets")
        return {
            int(item["Index"]): str(item.get("Name") or item["Index"])
            for item in (reply.get("params") or {}).get("presets") or []
            if isinstance(item, dict) and item.get("Index") is not None
        }

    async def async_goto_preset(self, index: int) -> None:
        await self._ptz("gotoPreset", {"index": index, "speed": PTZ_SPEED})

    async def async_save_preset(self, index: int, name: str) -> None:
        await self._ptz("setPreset", {"index": index, "name": name})

    async def async_ptz_reset(self) -> None:
        try:
            await self._ptz("reset")
        except LocalTimeoutError:
            pass  # contesta recién al terminar (más de 10 s): ya está recalibrando

    # --- Equipo ---

    async def async_identity(self) -> dict[str, Any]:
        """Serie, modelo, versión y nombre de la cámara."""
        serial = (await self._call("magicBox.getSerialNo", None)).get("params") or {}
        if not serial.get("sn"):
            raise LocalError("la cámara no informó su número de serie")
        identity = {"deviceId": str(serial["sn"]), "catalog": "IPC"}
        try:
            kind = (await self._call("magicBox.getDeviceType", None)).get("params") or {}
            identity["deviceModel"] = kind.get("type")
            version = (await self._call("magicBox.getSoftwareVersion", None)).get("params") or {}
            identity["deviceVersion"] = (version.get("version") or {}).get("Version")
            name = (await self._table("General")).get("MachineName")
        except LocalClosedError:
            raise
        except (LocalError, AttributeError):
            name = None
        identity["deviceName"] = f"{name or identity.get('deviceModel') or identity['deviceId']} (Local)"
        return identity

    async def async_has_speaker(self) -> bool:
        """¿Tiene sirena (parlante) que se pueda prender?

        Informar el estado no alcanza: hay cámaras que lo contestan sin tener parlante.
        """
        try:
            caps = (await self._call("CoaxialControlIO.getCaps", {"channel": self.channel})).get("params") or {}
            caps = caps.get("caps") or caps
            if "SupportControlSpeaker" in caps:
                return bool(caps["SupportControlSpeaker"])
        except LocalClosedError:
            raise
        except (LocalError, AttributeError, TypeError):
            pass
        try:
            reply = await self._call("CoaxialControlIO.getStatus", {"channel": self.channel})
        except LocalClosedError:
            raise
        except LocalError:
            return False
        return "Speaker" in ((reply.get("params") or {}).get("status") or {})

    async def async_storage(self) -> tuple[str, float | None]:
        """Estado de la tarjeta SD y porcentaje ocupado."""
        # Sin tarjeta contesta result=false con la lista vacía: no es una falla.
        params = (await self._local.async_call("storage.getDeviceAllInfo", None)).get("params") or {}
        if (cards := params.get("info")) is None:
            raise LocalError("la cámara no informa la tarjeta SD")
        if not cards:
            return "empty", None
        parts = [part for part in cards[0].get("Detail") or [] if isinstance(part, dict)]
        total = sum(part.get("TotalBytes") or 0 for part in parts)
        used = sum(part.get("UsedBytes") or 0 for part in parts)
        if not total or any(part.get("IsError") for part in parts):
            return "abnormal", None
        return "normal", round(100 * used / total, 1)

    async def async_restart(self) -> None:
        try:
            await self._call("magicBox.reboot", {"delay": 0})
        except LocalClosedError:
            pass  # se reinició antes de contestar

    async def async_siren(self, enable: bool) -> None:
        """Parlante de la cámara. Al prenderlo se comprueba que haya quedado sonando."""
        info = {"Type": SPEAKER, "IO": SWITCH_ON if enable else SWITCH_OFF, "TriggerMode": MANUAL}
        await self._call("CoaxialControlIO.control", {"channel": self.channel, "info": [info]})
        if enable:
            await asyncio.sleep(0.5)
            reply = await self._call("CoaxialControlIO.getStatus", {"channel": self.channel})
            status = (reply.get("params") or {}).get("status") or {}
            if str(status.get("Speaker")).lower() != "on":
                raise LocalError("la cámara no prendió la sirena")
