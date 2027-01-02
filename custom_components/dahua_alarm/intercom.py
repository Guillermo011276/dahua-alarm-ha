"""Portero (VTO) y monitor (VTH) por la red local, sin nube.

Copyright Guillermo Scarantino. Licencia Apache 2.0.

Hablan por el puerto 5000 con el mismo protocolo que las centrales nuevas. El portero es
también una cámara: se aprovecha todo lo de ipc_lan.py y se suma timbre, puerta y llamada.
"""

from __future__ import annotations

from collections.abc import Callable
import time
from datetime import datetime, timezone
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_call_later

from .const import CONNECTION_INTERCOM, CONNECTION_MONITOR
from .ipc_base import ABILITIES, CameraData, event_fields
from .ipc_control import AUDIO_NUMBERS, IMAGE_NUMBERS, SETTINGS, CameraControl, Choice, Number, _field
from .ipc_lan import DETECTIONS, NOTICES, LanCameraCoordinator
from .local.dhip import LocalClosedError, LocalError
from .texts import shown

TITLES = {CONNECTION_INTERCOM: "Dahua Door Phone (Local)", CONNECTION_MONITOR: "Dahua Indoor Monitor (Local)"}
# BackKeyLight.State del portero → en qué está la llamada. 8 es "abrió" y 9 "no pudo abrir".
CALL_STATES = {1: "ringing", 2: "ringing", 5: "answered", 6: "missed", 0: "idle"}
CALL_END = ("hangup", "hungupphone")  # cortaron: medido en un VTO2211G-WP
RING_GAP = 5  # segundos: una pulsación manda dos avisos
CALL_MAX = 90  # segundos: si no llega el fin de la llamada, vuelve sola a "sin llamada"
# Avisos sin interés: se repiten solos todo el tiempo.
NOISE = {
    "mdresult", "videomotioninfo", "newfile", "intelliframe", "ntpadjusttime", "timechange", "sipregisterresult",
    "intervideoaccess", "rtspsessiondisconnect", "configchange", "update", "keeplighton",
}
# Ajustes que en un portero no aplican o pueden dejar sin sonido al monitor.
SKIPPED = ("audioEncodeControl", "localRecord", "abAlarmSound", "linkageSiren", "linkDevAlarm")
_PHONE = "VideoTalkPhoneGeneral"
_DOOR = "AccessControl"  # puerta: contacto, avisos y tiempos
_VOLUMES = {
    **AUDIO_NUMBERS,
}
# Día/noche en la tabla de los equipos que no traen VideoInDayNight.
_DAY_NIGHT = Choice(
    "VideoInOptions",
    {1: "auto", 0: "color", 2: "black_white"},
    lambda table: [table[0], *(table[0][name] for name in ("NightOptions", "NormalOptions") if "DayNightColor" in table[0].get(name, {}))],
    "DayNightColor",
)


def connection_for(device_class: str, model: str) -> str | None:
    """Tipo de entrada de un portero o monitor, o None si es otra cosa."""
    for text in (device_class.upper(), model.upper().removeprefix("DHI-").removeprefix("DH-")):
        if text.startswith("VTO"):
            return CONNECTION_INTERCOM
        if text.startswith("VTH"):
            return CONNECTION_MONITOR
    return None


class NoCallError(LocalError):
    """Se pidió cortar y no había ninguna llamada."""


