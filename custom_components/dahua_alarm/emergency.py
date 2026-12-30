"""Disparos con la alarma desarmada: botón de pánico, SOS y zonas de 24 horas.

Copyright Guillermo Scarantino. Licencia Apache 2.0.

El área sigue desarmada en la central, así que el modo no alcanza para mostrar "Disparada".
Queda así hasta que alguien desarma (o cambia el modo) y, si nadie toca nada, hasta que pasa
EMERGENCY_HOLD: es el máximo que suena una sirena de Dahua.
"""

from __future__ import annotations

from collections.abc import Callable, Hashable
import time
from typing import Any

from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.event import async_call_later

EMERGENCY_HOLD = 180  # segundos

# Botones de emergencia (llavero, teclado, pánico): valen siempre, armada o no.
EMERGENCY_EVENTS = {"RCEmergencyCall", "SOSAlert"}
# Equipos que disparan siempre aunque la zona no figure como de 24 horas.
ALWAYS_ON_KINDS = {
    "UrgencyButton", "IntercomSiren", "RemoteControl", "LCDKeypad",
    "SmokingSensor", "FireAlarm", "GasSensor", "GasConcentration", "WaterSensor",
}


def is_emergency(event: str, kind: str, zone_24h: bool) -> bool:
    """¿Este aviso es un disparo aunque el área esté desarmada?

    Abrir una puerta desarmada también genera avisos: solo cuenta AlarmLocal, y de un equipo
    que dispara siempre o de una zona de 24 horas.
    """
    return event in EMERGENCY_EVENTS or (event == "AlarmLocal" and (zone_24h or kind in ALWAYS_ON_KINDS))


class Emergencies:
    """Áreas desarmadas con un disparo en curso."""

    def __init__(self, hass: HomeAssistant, update: Callable[[], None]) -> None:
        self._hass = hass
        self._update = update
        self._until: dict[Hashable, float] = {}
        self._timers: dict[Hashable, CALLBACK_TYPE] = {}

    def active(self, area: Hashable) -> bool:
        return self._until.get(area, 0) > time.monotonic()

    @callback
    def start(self, area: Hashable) -> None:
        self._until[area] = time.monotonic() + EMERGENCY_HOLD
        self._cancel(area)

        @callback
        def expire(_now: Any) -> None:
            self._timers.pop(area, None)
            self._until.pop(area, None)
            self._update()

        self._timers[area] = async_call_later(self._hass, EMERGENCY_HOLD + 0.1, expire)
        self._update()

    @callback
    def clear(self, area: Hashable) -> None:
        self._cancel(area)
        if self._until.pop(area, None) is not None:
            self._update()

    @callback
    def _cancel(self, area: Hashable) -> None:
        if cancel := self._timers.pop(area, None):
            cancel()

    @callback
    def async_stop(self) -> None:
        """Entrada descargada: no queda ningún temporizador."""
        for area in list(self._timers):
            self._cancel(area)
        self._until.clear()
