"""Grabaciones de los grabadores en "Medios": grabador → cámara → día → video.

Copyright Guillermo Scarantino. Licencia Apache 2.0.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from homeassistant.components.camera import DynamicStreamSettings
from homeassistant.components.media_player import MediaClass, MediaType
from homeassistant.components.media_source import (
    BrowseMediaSource,
    MediaSource,
    MediaSourceItem,
    PlayMedia,
    Unresolvable,
)
from homeassistant.components.stream import create_stream
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .const import CONF_CONNECTION, CONNECTION_RECORDER, DOMAIN
from .local.dhip import LocalError
from .recorder import RecorderCoordinator
from .texts import shown

SHAPE = "%Y-%m-%d %H:%M:%S"
# Segundos que se sigue leyendo el grabador después de cerrar el video. Con una hora, como antes, quedaba
# ocupado de más, y Home Assistant repetía el pedido al terminar cada tramo.
IDLE = 60
DAYS = 60  # días que se listan si todavía no se sabe desde cuándo hay grabaciones
# Por qué se grabó, según el aviso que trae cada archivo.
REASONS = {
    "VideoMotion": "Movimiento", "SmartMotionHuman": "Persona", "SmartMotionVehicle": "Vehículo",
    "CrossLineDetection": "Cruce de línea", "CrossRegionDetection": "Intrusión", "AlarmLocal": "Alarma",
}


async def async_get_media_source(hass: HomeAssistant) -> MediaSource:
    return RecorderMediaSource(hass)


class RecorderMediaSource(MediaSource):
    name = "Dahua"

    def __init__(self, hass: HomeAssistant) -> None:
        super().__init__(DOMAIN)
        self.hass = hass

    def _recorders(self) -> dict[str, RecorderCoordinator]:
        return {
            entry.entry_id: entry.runtime_data
            for entry in self.hass.config_entries.async_loaded_entries(DOMAIN)
            if entry.data.get(CONF_CONNECTION) == CONNECTION_RECORDER
        }

    def _recorder(self, entry_id: str) -> RecorderCoordinator:
        if (recorder := self._recorders().get(entry_id)) is None:
            raise Unresolvable(shown(self.hass, "el grabador no está conectado"))
        return recorder

    async def async_resolve_media(self, item: MediaSourceItem) -> PlayMedia:
        try:
            entry_id, channel, start, end = item.identifier.split("|")
            first, last = datetime.strptime(start, SHAPE), datetime.strptime(end, SHAPE)
            number = int(channel)
        except ValueError as err:
            raise Unresolvable("?") from err
        url = self._recorder(entry_id).playback_url(number, first, last)
        stream = create_stream(self.hass, url, {}, DynamicStreamSettings())
        stream.add_provider("hls", timeout=IDLE)
        return PlayMedia(stream.endpoint_url("hls").replace("master_", ""), "application/x-mpegURL")

    async def async_browse_media(self, item: MediaSourceItem) -> BrowseMediaSource:
        parts = item.identifier.split("|") if item.identifier else []
        if not parts:
            recorders = self._recorders()
            if len(recorders) == 1:
                return self._channels(next(iter(recorders)), root=True)
            return self._folder("", "Dahua", [
                self._folder(key, recorder.data.details.get("deviceName") or "Dahua") for key, recorder in recorders.items()
            ])
        if len(parts) == 1:
            return self._channels(parts[0])
        recorder, channel = self._recorder(parts[0]), int(parts[1])
        title = recorder.titles.get(channel) or f"{channel + 1}"
        if len(parts) == 2:
            today = dt_util.now().date()
            oldest = recorder.info.get("oldest")
            count = (today - oldest.date()).days + 1 if oldest else DAYS
            days = [today - timedelta(days=number) for number in range(count)]
            return self._folder(item.identifier, title, [
                self._folder(f"{item.identifier}|{day.isoformat()}", day.strftime("%d/%m/%Y")) for day in days
            ])
        day = datetime.strptime(parts[2], "%Y-%m-%d")
        try:
            files = await recorder.async_files(channel, day, day + timedelta(days=1) - timedelta(seconds=1))
        except (LocalError, TimeoutError, OSError) as err:
            raise Unresolvable(shown(self.hass, str(err) or "el grabador no está conectado")) from err
        return self._folder(item.identifier, f"{title} · {day:%d/%m/%Y}", [
            BrowseMediaSource(
                domain=DOMAIN,
                identifier=f"{parts[0]}|{channel}|{file['StartTime']}|{file['EndTime']}",
                media_class=MediaClass.VIDEO,
                media_content_type=MediaType.VIDEO,
                title=self._title(file),
                can_play=True,
                can_expand=False,
            )
            for file in reversed(files)
            if file.get("EndTime")
        ])

    def _title(self, file: dict) -> str:
        reasons = [shown(self.hass, REASONS[event]) for event in file.get("Events") or [] if event in REASONS]
        return " · ".join([f"{file['StartTime'][11:19]} – {file['EndTime'][11:19]}", *dict.fromkeys(reasons)])

    def _channels(self, entry_id: str, root: bool = False) -> BrowseMediaSource:
        recorder = self._recorder(entry_id)
        return self._folder("" if root else entry_id, recorder.data.details.get("deviceName") or "Dahua", [
            self._folder(f"{entry_id}|{channel}", recorder.titles.get(channel) or f"{channel + 1}")
            for channel in recorder.channels
        ])

    @staticmethod
    def _folder(identifier: str, title: str, children: list[BrowseMediaSource] | None = None) -> BrowseMediaSource:
        folder = BrowseMediaSource(
            domain=DOMAIN, identifier=identifier, media_class=MediaClass.DIRECTORY, media_content_type="",
            title=title, can_play=False, can_expand=True, children_media_class=MediaClass.DIRECTORY,
        )
        folder.children = children
        return folder
