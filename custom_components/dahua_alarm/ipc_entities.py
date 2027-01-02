"""Entidades de las cámaras, por DoLynk (ipc.py) o por la red local (ipc_lan.py)."""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from functools import partial
from typing import Any
from urllib.parse import urlsplit

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.components.button import ButtonDeviceClass, ButtonEntity
from homeassistant.components.camera import Camera, CameraEntityFeature
from homeassistant.components.event import EventDeviceClass
from homeassistant.components.image import ImageEntity
from homeassistant.components.light import ATTR_BRIGHTNESS, ColorMode, LightEntity
from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.components.select import SelectEntity
from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.components.siren import SirenEntity, SirenEntityFeature
from homeassistant.components.switch import SwitchEntity
from homeassistant.components.text import TextEntity
from homeassistant.components.websocket_api import current_connection
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfDataRate, UnitOfTime
from homeassistant.core import Context, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import ExtraStoredData, RestoredExtraData, RestoreEntity
from homeassistant.helpers.update_coordinator import CoordinatorEntity

try:
    from homeassistant.components.camera import CameraEntityCapabilities
except ImportError:  # antes de la 2026.11 Home Assistant no tenía audio en los dos sentidos
    CameraEntityCapabilities = None

from .const import DOMAIN, MANUFACTURER
from .door_prompt import get_prompt
from .dynamic import Candidate, async_add_dynamic
from .event import FreshEventEntity
from .texts import config_error
from .ipc_base import (
    ABILITIES,
    PTZ_DOWN,
    PTZ_LEFT,
    PTZ_RIGHT,
    PTZ_UP,
    CameraBaseCoordinator,
)

EVENT_TYPES = (
    "videoMotion", "smdHuman", "smdAnimal", "smdVehicle", "smdHumanAndVehicle",
    "AnimalDetection", "AudioMutation", "videoBlind", "SceneChange", "storageAbnormal",
    "CrossLineDetection", "CrossRegionDetection", "WanderDetection", "callEvent",
    "online", "offline",
)

VIEW_WIDTH = 1280  # ancho del video convertido (menos trabajo para el equipo de HA)


