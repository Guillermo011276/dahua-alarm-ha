"""Eventos en vivo de una central local (como las entidades "Eventos" de DoLynk).

Copyright Guillermo Scarantino. Licencia Apache 2.0.

La central manda cada evento por la conexión DHIP (eventManager.attach →
client.notifyEventStream): disparos, tamper, armado y desarmado, SOS, fallas de
red y de alimentación, etc. La entidad de la central recibe todos; la de cada
equipo, los suyos. Sirven como disparador de automatizaciones.
"""

from __future__ import annotations

import time
from typing import Any

from homeassistant.components.event import EventDeviceClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from ..event import FreshEventEntity
from .coordinator import LocalCoordinator, LocalZone
from .entities import _hub_device, _hub_id, _zone_device

# Tipos conocidos de la central (los nuevos se agregan solos al llegar).
KNOWN_EVENTS = [
    "AlarmLocal", "AlarmInputSourceSignal", "AlarmClear", "AreaArmModeChange", "ArmModeChange",
    "SensorAbnormal", "ChassisIntrusion", "PowerFault", "BatteryLowPower", "BatteryFault",
    "NetAbort", "CellularNetOffline", "RFJamming", "AlarmPIR", "RCEmergencyCall", "KeypadLock",
    "ShockAlarm", "TiltAlarm", "AccessoryOffline", "AccessoryOnline", "WirelessDevLowPower",
]

# Aviso interno que la 3800 repite cada 10 s: no es un evento de la alarma.
IGNORED_EVENTS = {"DGSErrorReport"}

# Datos que nunca pasan a los atributos del evento (quedarían en el historial).
_SECRET = ("password", "passwd", "pwd", "secret", "token", "cardno", "usercode")

# Modo que pide cada tecla del llavero.
KEY_MODES = {"T": "arm_away", "p1": "arm_home", "P1": "arm_home", "D": "disarm"}
KEY_GAP = 1.0  # segundos

# Campos del evento que pueden decir de qué zona es.
_ZONE_FIELDS = ("ZoneIndex", "Zone", "Channel", "AlarmInChannel", "DefenceArea", "Index")


def event_zone(coordinator: LocalCoordinator, event: dict[str, Any]) -> LocalZone | None:
    hub = coordinator.hub
    if hub is None:
        return None
    data = event.get("Data") if isinstance(event.get("Data"), dict) else {}
    # Por número de serie o nombre del equipo, si el evento los trae.
    for key in ("SN", "SerialNo", "Name", "ZoneName", "DeviceName"):
        value = data.get(key)
        if not value:
            continue
        for zone in hub.zones.values():
            if value == zone.name or (value == zone.serial and not zone.is_external):
                return zone
    # Por número de zona (0 = zona 1), solo en eventos de un equipo: los de la central
    # (Wi-Fi, red, registro...) también traen Index 0 y no son de la zona 1.
    if not any(key in data for key in ("SenseMethod", "DevType", "DefenceAreaType")):
        return None
    for source in (data, event):
        for key in _ZONE_FIELDS:
            value = source.get(key)
            if isinstance(value, int) and value in hub.zones:
                return hub.zones[value]
    return None


class LocalEventEntity(FreshEventEntity):
    _attr_has_entity_name = True
    _attr_translation_key = "events"

    def __init__(self, coordinator: LocalCoordinator, zone: LocalZone | None) -> None:
        self.coordinator = coordinator
        self.zone = zone
        self._attr_event_types = list(KNOWN_EVENTS)
        if zone is None:
            self._attr_unique_id = f"{_hub_id(coordinator)}_events"
            self._attr_device_info = _hub_device(coordinator)
        else:
            self._attr_unique_id = f"{_hub_id(coordinator)}_{zone.key}_events"
            self._attr_device_info = _zone_device(coordinator, zone)

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(self.hass, self.coordinator.event_signal, self._handle_event)
        )

    @callback
    def _handle_event(self, event: dict[str, Any]) -> None:
        if event.get("Code") in IGNORED_EVENTS:
            return
        zone = event_zone(self.coordinator, event)
        # Por identificador: los datos fijos se releen cada 5 min y el objeto cambia.
        if self.zone is not None and (zone is None or zone.key != self.zone.key):
            return
        code = str(event.get("Code"))
        if code not in self._attr_event_types:
            self._attr_event_types = [*self._attr_event_types, code]
        attributes: dict[str, Any] = {"action": event.get("Action"), "index": event.get("Index")}
        data = event.get("Data")
        if isinstance(data, dict):
            for key, value in data.items():
                if any(word in key.lower() for word in _SECRET):
                    continue
                if isinstance(value, (str, int, float, bool)) or value is None:
                    attributes[key] = value
        if zone is not None:
            attributes["zone"] = zone.name
        self._trigger_event(code, {k: v for k, v in attributes.items() if v is not None})
        self.async_write_ha_state()


def pressed_key(event: dict[str, Any]) -> str | None:
    """Qué tecla del llavero se apretó, según lo que hizo (medido con un ARA24-W2)."""
    data = event.get("Data") if isinstance(event.get("Data"), dict) else {}
    code = event.get("Code")
    if code == "AlarmLocal" and event.get("Action") != "Stop":
        return "sos"
    # Rechazado (ArmingFailure) o cortando un SOS (AlarmClear), la tecla se apretó igual.
    if code in ("AreaArmModeChange", "ArmingFailure", "AlarmClear") and data.get("TriggerMode") == "RemoteControl":
        return KEY_MODES.get(str(data.get("Mode")))
    return None


class LocalKeyEntity(LocalEventEntity):
    """Teclas del llavero: un evento por tecla, para usar cada una en una automatización."""

    _attr_translation_key = "keyfob"
    _attr_device_class = EventDeviceClass.BUTTON

    def __init__(self, coordinator: LocalCoordinator, zone: LocalZone) -> None:
        super().__init__(coordinator, zone)
        self._attr_event_types = ["arm_away", "arm_home", "disarm", "sos"]
        self._attr_unique_id = f"{_hub_id(coordinator)}_{zone.key}_key"
        self._last: tuple[str, float] = ("", 0.0)

    @callback
    def _handle_event(self, event: dict[str, Any]) -> None:
        zone = event_zone(self.coordinator, event)
        if zone is None or zone.key != self.zone.key or (key := pressed_key(event)) is None:
            return
        last, self._last = self._last, (key, time.monotonic())
        if last[0] == key and self._last[1] - last[1] < KEY_GAP:
            return  # con varias áreas llega un aviso por cada una
        self._trigger_event(key)
        self.async_write_ha_state()


async def async_setup_events(hass: HomeAssistant, entry: ConfigEntry, add: AddEntitiesCallback) -> None:
    coordinator: LocalCoordinator = entry.runtime_data
    entities = [LocalEventEntity(coordinator, None)]
    entities += [LocalEventEntity(coordinator, zone) for zone in coordinator.hub.zones.values() if not zone.is_external]
    entities += [
        LocalKeyEntity(coordinator, zone)
        for zone in coordinator.hub.zones.values()
        if zone.kind == "RemoteControl" and not zone.is_external
    ]
    add(entities)
