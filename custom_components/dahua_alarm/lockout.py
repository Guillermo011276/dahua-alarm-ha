"""Bloqueo del teclado por códigos incorrectos.

Copyright Guillermo Scarantino. Licencia Apache 2.0.

Lo lleva la integración y no la tarjeta: vale igual desde cualquier pantalla, servicio o
aplicación. Se cuenta por usuario de Home Assistant y por entrada (todas las áreas que
comparten el código). Cada 3 errores se bloquea: 1, 5, 10, 30 y 60 minutos y, después, del todo.

Bloqueado no se puede desarmar desde Home Assistant, ni con el código correcto. Armar sí, sin
validar el código: si se validara, la respuesta serviría para adivinarlo. Los bloqueos con
tiempo terminan solos; el completo, cuando alguien desarma desde afuera (DMSS, el teclado
físico o el llavero). Se guarda en disco: reiniciar Home Assistant no lo borra.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import logging
import time
from typing import Any

from homeassistant.core import Context, HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.storage import Store

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

ATTEMPTS = 3
STEPS = (1, 5, 10, 30, 60)  # minutos de cada bloqueo; el siguiente es completo
FULL = len(STEPS) + 1
SIGNAL_LOCKOUT = f"{DOMAIN}_lockout"
DATA_LOCKOUT = f"{DOMAIN}_lockout"
RECENT = 20  # intentos incorrectos que se recuerdan para no contar dos veces el mismo


@dataclass
class Count:
    """Cuenta de un usuario en una entrada."""

    errors: int = 0
    level: int = 0  # bloqueos ya disparados: 0 a 5; 6 = completo
    until: float = 0.0  # hora (time.time) en que termina el bloqueo con tiempo


class Lockout:
    """Cuentas de errores y bloqueos, guardados en disco."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.lockout", private=True)
        self._counts: dict[tuple[str, str], Count] = {}
        # Mismo pedido y mismo código en varias áreas ("toda la casa"): es un solo error.
        # Solo en memoria, y del código queda nada más que el hash de Python.
        self._recent: dict[tuple[str, str], deque[tuple[str, int]]] = {}

    async def async_load(self) -> None:
        for item in (await self._store.async_load() or {}).get("counts", []):
            self._counts[(item["entry"], item["user"])] = Count(item["errors"], item["level"], item["until"])

    @callback
    def _changed(self) -> None:
        counts = [
            {"entry": entry, "user": user, "errors": c.errors, "level": c.level, "until": c.until}
            for (entry, user), c in self._counts.items()
        ]
        self.hass.async_create_task(self._store.async_save({"counts": counts}), "dahua_alarm bloqueo")
        async_dispatcher_send(self.hass, SIGNAL_LOCKOUT)

    def left(self, entry: str, user: str) -> float | None:
        """Segundos de bloqueo que faltan: 0 = sin bloqueo, None = bloqueo completo."""
        count = self._counts.get((entry, user))
        if count is None or not count.level:
            return 0
        if count.level >= FULL:
            return None
        now, span = time.time(), STEPS[count.level - 1] * 60
        if count.until - now > span:
            count.until = now + span  # el reloj del equipo se atrasó: no se alarga el bloqueo
        return max(0.0, count.until - now)

    def is_locked(self, entry: str, user: str) -> bool:
        return self.left(entry, user) != 0

    def attempts(self, entry: str, user: str) -> int:
        """Intentos que quedan antes del próximo bloqueo."""
        count = self._counts.get((entry, user))
        return ATTEMPTS - (count.errors if count else 0)

    def is_repeated(self, entry: str, user: str, context: Context, code: str) -> bool:
        """True si ese mismo pedido ya se rechazó en otra área."""
        return (context.id, hash(code)) in self._recent.get((entry, user), ())

    @callback
    def fail(self, entry: str, user: str, context: Context, code: str) -> None:
        """Suma un error; al tercero, bloquea."""
        key = (entry, user)
        self._recent.setdefault(key, deque(maxlen=RECENT)).append((context.id, hash(code)))
        count = self._counts.setdefault(key, Count())
        count.errors += 1
        if count.errors >= ATTEMPTS:
            count.errors = 0
            count.level = min(FULL, count.level + 1)
            count.until = 0.0 if count.level >= FULL else time.time() + STEPS[count.level - 1] * 60
            _LOGGER.warning(
                "Teclado bloqueado por códigos incorrectos (%s)",
                "completo: se libera desarmando desde afuera"
                if count.level >= FULL
                else f"{STEPS[count.level - 1]} min",
            )
        self._changed()

    @callback
    def reset(self, entry: str, user: str) -> None:
        """Código correcto, sin bloqueo: la cuenta vuelve a cero."""
        if self._counts.pop((entry, user), None) is not None:
            self._changed()

    @callback
    def release(self, entry: str) -> None:
        """Desarmaron desde afuera, o se borró la entrada: se libera a todos sus usuarios."""
        keys = [key for key in self._counts if key[0] == entry]
        for key in keys:
            del self._counts[key]
        if keys:
            self._changed()


async def async_setup_lockout(hass: HomeAssistant) -> None:
    lockout = Lockout(hass)
    await lockout.async_load()
    hass.data[DATA_LOCKOUT] = lockout


def get_lockout(hass: HomeAssistant) -> Lockout:
    return hass.data[DATA_LOCKOUT]
