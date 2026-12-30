"""Datos fijos de las centrales guardados en disco, para arrancar sin esperar a DoLynk.

Copyright Guillermo Scarantino. Licencia Apache 2.0.

Al arrancar se crean las entidades con lo último que informó cada central (equipos,
áreas y ajustes) y se lee en vivo solo el estado. Los datos fijos se vuelven a pedir
unos segundos después; si algo cambió, la entrada se recarga sola.
"""

from __future__ import annotations

from collections.abc import Iterable
import copy
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import DOMAIN

VERSION = 1
# Datos de HubInfo que se guardan (layout se calcula de los accesorios).
FIELDS = (
    "device_id", "name", "model", "version", "accessories", "areas", "functions",
    "heartbeat", "power_delay", "tamper_siren", "talkback", "sia_report",
)


class HubCache:
    """Última lectura de las centrales de una entrada."""

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        self._store: Store[dict[str, Any]] = Store(hass, VERSION, f"{DOMAIN}.{entry_id}", private=True)
        self._saved: dict[str, Any] | None = None

    async def async_load(self) -> list[dict[str, Any]]:
        """Centrales guardadas, listas para HubInfo(**datos). Vacío si no hay o no se entiende."""
        try:
            self._saved = await self._store.async_load()
            hubs = []
            for saved in (self._saved or {}).get("hubs") or []:
                data = {name: saved[name] for name in FIELDS if name in saved}
                # En JSON las claves son texto: los números de área vuelven a ser enteros.
                data["areas"] = {int(area): str(name) for area, name in data["areas"].items()}
                if data["device_id"] and data["areas"]:
                    hubs.append(data)
            return hubs
        except Exception:  # noqa: BLE001 - un archivo dañado no puede impedir el arranque
            self._saved = None
            return []

    async def async_save(self, hubs: Iterable[Any]) -> None:
        """Guarda si cambió algo. Termina antes de volver: una recarga lee este archivo."""
        hubs = list(hubs)
        data = {
            "hubs": [
                {
                    **{name: getattr(hub, name) for name in FIELDS},
                    "areas": {str(area): name for area, name in hub.areas.items()},
                }
                for hub in hubs
                if hub.areas
            ]
        }
        if any(getattr(hub, "incomplete", False) for hub in hubs):
            return
        if data["hubs"] and data != self._saved:
            self._saved = copy.deepcopy(data)
            await self._store.async_save(self._saved)

    async def async_remove(self) -> None:
        await self._store.async_remove()
