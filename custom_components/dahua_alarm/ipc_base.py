"""Lo común a las cámaras por DoLynk (ipc.py) y directas por la red local (ipc_lan.py).

Copyright Guillermo Scarantino. Licencia Apache 2.0.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

# Interruptores: (capacidad que debe informar la cámara, clave de traducción).
ABILITIES: dict[str, tuple[str, str]] = {
    "motionDetect": ("AlarmMD", "cam_motion_detect"),
    "smdHuman": ("SMDH", "cam_smd_human"),
    "smdAnimal": ("SMDA", "cam_smd_animal"),
    "smdVehicle": ("SMDV", "cam_smd_vehicle"),
    "smartTrack": ("SmartTrack", "cam_smart_track"),
    "closeCamera": ("CloseCamera", "cam_privacy"),
    "localRecord": ("LocalRecord", "cam_local_record"),
    "breathingLight": ("BreathingLight", "led"),
    "infraredLight": ("InfraredLight", "cam_infrared"),
    "whiteLight": ("WhiteLight", "cam_white_light"),
    "wideDynamic": ("WideDynamic", "cam_wdr"),
    "audioEncodeControl": ("AudioEncodeControl", "cam_microphone"),
    "noiseFilter": ("NoiseFilter", "cam_noise_filter"),
    "playSound": ("PlaySound", "cam_play_sound"),
    "abAlarmSound": ("AudioMutation", "cam_abnormal_sound"),
    "linkageSiren": ("Siren", "cam_linkage_siren"),
    "linkDevAlarm": ("LinkDevAlarm", "cam_link_dev_alarm"),
    "phoneSilence": ("PhoneSilence", "phone_silence"),
    "ringSound": ("RingSound", "ring_sound"),
    "mirror": ("Mirror", "cam_mirror"),
    "timeTitle": ("TimeTitle", "cam_time_title"),
    "nameTitle": ("NameTitle", "cam_name_title"),
    "doorSensor": ("DoorSensor", "door_sensor"),
    "doorOpenAlarm": ("DoorOpenAlarm", "door_open_alarm"),
    "breakInAlarm": ("BreakInAlarm", "door_break_in_alarm"),
    "duressAlarm": ("DuressAlarm", "door_duress_alarm"),
    "alertNoDisk": ("AlertNoDisk", "nvr_alert_no_disk"),
    "alertDiskFailure": ("AlertDiskFailure", "nvr_alert_disk_failure"),
    "alertDiskSpace": ("AlertDiskSpace", "nvr_alert_disk_space"),
    "alertNetwork": ("AlertNetwork", "nvr_alert_network"),
    "alertIp": ("AlertIp", "nvr_alert_ip"),
    "alertLogin": ("AlertLogin", "nvr_alert_login"),
    "beepNoDisk": ("BeepNoDisk", "nvr_beep_no_disk"),
    "beepDiskFailure": ("BeepDiskFailure", "nvr_beep_disk_failure"),
    "beepDiskSpace": ("BeepDiskSpace", "nvr_beep_disk_space"),
    "beepNetwork": ("BeepNetwork", "nvr_beep_network"),
    "beepIp": ("BeepIp", "nvr_beep_ip"),
    "beepLogin": ("BeepLogin", "nvr_beep_login"),
    "overwrite": ("Overwrite", "nvr_overwrite"),
    "autoH265": ("AutoH265", "nvr_auto_h265"),
    "ntp": ("Ntp", "cam_ntp"),
    "screenAlwaysOn": ("ScreenAlwaysOn", "screen_always_on"),
    "regularCruise": ("RegularCruise", "cam_cruise"),
}
# Campos de un aviso que pasan a Home Assistant. El resto queda afuera: el aviso de acceso
# de un portero, por ejemplo, trae la clave y la tarjeta con que se abrió.
EVENT_FIELDS = {
    "Address", "CallID", "Channel", "Count", "Device", "Direction", "Door", "DoorIndex", "Duration",
    "Error", "ErrorCode", "EventType", "Floor", "Index", "Interface", "Level", "LocaleTime", "Lock",
    "LockNum", "Method", "ObjectType", "Partition", "Port", "ReaderID", "Reason", "Relay", "Result",
    "State", "Status", "Type", "UTC",
}
MOTION_KINDS = {"motion", "person", "pet", "vehicle"}
DETECTION_HOLD = 15  # segundos que queda prendida una detección
SNAPSHOT_MIN_INTERVAL = 30  # segundos entre fotos

PTZ_UP, PTZ_DOWN, PTZ_LEFT, PTZ_RIGHT = "0", "1", "2", "3"
PTZ_DURATION = 500  # ms por pulsación


def event_fields(event: dict[str, Any]) -> dict[str, Any]:
    """Los datos de un aviso que se pueden mostrar: solo valores sueltos de EVENT_FIELDS."""
    data = event.get("Data")
    if not isinstance(data, dict):
        return {}
    return {
        key: value for key, value in data.items()
        if key in EVENT_FIELDS and isinstance(value, (str, int, float, bool))
    }


def hide_event(value: Any) -> Any:
    """El aviso para el diagnóstico: quedan los nombres de todos los campos y se tapan sus valores."""
    if isinstance(value, dict):
        return {
            key: item if key in EVENT_FIELDS and not isinstance(item, (dict, list)) else hide_event(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [hide_event(item) for item in value]
    return value if value is None or isinstance(value, bool) else "**oculto**"


@dataclass
class CameraData:
    """Lo último que informó la cámara."""

    details: dict[str, Any] = field(default_factory=dict)
    abilities: dict[str, bool] = field(default_factory=dict)
    presets: dict[int, str] = field(default_factory=dict)
    sensitivity: int | None = None
    sensitivity_levels: list[int] = field(default_factory=list)
    flipped: bool | None = None
    wifi: int | None = None
    sd_status: str | None = None
    sd_used: float | None = None
    choices: dict[str, str | None] = field(default_factory=dict)  # luces, día/noche
    options: dict[str, list[str]] = field(default_factory=dict)
    numbers: dict[str, int] = field(default_factory=dict)  # imagen, volúmenes
    limits: dict[str, tuple[int, int]] = field(default_factory=dict)  # mínimo y máximo de cada número
    rules: dict[int, tuple[str, bool]] = field(default_factory=dict)  # reglas inteligentes: nombre y si está activa
    ntp_server: str | None = None  # de dónde toma la hora
    light: int | None = None  # brillo de la luz blanca, 0-100

    @property
    def online(self) -> bool:
        return str(self.details.get("deviceStatus") or "").lower() == "online"

    @property
    def capabilities(self) -> set[str]:
        """Capacidades del equipo y de su canal, en minúsculas."""
        texts = [self.details.get("deviceAbility") or ""]
        for channel in self.details.get("channels") or []:
            texts.append(channel.get("channelAbility") or "")
        return {item.strip().lower() for text in texts for item in text.split(",") if item.strip()}

    def supports(self, *names: str) -> bool:
        return any(name.lower() in self.capabilities for name in names)


class CameraBaseCoordinator(DataUpdateCoordinator[CameraData]):
    """Detecciones, eventos y foto. Cada conexión agrega cómo lee y cómo manda órdenes."""

    uid: str  # prefijo de los identificadores de sus entidades
    device_id: str
    has_video = True
    view_options = ""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, name: str, interval: int) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {name}",
            update_interval=timedelta(seconds=interval),
        )
        self.detections: dict[str, float] = {}
        self.last_event: dict[str, Any] | None = None
        self.last_picture: tuple[str, datetime] | None = None
        self.siren_until = 0.0
        self.current_preset: int | None = None
        self._listeners_event: list[Callable[[dict[str, Any]], None]] = []
        self._snapshot: bytes | None = None
        self._snapshot_at = 0.0
        self._snapshot_lock = asyncio.Lock()

    def device_info_for(self, info: DeviceInfo) -> DeviceInfo:
        """El dispositivo de sus entidades. Un canal lo cuelga del grabador."""
        return info

    @callback
    def async_listen_events(self, listener: Callable[[dict[str, Any]], None]) -> Callable[[], None]:
        self._listeners_event.append(listener)
        return lambda: self._listeners_event.remove(listener)

    @callback
    def _emit_event(self, event: dict[str, Any]) -> None:
        self.last_event = event
        for listener in list(self._listeners_event):
            listener(event)

    @callback
    def _set_detection(self, kind: str, active: bool, hold: float = DETECTION_HOLD) -> None:
        if not active:
            self.detections.pop(kind, None)
            return
        self.detections[kind] = time.monotonic() + hold
        async_call_later(self.hass, hold + 0.5, self._expire)

    @callback
    def _expire(self, _now: Any = None) -> None:
        now = time.monotonic()
        self.detections = {kind: until for kind, until in self.detections.items() if until > now}
        self.async_update_listeners()

    def is_detected(self, kind: str) -> bool:
        now = time.monotonic()
        kinds = MOTION_KINDS if kind == "motion" else {kind}
        return any(self.detections.get(item, 0) > now for item in kinds)

    def _new_preset(self, limit: int) -> tuple[int, str] | None:
        """Primer número de posición libre y su nombre ("Posicion N")."""
        index = next((n for n in range(1, limit + 1) if n not in self.data.presets), None)
        if index is None:
            return None
        spanish = self.hass.config.language.startswith("es")
        return index, f"{'Posicion' if spanish else 'Position'} {index}"

    def stream_url(self, sub_stream: bool = False) -> str | None:
        """Video en vivo. Por DoLynk no hay una dirección que HA pueda abrir."""
        return None

    @property
    def can_talk(self) -> bool:
        """¿Se puede hablar por la cámara desde el video en vivo?"""
        return False

    @property
    def can_talk_apart(self) -> bool:
        """¿Se le habla por una cámara aparte? (el portero, que queda "en llamada")"""
        return False

    def codec(self, sub_stream: bool = False) -> str | None:
        """Formato del video (H.264, H.265...), si se conoce."""
        return None

    async def async_snapshot(self) -> bytes | None:
        """Foto actual. Como mucho una cada SNAPSHOT_MIN_INTERVAL s; en el medio, la última."""
        async with self._snapshot_lock:
            now = time.monotonic()
            if self._snapshot_at and now - self._snapshot_at < SNAPSHOT_MIN_INTERVAL:
                return self._snapshot
            self._snapshot_at = now
            if content := await self._async_take_picture():
                self._snapshot = content
            elif self._snapshot is None:
                self._snapshot_at = 0.0  # sin ninguna para mostrar, la próxima vez se prueba enseguida
            return self._snapshot

    async def _async_take_picture(self) -> bytes | None:
        raise NotImplementedError

    async def async_picture(self, reference: str) -> bytes | None:
        """Imagen del último aviso."""
        raise NotImplementedError
