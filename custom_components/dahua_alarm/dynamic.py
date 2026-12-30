"""Alta de entidades cuando el equipo empieza a informar un dato, sin esperar una recarga.

Copyright Guillermo Scarantino. Licencia Apache 2.0.

Qué entidades existen se decidía una sola vez, al cargar la entrada: si en ese momento un
equipo estaba fuera de línea o no informaba un campo (batería, señal, sirena de la cámara),
su entidad no aparecía hasta recargar. Por eso el mismo equipo podía mostrar distintas
entidades en dos centrales. Acá se vuelve a mirar en cada actualización.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

# (identificador de la entidad, función que la crea)
Candidate = tuple[str, Callable[[], Any]]


@callback
def async_add_dynamic(
    entry: ConfigEntry,
    coordinator: DataUpdateCoordinator[Any],
    add: AddEntitiesCallback,
    candidates: Callable[[], Iterable[Candidate]],
) -> None:
    """Crea las entidades de `candidates` y, después, las que vayan apareciendo."""
    known: set[str] = set()

    @callback
    def check() -> None:
        new = []
        for unique_id, build in candidates():
            if unique_id not in known:
                known.add(unique_id)
                new.append(build())
        if new:
            add(new)

    check()
    entry.async_on_unload(coordinator.async_add_listener(check))
