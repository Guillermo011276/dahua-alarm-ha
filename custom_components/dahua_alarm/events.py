"""Mensajes de la central casi en tiempo real (polling de getMessage).

DoLynk guarda cada evento de la central (disparo de zona, SOS del llavero, cambio de
armado, tamper, corte de 220 V...). La consulta de estado no alcanza para
eventos instantáneos (un movimiento o un botón del llavero no dejan estado), así que
se leen los mensajes nuevos cada pocos segundos y por cada uno:

- se dispara el evento ``dahua_alarm_event`` en el bus de Home Assistant,
- se avisa a las entidades "Eventos" de la central y del accesorio,
- si el mensaje cambia el estado (armado, alarma, tamper...), se pide una
  actualización inmediata del estado.
"""

from __future__ import annotations

import logging
import time
from collections import deque
from datetime import timedelta
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_call_later, async_track_time_interval

from .api import DolynkError
from .const import (
    DOMAIN,
    EVENT_ALARM_HOLD,
    EVENT_ALARM_TYPES,
    EVENT_BUS_NAME,
    EVENT_INTERVAL,
    EVENT_LOOKBACK,
    EVENT_REFRESH_TYPES,
    SIGNAL_EVENT,
)
from .coordinator import DahuaAlarmCoordinator
from .emergency import is_emergency

_LOGGER = logging.getLogger(__name__)

MAX_PAGES = 5
SEEN_IDS = 500
# Tras un error, se espera más antes de volver a consultar (hasta 60 s).
MAX_BACKOFF = 60


