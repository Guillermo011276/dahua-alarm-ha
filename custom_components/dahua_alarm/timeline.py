"""Línea de tiempo de las grabaciones: comandos para la pantalla y registro del archivo.

Copyright Guillermo Scarantino. Licencia Apache 2.0.

timeline_card.js muestra la barra del día y el video. Acá se arma cada día (qué hay grabado, según
el grabador, y qué se detectó, según el grabador y el historial de Home Assistant) y se abre la
reproducción desde una hora, que se corta apenas la tarjeta pide otra o se cierra la página.
"""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable, Iterable
from datetime import date, datetime, timedelta
from functools import partial
import logging
from pathlib import Path
from typing import Any

import voluptuous as vol

from homeassistant.auth.models import User
from homeassistant.auth.permissions.const import POLICY_READ
from homeassistant.components import websocket_api
from homeassistant.components.camera import DynamicStreamSettings
from homeassistant.components.stream import create_stream
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_call_later
from homeassistant.loader import async_get_integration
from homeassistant.util import dt as dt_util

from .const import CONF_CONNECTION, CONNECTION_RECORDER, DOMAIN
from .ipc_lan import DETECTIONS
from .local.dhip import LocalError
from .recorder import CLOCK_SHAPE, ChannelCoordinator, RecorderCoordinator

_LOGGER = logging.getLogger(__name__)

SCRIPT = "timeline_card.js"
SCRIPT_URL = f"/{DOMAIN}/{SCRIPT}"
DATA_DAYS = f"{DOMAIN}_timeline_days"
DAY = 86400
DAY_FILES = 6000  # una cámara con mucho movimiento corta un archivo por evento: se vieron 896 en un día
DAYS_KEPT = 16  # días que se recuerdan sin volver a preguntarle al grabador
DAYS_TTL = 3600  # el grabador puede haber borrado lo más viejo
JOIN = 2  # segundos entre archivos que se toman como corrido
KINDS = ("motion", "person", "vehicle", "pet", "line", "region")
NOT_EVENTS = {"", "timing", "manual"}  # se grabó por horario o a mano: no es un aviso
IDLE = 60  # segundos sin nadie mirando
# Al terminar, Home Assistant espera 10 s y vuelve a pedir el mismo video desde el principio:
# se corta antes, pero dejando ver lo que ya está en camino.
GRACE = 8

type Span = list[int]


def join(spans: Iterable[Span], gap: int = JOIN) -> list[Span]:
    """Une los tramos que se tocan o casi."""
    found: list[Span] = []
    for start, end in sorted(spans):
        if found and start - found[-1][1] <= gap:
            found[-1][1] = max(found[-1][1], end)
        else:
            found.append([start, end])
    return found


def _span(day: datetime, start: datetime, end: datetime) -> Span | None:
    """Segundos del día, recortados. None si cae afuera."""
    first = max(0, int((start - day).total_seconds()))
    last = min(DAY, int((end - day).total_seconds()))
    return [first, last] if last >= first and first < DAY and last > 0 else None


def file_kinds(file: dict[str, Any]) -> set[str]:
    """Por qué se grabó ese archivo. Un código que no conocemos es "other"."""
    events = file.get("Events")
    codes = {str(code).lower() for code in events} if isinstance(events, list) else set()
    kinds = {DETECTIONS.get(code, "other") for code in codes - NOT_EVENTS}
    return {kind if kind in KINDS else "other" for kind in kinds}


def _recorders(hass: HomeAssistant) -> dict[str, RecorderCoordinator]:
    return {
        entry.entry_id: entry.runtime_data
        for entry in hass.config_entries.async_loaded_entries(DOMAIN)
        if entry.data.get(CONF_CONNECTION) == CONNECTION_RECORDER
    }


def _may_read(hass: HomeAssistant, user: User, unique_id: str) -> str | None:
    """El sensor con ese identificador, si existe y el usuario lo puede ver."""
    entity_id = er.async_get(hass).async_get_entity_id("binary_sensor", DOMAIN, unique_id)
    return entity_id if entity_id and user.permissions.check_entity(entity_id, POLICY_READ) else None


def _allowed(hass: HomeAssistant, user: User, channel: ChannelCoordinator) -> bool:
    return user.is_admin or _may_read(hass, user, f"{channel.uid}_online") is not None


def _channel(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> ChannelCoordinator | None:
    """El canal pedido. Si no está o no lo puede ver, contesta el error."""
    recorder = _recorders(hass).get(msg["entry_id"])
    channel = recorder.channels.get(msg["channel"]) if recorder else None
    if channel is None:
        connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "Unknown camera")
    elif not _allowed(hass, connection.user, channel):
        connection.send_error(msg["id"], websocket_api.ERR_UNAUTHORIZED, "Unauthorized")
    else:
        return channel
    return None