class CameraBase(CoordinatorEntity[CameraBaseCoordinator]):
    """Base: dispositivo y disponibilidad."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: CameraBaseCoordinator, key: str, translation_key: str | None = None) -> None:
        super().__init__(coordinator)
        details = coordinator.data.details
        self._attr_unique_id = f"{coordinator.uid}_{key}"
        self._attr_translation_key = translation_key or key
        self._attr_device_info = coordinator.device_info_for(DeviceInfo(
            identifiers={(DOMAIN, coordinator.uid)},
            name=details.get("deviceName") or coordinator.device_id,
            manufacturer=MANUFACTURER,
            model=details.get("deviceModel"),
            sw_version=details.get("deviceVersion"),
            serial_number=coordinator.device_id,
        ))

    @property
    def available(self) -> bool:
        return super().available and self.coordinator.data.online


class DahuaCamera(CameraBase, Camera):
    """Foto y, en la conexión local, video en vivo."""

    _attr_brand = MANUFACTURER

    def __init__(self, coordinator: CameraBaseCoordinator, sub_stream: bool) -> None:
        CameraBase.__init__(self, coordinator, "camera_sub" if sub_stream else "camera")
        Camera.__init__(self)
        self._sub_stream = sub_stream
        self._original_video = False
        self._attr_model = coordinator.data.details.get("deviceModel")
        self._attr_entity_registry_enabled_default = not sub_stream
        if coordinator.stream_url(sub_stream):
            self._attr_supported_features = CameraEntityFeature.STREAM
        if not sub_stream:
            self._attr_name = None  # lleva el nombre de la cámara

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        known = getattr(self.coordinator, "cameras", None)
        if known is not None:  # la ventana del portero necesita saber cuáles son
            known[self.unique_id.removeprefix(f"{self.coordinator.uid}_")] = self

    @property
    def motion_detection_enabled(self) -> bool:
        return bool(self.coordinator.data.abilities.get("motionDetect"))

    def _url(self) -> str | None:
        return self.coordinator.stream_url(self._sub_stream)

    def _codec(self) -> str | None:
        return self.coordinator.codec(self._sub_stream)

    def _can_talk(self) -> bool:
        return not self._sub_stream and self.coordinator.can_talk

    @property
    def camera_entity_capabilities(self) -> Any:
        """Botón para hablar por la cámara (hay que prenderlo en Ajustes, Sistema, Laboratorio)."""
        if CameraEntityCapabilities is None:
            return None
        return CameraEntityCapabilities(two_way_audio=self._can_talk())

    def _talks_here(self) -> bool:
        """Se puede hablar y el servidor de video es el de Home Assistant (en el mismo equipo)."""
        if not self._can_talk() or not getattr(self.camera_capabilities, "two_way_audio", False):
            return False
        server = getattr(self.hass.data.get("go2rtc"), "url", None) or ""
        return urlsplit(server).hostname in ("localhost", "127.0.0.1")

    async def stream_source(self) -> str | None:
        """Dirección del video. En pantalla (WebRTC) se convierte a H.264 mientras se mira,
        solo si la cámara manda H.265: muchos navegadores no lo reproducen."""
        url = self._url()
        codec = self._codec() or ""
        if url is None or self._original_video:
            return url
        if self._talks_here() and (bridge := await self.coordinator.async_talk_url()):
            return bridge
        if codec.startswith("H.264"):
            return url + self.coordinator.view_options
        width = "" if self._sub_stream else f"#width={VIEW_WIDTH}"
        return f"ffmpeg:{url}#video=h264{width}#audio=copy"

    async def async_create_stream(self) -> Any:
        """HLS y grabaciones: video original, sin convertir."""
        self._original_video = True
        try:
            return await super().async_create_stream()
        finally:
            self._original_video = False

    async def async_ptz_goto(self, pan: float | None = None, tilt: float | None = None, zoom: float | None = None) -> None:
        """Servicio dahua_alarm.ptz_goto."""
        if getattr(self.coordinator, "dome", None) is None:
            raise config_error(self.hass, "esta cámara no tiene zoom óptico ni posición exacta")
        await self.coordinator.async_dome(self.coordinator.dome.async_goto(pan, tilt, zoom))

    async def async_camera_image(self, width: int | None = None, height: int | None = None) -> bytes | None:
        return await self.coordinator.async_snapshot()


class TalkCamera(DahuaCamera):
    """Portero: la misma imagen, con el botón para hablar.

    Va aparte porque pedirle el canal de voz lo pone "en llamada": así, mirar la cámara
    común no lo ocupa, y la llamada dura solo mientras esta está abierta.
    """

    def __init__(self, coordinator: CameraBaseCoordinator) -> None:
        super().__init__(coordinator, False)
        self._attr_unique_id = f"{coordinator.uid}_camera_talk"
        self._attr_translation_key = "camera_talk"
        del self._attr_name

    def _can_talk(self) -> bool:
        return self.coordinator.can_talk_apart

    def talks_here(self) -> bool:
        return self._talks_here()

    async def async_handle_async_webrtc_offer(self, offer_sdp: str, session_id: str, send_message: Any) -> None:
        """Hablar: solo quien recibe el aviso del portero (ver door_prompt.py)."""
        if (connection := current_connection.get()) is not None:
            await get_prompt(self.hass).async_check_door(Context(user_id=connection.user.id), "alert")
        await super().async_handle_async_webrtc_offer(offer_sdp, session_id, send_message)


class LensCamera(DahuaCamera):
    """Otro lente de la misma cámara: video y foto."""

    def __init__(self, coordinator: Any, lens: int, sub_stream: bool) -> None:
        super().__init__(coordinator, sub_stream)
        self._lens = lens
        self._attr_unique_id = f"{coordinator.uid}_lens{lens + 1}{'_sub' if sub_stream else ''}"
        name = coordinator.control.lenses[lens - 1]
        if hasattr(self, "_attr_name"):
            del self._attr_name
        self._attr_translation_key = "camera_lens_sub" if sub_stream else "camera_lens"
        self._attr_translation_placeholders = {"name": name or str(lens + 1)}

    def _url(self) -> str | None:
        return self.coordinator.lens_url(self._lens, self._sub_stream)

    def _can_talk(self) -> bool:
        return False  # el parlante es uno solo: se habla por el primer lente

    def _codec(self) -> str | None:
        return self.coordinator.lens_codec(self._lens, self._sub_stream)

    async def async_camera_image(self, width: int | None = None, height: int | None = None) -> bytes | None:
        return await self.coordinator.async_lens_snapshot(self._lens)


class CameraOnline(CameraBase, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: CameraBaseCoordinator) -> None:
        super().__init__(coordinator, "online")

    @property
    def available(self) -> bool:
        return self.coordinator.last_update_success

    @property
    def is_on(self) -> bool:
        return self.coordinator.data.online


class CameraDetection(CameraBase, BinarySensorEntity):
    """Movimiento, persona, mascota, vehículo o sonido (por aviso de la cámara)."""

    def __init__(self, coordinator: CameraBaseCoordinator, kind: str, device_class: BinarySensorDeviceClass) -> None:
        super().__init__(coordinator, f"detect_{kind}", f"cam_{kind}")
        self._kind = kind
        self._attr_device_class = device_class

    @property
    def is_on(self) -> bool:
        return self.coordinator.is_detected(self._kind)


@dataclass(frozen=True)
class CameraSensorType:
    key: str
    value: Callable[[Any], Any]
    unit: str | None = None
    numeric: bool = True


SENSORS = (
    CameraSensorType("cam_wifi", lambda data: data.wifi),
    CameraSensorType("cam_sd_status", lambda data: data.sd_status, numeric=False),
    CameraSensorType("cam_sd_used", lambda data: data.sd_used, PERCENTAGE),
)


class CameraSensor(CameraBase, SensorEntity):
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: CameraBaseCoordinator, kind: CameraSensorType) -> None:
        super().__init__(coordinator, kind.key)
        self._kind = kind
        self._attr_native_unit_of_measurement = kind.unit
        if kind.numeric:
            self._attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self) -> Any:
        return self._kind.value(self.coordinator.data)


class CameraAbilitySwitch(CameraBase, SwitchEntity):
    """Función on/off de la cámara (las mismas de DMSS)."""

    def __init__(self, coordinator: CameraBaseCoordinator, ability: str) -> None:
        super().__init__(coordinator, f"ability_{ability}", ABILITIES[ability][1])
        self._ability = ability
        if ability not in ("closeCamera", "smartTrack", "whiteLight", "phoneSilence"):
            self._attr_entity_category = EntityCategory.CONFIG

    @property
    def is_on(self) -> bool | None:
        return self.coordinator.data.abilities.get(self._ability)

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_ability(self._ability, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_ability(self._ability, False)


class CameraFlipSwitch(CameraBase, SwitchEntity):
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: CameraBaseCoordinator) -> None:
        super().__init__(coordinator, "flip", "cam_flip")

    @property
    def is_on(self) -> bool | None:
        return self.coordinator.data.flipped

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_flip(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_flip(False)


class CameraRule(CameraBase, SwitchEntity):
    """Una regla inteligente dibujada en la cámara o en el grabador."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: CameraBaseCoordinator, index: int) -> None:
        super().__init__(coordinator, f"rule_{index}", "cam_rule")
        self._index = index
        self._attr_translation_placeholders = {"rule": rule_label(coordinator, index)}
        self._attr_entity_registry_enabled_default = coordinator.data.rules[index] != (FACTORY_RULE, False)

    @property
    def available(self) -> bool:
        return super().available and self._index in self.coordinator.data.rules

    @property
    def is_on(self) -> bool | None:
        rule = self.coordinator.data.rules.get(self._index)
        return None if rule is None else rule[1]

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_rule(self._index, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_rule(self._index, False)


FACTORY_RULE = "FullScreen"  # la que viene de fábrica en los grabadores: toda la imagen


def rule_label(coordinator: CameraBaseCoordinator, index: int) -> str:
    name = coordinator.data.rules[index][0]
    if name != FACTORY_RULE:
        return name
    return "Pantalla completa" if coordinator.hass.config.language.startswith("es") else "Full screen"


class CameraRuleDetection(CameraBase, BinarySensorEntity):
    """Se cumplió esa regla: un sensor por cada una, para automatizar cada cruce por separado."""

    _attr_device_class = BinarySensorDeviceClass.MOTION

    def __init__(self, coordinator: CameraBaseCoordinator, index: int) -> None:
        super().__init__(coordinator, f"rule_{index}_detected", "cam_rule_detected")
        self._index = index
        self._attr_translation_placeholders = {"rule": rule_label(coordinator, index)}
        self._attr_entity_registry_enabled_default = coordinator.data.rules[index] != (FACTORY_RULE, False)

    @property
    def available(self) -> bool:
        return super().available and self._index in self.coordinator.data.rules

    @property
    def is_on(self) -> bool:
        rule = self.coordinator.data.rules.get(self._index)
        return rule is not None and self.coordinator.is_detected(f"rule {rule[0]}")


class CameraSensitivity(CameraBase, SelectEntity):
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: CameraBaseCoordinator) -> None:
        super().__init__(coordinator, "sensitivity", "cam_sensitivity")
        self._attr_options = [str(n) for n in coordinator.data.sensitivity_levels or range(1, 6)]

    @property
    def current_option(self) -> str | None:
        level = self.coordinator.data.sensitivity
        return None if level is None else str(level)

    async def async_select_option(self, option: str) -> None:
        await self.coordinator.async_set_sensitivity(int(option))


