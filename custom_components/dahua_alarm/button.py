"""Botones de los accesorios: foto y pruebas de la cámara con PIR, pruebas de la sirena."""

from __future__ import annotations

from typing import Any

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .accessory import is_intercom_siren, is_pircam
from .api import DolynkError
from .coordinator import DahuaAlarmCoordinator
from .entity import DahuaAccessoryEntity
from .texts import config_error

# Pruebas de la cámara (pirCamera/setAccessoryInfo): {key: lo que se manda}.
PIRCAM_TESTS: dict[str, dict[str, Any]] = {
    "pircam_capture_test": {"snapshotTestEnable": True},
    "pircam_wifi_test": {"wifiTestEnable": True},
}
# Pruebas de la sirena con intercomunicador (la de sonido dura 5 s).
SIREN_TESTS: dict[str, dict[str, Any]] = {
    "siren_test": {"volumeTest": True},
    "siren_rfhd_test": {"RFHDTest": {"enable": True}},
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    from .const import CAMERA_CONNECTIONS, CONF_CONNECTION, CONNECTION_LOCAL, CONNECTION_SWITCH

    if entry.data.get(CONF_CONNECTION) == CONNECTION_SWITCH:
        from .netswitch_entities import async_add_switch_entities

        async_add_switch_entities(entry, async_add_entities, "button")
        return
    if entry.data.get(CONF_CONNECTION) in CAMERA_CONNECTIONS:
        from .ipc_entities import async_add_camera_entities

        async_add_camera_entities(entry, async_add_entities, "button")
        return
    if entry.data.get(CONF_CONNECTION) == CONNECTION_LOCAL:
        from .local.photos import async_setup_buttons

        await async_setup_buttons(hass, entry, async_add_entities)
        return
    coordinator: DahuaAlarmCoordinator = entry.runtime_data
    entities: list[ButtonEntity] = []
    for device_id, hub in coordinator.hubs.items():
        for accessory_id, info in hub.accessories.items():
            if is_intercom_siren(info):
                for key, payload in SIREN_TESTS.items():
                    entities.append(DahuaTestButton(coordinator, device_id, accessory_id, key, payload))
            if not is_pircam(info):
                continue
            entities.append(DahuaSnapshotButton(coordinator, device_id, accessory_id))
            for key, payload in PIRCAM_TESTS.items():
                entities.append(DahuaTestButton(coordinator, device_id, accessory_id, key, payload))
    async_add_entities(entities)


class DahuaSnapshotButton(DahuaAccessoryEntity, ButtonEntity):
    """Saca una foto con la cámara (como mucho una cada 30 s)."""

    _attr_translation_key = "take_snapshot"

    def __init__(self, coordinator: DahuaAlarmCoordinator, device_id: str, accessory_id: str) -> None:
        super().__init__(coordinator, device_id, accessory_id, "take_snapshot")

    async def async_press(self) -> None:
        try:
            done = await self.coordinator.async_pircam_snapshot(self._device_id, self._accessory_id)
        except DolynkError as err:
            raise config_error(self.hass, err) from err
        if not done:
            raise HomeAssistantError(
                "Esperá 30 segundos entre fotos"
                if self.hass.config.language.startswith("es")
                else "Wait 30 seconds between snapshots"
            )


class DahuaTestButton(DahuaAccessoryEntity, ButtonEntity):
    """Prueba de un accesorio (captura, RF-HD o sirena)."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self,
        coordinator: DahuaAlarmCoordinator,
        device_id: str,
        accessory_id: str,
        key: str,
        payload: dict[str, Any],
    ) -> None:
        super().__init__(coordinator, device_id, accessory_id, key)
        self._attr_translation_key = key
        self._payload = payload

    async def async_press(self) -> None:
        try:
            await self.coordinator.async_accessory_test(self._device_id, self._accessory_id, self._payload)
        except DolynkError as err:
            raise config_error(self.hass, err) from err
