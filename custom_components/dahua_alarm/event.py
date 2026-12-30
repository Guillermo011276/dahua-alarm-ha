"""Entidades de evento: lo último que informó la central o cada accesorio.

Sirven como disparador de automatizaciones ("cuando el llavero mande SOS",
"cuando se dispare la puerta"). Los datos del mensaje van como atributos.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.event import EventEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import MESSAGE_TYPES, SIGNAL_EVENT
from .coordinator import DahuaAlarmCoordinator
from .entity import accessory_device_info, hub_device_info


class FreshEventEntity(EventEntity):
    """Evento que no se repite al reiniciar ni al recargar la entrada.

    Home Assistant recupera el último evento guardado y lo vuelve a mostrar en la
    actividad como si acabara de pasar. Acá queda sin evento hasta que llega uno nuevo.
    """

    async def async_get_last_state(self) -> None:
        return None


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    from .const import CONF_CONNECTION, CAMERA_CONNECTIONS, CONNECTION_LOCAL

    if entry.data.get(CONF_CONNECTION) in CAMERA_CONNECTIONS:
        from .ipc_entities import async_add_camera_entities

        async_add_camera_entities(entry, async_add_entities, "event")
        return
    if entry.data.get(CONF_CONNECTION) == CONNECTION_LOCAL:
        from .local.events import async_setup_events

        await async_setup_events(hass, entry, async_add_entities)
        return
    coordinator: DahuaAlarmCoordinator = entry.runtime_data
    entities: list[DahuaEventEntity] = []
    for device_id, hub in coordinator.hubs.items():
        entities.append(DahuaEventEntity(coordinator, device_id, None))
        for accessory_id in hub.accessories:
            entities.append(DahuaEventEntity(coordinator, device_id, accessory_id))
    async_add_entities(entities)


class DahuaEventEntity(FreshEventEntity):
    """Eventos de la central (todos) o de un accesorio (solo los suyos)."""

    _attr_has_entity_name = True
    _attr_translation_key = "events"
    _attr_event_types = list(MESSAGE_TYPES)

    def __init__(
        self, coordinator: DahuaAlarmCoordinator, device_id: str, accessory_id: str | None
    ) -> None:
        self._device_id = device_id
        self._accessory_id = accessory_id
        if accessory_id is None:
            self._attr_unique_id = f"{device_id}_events"
            self._attr_device_info = hub_device_info(coordinator, device_id)
        else:
            self._attr_unique_id = f"{device_id}_{accessory_id}_events"
            self._attr_device_info = accessory_device_info(coordinator, device_id, accessory_id)

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(self.hass, SIGNAL_EVENT, self._handle_message)
        )

    @callback
    def _handle_message(self, data: dict[str, Any]) -> None:
        if data.get("device_id") != self._device_id:
            return
        if self._accessory_id is not None and data.get("accessory_id") != self._accessory_id:
            return
        event_type = data.get("type")
        if event_type not in self._attr_event_types:
            # Tipo nuevo que no está en la lista: se agrega para no perderlo.
            self._attr_event_types = [*self._attr_event_types, str(event_type)]
        attributes = {key: value for key, value in data.items() if key != "type" and value is not None}
        self._trigger_event(str(event_type), attributes)
        self.async_write_ha_state()
