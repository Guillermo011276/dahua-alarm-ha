"""Cámara Dahua directa por la red local (puerto privado 37777), sin DoLynk.

Copyright Guillermo Scarantino. Licencia Apache 2.0.

Los avisos llegan solos por la conexión; los ajustes se releen cada tanto y cuando la
cámara informa un cambio. Solo se crea lo que la cámara informa en sus tablas.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote

from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.update_coordinator import UpdateFailed
from homeassistant.util import dt as dt_util

from .const import CONF_LOCAL_HOST, CONF_LOCAL_PASSWORD, CONF_LOCAL_USER, DOMAIN
from .ipc_base import (
    ABILITIES,
    DETECTION_HOLD,
    PTZ_DOWN,
    PTZ_DURATION,
    PTZ_LEFT,
    PTZ_RIGHT,
    PTZ_UP,
    SNAPSHOT_MIN_INTERVAL,
    CameraBaseCoordinator,
    CameraData,
)
from .ipc_control import VIDEO_FORMAT, CameraControl, same_setting
from .ipc_local import CameraLocal
from .ipc_talk import TalkBridge
from .local.dhip import LocalError
from .texts import config_error, shown

_LOGGER = logging.getLogger(__name__)

# Eventos (Code en minúsculas) → detección. "motion" se prende con cualquiera de ellas.
DETECTIONS = {
    "videomotion": "motion",
    "smartmotionhuman": "person",
    "smartmotionvehicle": "vehicle",
    "smartmotionpet": "pet",
    "smartmotionanimal": "pet",
    "animaldetection": "pet",
    "audiomutation": "sound",
    "audioanomaly": "sound",
    "crosslinedetection": "line",
    "crossregiondetection": "region",
    "videoblind": "blind",
}
# Lo que vio una regla inteligente, además de la regla en sí.
OBJECTS = {"human": "person", "vehicle": "vehicle", "nonmotor": "vehicle"}
# Avisos que no prenden ninguna detección, pero sirven para automatizar.
NOTICES = {
    "videoloss", "videounfocus", "videoabnormaldetection", "scenechange", "storagenotexist", "storagefailure",
    "storagelowspace", "alarmlocal", "wanderdetection", "leftdetection", "takenawaydetection", "facedetection",
    "parkingdetection", "crowddetection", "riotdetection", "rioterdetection",
}
READ_INTERVAL = 30  # segundos entre relecturas de los ajustes
REREAD_DELAY = 1.5  # segundos: la cámara avisa varias veces por cada cambio
EVENT_HOLD = 120  # segundos máximos si la cámara no manda el fin de la detección
PICTURE_INTERVAL = 15  # segundos entre fotos de aviso
CONNECT_TIMEOUT = 25
MAX_PRESET = 50
RTSP_PORT = 554
PTZ_CODES = {PTZ_UP: "Up", PTZ_DOWN: "Down", PTZ_LEFT: "Left", PTZ_RIGHT: "Right"}
SIREN_SECONDS = 10
PICTURE_SIZE = "scale=1280:-2"
# De fábrica ffmpeg mira 5 s de video antes de sacar el cuadro, y espera un audio que algunas
# cámaras anuncian y no mandan: solo video y lo justo para reconocerlo.
PICTURE_QUICK = "-allowed_media_types video -analyzeduration 500000 -fpsprobesize 0"
LIGHT_PERIOD = 3600
PICTURE_TIMEOUT = 9  # Home Assistant espera 10


def _rule_details(event: dict[str, Any]) -> dict[str, Any]:
    """Nombre de la regla, sentido y qué vio (Human, Vehicle...)."""
    data = event.get("Data")
    if not isinstance(data, dict):
        return {}
    seen = data.get("Object")
    found = {
        "rule": data.get("Name"),
        "direction": data.get("Direction"),
        "object": seen.get("ObjectType") if isinstance(seen, dict) else None,
    }
    return {key: value for key, value in found.items() if value and value != "Unknown"}


class LanCameraCoordinator(CameraBaseCoordinator):
    """Una cámara por la red local: lectura, avisos y órdenes."""

    has_video = True
    view_options = ""  # agregado a la dirección del video para verlo en pantalla

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(hass, entry, "cámara local", READ_INTERVAL)
        self.local = CameraLocal(hass, entry, self._handle_event, self._handle_state)
        self.control = CameraControl(self.local)
        self.device_id = ""
        self.uid = ""
        self._identity: dict[str, Any] = {}
        self._reread: Callable[[], None] | None = None
        self._picture_at = 0.0
        self._light_until: dict[int, float] = {}  # lentes cuya foto sale del video liviano
        self._lens_pictures: dict[int, tuple[float, bytes | None]] = {}
        self.dome: Any = None  # ipc_dome.Dome, si tiene zoom óptico
        self._dome_unknown = True
        self._following: asyncio.Task[None] | None = None
        self._bridge: TalkBridge | None = None

    async def async_open(self) -> None:
        """Primera conexión y datos del equipo."""
        self.local.async_start()
        try:
            await asyncio.wait_for(self.local.first_attempt.wait(), CONNECT_TIMEOUT)
        except TimeoutError as err:
            raise ConfigEntryNotReady(shown(self.hass, "la cámara no contesta")) from err
        if self.local.rejected:
            # Sin reintentos: con varios ingresos fallidos la cámara bloquea el usuario.
            raise ConfigEntryAuthFailed(shown(self.hass, f"La cámara rechazó el ingreso: {self.local.error}"))
        if not self.local.connected:
            raise ConfigEntryNotReady(shown(self.hass, self.local.error or "sin conexión con la cámara"))
        try:
            self._identity = await self.control.async_identity()
        except (LocalError, TimeoutError) as err:
            raise ConfigEntryNotReady(shown(self.hass, str(err))) from err
        self.device_id = self._identity["deviceId"]
        model, host = self._identity.get("deviceModel"), self.config_entry.data[CONF_LOCAL_HOST]
        if str(self._identity.get("deviceName")).removesuffix(" (Local)") in (self.device_id, model):
            # De fábrica el nombre es el número de serie: el modelo y la dirección dicen más.
            self._identity["deviceName"] = f"{model or 'Dahua'} {host} (Local)"
        self.uid = f"local_{self.device_id}"

    @callback
    def async_stop(self) -> None:
        if self._reread is not None:
            self._reread()
            self._reread = None

    async def async_stop_bridge(self) -> None:
        if self._bridge is not None:
            bridge, self._bridge = self._bridge, None
            await bridge.async_stop()

    # --- Lectura ---

    async def _async_update_data(self) -> CameraData:
        previous = self.data
        if not self.local.connected:
            if previous is None:
                raise UpdateFailed(shown(self.hass, self.local.error or "sin conexión con la cámara"))
            previous.details = {**previous.details, "deviceStatus": "offline"}
            return previous
        data = CameraData()
        try:
            await self._async_read(data)
        except (LocalError, TimeoutError) as err:
            raise UpdateFailed(shown(self.hass, f"La cámara no contestó: {err}")) from err
        return data

    async def _async_read(self, data: CameraData) -> None:
        values, level = await self.control.async_read()
        found = {ABILITIES[name][0] for name in values if name in ABILITIES}
        data.abilities = {name: value for name, value in values.items() if name in ABILITIES}
        if "flip" in values:
            data.flipped = values["flip"]
            found.add("FrameReverse")
        if level is not None:
            data.sensitivity, data.sensitivity_levels = level, [1, 2, 3, 4, 5]
            found.add("COMSEN")
        try:
            data.presets = await self.control.async_presets()
            found |= {"PT1", "PTZRESET", "Preset"}
            if await self._async_read_dome():
                found.add("OpticalZoom")
        except LocalError as err:
            _LOGGER.debug("La cámara no se mueve o no tiene posiciones: %s", err)
        if await self.control.async_has_speaker():
            found.add("Siren")
        else:  # sin parlante no hay nada que sonar al detectar
            found -= {"Siren", "LinkDevAlarm"}
            for name in ("linkageSiren", "linkDevAlarm"):
                data.abilities.pop(name, None)
        try:
            data.sd_status, data.sd_used = await self.control.async_storage()
            found.add("LocalStorage")
        except LocalError as err:
            _LOGGER.debug("Sin datos de la tarjeta SD: %s", err)
        found |= {f"warning_{kind}" for kind in self.control.warnings}
        self._read_control(data)
        found |= {f"set_{key}" for key in (*data.choices, *data.numbers)}
        found |= {f"rule_{index}" for index in data.rules}
        self._check_rules(data)
        if data.light is not None:
            found.add("set_light")
        if data.ntp_server is not None:
            found.add("set_ntp_server")
        found.add("Reboot")
        data.details = {
            **self._identity,
            "deviceStatus": "online",
            "deviceAbility": ",".join(sorted(found)),
        }

    async def _async_read_dome(self) -> bool:
        """Domos con zoom óptico: qué declara se pregunta una sola vez."""
        from .ipc_dome import Dome

        if self._dome_unknown:
            caps = await self.control.async_ptz_caps()
            self._dome_unknown = not caps  # sin respuesta: se vuelve a preguntar
            self.dome = Dome(self.control, caps) if Dome.supported(caps) else None
        if self.dome is not None:
            await self.dome.async_read()
        return self.dome is not None

    async def async_dome(self, order: Awaitable[Any]) -> None:
        """Manda la orden y, cuando terminó de moverse, muestra dónde quedó."""
        await self._async_order(order)
        self.current_preset = None
        self._after_dome()

    async def async_dome_move(self, code: str) -> None:
        from .ipc_dome import DIAGONALS, STEP

        duration = PTZ_DURATION / 1000 if code in DIAGONALS.values() else STEP
        await self.async_dome(self.control.async_move(code, duration, self.dome.speed))

    @callback
    def _after_dome(self) -> None:
        async def read() -> None:
            try:
                async for _ in self.dome.async_follow():
                    self.async_update_listeners()
            except (LocalError, TimeoutError, OSError):
                return

        if self._following is not None:
            self._following.cancel()
        self._following = self.config_entry.async_create_background_task(
            self.hass, read(), "dahua_alarm posición del domo"
        )

    @callback
    def _check_rules(self, data: CameraData) -> None:
        """El nombre de la regla es el de la entidad: si lo cambian en el equipo, se vuelve a cargar."""
        old = self.data.rules if self.data is not None else {}
        if any(index in old and old[index][0] != name for index, (name, _on) in data.rules.items()):
            _LOGGER.info("Cambió el nombre de una regla: se vuelve a cargar")
            self.hass.config_entries.async_schedule_reload(self.config_entry.entry_id)

    def _read_control(self, data: CameraData) -> None:
        control = self.control
        data.choices, data.options = control.choices, control.options
        data.numbers, data.light = control.numbers, control.light
        data.rules = control.rules
        data.limits, data.ntp_server = control.limits, control.ntp_server

    @callback
    def _handle_state(self) -> None:
        """Se conectó o se cortó la conexión."""
        if self.local.rejected and self.data is not None:
            self.config_entry.async_start_reauth_if_available(self.hass)
        if self.data is not None:
            self.hass.async_create_task(self.async_refresh())

    # --- Avisos ---

    @callback
    def _handle_event(self, event: dict[str, Any]) -> None:
        code = str(event.get("Code") or "")
        action = str(event.get("Action") or "")
        if code.lower() == "configchange":
            self._schedule_reread()
            return
        started = action.lower() != "stop"
        if (kind := DETECTIONS.get(code.lower())) is None:
            if code.lower() in NOTICES and started:
                self._emit_event({"type": code, "action": action, "time": int(time.time() * 1000)})
                self.async_update_listeners()
            return
        hold = EVENT_HOLD if action.lower() == "start" else DETECTION_HOLD
        self._set_detection(kind, started, hold)
        details = _rule_details(event) if kind in ("line", "region") else {}
        if rule := details.get("rule"):
            self._set_detection(f"rule {rule}", started, hold)
        if seen := OBJECTS.get(str(details.get("object") or "").lower()):
            self._set_detection(seen, started, hold)
        if started:
            now = time.monotonic()
            if kind not in ("sound", "blind") and (not self._picture_at or now - self._picture_at >= PICTURE_INTERVAL):
                self._picture_at = now
                self.last_picture = (f"local:{now}:{self._event_lens(event)}", datetime.now(timezone.utc))
            self._emit_event({"type": code, "action": action, "time": int(time.time() * 1000), **details})
        self.async_update_listeners()

    def _event_lens(self, event: dict[str, Any]) -> int:
        """Qué lente vio el movimiento. 0 si tiene uno solo (o si es un canal de un grabador)."""
        index = event.get("Index")
        return index if isinstance(index, int) and 0 < index <= len(self.control.lenses) else 0

    @callback
    def _schedule_reread(self) -> None:
        """Alguien cambió un ajuste (la app, por ejemplo): se relee enseguida."""
        self.async_stop()

        async def reread(_now: Any) -> None:
            self._reread = None
            await self.async_refresh()

        self._reread = async_call_later(self.hass, REREAD_DELAY, reread)

    # --- Órdenes ---

    async def _async_order(self, order: Awaitable[Any]) -> None:
        try:
            await order
        except (LocalError, TimeoutError, OSError) as err:
            raise config_error(self.hass, err) from err

    async def async_set_ability(self, ability: str, enable: bool) -> None:
        if ability == "ntp":
            zone = self._time_zone() if enable else None
            await self._async_order(self.control.async_set_ntp(enable, zone))
            if zone in self.data.options.get("cam_time_zone", ()):
                self.data.choices["cam_time_zone"] = zone
        else:
            await self._async_order(self.control.async_set(ability, enable))
        for name in same_setting(ability):
            if name in self.data.abilities:
                self.data.abilities[name] = enable
        self.async_update_listeners()

    @staticmethod
    def _time_zone() -> str:
        """La de Home Assistant, sin el horario de verano: eso la cámara lo suma aparte."""
        now = dt_util.now()
        minutes = round((now.utcoffset() - (now.dst() or timedelta())).total_seconds() / 60)
        return f"GMT{'-' if minutes < 0 else '+'}{abs(minutes) // 60:02}:{abs(minutes) % 60:02}"

    async def async_set_ntp_server(self, server: str) -> None:
        await self._async_order(self.control.async_set_ntp_server(server))
        self.data.ntp_server = server
        self.async_update_listeners()

    async def async_set_flip(self, reverse: bool) -> None:
        await self._async_order(self.control.async_set("flip", reverse))
        self.data.flipped = reverse
        self.async_update_listeners()

    async def async_set_sensitivity(self, level: int) -> None:
        await self._async_order(self.control.async_set_sensitivity(level))
        self.data.sensitivity = level
        self.async_update_listeners()

    async def async_choose(self, key: str, option: str) -> None:
        await self._async_order(self.control.async_choose(key, option))
        self.data.choices[key] = option
        if key == VIDEO_FORMAT:
            self._warn_forced_format(option)
        self.async_update_listeners()

    def _warn_forced_format(self, option: str) -> None:
        """Hay grabadores que vuelven a pasar sus cámaras a H.265: se avisa, no se les cambia nada."""
        notice = f"{DOMAIN}_h265_{self.device_id}"
        recorder = next((
            entry for entry in self.hass.config_entries.async_loaded_entries(DOMAIN)
            if (data := getattr(entry.runtime_data, "data", None)) is not None
            and getattr(data, "abilities", {}).get("autoH265")
            and any(channel.serial == self.device_id for channel in entry.runtime_data.channels.values())
        ), None)
        if option != "h264" or recorder is None:
            persistent_notification.async_dismiss(self.hass, notice)
            return
        camera, name = self.data.details.get("deviceName"), recorder.title
        if self.hass.config.language.startswith("es"):
            title = f"{camera}: el grabador puede volver a pasarla a H.265"
            message = (
                f"«{name}» tiene prendido **Pasar las cámaras a H.265**: puede cambiarla solo, aunque se elija H.264. "
                "Para que quede en H.264, apagar ese ajuste en el grabador."
            )
        else:
            title = f"{camera}: the recorder may switch it back to H.265"
            message = (
                f"“{name}” has **Switch cameras to H.265** turned on: it may change the camera by itself, even after "
                "you choose H.264. To keep H.264, turn that setting off on the recorder."
            )
        persistent_notification.async_create(self.hass, message, title=title, notification_id=notice)

    async def async_set_number(self, key: str, value: int) -> None:
        try:
            await self._async_order(self.control.async_set_number(key, value))
            self.data.numbers[key] = value
        finally:  # si la cámara dejó otro valor, se muestra ese
            self.async_update_listeners()

    async def async_set_rule(self, index: int, enable: bool) -> None:
        await self._async_order(self.control.async_set_rule(index, enable))
        self.data.rules[index] = (self.data.rules[index][0], enable)
        self.async_update_listeners()
        self._schedule_reread()

    async def async_light(self, mode: str, level: int | None = None) -> None:
        await self._async_order(self.control.async_light(mode, level))
        self.data.choices["cam_white_mode"] = mode
        if level is not None:
            self.data.light = level
        self.async_update_listeners()

    async def async_move(self, operation: str, duration: int = PTZ_DURATION) -> None:
        speed = {"speed": self.dome.speed} if self.dome is not None else {}
        await self._async_order(self.control.async_move(PTZ_CODES[operation], duration / 1000, **speed))
        self.current_preset = None
        if self.dome is not None:
            self._after_dome()
        self.async_update_listeners()

    async def async_ptz_reset(self) -> None:
        await self._async_order(self.control.async_ptz_reset())
        self.current_preset = None
        self.async_update_listeners()

    async def async_goto_preset(self, index: int) -> None:
        await self._async_order(self.control.async_goto_preset(index))
        self.current_preset = index
        self.async_update_listeners()

    async def async_save_preset(self) -> None:
        """Guarda la posición actual en el primer número libre."""
        if (new := self._new_preset(MAX_PRESET)) is None:
            raise config_error(self.hass, "no quedan posiciones libres en la cámara")
        await self._async_order(self.control.async_save_preset(*new))
        self.data.presets = {**self.data.presets, new[0]: new[1]}
        self.current_preset = new[0]
        self.async_update_listeners()

    async def async_restart(self) -> None:
        await self._async_order(self.control.async_restart())

    async def async_siren(self, enable: bool) -> None:
        """Suena SIREN_SECONDS y se apaga sola."""
        await self._async_order(self.control.async_siren(enable))
        self.siren_until = until = time.monotonic() + SIREN_SECONDS if enable else 0.0

        async def finish(_now: Any) -> None:
            if self.siren_until == until:  # nadie la cortó ni la volvió a prender
                try:
                    await self.control.async_siren(False)
                except (LocalError, TimeoutError) as err:
                    _LOGGER.warning("No se pudo apagar la sirena de la cámara: %s", err)
            self._expire()

        if enable:
            async_call_later(self.hass, SIREN_SECONDS, finish)
        self.async_update_listeners()

    # --- Video y foto ---

    def stream_url(self, sub_stream: bool = False) -> str | None:
        """Video en vivo directo de la cámara (RTSP)."""
        data = self.config_entry.data
        user, password = quote(data[CONF_LOCAL_USER], safe=""), quote(data[CONF_LOCAL_PASSWORD], safe="")
        return (
            f"rtsp://{user}:{password}@{data[CONF_LOCAL_HOST]}:{RTSP_PORT}"
            f"/cam/realmonitor?channel=1&subtype={1 if sub_stream else 0}"
        )

    @property
    def can_talk(self) -> bool:
        """La voz viaja de vuelta por el mismo video principal (G.711A a 8 kHz).

        Solo en H.264: el de H.265 se convierte para verlo, y al convertirlo se pierde el
        canal de vuelta. Medido en la DH-P3F-PV: con "proto=Onvif" en la dirección rechaza
        el usuario; con la común, ofrece el canal.
        """
        return self.control.has_talk and not self.view_options and (self.codec() or "").startswith("H.264")

    async def async_talk_url(self) -> str | None:
        """Video principal por el puente que permite hablar (ver ipc_talk.py)."""
        if self._bridge is None:
            data = self.config_entry.data
            url = f"rtsp://{data[CONF_LOCAL_HOST]}:{RTSP_PORT}/cam/realmonitor?channel=1&subtype=0"
            self._bridge = TalkBridge(url, data[CONF_LOCAL_USER], data[CONF_LOCAL_PASSWORD])
        return await self._bridge.async_url()

    def codec(self, sub_stream: bool = False) -> str | None:
        return self.control.codecs.get("sub" if sub_stream else "main")

    def lens_url(self, lens: int, sub_stream: bool = False) -> str:
        """Video de otro lente de la misma cámara (1 = el segundo)."""
        return str(self.stream_url(sub_stream)).replace("channel=1&", f"channel={lens + 1}&")

    def lens_codec(self, lens: int, sub_stream: bool = False) -> str | None:
        codecs = self.control.lens_codecs
        return codecs[lens - 1].get("sub" if sub_stream else "main") if lens <= len(codecs) else None

    async def async_lens_snapshot(self, lens: int) -> bytes | None:
        """Como async_snapshot, para otro lente."""
        async with self._snapshot_lock:
            taken, content = self._lens_pictures.get(lens, (0.0, None))
            now = time.monotonic()
            if taken and now - taken < SNAPSHOT_MIN_INTERVAL:
                return content
            content = await self._async_take_picture(lens) or content
            self._lens_pictures[lens] = now if content else 0.0, content
            return content

    async def _async_take_picture(self, lens: int = 0) -> bytes | None:
        """Un cuadro del video de la cámara."""
        if not self.local.connected:
            return None
        light = time.monotonic() < self._light_until.get(lens, 0)
        source = self.lens_url(lens, light)
        try:
            from homeassistant.components.ffmpeg import async_get_image  # solo si HA lo tiene

            async with asyncio.timeout(PICTURE_TIMEOUT):
                content = await async_get_image(
                    self.hass,
                    f"-rtsp_transport tcp {PICTURE_QUICK} -i {source}",
                    extra_cmd=None if light else f"-vf {PICTURE_SIZE}",
                )
        except Exception as err:  # noqa: BLE001 - sin foto, el resto sigue andando
            _LOGGER.debug("No se pudo sacar la foto: %s", type(err).__name__)
            if isinstance(err, TimeoutError) and not light:
                # Enlace lento: por un rato, la foto sale del video liviano.
                self._light_until[lens] = time.monotonic() + LIGHT_PERIOD
            return None
        return content if content and content.startswith(b"\xff\xd8") else None

    async def async_picture(self, reference: str) -> bytes | None:
        """La foto del aviso se saca en el momento, sin pasar por ningún servicio."""
        lens = reference.split(":")[2:]  # el portero no lo pone
        return await self._async_take_picture(int(lens[0]) if lens else 0)

    async def async_diagnostics(self) -> dict[str, Any]:
        data = self.data or CameraData()
        return {
            "details": data.details,
            "abilities": data.abilities,
            "presets": data.presets,
            "sensitivity": data.sensitivity,
            "flipped": data.flipped,
            "sd_status": data.sd_status,
            "sd_used": data.sd_used,
            "codecs": self.control.codecs,
            "last_event": self.last_event,
            "local": self.local.diagnostics(),
        }