class CameraChoice(CameraBase, SelectEntity):
    """Luces y día/noche."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: CameraBaseCoordinator, key: str) -> None:
        super().__init__(coordinator, key)
        self._key = key
        self._attr_options = list(coordinator.data.options[key])

    @property
    def current_option(self) -> str | None:
        return self.coordinator.data.choices.get(self._key)

    async def async_select_option(self, option: str) -> None:
        await self.coordinator.async_choose(self._key, option)


class CameraNumber(CameraBase, NumberEntity):
    """Ajuste numérico: imagen, volúmenes, pantalla."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_native_step = 1

    def __init__(self, coordinator: CameraBaseCoordinator, key: str) -> None:
        super().__init__(coordinator, key)
        self._key = key
        self._attr_native_min_value, self._attr_native_max_value = coordinator.data.limits.get(key, (0, 100))
        if key.endswith("_time"):
            self._attr_native_unit_of_measurement = UnitOfTime.SECONDS
        elif key.endswith("_bitrate"):
            self._attr_native_unit_of_measurement = UnitOfDataRate.KILOBITS_PER_SECOND
            self._attr_mode = NumberMode.BOX
        elif key.endswith("_fps"):
            self._attr_native_unit_of_measurement = "fps"

    @property
    def native_value(self) -> int | None:
        return self.coordinator.data.numbers.get(self._key)

    async def async_set_native_value(self, value: float) -> None:
        await self.coordinator.async_set_number(self._key, int(value))