class IntercomControl(CameraControl):
    has_lenses = False
    settings = {
        **{key: item for key, item in SETTINGS.items() if key not in SKIPPED},
        "ringSound": (_PHONE, *_field("RingSoundEnable")),
        "doorSensor": (_DOOR, *_field(0, "SensorEnable")),
        "doorOpenAlarm": (_DOOR, *_field(0, "DoorNotClosedAlarmEnable")),
        "breakInAlarm": (_DOOR, *_field(0, "BreakInAlarmEnable")),
        "duressAlarm": (_DOOR, *_field(0, "DuressAlarmEnable")),
    }
    number_fields = {
        **IMAGE_NUMBERS,
        **_VOLUMES,
        "door_open_time": Number(_DOOR, (0, "CloseTimeout"), 1, 9999),
        "door_unlock_time": Number(_DOOR, (0, "UnlockHoldInterval"), 1, 600),
    }
    choice_fields = {"cam_day_night": _DAY_NIGHT}

    async def async_presets(self) -> dict[int, str]:
        raise LocalError("no se mueve")

    async def async_read(self) -> tuple[dict[str, bool], int | None]:
        if self._offered is None:
            # No contesta qué ajustes de imagen tiene: alcanza con que traiga la tabla.
            options = {key: list(item.options.values()) for key, item in self.choice_fields.items()}
            self._offered = options, set(self.number_fields) - {"cam_hue"}
        return await super().async_read()

    async def async_open_door(self) -> None:
        """Una sola orden por toque: no se repite aunque se pierda la respuesta."""
        created = await self._call("accessControl.factory.instance", {"channel": 0})
        door = created["result"]
        try:
            await self._call("accessControl.openDoor", {"DoorIndex": 0, "ShortNumber": "HA"}, door)
        finally:
            try:
                await self._call("accessControl.destroy", None, door)
            except (LocalError, TimeoutError):
                pass

    async def async_cancel_call(self) -> None:
        try:
            await self._call("console.runCmd", {"command": "hc"})
        except LocalClosedError:
            raise
        except LocalError:
            try:
                phone = await self._call("VideoTalkPhone.factory.instance", None)
                await self._call("VideoTalkPhone.endCall", None, phone["result"])
            except LocalClosedError:
                raise
            except LocalError as err:
                raise NoCallError("No hay una llamada activa") from err


class IntercomCoordinator(LanCameraCoordinator):
    """Portero: cámara, timbre, puerta y llamada."""

    view_options = "#backchannel=0"  # sin esto, mirar el video lo deja "en llamada"

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(hass, entry)
        self.control = IntercomControl(self.local)
        self.door_open: bool | None = None
        self.call = "idle"
        self._ring_at = 0.0
        self._rings: list[Callable[[], None]] = []
        self._calls: list[Callable[[str], None]] = []
        self.cameras: dict[str, Any] = {}  # por clave, para la ventana del portero
        self._call_end: Callable[[], None] | None = None

    @property
    def can_talk_apart(self) -> bool:
        """En H.264, como en las cámaras (ver can_talk en ipc_lan.py)."""
        return (self.codec() or "").startswith("H.264")

    @callback
    def async_listen_rings(self, listener: Callable[[], None]) -> Callable[[], None]:
        self._rings.append(listener)
        return lambda: self._rings.remove(listener)

    @callback
    def async_listen_calls(self, listener: Callable[[str], None]) -> Callable[[], None]:
        """Cada estado de la llamada, también los que duran un instante ("perdida")."""
        self._calls.append(listener)
        return lambda: self._calls.remove(listener)

    @callback
    def _tell_call(self) -> None:
        for listener in list(self._calls):
            listener(self.call)

    @callback
    def async_stop(self) -> None:
        super().async_stop()
        self._set_timer(None)

    async def _async_read(self, data: CameraData) -> None:
        await super()._async_read(data)
        self._add(data, "OpenDoor", *(["DoorStatus"] if self.door_open is not None else []))

    @staticmethod
    def _add(data: CameraData, *names: str) -> None:
        data.details["deviceAbility"] = ",".join([data.details["deviceAbility"], *names])

    @callback
    def _handle_event(self, event: dict[str, Any]) -> None:
        code = str(event.get("Code") or "")
        details = event.get("Data") if isinstance(event.get("Data"), dict) else {}
        kind = code.lower()
        if kind == "backkeylight":
            self._handle_call(details.get("State"))
        elif kind in CALL_END:
            self._handle_call(0)
        elif kind == "doorstatus" and ("DoorIndex" in details or "Relay" not in details):  # si no, es el relé
            self.door_open = str(details.get("Status")).lower() == "open"
            if self.data is not None and not self.data.supports("DoorStatus"):
                self._add(self.data, "DoorStatus")
        super()._handle_event(event)
        if kind not in NOISE and kind not in DETECTIONS and kind not in NOTICES:
            self._emit_event({
                **event_fields(event), "type": code, "action": event.get("Action"), "time": int(time.time() * 1000),
            })
        self.async_update_listeners()

    @callback
    def _handle_call(self, state: Any) -> None:
        if state not in CALL_STATES:
            return
        self.call = CALL_STATES[state]
        self._set_timer(None if self.call == "idle" else CALL_MAX)
        now = time.monotonic()
        if self.call == "ringing" and (not self._ring_at or now - self._ring_at > RING_GAP):
            self.last_picture = (f"local:{now}", datetime.now(timezone.utc))
            for listener in list(self._rings):
                listener()
        if self.call == "ringing":
            self._ring_at = now
        self._tell_call()

    @callback
    def _set_timer(self, seconds: float | None) -> None:
        if self._call_end is not None:
            self._call_end()
            self._call_end = None

        @callback
        def finish(_now: Any) -> None:
            self._call_end = None
            self.call = "idle"
            self._tell_call()
            self.async_update_listeners()

        if seconds is not None:
            self._call_end = async_call_later(self.hass, seconds, finish)

    async def async_open_door(self) -> None:
        await self._async_order(self.control.async_open_door())

    async def async_end_call(self) -> None:
        """Corta la llamada en todos lados; si ya no hay ninguna, está bien."""
        try:
            await self._async_order(self.control.async_cancel_call())
        except HomeAssistantError as err:
            if not isinstance(err.__cause__, NoCallError):
                raise

    async def async_cancel_call(self) -> None:
        try:
            await self._async_order(self.control.async_cancel_call())
        except HomeAssistantError as err:
            if isinstance(err.__cause__, NoCallError):
                raise HomeAssistantError(shown(self.hass, str(err.__cause__))) from err
            raise


