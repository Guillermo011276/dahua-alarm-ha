"""Fotos de la cámara con PIR por la red local: "Última foto" y "Sacar foto".

Copyright Guillermo Scarantino. Licencia Apache 2.0.

- Pedir una foto: LowRateWPAN.setAccessoryParam con {"SnapshotTest": 1}.
- La central avisa dos veces: ManualTest (ya sacó la foto) y, unos segundos después,
  SpecialFileDelayUpload con el mismo número de envío y la ruta del archivo listo.
- El archivo se baja con files.async_fetch.

- Con más de una foto ("Fotos a pedido" o "Fotos por disparo"), la central arma un video MP4:
  se guarda entero y su último cuadro queda como "Última foto".

También se guardan las fotos pedidas desde DMSS o DoLynk: el aviso es el mismo.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from functools import partial
import logging
import time
from typing import Any

from homeassistant.components.button import ButtonEntity
from homeassistant.components.image import Image, ImageEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util, slugify

from .. import catalog as cat
from ..const import CONF_LOCAL_HOST, CONF_LOCAL_PASSWORD, CONF_LOCAL_PORT, CONF_LOCAL_USER, DEFAULT_LOCAL_PORT
from ..dynamic import async_add_dynamic
from ..image import LAST_PREFIX, MEDIA_FOLDER, _media_root, _read_photo, _save_photo, _save_video
from ..texts import shown
from .connect import TRANSPORT_DHIP
from .coordinator import LocalCoordinator, LocalZone
from .dhip import LocalError
from .entities import _hub_id, _ZoneEntity
from .events import event_zone
from .files import async_fetch, extract_jpeg, extract_video

_LOGGER = logging.getLogger(__name__)

MIN_INTERVAL = 30  # segundos entre fotos: cada una gasta batería
READY_WAIT = 20  # si no llega el segundo aviso, se prueba con la ruta del primero
VIDEO_WAIT = 60  # un video tarda más en estar listo
FRAME_TIMEOUT = 30  # segundos para sacar un cuadro del video
PICTURE, VIDEO = 1, 2  # FileType


def _cameras(coordinator: LocalCoordinator):
    # Las descargas van por DHIP: con el transporte HTTP no hay fotos.
    if coordinator.hub is None or getattr(coordinator.client, "transport", None) != TRANSPORT_DHIP:
        return
    for zone in coordinator.hub.zones.values():
        if cat.CAMERA in zone.traits and zone.serial and not zone.is_external:
            yield zone


async def async_setup_images(hass: HomeAssistant, entry: ConfigEntry, add: AddEntitiesCallback) -> None:
    coordinator: LocalCoordinator = entry.runtime_data

    def candidates():
        for zone in _cameras(coordinator):
            yield f"{zone.key}_last_snapshot", partial(LocalSnapshotImage, coordinator, zone, entry)

    async_add_dynamic(entry, coordinator, add, candidates)


async def async_setup_buttons(hass: HomeAssistant, entry: ConfigEntry, add: AddEntitiesCallback) -> None:
    coordinator: LocalCoordinator = entry.runtime_data

    def candidates():
        for zone in _cameras(coordinator):
            yield f"{zone.key}_take_snapshot", partial(LocalSnapshotButton, coordinator, zone, "take_snapshot", "take_snapshot")

    async_add_dynamic(entry, coordinator, add, candidates)


class LocalSnapshotButton(_ZoneEntity, ButtonEntity):
    """Saca una foto con la cámara (como mucho una cada 30 s)."""

    _last = -float(MIN_INTERVAL)

    async def async_press(self) -> None:
        if time.monotonic() - self._last < MIN_INTERVAL:
            raise HomeAssistantError(shown(self.hass, "Esperá 30 segundos entre fotos"))
        client = self.coordinator.client
        if client is None:
            raise HomeAssistantError(shown(self.hass, "sin conexión con la central"))
        self._last = time.monotonic()
        try:
            await client.async_call(
                "LowRateWPAN.setAccessoryParam",
                {"Condition": {"SN": self.zone.serial}, "Info": {"SnapshotTest": 1}},
            )
        except (LocalError, OSError, TimeoutError) as err:
            self._last = -float(MIN_INTERVAL)
            detail = str(err) or "sin respuesta de la central"
            raise HomeAssistantError(shown(self.hass, detail)) from err


class LocalSnapshotImage(_ZoneEntity, ImageEntity):
    """Última foto de la cámara, bajada directo de la central."""

    _attr_content_type = "image/jpeg"

    def __init__(self, coordinator: LocalCoordinator, zone: LocalZone, entry: ConfigEntry) -> None:
        _ZoneEntity.__init__(self, coordinator, zone, "last_snapshot", "last_snapshot")
        ImageEntity.__init__(self, coordinator.hass)
        self._entry = entry
        self._waiting: dict[str, asyncio.TimerHandle] = {}
        self._folder = _media_root(coordinator.hass) / MEDIA_FOLDER / (slugify(zone.name) or zone.serial.lower())
        self._last_name = f"{LAST_PREFIX}_{slugify(_hub_id(coordinator))}_{slugify(zone.serial)}.jpg"

    @property
    def available(self) -> bool:
        return True  # la última foto se ve aunque la central no conteste

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(async_dispatcher_connect(self.hass, self.coordinator.event_signal, self._handle_event))
        self.async_on_remove(self._cancel_waiting)
        stored = await self.hass.async_add_executor_job(_read_photo, self._folder, self._last_name)
        if stored is not None and self._cached_image is None:
            self._cached_image = Image(content_type="image/jpeg", content=stored[0])
            self._attr_image_last_updated = datetime.fromtimestamp(stored[1], timezone.utc)

    async def async_image(self) -> bytes | None:
        return self._cached_image.content if self._cached_image is not None else None

    @callback
    def _cancel_waiting(self) -> None:
        for timer in self._waiting.values():
            timer.cancel()
        self._waiting.clear()

    @callback
    def _handle_event(self, event: dict[str, Any]) -> None:
        data = event.get("Data")
        if not isinstance(data, dict):
            return
        if event.get("Code") == "SpecialFileDelayUpload":
            timer = self._waiting.pop(str(data.get("UploadSeq") or ""), None)
            if timer is None:
                return
            timer.cancel()
            files = data.get("Files")
            first = files[0] if isinstance(files, list) and files and isinstance(files[0], dict) else {}
            length = first.get("Length")
            self._download(str(first.get("FilePath") or ""), length if isinstance(length, int) and length > 0 else None)
            return
        path, seq = str(data.get("FilePath") or ""), str(data.get("DelayUploadSeq") or "")
        if data.get("FileType") not in (PICTURE, VIDEO) or not path:
            return
        zone = event_zone(self.coordinator, event)
        if zone is None or zone.key != self.zone.key or seq in self._waiting:
            return
        if not seq:
            self._download(path, None)
            return
        self._waiting[seq] = self.hass.loop.call_later(
            READY_WAIT if data["FileType"] == PICTURE else VIDEO_WAIT, self._not_ready, seq, path
        )

    @callback
    def _not_ready(self, seq: str, path: str) -> None:
        self._waiting.pop(seq, None)
        self._download(path, None)

    @callback
    def _download(self, path: str, length: int | None) -> None:
        if path:
            self._entry.async_create_background_task(
                self.hass, self._async_download(path, length), f"dahua_alarm foto {self.zone.serial}"
            )

    async def _async_download(self, path: str, length: int | None) -> None:
        data = self._entry.data
        try:
            raw = await async_fetch(
                data[CONF_LOCAL_HOST],
                int(data.get(CONF_LOCAL_PORT) or DEFAULT_LOCAL_PORT),
                data.get(CONF_LOCAL_USER) or "admin",
                data.get(CONF_LOCAL_PASSWORD) or "",
                path,
                length,
            )
        except (LocalError, OSError, TimeoutError) as err:
            _LOGGER.warning("No se pudo bajar la foto de %s: %s", self.zone.name, str(err) or "sin respuesta")
            return
        stamp = dt_util.now().strftime("%Y-%m-%d_%H-%M-%S")
        if (video := extract_video(raw, length)) is not None:
            photo = await self._async_last_frame(video, stamp)
        else:
            photo = extract_jpeg(raw, length)
        if photo is None:
            _LOGGER.warning("La central entregó %s bytes sin una foto de %s", len(raw), self.zone.name)
            return
        self._cached_image = Image(content_type="image/jpeg", content=photo)
        self._attr_image_last_updated = dt_util.utcnow()
        self.async_write_ha_state()
        try:
            await self.hass.async_add_executor_job(_save_photo, self._folder, self._last_name, photo, stamp)
        except OSError as err:
            _LOGGER.warning("No se pudo guardar la foto de %s: %s", self.zone.name, err)

    async def _async_last_frame(self, video: bytes, stamp: str) -> bytes | None:
        """Guarda el video y devuelve su último cuadro."""
        try:
            path = await self.hass.async_add_executor_job(_save_video, self._folder, video, stamp)
        except OSError as err:
            _LOGGER.warning("No se pudo guardar el video de %s: %s", self.zone.name, err)
            return None
        try:
            from homeassistant.components.ffmpeg import get_ffmpeg_manager  # solo si HA lo tiene

            process = await asyncio.create_subprocess_exec(
                get_ffmpeg_manager(self.hass).binary,
                *("-v", "error", "-i", str(path), "-q:v", "2", "-f", "image2pipe", "-c:v", "mjpeg", "-"),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
        except (ImportError, OSError, ValueError) as err:
            _LOGGER.warning("Sin ffmpeg no se puede mostrar el video de %s: %s", self.zone.name, err)
            return None
        try:
            async with asyncio.timeout(FRAME_TIMEOUT):
                frames, _ = await process.communicate()
        except TimeoutError:
            process.kill()
            await process.wait()
            return None
        start = frames.rfind(b"\xff\xd8\xff")
        return frames[start:] if start >= 0 else None