class CameraNtpServer(CameraBase, TextEntity):
    """De dónde toma la hora la cámara."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_native_min = 1
    _attr_native_max = 63
    _attr_pattern = r"^[A-Za-z0-9.:\-]+$"

    def __init__(self, coordinator: CameraBaseCoordinator) -> None:
        super().__init__(coordinator, "cam_ntp_server")

    @property
    def native_value(self) -> str | None:
        return self.coordinator.data.ntp_server or None  # vacío: todavía sin cargar

    async def async_set_value(self, value: str) -> None:
        await self.coordinator.async_set_ntp_server(value)


class CameraWhiteLight(CameraBase, LightEntity, RestoreEntity):
    """Luz blanca prendida a mano. Al apagarla, la cámara vuelve a como estaba antes.

    Con luz dual hay que pasar la cámara al modo de luz blanca: en el inteligente acepta la
    orden y no prende. Lo anterior se guarda por si HA se reinicia con la luz prendida.
    """

    _attr_color_mode = ColorMode.BRIGHTNESS
    _attr_supported_color_modes = {ColorMode.BRIGHTNESS}

    def __init__(self, coordinator: CameraBaseCoordinator) -> None:
        super().__init__(coordinator, "white_light", "cam_white_light")
        self._before: dict[str, Any] = {}  # lo leído al prender; vacío si no la prendió Home Assistant
        self._turning_on = False

    @property
    def extra_restore_state_data(self) -> ExtraStoredData:
        return RestoredExtraData(self._before)

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (stored := await self.async_get_last_extra_data()) is not None:
            self._before = stored.as_dict()

    @callback
    def _handle_coordinator_update(self) -> None:
        # Apagada desde la cámara o la app: lo guardado ya no corresponde.
        if (
            self._before and not self._turning_on and not self.is_on
            and self.coordinator.last_update_success and self.coordinator.data.choices.get("cam_white_mode")
        ):
            self._before = {}
        super()._handle_coordinator_update()

    @property
    def is_on(self) -> bool:
        choices = self.coordinator.data.choices
        manual = choices.get("cam_white_mode") == "on" or bool(self._before.get("by_scheme"))
        return manual and choices.get("cam_light_scheme", "white") == "white"

    @property
    def brightness(self) -> int | None:
        level = self.coordinator.data.light
        return None if level is None else round(level * 255 / 100)

    async def async_turn_on(self, **kwargs: Any) -> None:
        data = self.coordinator.data
        if not self.is_on:
            self._before = {
                "mode": data.choices.get("cam_white_mode"),
                "scheme": data.choices.get("cam_light_scheme"),
                "level": data.light,
            }
            self.async_write_ha_state()
        level = data.light or 100
        if ATTR_BRIGHTNESS in kwargs:
            level = max(1, round(kwargs[ATTR_BRIGHTNESS] * 100 / 255))
        self._turning_on = True
        try:
            try:
                await self.coordinator.async_light("on", level)
            except HomeAssistantError:
                if data.choices.get("cam_light_scheme", "white") == "white":
                    raise
                # No guarda el modo manual (DH-P3F). Con la iluminación en luz blanca y el modo
                # automático prende igual si está oscuro: comprobado con la cámara.
                await self.coordinator.async_choose("cam_light_scheme", "white")
                self._before["by_scheme"] = True
                self.async_write_ha_state()
                return
            if data.choices.get("cam_light_scheme", "white") != "white":
                await self.coordinator.async_choose("cam_light_scheme", "white")
        finally:
            self._turning_on = False

    async def async_turn_off(self, **kwargs: Any) -> None:
        if not self.is_on:
            return
        data, before = self.coordinator.data, self._before
        # Solo se repone lo que se leyó al prenderla. Sin eso, se apaga y no se toca nada más.
        scheme, mode = before.get("scheme"), before.get("mode")
        restore = scheme in data.options.get("cam_light_scheme", []) and scheme != data.choices.get("cam_light_scheme")
        if restore:
            await self.coordinator.async_choose("cam_light_scheme", scheme)
        if mode not in ("auto", "off") and not (mode == "on" and restore):
            mode = "off"
        await self.coordinator.async_light(mode, before.get("level"))
        self._before = {}
        self.async_write_ha_state()


class CameraPreset(CameraBase, SelectEntity):
    """Mueve la cámara a una posición guardada."""

    def __init__(self, coordinator: CameraBaseCoordinator) -> None:
        super().__init__(coordinator, "preset", "cam_preset")

    def _labels(self) -> dict[int, str]:
        presets = self.coordinator.data.presets
        names = list(presets.values())
        return {i: (n if names.count(n) == 1 else f"{n} ({i})") for i, n in sorted(presets.items())}

    @property
    def options(self) -> list[str]:
        return list(self._labels().values())

    @property
    def current_option(self) -> str | None:
        return self._labels().get(self.coordinator.current_preset or 0)

    async def async_select_option(self, option: str) -> None:
        for index, label in self._labels().items():
            if label == option:
                await self.coordinator.async_goto_preset(index)
                return


class CameraButton(CameraBase, ButtonEntity):
    def __init__(
        self,
        coordinator: CameraBaseCoordinator,
        key: str,
        action: Callable[[], Awaitable[None]],
        category: EntityCategory | None = None,
        device_class: ButtonDeviceClass | None = None,
    ) -> None:
        super().__init__(coordinator, key)
        self._action = action
        self._attr_entity_category = category
        self._attr_device_class = device_class

    async def async_press(self) -> None:
        await self._action()


class OpenDoorButton(CameraButton):
    """Abrir la puerta: solo quien tiene permiso (ver door_prompt.py)."""

    async def async_press(self) -> None:
        prompt = get_prompt(self.hass)
        user = await prompt.async_check_door(self._context)
        await self._action()
        prompt.note_open(self.coordinator.config_entry.entry_id, user)


class CancelCallButton(CameraButton):
    """Cortar la llamada: solo quien recibe el aviso del portero."""

    async def async_press(self) -> None:
        await get_prompt(self.hass).async_check_door(self._context, "alert")
        await self._action()


class CameraSiren(CameraBase, SirenEntity):
    _attr_supported_features = SirenEntityFeature.TURN_ON | SirenEntityFeature.TURN_OFF

    def __init__(self, coordinator: CameraBaseCoordinator) -> None:
        super().__init__(coordinator, "siren", "cam_siren")

    @property
    def is_on(self) -> bool:
        return self.coordinator.siren_until > time.monotonic()

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_siren(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_siren(False)


class CameraEvents(CameraBase, FreshEventEntity):
    """Último aviso de la cámara, para usar como disparador."""

    def __init__(self, coordinator: CameraBaseCoordinator) -> None:
        super().__init__(coordinator, "events")
        self._attr_event_types = list(EVENT_TYPES)

    @property
    def available(self) -> bool:
        return self.coordinator.last_update_success

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self.coordinator.async_listen_events(self._handle_event))

    @callback
    def _handle_event(self, event: dict[str, Any]) -> None:
        kind = event["type"]
        if kind not in self._attr_event_types:
            self._attr_event_types = [*self._attr_event_types, kind]
        self._trigger_event(kind, {k: v for k, v in event.items() if k != "type" and v is not None})
        self.async_write_ha_state()


class IntercomDoorbell(CameraBase, FreshEventEntity):
    """Timbre: un evento por cada vez que tocan."""

    _attr_device_class = EventDeviceClass.DOORBELL
    _attr_event_types = ["ring"]

    def __init__(self, coordinator: CameraBaseCoordinator) -> None:
        super().__init__(coordinator, "doorbell")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self.coordinator.async_listen_rings(self._ring))

    @callback
    def _ring(self) -> None:
        self._trigger_event("ring")
        self.async_write_ha_state()


class IntercomDoor(CameraBase, BinarySensorEntity):
    """Puerta, según el contacto conectado al portero."""

    _attr_device_class = BinarySensorDeviceClass.DOOR

    def __init__(self, coordinator: CameraBaseCoordinator) -> None:
        super().__init__(coordinator, "intercom_door")

    @property
    def is_on(self) -> bool | None:
        return self.coordinator.door_open


class IntercomCall(CameraBase, SensorEntity):
    """En qué está la llamada."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ["idle", "ringing", "answered", "missed"]

    def __init__(self, coordinator: CameraBaseCoordinator) -> None:
        super().__init__(coordinator, "intercom_call")

    @property
    def native_value(self) -> str:
        return self.coordinator.call