async def _async_day_files(hass: HomeAssistant, channel: ChannelCoordinator, day: datetime) -> list[dict[str, Any]]:
    """Los archivos de un día. De uno que ya se leyó se pide solo lo nuevo."""
    days: OrderedDict[tuple[str, date], tuple[datetime, list[dict[str, Any]]]]
    days = hass.data.setdefault(DATA_DAYS, OrderedDict())
    key = (channel.uid, day.date())
    now = dt_util.now().replace(tzinfo=None)
    end = day + timedelta(days=1)
    start, known = day, []
    if (saved := days.get(key)) is not None:
        read_at, files = saved
        if now - read_at < timedelta(seconds=DAYS_TTL):
            if read_at > end + timedelta(minutes=5):  # ya estaba terminado
                days.move_to_end(key)
                return files
            if files:
                # El último pudo seguir creciendo: se vuelve a pedir desde ahí.
                known = files[:-1]
                start = max(day, datetime.strptime(files[-1]["StartTime"], CLOCK_SHAPE))
    fresh = await channel.recorder.async_files(channel.channel, start, end - timedelta(seconds=1), DAY_FILES)
    seen = {file["StartTime"] for file in fresh}
    files = [*(file for file in known if file["StartTime"] not in seen), *fresh]
    files.sort(key=lambda file: file["StartTime"])
    days[key] = now, files
    days.move_to_end(key)
    while len(days) > DAYS_KEPT:
        days.popitem(last=False)
    return files


