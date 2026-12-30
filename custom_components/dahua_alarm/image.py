"""Última foto de la cámara con PIR (ARD1731-W2 y similares).

Cada foto se guarda en la carpeta de medios de HA (media/dahua_alarm/<cámara>/):
"ultima_<central>_<cámara>.jpg" (la que se muestra al reiniciar HA; va por número de
serie, así una cámara con el mismo nombre o en otra central empieza sin foto) y una
copia con fecha y hora, visible en Medios. Se conservan las últimas MAX_SAVED_PHOTOS.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import logging
from pathlib import Path

import httpx

from homeassistant.components.image import Image, ImageEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util, slugify

from .accessory import is_pircam
from .api import DolynkError
from .coordinator import DahuaAlarmCoordinator
from .entity import DahuaAccessoryEntity

_LOGGER = logging.getLogger(__name__)

MEDIA_FOLDER = "dahua_alarm"
LAST_PREFIX = "ultima"
MAX_SAVED_PHOTOS = 50


def _media_root(hass: HomeAssistant) -> Path:
    """Carpeta de medios de HA ("local" si está definida; si no, <config>/media)."""
    local = (hass.config.media_dirs or {}).get("local")
    return Path(local) if local else Path(hass.config.path("media"))


def _save_photo(folder: Path, last_name: str, content: bytes, stamp: str) -> None:
    """Guarda la foto como última y con fecha; borra las más viejas (en el executor)."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{stamp}.jpg").write_bytes(content)
    tmp = folder / (last_name + ".tmp")
    tmp.write_bytes(content)
    tmp.replace(folder / last_name)
    saved = sorted(p for p in folder.glob("*.jpg") if not p.name.startswith(LAST_PREFIX))
    for old in saved[:-MAX_SAVED_PHOTOS]:
        old.unlink(missing_ok=True)


def _save_video(folder: Path, content: bytes, stamp: str) -> Path:
    """Guarda el video de varias fotos juntas; borra los más viejos (en el executor)."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{stamp}.mp4"
    path.write_bytes(content)
    for old in sorted(folder.glob("*.mp4"))[:-MAX_SAVED_PHOTOS]:
        old.unlink(missing_ok=True)
    return path


def _read_photo(folder: Path, last_name: str) -> tuple[bytes, float] | None:
    path = folder / last_name
    if not path.is_file():
        return None
    return path.read_bytes(), path.stat().st_mtime


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    from .const import CAMERA_CONNECTIONS, CONF_CONNECTION, CONNECTION_LOCAL

    if entry.data.get(CONF_CONNECTION) in CAMERA_CONNECTIONS:
        from .ipc_entities import async_add_camera_entities

        async_add_camera_entities(entry, async_add_entities, "image")
        return
    if entry.data.get(CONF_CONNECTION) == CONNECTION_LOCAL:
        from .local.photos import async_setup_images

        await async_setup_images(hass, entry, async_add_entities)
        return
    coordinator: DahuaAlarmCoordinator = entry.runtime_data
    async_add_entities(
        DahuaPirCamImage(coordinator, device_id, accessory_id)
        for device_id, hub in coordinator.hubs.items()
        for accessory_id, info in hub.accessories.items()
        if is_pircam(info)
    )


class DahuaPirCamImage(DahuaAccessoryEntity, ImageEntity):
    """Última foto de la cámara. Se actualiza con el botón "Sacar foto" y al dispararse."""

    _attr_translation_key = "last_snapshot"
    _attr_content_type = "image/jpeg"

    def __init__(self, coordinator: DahuaAlarmCoordinator, device_id: str, accessory_id: str) -> None:
        DahuaAccessoryEntity.__init__(self, coordinator, device_id, accessory_id, "last_snapshot")
        ImageEntity.__init__(self, coordinator.hass)
        self._key = (device_id, accessory_id)
        self._was_alarm = False
        self._shown_url: str | None = None
        self._saved_url: str | None = None
        name = str(coordinator.hubs[device_id].accessories.get(accessory_id, {}).get("name") or "")
        self._folder = _media_root(coordinator.hass) / MEDIA_FOLDER / (slugify(name) or accessory_id.lower())
        self._last_name = f"{LAST_PREFIX}_{slugify(device_id)}_{slugify(accessory_id)}.jpg"
        self._load_snapshot()

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if self._cached_image is not None or self._shown_url:
            return
        # Al arrancar HA: se muestra la última foto guardada.
        stored = await self.hass.async_add_executor_job(_read_photo, self._folder, self._last_name)
        if stored is not None and self._cached_image is None and not self._shown_url:
            content, mtime = stored
            self._cached_image = Image(content_type="image/jpeg", content=content)
            self._attr_image_last_updated = datetime.fromtimestamp(mtime, timezone.utc)
            self.async_write_ha_state()

    @property
    def available(self) -> bool:
        # La foto sigue visible aunque la cámara no responda un momento.
        return self.coordinator.last_update_success

    def _load_snapshot(self) -> None:
        snapshot = self.coordinator.pircam_snapshots.get(self._key)
        if snapshot is None or snapshot[0] == self._shown_url:
            return
        self._shown_url, self._attr_image_last_updated = snapshot
        self._attr_image_url = self._shown_url
        self._cached_image = None  # que HA descargue la foto nueva
        if self.hass is not None:
            # Se baja enseguida, así está lista cuando se abre.
            self.hass.async_create_task(self.async_image())

    async def async_image(self) -> bytes | None:
        """Descarga la foto. DoLynk la sube con demora: mientras dé 404 se reintenta (~30 s)."""
        if self._cached_image is not None:
            return self._cached_image.content
        url = self._shown_url
        if not url:
            return None
        for _ in range(10):
            try:
                response = await self._client.get(url, timeout=10, follow_redirects=True)
                if response.status_code == 200 and response.content:
                    if url == self._shown_url:
                        self._cached_image = Image(content_type="image/jpeg", content=response.content)
                    if url != self._saved_url:
                        self._saved_url = url
                        stamp = dt_util.now().strftime("%Y-%m-%d_%H-%M-%S")
                        try:
                            await self.hass.async_add_executor_job(
                                _save_photo, self._folder, self._last_name, response.content, stamp
                            )
                        except OSError as err:
                            _LOGGER.warning("No se pudo guardar la foto de %s: %s", self._key[1], err)
                    return response.content
            except httpx.HTTPError as err:
                _LOGGER.debug("Foto de %s todavía no disponible: %s", self._key[1], err)
            await asyncio.sleep(3)
        _LOGGER.warning("No se pudo descargar la foto de %s", self._key[1])
        return None

    @callback
    def _handle_coordinator_update(self) -> None:
        status = self._status or {}
        alarm = str(status.get("alarmState")) == "1" or self.coordinator.is_event_alarm(*self._key)
        if alarm and not self._was_alarm:
            # Disparo: se pide una foto (como mucho una cada 30 s).
            self.hass.async_create_task(self._async_snapshot_on_alarm())
        self._was_alarm = alarm
        self._load_snapshot()
        super()._handle_coordinator_update()

    async def _async_snapshot_on_alarm(self) -> None:
        try:
            await self.coordinator.async_pircam_snapshot(*self._key)
        except DolynkError as err:
            _LOGGER.warning("No se pudo pedir la foto de %s: %s", self._key[1], err)