class CameraLastDetection(CameraBase, ImageEntity):
    """Foto que manda la cámara con el último aviso."""

    _attr_content_type = "image/jpeg"

    def __init__(self, coordinator: CameraBaseCoordinator) -> None:
        CameraBase.__init__(self, coordinator, "last_detection", "cam_last_detection")
        ImageEntity.__init__(self, coordinator.hass)
        self._shown: str | None = None
        self._content: bytes | None = None

    @property
    def available(self) -> bool:
        return self.coordinator.last_update_success

    @callback
    def _handle_coordinator_update(self) -> None:
        picture = self.coordinator.last_picture
        if picture is not None and picture[0] != self._shown:
            self._shown = picture[0]
            self.hass.async_create_task(self._async_load(*picture))
        super()._handle_coordinator_update()

    async def _async_load(self, url: str, when: Any) -> None:
        content = await self.coordinator.async_picture(url)
        if content is not None and url == self._shown:
            self._content = content
            self._attr_image_last_updated = when
            self.async_write_ha_state()

    async def async_image(self) -> bytes | None:
        return self._content


def async_add_camera_entities(entry: ConfigEntry, add: AddEntitiesCallback, platform: str) -> None:
    """Entidades de la cámara (o del grabador y sus canales)."""
    coordinator: CameraBaseCoordinator = entry.runtime_data
    for item in (coordinator, *getattr(coordinator, "channels", {}).values()):
        _async_add(entry, add, platform, item)


