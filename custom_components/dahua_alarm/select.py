"""Accessory settings with a list of options (wiring type, alarm type, power...)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .accessory import SELECT_FIELDS, ConfigField, SelectField, fields_for, has_external_input, has_user_controls, is_configurable
from .coordinator import DahuaAlarmCoordinator
from .entity import DahuaConfigEntity, remove_stale_entities

# Permisos de control del llavero: -1 = todas las áreas, 0 = ninguna, 1-32 = área.
# Las opciones incluyen los nombres de las áreas (dinámicos), así que no se pueden
# traducir con translations/: se elige el texto según el idioma de HA.
CONTROL_LABELS = {
    "es": ("Todas las áreas", "Ninguna"),
    "en": ("All areas", "None"),
}
CONTROL_AREAS_FIELD = ConfigField(
    key="control_areas",
    getter=lambda info: info.get("controlAreaIds"),
    builder=lambda info, value: {"controlAreaIds": value},
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    from .const import CONF_CONNECTION, CAMERA_CONNECTIONS, CONNECTION_LOCAL

    if entry.data.get(CONF_CONNECTION) in CAMERA_CONNECTIONS:
        from .ipc_entities import async_add_camera_entities

        async_add_camera_entities(entry, async_add_entities, "select")
        return
    if entry.data.get(CONF_CONNECTION) == CONNECTION_LOCAL:
        from .local.settings import async_setup_selects

        await async_setup_selects(hass, entry, async_add_entities)
        return
    coordinator: DahuaAlarmCoordinator = entry.runtime_data
    entities: list[SelectEntity] = []
    language = (hass.config.language or "en").split("-")[0]
    labels = CONTROL_LABELS.get(language, CONTROL_LABELS["en"])
    for device_id, hub in coordinator.hubs.items():
        for accessory_id, info in hub.accessories.items():
            for config in fields_for(info, SELECT_FIELDS):
                if config.external and not has_external_input(info):
                    continue
                entities.append(DahuaConfigSelect(coordinator, device_id, accessory_id, config))
            if "controlAreaIds" in info and has_user_controls(info) and is_configurable(info) and hub.areas:
                entities.append(DahuaControlAreasSelect(
                    coordinator, device_id, accessory_id, hub.areas, labels))
    remove_stale_entities(hass, entry, coordinator, "select", {entity.unique_id for entity in entities})
    async_add_entities(entities)


class DahuaConfigSelect(DahuaConfigEntity, SelectEntity):
    """Setting of an accessory with fixed options."""

    _config: SelectField

    @property
    def options(self) -> list[str]:
        return list(self._config.options.values())

    @property
    def current_option(self) -> str | None:
        value = self.config_value
        for api_value, option in self._config.options.items():
            if str(api_value) == str(value):
                return option
        return None

    async def async_select_option(self, option: str) -> None:
        for api_value, name in self._config.options.items():
            if name == option:
                await self.async_apply(api_value)
                return


class DahuaControlAreasSelect(DahuaConfigEntity, SelectEntity):
    """Áreas que controla el llavero: todas, ninguna o una sola (como en DMSS)."""

    def __init__(
        self,
        coordinator: DahuaAlarmCoordinator,
        device_id: str,
        accessory_id: str,
        areas: dict[int, str],
        labels: tuple[str, str],
    ) -> None:
        super().__init__(coordinator, device_id, accessory_id, CONTROL_AREAS_FIELD)
        self._areas = areas
        self._all, self._none = labels
        self._choices: dict[str, list[int]] = {self._all: [-1], self._none: [0]}
        for area_id, name in areas.items():
            self._choices[name] = [area_id]

    @property
    def options(self) -> list[str]:
        return list(self._choices)

    @property
    def current_option(self) -> str | None:
        ids: Any = self.config_value
        if not isinstance(ids, list):
            return None
        if -1 in ids:
            return self._all
        if not ids or 0 in ids:
            return self._none
        if len(ids) == 1 and ids[0] in self._areas:
            return self._areas[ids[0]]
        return None

    async def async_select_option(self, option: str) -> None:
        ids = self._choices.get(option)
        if ids is not None:
            await self.async_apply(ids)