async def _async_history(
    hass: HomeAssistant, user: User, channel: ChannelCoordinator, day: datetime
) -> dict[str, list[Span]]:
    """Lo detectado según Home Assistant: por el canal y por la misma cámara, si está agregada directa.

    El grabador no dice todo: uno real marcaba solo "movimiento" donde la cámara había visto personas.
    """
    if "recorder" not in hass.config.components:
        return {}
    from homeassistant.components.recorder import get_instance, history

    owners = [channel.uid, *([f"local_{channel.serial}"] if channel.serial else [])]
    sensors = {
        entity_id: kind
        for owner in owners
        for kind in KINDS
        if (entity_id := _may_read(hass, user, f"{owner}_detect_{kind}"))
    }
    if not sensors:
        return {}
    begin = day.replace(tzinfo=dt_util.get_default_time_zone())
    end = min((day + timedelta(days=1)).replace(tzinfo=begin.tzinfo), dt_util.now())
    if end <= begin:
        return {}
    states = await get_instance(hass).async_add_executor_job(
        partial(
            history.get_significant_states, hass, dt_util.as_utc(begin), dt_util.as_utc(end), list(sensors),
            significant_changes_only=False, no_attributes=True,
        )
    )

    def clock(moment: datetime) -> datetime:
        return dt_util.as_local(moment).replace(tzinfo=None)

    found: dict[str, list[Span]] = {}
    for entity_id, rows in states.items():
        since: datetime | None = None
        for row in rows:
            if row.state == "on":
                since = since or clock(row.last_changed)
            elif since is not None:
                if span := _span(day, since, clock(row.last_changed)):
                    found.setdefault(sensors[entity_id], []).append(span)
                since = None
        if since is not None and (span := _span(day, since, clock(end))):
            found.setdefault(sensors[entity_id], []).append(span)
    return found


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/timeline_cameras"})
@callback
def ws_cameras(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Las cámaras de todos los grabadores que el usuario puede ver."""
    recorders = _recorders(hass)
    found = []
    for entry_id, recorder in recorders.items():
        oldest = recorder.info.get("oldest")
        found += [
            {
                "entry_id": entry_id,
                "channel": number,
                "name": recorder.titles.get(number) or recorder.remote_name(number) or str(number + 1),
                "recorder": (recorder.data.details.get("deviceName") or "Dahua") if len(recorders) > 1 else None,
                "oldest": oldest.date().isoformat() if oldest else None,
            }
            for number, channel in recorder.channels.items()
            if _allowed(hass, connection.user, channel)
        ]
    connection.send_result(msg["id"], {"cameras": found})


CAMERA = {vol.Required("entry_id"): str, vol.Required("channel"): int}


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/timeline_day", **CAMERA, vol.Optional("day"): vol.Date()}
)
@websocket_api.async_response
async def ws_day(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Un día de una cámara: tramos grabados y detecciones, en segundos desde las 0."""
    if (channel := _channel(hass, connection, msg)) is None:
        return
    now = dt_util.now().replace(tzinfo=None)
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    day = datetime.strptime(msg["day"], "%Y-%m-%d") if "day" in msg else today
    try:
        files = await _async_day_files(hass, channel, day)
    except (LocalError, TimeoutError, OSError) as err:
        _LOGGER.debug("No se pudieron leer las grabaciones: %s", err)
        connection.send_error(msg["id"], "no_recorder", "The recorder did not answer")
        return
    recorded: list[Span] = []
    marks = await _async_history(hass, connection.user, channel, day)
    for file in files:
        try:
            span = _span(day, *(datetime.strptime(file[key], CLOCK_SHAPE) for key in ("StartTime", "EndTime")))
        except (KeyError, TypeError, ValueError):
            continue  # todavía se está grabando
        if span is None:
            continue
        recorded.append(span)
        for kind in file_kinds(file):
            marks.setdefault(kind, []).append(list(span))
    connection.send_result(
        msg["id"],
        {
            "day": day.date().isoformat(),
            "today": today.date().isoformat(),
            "now": int((now - today).total_seconds()),
            "recorded": join(recorded),
            "marks": {kind: join(spans, 0) for kind, spans in marks.items()},
        },
    )


class Playback:
    """Una reproducción. Termina sola, o cuando la tarjeta deja de escucharla."""

    def __init__(self, hass: HomeAssistant, url: str, done: Callable[[bool], None]) -> None:
        self._hass = hass
        self._done = done
        self._closed = False
        self._cancel: Callable[[], None] | None = None
        self._stream = create_stream(hass, url, {}, DynamicStreamSettings())
        self._output = self._stream.add_provider("hls", timeout=IDLE)
        self._stream.set_update_callback(self._changed)
        self.url = self._stream.endpoint_url("hls").replace("master_", "")

    @callback
    def _changed(self) -> None:
        """Home Assistant avisa que se quedó sin video, justo antes de volver a pedirlo desde el principio."""
        if self._closed or self._stream.available or self._cancel is not None:
            return
        played = self._output.last_segment is not None

        @callback
        def finish(_now: datetime | None = None) -> None:
            self.close()
            self._done(played)

        if played:
            self._cancel = async_call_later(self._hass, GRACE, finish)
        else:
            finish()

    @callback
    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._cancel is not None:
            self._cancel()
        # Cerrar espera a que el grabador suelte el video: no se hace esperar a la tarjeta.
        self._hass.async_create_background_task(self._stream.stop(), f"{DOMAIN} cerrar grabación")


SECONDS = vol.All(int, vol.Range(min=0, max=DAY))


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/timeline_play",
        **CAMERA,
        vol.Required("day"): vol.Date(),
        vol.Required("start"): SECONDS,
        vol.Required("end"): SECONDS,
    }
)
@callback
def ws_play(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Reproduce de corrido desde esa hora. Al dejar de escuchar este pedido, se corta."""
    if (channel := _channel(hass, connection, msg)) is None:
        return
    if msg["end"] <= msg["start"]:
        connection.send_error(msg["id"], websocket_api.ERR_INVALID_FORMAT, "Nothing to play")
        return
    day = datetime.strptime(msg["day"], "%Y-%m-%d")
    url = channel.recorder.playback_url(
        channel.channel, day + timedelta(seconds=msg["start"]), day + timedelta(seconds=msg["end"])
    )

    @callback
    def done(played: bool) -> None:
        connection.send_message(websocket_api.event_message(msg["id"], {"ended": played, "failed": not played}))

    try:
        playback = Playback(hass, url, done)
    except HomeAssistantError:
        connection.send_error(msg["id"], "no_stream", "Stream integration is not available")
        return
    connection.subscriptions[msg["id"]] = playback.close
    connection.send_result(msg["id"])
    connection.send_message(websocket_api.event_message(msg["id"], {"url": playback.url}))


async def async_register(hass: HomeAssistant) -> None:
    """Se llama una vez, al cargar la integración."""
    for command in (ws_cameras, ws_day, ws_play):
        websocket_api.async_register_command(hass, command)
    if "frontend" not in hass.config.components:
        return
    from homeassistant.components.frontend import add_extra_js_url
    from homeassistant.components.http import StaticPathConfig

    path = str(Path(__file__).parent / SCRIPT)
    await hass.http.async_register_static_paths([StaticPathConfig(SCRIPT_URL, path, True)])
    version = (await async_get_integration(hass, DOMAIN)).version
    add_extra_js_url(hass, f"{SCRIPT_URL}?v={version}")
