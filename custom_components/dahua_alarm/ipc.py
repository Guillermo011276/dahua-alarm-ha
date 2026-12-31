"""Cámaras Dahua por DoLynk (Hero A1 / DH-H3A y similares): datos, avisos y órdenes.

Copyright Guillermo Scarantino. Licencia Apache 2.0.

Una entrada por cámara. Solo se crea lo que la cámara informa: DoLynk entrega la lista
de capacidades (deviceAbility) y cada interruptor se consulta una vez antes de crearlo.
La conexión directa por la red local es otra entrada, aparte (ver ipc_lan.py).
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections import deque
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any

import aiohttp

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_call_later, async_track_time_interval
from homeassistant.helpers.update_coordinator import UpdateFailed
from homeassistant.util import dt as dt_util

from .api import DolynkAuthError, DolynkClient, DolynkError, gather_limited
from .const import (
    CONF_DEVICE_IDS,
    CONF_SCAN_INTERVAL,
    DEFAULT_SCAN_INTERVAL,
)
from .ipc_base import ABILITIES, PTZ_DURATION, CameraBaseCoordinator, CameraData
from .texts import config_error, shown

_LOGGER = logging.getLogger(__name__)

_IOT = "/open-api/api-iot/device/"
_AIOT = "/open-api/api-aiot/device/"
PATH_DETAILS = _IOT + "listDeviceDetailsByIds"
PATH_MESSAGES = "/open-api/api-message/getMessage"

# Categorías de DoLynk que se cargan como cámara.
CAMERA_CATALOGS = {"IPC", "SD"}

# Avisos (msgType en minúsculas) → detección. "motion" se prende con cualquiera de ellas.
DETECTIONS = {
    "videomotion": "motion",
    "smdhuman": "person",
    "smdhumanandvehicle": "person",
    "smdanimal": "pet",
    "animaldetection": "pet",
    "smdvehicle": "vehicle",
    "audiomutation": "sound",
}
MESSAGE_INTERVAL = 3  # segundos entre consultas de avisos
MESSAGE_LOOKBACK = 60_000  # ms
SETTINGS_INTERVAL = 60  # segundos entre relecturas de la configuración
PENDING_HOLD = 30  # segundos que se sostiene un cambio hasta que DoLynk lo devuelve
MAX_BACKOFF = 60
ABILITY_ROUNDS = 3  # lecturas completas antes de dar por no soportada una función

MAX_PRESET = 300


async def async_camera_details(
    client: DolynkClient, device_ids: list[str]
) -> dict[str, dict[str, Any]]:
    """Detalle de cada equipo (categoría, capacidades, estado): {SN: datos}."""
    if not device_ids:
        return {}
    data = await client.async_call(
        PATH_DETAILS, {"deviceList": [{"deviceId": device_id} for device_id in device_ids]}
    )
    devices = (data or {}).get("deviceList") if isinstance(data, dict) else None
    result: dict[str, dict[str, Any]] = {}
    for device in devices or []:
        if isinstance(device, dict) and device.get("deviceId"):
            # playInfo es una clave de reproducción: no se guarda.
            result[str(device["deviceId"])] = {k: v for k, v in device.items() if k != "playInfo"}
    return result


def is_camera(details: dict[str, Any]) -> bool:
    return str(details.get("catalog") or "").upper() in CAMERA_CATALOGS


class CameraCoordinator(CameraBaseCoordinator):
    """Lee el estado de una cámara, sus avisos y le manda órdenes."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, client: DolynkClient) -> None:
        super().__init__(
            hass, entry, "cámara", int(entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL))
        )
        self.client = client
        self.device_id = self.uid = str(entry.options[CONF_DEVICE_IDS]).strip()
        self.channel_id = "0"
        self._abilities_known: set[str] | None = None
        self._ability_rounds = 0
        self._pending: dict[str, tuple[Any, float]] = {}
        self._last_settings = 0.0
        self._since_ms = int(time.time() * 1000) - MESSAGE_LOOKBACK
        self._seen: deque[str] = deque(maxlen=500)
        self._first_messages = True
        self._busy = False
        self._skip_until = 0.0
        self._backoff = MESSAGE_INTERVAL

    # --- Lectura ---

    @property
    def body(self) -> dict[str, str]:
        return {"deviceId": self.device_id, "channelId": self.channel_id}

    async def _async_update_data(self) -> CameraData:
        try:
            details = (await async_camera_details(self.client, [self.device_id])).get(self.device_id)
        except DolynkAuthError as err:
            raise ConfigEntryAuthFailed(shown(self.hass, str(err))) from err
        except DolynkError as err:
            raise UpdateFailed(shown(self.hass, str(err))) from err
        if details is None:
            raise UpdateFailed(
                f"{self.device_id}: {shown(self.hass, 'la cámara no figura en DoLynk (¿sigue compartida?)')}"
            )
        previous = self.data or CameraData()
        data = CameraData(
            **{**{name: getattr(previous, name) for name in CameraData.__dataclass_fields__}, "details": details}
        )
        channels = details.get("channels") or []
        if channels and channels[0].get("channelId") not in (None, ""):
            self.channel_id = str(channels[0]["channelId"])
        now = time.monotonic()
        if data.online and (not self._last_settings or now - self._last_settings >= SETTINGS_INTERVAL):
            await self._async_read_settings(data)
            self._last_settings = time.monotonic()
        return data

    async def _async_probe(self, path: str, body: dict[str, Any]) -> dict[str, Any] | None:
        """Lectura que puede no estar soportada: devuelve None sin renovar el token."""
        try:
            data = await self.client.async_probe(path, body)
        except DolynkError as err:
            _LOGGER.debug("%s de la cámara no disponible: %s", path.rsplit("/", 1)[-1], err)
            return None
        return data if isinstance(data, dict) else {}

    async def _async_read_ability(self, ability: str) -> bool | None:
        data = await self._async_probe(_IOT + "getAbilityStatus", {**self.body, "abilityType": ability})
        status = str((data or {}).get("status") or "").lower()
        return {"on": True, "off": False}.get(status)

    async def _async_read_settings(self, data: CameraData) -> None:
        if self._abilities_known is None:
            wanted = [name for name, (capability, _) in ABILITIES.items() if data.supports(capability)]
        else:
            wanted = sorted(self._abilities_known)
        abilities = dict(data.abilities)
        values = await gather_limited(*(self._async_read_ability(ability) for ability in wanted))
        for ability, value in zip(wanted, values, strict=True):
            if value is not None:
                abilities[ability] = self._settled(ability, value)
        if self._abilities_known is None and abilities:
            # Una consulta puede fallar una vez: se prueban todas en las primeras lecturas.
            self._ability_rounds += 1
            if self._ability_rounds >= ABILITY_ROUNDS:
                self._abilities_known = set(abilities)
        data.abilities = abilities

        device = {"deviceId": self.device_id}

        async def read(supported: bool, name: str, body: dict[str, Any]) -> dict[str, Any] | None:
            return await self._async_probe(_AIOT + name, body) if supported else None

        presets, sensitivity, reverse, wifi, card = await gather_limited(
            read(data.supports("Preset"), "queryPreset", self.body),
            read(data.supports("COMSEN", "COMSENV2"), "getDeviceComAlarmSensitivity", self.body),
            read(data.supports("FrameReverse"), "getFrameReverseStatus", self.body),
            read(data.supports("WLAN"), "currentDeviceWifi", device),
            read(data.supports("LocalStorage"), "getSDCardStatus", device),
        )
        if (reply := presets) is not None:
            data.presets = {
                int(item["index"]): str(item.get("name") or item["index"])
                for item in reply.get("presetList") or []
                if isinstance(item, dict) and str(item.get("index", "")).isdigit()
            }
        if reply := sensitivity:
            if reply.get("sensitiveLevel") is not None:
                data.sensitivity = self._settled("sensitivity", int(reply["sensitiveLevel"]))
            data.sensitivity_levels = [int(level) for level in reply.get("sensitiveLevels") or []]
        if reply := reverse:
            data.flipped = self._settled("flip", reply.get("direction") == "reverse")
        if reply := wifi:
            try:
                data.wifi = int(reply["intensity"]) if reply.get("linkEnable") else None
            except (KeyError, TypeError, ValueError):
                data.wifi = None
        if (reply := card) is not None:
            data.sd_status = str(reply.get("status") or "").lower() or None
            data.sd_used = None
            if data.sd_status == "normal" and (
                reply := await self._async_probe(_AIOT + "getSDCardStorage", device)
            ):
                total = reply.get("totalBytes") or 0
                if total:
                    data.sd_used = round(100 * (reply.get("usedBytes") or 0) / total, 1)

    def _settled(self, key: str, value: Any) -> Any:
        """Sostiene un cambio recién enviado hasta que DoLynk lo devuelva (o venza)."""
        if (pending := self._pending.get(key)) is None:
            return value
        if value == pending[0] or time.monotonic() > pending[1]:
            self._pending.pop(key, None)
            return value
        return pending[0]

    # --- Avisos (movimiento, persona, mascota, sonido...) ---

    @callback
    def async_start_messages(self) -> Callable[[], None]:
        return async_track_time_interval(
            self.hass, self._async_message_tick, timedelta(seconds=MESSAGE_INTERVAL)
        )

    async def _async_message_tick(self, _now: Any = None) -> None:
        if self._busy or time.monotonic() < self._skip_until:
            return
        self._busy = True
        try:
            await self.async_poll_messages()
            self._backoff = MESSAGE_INTERVAL
        except DolynkError as err:
            self._backoff = min(self._backoff * 2, MAX_BACKOFF)
            self._skip_until = time.monotonic() + self._backoff
            _LOGGER.debug("No se pudieron leer los avisos de la cámara: %s", err)
        finally:
            self._busy = False

    async def async_poll_messages(self) -> None:
        end_ms = int(time.time() * 1000) - 1000
        begin_ms = min(self._since_ms, end_ms - 30_000)  # se repasan 30 s por demoras
        data = await self.client.async_get_messages([self.device_id], begin_ms, end_ms)
        first, self._first_messages = self._first_messages, False
        self._since_ms = end_ms
        for message in sorted(data.get("pageData") or [], key=lambda item: item.get("time") or 0):
            message_id = str(message.get("id") or "")
            if not message_id or message_id in self._seen:
                continue
            self._seen.append(message_id)
            if not first and str(message.get("deviceId")) == self.device_id:
                self._handle_message(message)

    @callback
    def _handle_message(self, message: dict[str, Any]) -> None:
        kind = str(message.get("msgType") or "")
        event = {
            "type": kind,
            "action": message.get("action"),
            "time": message.get("time"),
            "channel_id": message.get("channelId"),
            "message_id": message.get("id"),
        }
        pictures = [url for url in (message.get("picUrls") or []) if url]
        if url := (pictures[0] if pictures else message.get("thumbUrl")):
            self.last_picture = (url, datetime.now(timezone.utc))
        if detection := DETECTIONS.get(kind.lower()):
            self._set_detection(detection, str(message.get("action") or "").lower() != "stop")
        if kind.lower() in ("online", "offline"):
            self.hass.async_create_task(self.async_request_refresh())
        self._emit_event(event)
        self.async_update_listeners()

    # --- Órdenes ---

    async def _async_command(self, path: str, body: dict[str, Any]) -> Any:
        try:
            return await self.client.async_call(path, body)
        except DolynkError as err:
            raise config_error(self.hass, err) from err

    def _hold(self, key: str, value: Any) -> None:
        self._pending[key] = (value, time.monotonic() + PENDING_HOLD)

    async def async_set_ability(self, ability: str, enable: bool) -> None:
        await self._async_command(
            _IOT + "setAbilityStatus",
            {**self.body, "abilityType": ability, "status": "on" if enable else "off"},
        )
        self._hold(ability, enable)
        self.data.abilities[ability] = enable
        self.async_update_listeners()

    async def async_set_flip(self, reverse: bool) -> None:
        await self._async_command(
            _AIOT + "modifyFrameReverseStatus",
            {**self.body, "direction": "reverse" if reverse else "normal"},
        )
        self._hold("flip", reverse)
        self.data.flipped = reverse
        self.async_update_listeners()

    async def async_set_sensitivity(self, level: int) -> None:
        await self._async_command(
            _AIOT + "setDeviceComAlarmSensitivity", {**self.body, "sensitiveLevel": level}
        )
        self._hold("sensitivity", level)
        self.data.sensitivity = level
        self.async_update_listeners()

    async def async_move(self, operation: str, duration: int = PTZ_DURATION) -> None:
        await self._async_command(
            _IOT + "controlMovePTZ", {**self.body, "operation": operation, "duration": duration}
        )
        self.current_preset = None
        self.async_update_listeners()

    async def async_ptz_reset(self) -> None:
        await self._async_command(_AIOT + "controlResetPTZ", dict(self.body))

    async def async_goto_preset(self, index: int) -> None:
        await self._async_command(_AIOT + "turnPreset", {**self.body, "index": index})
        self.current_preset = index
        self.async_update_listeners()

    async def async_save_preset(self) -> None:
        """Guarda la posición actual en el primer número libre ("Posición N")."""
        if (new := self._new_preset(MAX_PRESET)) is None:
            raise config_error(self.hass, "no quedan posiciones libres en la cámara")
        index, name = new
        await self._async_command(_AIOT + "configPreset", {**self.body, "name": name, "index": index})
        self.data.presets = {**self.data.presets, index: name}
        self.current_preset = index
        self.async_update_listeners()

    async def async_restart(self) -> None:
        await self._async_command(_IOT + "restartDevice", {"deviceId": self.device_id})

    async def async_siren(self, enable: bool) -> None:
        if not enable:
            await self._async_command(
                _AIOT + "stopSiren", {"deviceId": self.device_id, "channels": [self.channel_id]}
            )
            self.siren_until = 0.0
        else:
            reply = await self._async_command(
                _AIOT + "startSiren",
                {
                    "deviceId": self.device_id,
                    "clientLocalTime": dt_util.now().strftime("%Y-%m-%d %H:%M"),
                    "channels": [self.channel_id],
                },
            )
            seconds = 10.0
            if isinstance(reply, dict):
                times = [reply.get("time")] + [c.get("time") for c in reply.get("channels") or []]
                seconds = float(max((t for t in times if isinstance(t, (int, float))), default=10) or 10)
            self.siren_until = time.monotonic() + seconds
            async_call_later(self.hass, seconds + 0.5, self._expire)
        self.async_update_listeners()

    # --- Foto ---

    async def _async_take_picture(self) -> bytes | None:
        try:
            data = await self.client.async_probe(_IOT + "setDeviceSnapEnhanced", dict(self.body))
        except DolynkError as err:
            _LOGGER.debug("No se pudo sacar la foto: %s", err)
            return None
        url = data.get("url") if isinstance(data, dict) else None
        return await self.async_picture(url) if url else None

    async def async_picture(self, reference: str) -> bytes | None:
        """Baja una imagen de DoLynk (la sube con unos segundos de demora)."""
        session = async_get_clientsession(self.hass)
        for attempt in range(6):
            if attempt:
                await asyncio.sleep(1)
            try:
                async with session.get(reference, timeout=aiohttp.ClientTimeout(total=10)) as response:
                    content = await response.read()
                    if response.status == 200 and content.startswith(b"\xff\xd8"):
                        return content
            except (aiohttp.ClientError, TimeoutError) as err:
                _LOGGER.debug("La imagen todavía no está disponible: %s", type(err).__name__)
        return None

    async def async_diagnostics(self) -> dict[str, Any]:
        """Datos crudos: todas las funciones probadas, también las que no se muestran."""
        raw = {name: await self._async_read_ability(name) for name in ABILITIES}
        data = self.data or CameraData()
        return {
            "details": {k: v for k, v in data.details.items() if k not in ("ip", "mac")},
            "abilities_raw": raw,
            "presets": data.presets,
            "sensitivity": data.sensitivity,
            "sensitivity_levels": data.sensitivity_levels,
            "flipped": data.flipped,
            "wifi": data.wifi,
            "sd_status": data.sd_status,
            "sd_used": data.sd_used,
            "last_event": self.last_event,
        }