class MonitorControl(IntercomControl):
    settings = {
        "phoneSilence": (_PHONE, *_field("SilenceEnable")),
        "screenAlwaysOn": ("GUISet", *_field(0, "LCDAlwaysOn")),
    }
    number_fields = {
        "volume_ring": Number(_PHONE, ("VthRingVolume",)),
        "volume_talk": Number(_PHONE, ("TalkVolume",)),
        "volume_alarm": Number(_PHONE, ("AlarmVolume",)),
        "screen_brightness": Number("GUISet", (0, "LCDBackLightLevel"), 0, 10),
        "screen_off_time": Number("GUISet", (0, "LCDCloseTime"), 15, 300),
    }
    choice_fields: dict[str, Choice] = {}
    extra_tables = ()


class MonitorCoordinator(LanCameraCoordinator):
    """Monitor interior: no tiene cámara."""

    has_video = False

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(hass, entry)
        self.control = MonitorControl(self.local)

    def stream_url(self, sub_stream: bool = False) -> str | None:
        return None

    async def _async_read(self, data: CameraData) -> None:
        values, _level = await self.control.async_read()
        data.abilities = values
        self._read_control(data)
        names = [ABILITIES[name][0] for name in values] + [f"set_{key}" for key in data.numbers]
        data.details = {**self._identity, "deviceStatus": "online", "deviceAbility": ",".join(["Reboot", *names])}

    @callback
    def _handle_event(self, event: dict[str, Any]) -> None:
        code = str(event.get("Code") or "")
        if code.lower() in NOISE:
            return
        self._emit_event({
            **event_fields(event), "type": code, "action": event.get("Action"), "time": int(time.time() * 1000),
        })
        self.async_update_listeners()


COORDINATORS = {CONNECTION_INTERCOM: IntercomCoordinator, CONNECTION_MONITOR: MonitorCoordinator}