def _async_add(
    entry: ConfigEntry, add: AddEntitiesCallback, platform: str, coordinator: CameraBaseCoordinator
) -> None:
    """Si después informa algo más (sirena, tarjeta SD...), se agrega."""
    from .ipc_dome import dome_entities
    from .recorder import ChannelCoordinator
    from .recorder_entities import extra_entities, quiet

    seen: list[Any] = [None, []]

    def candidates() -> list[Candidate]:
        data = coordinator.data
        if data is None:  # un canal que todavía no contestó
            return []
        signature = (data.capabilities, set(data.abilities))
        if signature != seen[0]:
            seen[0] = signature
            entities = camera_entities(coordinator, platform) + extra_entities(coordinator, platform)
            entities += dome_entities(coordinator, platform)
            if isinstance(coordinator, ChannelCoordinator):
                entities = [quiet(coordinator, entity) for entity in entities]
            seen[1] = [(entity.unique_id, partial(_same, entity)) for entity in entities]
        return seen[1]

    async_add_dynamic(entry, coordinator, add, candidates)


def _same(entity: Entity) -> Entity:
    return entity


def camera_entities(coordinator: CameraBaseCoordinator, platform: str) -> list[Entity]:
    """Entidades de cada plataforma, solo con lo que la cámara soporta."""
    data = coordinator.data
    c = coordinator
    if not c.has_video and platform in ("camera", "image"):
        return []
    if platform == "camera":
        cameras: list[Entity] = [DahuaCamera(c, False)]
        if c.stream_url(True):
            cameras.append(DahuaCamera(c, True))
        if CameraEntityCapabilities is not None and c.can_talk_apart:
            cameras.append(TalkCamera(c))
        for lens in range(1, 1 + len(getattr(getattr(c, "control", None), "lenses", ()))):
            cameras += [LensCamera(c, lens, False), LensCamera(c, lens, True)]
        return cameras
    if platform == "binary_sensor":
        entities: list[Entity] = [CameraOnline(c)]
        if data.supports("AlarmMD", "SMDH"):
            entities.append(CameraDetection(c, "motion", BinarySensorDeviceClass.MOTION))
        for capability, kind, device_class in (
            ("SMDH", "person", BinarySensorDeviceClass.OCCUPANCY),
            ("SMDA", "pet", BinarySensorDeviceClass.OCCUPANCY),
            ("SMDV", "vehicle", BinarySensorDeviceClass.OCCUPANCY),
            ("AudioMutation", "sound", BinarySensorDeviceClass.SOUND),
            ("warning_line", "line", BinarySensorDeviceClass.MOTION),
            ("warning_region", "region", BinarySensorDeviceClass.MOTION),
            ("warning_blind", "blind", BinarySensorDeviceClass.PROBLEM),
        ):
            if data.supports(capability):
                entities.append(CameraDetection(c, kind, device_class))
        entities += [CameraRuleDetection(c, index) for index in data.rules]
        if data.supports("DoorStatus"):
            entities.append(IntercomDoor(c))
        return entities
    if platform == "sensor":
        call: list[Entity] = [IntercomCall(c)] if data.supports("OpenDoor") else []
        return call + [
            CameraSensor(c, kind)
            for kind, capability in zip(SENSORS, ("WLAN", "LocalStorage", "LocalStorage"))
            if data.supports(capability)
        ]
    if platform == "switch":
        switches: list[Entity] = [CameraAbilitySwitch(c, name) for name in data.abilities]
        if data.supports("FrameReverse"):
            switches.append(CameraFlipSwitch(c))
        switches += [CameraRule(c, index) for index in data.rules]
        return switches
    if platform == "select":
        selects: list[Entity] = []
        if data.supports("Preset"):
            selects.append(CameraPreset(c))
        if data.supports("COMSEN", "COMSENV2"):
            selects.append(CameraSensitivity(c))
        selects += [CameraChoice(c, key) for key in data.choices]
        return selects
    if platform == "number":
        return [CameraNumber(c, key) for key in data.numbers]
    if platform == "text":
        return [CameraNtpServer(c)] if data.supports("set_ntp_server") else []
    if platform == "light":
        return [CameraWhiteLight(c)] if data.supports("set_light") else []
    if platform == "button":
        buttons: list[Entity] = []
        if data.supports("OpenDoor"):
            buttons.append(OpenDoorButton(c, "open_door", c.async_open_door))
            buttons.append(CancelCallButton(c, "cancel_call", c.async_cancel_call))
        if data.supports("PT", "PT1", "PTZ"):
            for key, operation in (
                ("ptz_up", PTZ_UP), ("ptz_down", PTZ_DOWN), ("ptz_left", PTZ_LEFT), ("ptz_right", PTZ_RIGHT),
            ):
                buttons.append(CameraButton(c, key, lambda op=operation: c.async_move(op)))
        if data.supports("Preset"):
            buttons.append(CameraButton(c, "save_preset", c.async_save_preset, EntityCategory.CONFIG))
        if data.supports("PTZRESET"):
            buttons.append(CameraButton(c, "ptz_reset", c.async_ptz_reset, EntityCategory.CONFIG))
        if data.supports("Reboot"):
            buttons.append(
                CameraButton(c, "restart", c.async_restart, EntityCategory.CONFIG, ButtonDeviceClass.RESTART)
            )
        return buttons
    if platform == "siren":
        return [CameraSiren(c)] if data.supports("Siren", "ChnSiren") else []
    if platform == "event":
        return [CameraEvents(c), IntercomDoorbell(c)] if data.supports("OpenDoor") else [CameraEvents(c)]
    if platform == "image":
        return [CameraLastDetection(c)]
    return []
