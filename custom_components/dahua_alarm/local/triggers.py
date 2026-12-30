"""Áreas en "Disparada" guardadas en disco: siguen así después de reiniciar Home Assistant.

Copyright Guillermo Scarantino. Licencia Apache 2.0.

La central informa el modo del área, no que esté disparada: eso se sabe por el aviso del
momento. Al volver, el área sigue disparada si la central la muestra en el mismo modo que
tenía. Si la desarmaron mientras HA no estaba, no.

Se aplica cuando HA terminó de arrancar: antes de eso las automatizaciones todavía no
escuchan, y se perdería el aviso.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store

from ..const import DOMAIN

if TYPE_CHECKING:
    from .coordinator import LocalCoordinator


def trigger_store(hass: HomeAssistant, entry_id: str) -> Store[dict[str, Any]]:
    return Store(hass, 1, f"{DOMAIN}.{entry_id}.triggered")


class TriggerMemory:
    """Guarda las áreas disparadas y las repone una vez."""

    def __init__(self, hass: HomeAssistant, coordinator: LocalCoordinator, entry_id: str) -> None:
        self._hass = hass
        self._coordinator = coordinator
        self._store = trigger_store(hass, entry_id)
        self._saved: dict[str, str] = {}
        self._ready = False  # hasta reponer no se guarda: se pisaría lo de antes del reinicio

    async def async_start(self) -> None:
        saved = await self._store.async_load()
        areas = saved.get("areas") if isinstance(saved, dict) else None
        self._saved = {str(key): str(mode) for key, mode in areas.items()} if isinstance(areas, dict) else {}

        @callback
        def restore(_hass: HomeAssistant) -> None:
            state = self._coordinator.data
            if self._ready or state is None:
                return
            self._ready = True
            again = {
                int(key) for key, mode in self._saved.items()
                if key.isdigit() and mode != "D" and state.arm_modes.get(int(key)) == mode
            }
            if again - self._coordinator.triggered_areas:
                self._coordinator.triggered_areas |= again
                self._coordinator.async_update_listeners()
            self.async_check()

        self._coordinator.config_entry.async_on_unload(async_at_started(self._hass, restore))

    @callback
    def async_check(self) -> None:
        """Después de cada lectura o disparo: si cambió algo, se guarda."""
        state = self._coordinator.data
        if not self._ready or state is None:
            return
        now = {str(area): state.arm_modes.get(area, "") for area in sorted(self._coordinator.triggered_areas)}
        if now != self._saved:
            self._saved = now
            self._hass.async_create_task(self._store.async_save({"areas": now}), "dahua_alarm disparo")