def _number(value: Any) -> int | None:
    """Entero aunque llegue como texto; None si no es un número."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def event_data(message: dict[str, Any]) -> dict[str, Any]:
    """Datos útiles de un mensaje (sin firmas ni enlaces a fotos)."""
    data: dict[str, Any] = {
        "device_id": message.get("deviceId"),
        "accessory_id": message.get("accessoryId"),
        "type": message.get("msgType"),
        "action": message.get("action"),
        "area_id": _number(message.get("areaId")),
        "time": message.get("time"),
        "message_id": message.get("id"),
    }
    for key, name in (("mode", "mode"), ("alarmType", "alarm_type"), ("profile", "profile"),
                      ("channelId", "channel_id"), ("userName", "user_name")):
        if message.get(key) is not None:
            data[name] = message[key]
    return data


class DahuaEventListener:
    """Lee los mensajes nuevos de las centrales cada EVENT_INTERVAL segundos."""

    def __init__(self, hass: HomeAssistant, coordinator: DahuaAlarmCoordinator) -> None:
        self.hass = hass
        self.coordinator = coordinator
        self._since_ms = int(time.time() * 1000) - EVENT_LOOKBACK * 1000
        self._seen: deque[str] = deque(maxlen=SEEN_IDS)
        self._seen_set: set[str] = set()
        self._busy = False
        self._skip_until = 0.0
        self._backoff = EVENT_INTERVAL
        self._first = True

    @callback
    def async_start(self) -> Any:
        """Empieza a consultar; devuelve la función que lo detiene."""
        return async_track_time_interval(
            self.hass, self._async_tick, timedelta(seconds=EVENT_INTERVAL)
        )

    async def _async_tick(self, _now: Any = None) -> None:
        if self._busy or time.monotonic() < self._skip_until or not self.coordinator.hubs:
            return
        self._busy = True
        try:
            await self._async_poll()
            self._backoff = EVENT_INTERVAL
        except DolynkError as err:
            self._backoff = min(self._backoff * 2, MAX_BACKOFF)
            self._skip_until = time.monotonic() + self._backoff
            _LOGGER.debug("No se pudieron leer los mensajes (reintento en %s s): %s", self._backoff, err)
        except Exception:
            # Un mensaje con formato inesperado no puede dejar a la central sin eventos.
            self._since_ms = int(time.time() * 1000) - 1000
            self._skip_until = time.monotonic() + MAX_BACKOFF
            _LOGGER.exception("Error al leer los mensajes de la central")
        finally:
            self._busy = False

    async def _async_poll(self) -> None:
        # endTime no puede ser posterior a la hora del servidor: se deja 1 s de margen.
        end_ms = int(time.time() * 1000) - 1000
        # Se repasan 30 s hacia atrás por si un mensaje llega a DoLynk con demora;
        # los repetidos se descartan por id.
        begin_ms = min(self._since_ms, end_ms - 30_000)
        messages: list[dict[str, Any]] = []
        complete = False
        for page in range(1, MAX_PAGES + 1):
            data = await self.coordinator.client.async_get_messages(
                list(self.coordinator.hubs), begin_ms, end_ms, page
            )
            messages.extend(data.get("pageData") or [])
            if page >= (_number(data.get("totalPage")) or 1):
                complete = True
                break
        # Si quedaron páginas sin leer (tras un corte largo), se sigue desde el último leído.
        last = max((_number(item.get("time")) or 0 for item in messages), default=0)
        self._since_ms = end_ms if complete or not last else last
        first = self._first
        self._first = False
        refresh = False
        for message in sorted(messages, key=lambda item: _number(item.get("time")) or 0):
            message_id = str(message.get("id") or "")
            if not message_id or message_id in self._seen_set:
                continue
            self._remember(message_id)
            if first:
                # Primera lectura tras arrancar: solo se marcan como vistos, así un
                # reinicio de HA no repite automatizaciones por eventos viejos.
                continue
            if message.get("deviceId") not in self.coordinator.hubs:
                continue
            data = event_data(message)
            self._apply_state(data)
            self.hass.bus.async_fire(EVENT_BUS_NAME, data)
            async_dispatcher_send(self.hass, SIGNAL_EVENT, data)
            if data["type"] in EVENT_REFRESH_TYPES:
                refresh = True
        if refresh:
            await self.coordinator.async_request_refresh()

    def _apply_state(self, data: dict[str, Any]) -> None:
        """Refleja el mensaje en las entidades (sensor de alarma y panel)."""
        coordinator = self.coordinator
        device_id = str(data.get("device_id"))
        accessory_id = data.get("accessory_id")
        area_id = _number(data.get("area_id"))
        kind = data.get("type")
        action = str(data.get("action") or "").lower()
        if kind in EVENT_ALARM_TYPES:
            if action == "stop":
                if accessory_id:
                    coordinator.event_alarms.pop((device_id, str(accessory_id)), None)
            else:
                if accessory_id:
                    coordinator.event_alarms[(device_id, str(accessory_id))] = (
                        time.monotonic() + EVENT_ALARM_HOLD
                    )
                    async_call_later(
                        self.hass, EVENT_ALARM_HOLD + 0.5, self._expire_alarm
                    )
                if isinstance(area_id, int):
                    coordinator.triggered_areas.add((device_id, area_id))
                    hub = coordinator.hubs.get(device_id)
                    info = (hub.accessories.get(str(accessory_id)) if hub else None) or {}
                    if is_emergency(str(kind), str(info.get("type") or ""), bool(info.get("defenceStatus24H"))):
                        coordinator.emergencies.start((device_id, area_id))
        elif kind == "AreaArmModeChange" and str(data.get("mode")) == "D":
            for area in (coordinator.hubs[device_id].areas if device_id in coordinator.hubs else ()):
                if area_id is None or area == area_id:
                    coordinator.emergencies.clear((device_id, area))
            # Desarmado: se limpian los disparos de esa área (o de toda la central)
            # y el panel pasa a desarmado sin esperar la próxima consulta.
            coordinator.triggered_areas = {
                item for item in coordinator.triggered_areas
                if item[0] != device_id or (isinstance(area_id, int) and item[1] != area_id)
            }
            state = (coordinator.data or {}).get(device_id)
            if state is not None:
                coordinator.async_set_modes(device_id, {
                    area: "D" for area in state.arm_modes if not isinstance(area_id, int) or area == area_id
                })
        coordinator.async_update_listeners()

    @callback
    def _expire_alarm(self, _now: Any = None) -> None:
        now = time.monotonic()
        coordinator = self.coordinator
        coordinator.event_alarms = {
            key: until for key, until in coordinator.event_alarms.items() if until > now
        }
        coordinator.async_update_listeners()

    def _remember(self, message_id: str) -> None:
        if len(self._seen) == self._seen.maxlen:
            self._seen_set.discard(self._seen[0])
        self._seen.append(message_id)
        self._seen_set.add(message_id)


__all__ = ["DahuaEventListener", "DOMAIN", "event_data"]
