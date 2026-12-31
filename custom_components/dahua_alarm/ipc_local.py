"""Conexión local de una cámara (puerto privado de Dahua): sesión, avisos y consultas.

Copyright Guillermo Scarantino. Licencia Apache 2.0.

Usa la IP y la clave de la entrada. Si se corta, vuelve a conectar solo
con espera creciente. Con una clave rechazada no insiste (la cámara bloquea el usuario).
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections import deque
from collections.abc import Callable
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import HomeAssistant, callback

from .const import (
    CONF_CONNECTION,
    CONF_LOCAL_HOST,
    CONF_LOCAL_PASSWORD,
    CONF_LOCAL_PORT,
    CONF_LOCAL_TRANSPORT,
    CONF_LOCAL_USER,
    INTERCOM_CONNECTIONS,
)
from .ipc_base import hide_event
from .local.dhip import PORT as DHIP_PORT, LocalAuthError, LocalBusyError, LocalClient, LocalError
from .local.dvrip import PORT, DvripClient, LocalTimeoutError
from .local.legacy import LegacyClient
from .local.rpc_http import HTTP_PORT

_LOGGER = logging.getLogger(__name__)

RETRY_FIRST = 5  # segundos
RETRY_MAX = 120
RETRY_BUSY = 300  # usuario bloqueado o sin lugar para otra conexión
RETRY_NOW = 0.3  # primer reintento tras un corte
STEADY = 30  # segundos conectada para tomarla como estable
SESSION_EXPIRED = {287637504, 287637505}


def _hidden(item: dict[str, Any]) -> dict[str, Any]:
    """Un aviso guardado, sin sus datos privados (claves, tarjetas, nombres)."""
    shown = {"Code", "Action", "Index", "method"}
    return {
        "time": item["time"],
        **{
            part: {k: v if k in shown else hide_event(v) for k, v in item[part].items()}
            for part in ("event", "message") if part in item
        },
    }


class CameraLocal:
    """Mantiene la sesión local abierta y entrega los eventos de la cámara."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        on_event: Callable[[dict[str, Any]], None],
        on_state: Callable[[], None],
    ) -> None:
        self.hass = hass
        self._entry = entry
        self._on_event = on_event
        self._on_state = on_state
        self.client: LocalClient | LegacyClient | None = None
        self.connected = False
        self.error: str | None = None
        self.trace: list[str] = []
        self.events: deque[dict[str, Any]] = deque(maxlen=60)
        self.latest: dict[str, dict[str, Any]] = {}  # último evento de cada tipo
        self.connections = 0
        self.rejected = False  # usuario o clave incorrectos: no se reintenta
        self.first_attempt = asyncio.Event()
        self._closed = asyncio.Event()
        self._task: asyncio.Task | None = None

    @callback
    def async_start(self) -> None:
        if self._task is None:
            self._task = self._entry.async_create_background_task(
                self.hass, self._async_run(), "dahua_alarm cámara local"
            )
            data = self._entry.data
            if data.get(CONF_LOCAL_TRANSPORT) == "http" and data.get(CONF_CONNECTION) not in INTERCOM_CONNECTIONS:
                # Un equipo viejo admite una sola sesión: sin cerrarla, al reiniciar no deja entrar por unos minutos.
                async def stop(_event: Any) -> None:
                    await self.async_stop()

                self._entry.async_on_unload(self.hass.bus.async_listen(EVENT_HOMEASSISTANT_STOP, stop))

    async def async_stop(self) -> None:
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
        await self._async_close()

    async def _async_close(self) -> None:
        client, self.client = self.client, None
        self.connected = False
        if client is not None:
            await client.async_close()

    async def _async_run(self) -> None:
        wait = RETRY_FIRST
        again = False  # se cortó una conexión que venía andando: se vuelve a entrar en el acto
        while True:
            started = time.monotonic()
            busy = False
            lasted = False
            try:
                await self._async_connect()
                again = False
                self.first_attempt.set()
                self._on_state()
                await self._closed.wait()
                self.error = "la cámara cortó la conexión"
                lasted = time.monotonic() - started > STEADY
            except LocalAuthError as err:
                self.error = str(err)
                self.rejected = True
                _LOGGER.error("La cámara rechazó el ingreso local (%s): revisá la clave en las opciones", err)
                await self._async_close()
                self.first_attempt.set()
                self._on_state()
                return
            except (LocalError, OSError, TimeoutError) as err:
                self.error = str(err) or type(err).__name__
                _LOGGER.debug("Sin conexión local con la cámara: %s", self.error)
                if isinstance(err, LocalBusyError):
                    busy = True
            except Exception as err:
                # Una respuesta inesperada no puede dejar a la cámara desconectada para siempre.
                self.error = f"{type(err).__name__}: {err}"
                _LOGGER.exception("Error inesperado en la conexión local con la cámara")
            await self._async_close()
            if lasted and not again:
                again = True
                await asyncio.sleep(RETRY_NOW)
                continue
            again = False
            self.first_attempt.set()
            self._on_state()
            wait = RETRY_FIRST if time.monotonic() - started > 60 else min(wait * 2, RETRY_MAX)
            await asyncio.sleep(RETRY_BUSY if busy else wait)

    async def _async_connect(self) -> None:
        data = self._entry.data
        self._closed.clear()
        client: LocalClient | LegacyClient
        if data.get(CONF_CONNECTION) in INTERCOM_CONNECTIONS:
            client = LocalClient(data[CONF_LOCAL_HOST], data.get(CONF_LOCAL_PORT, DHIP_PORT))
            self.trace = []
        elif data.get(CONF_LOCAL_TRANSPORT) == "http":
            client = LegacyClient(data[CONF_LOCAL_HOST], data.get(CONF_LOCAL_PORT, HTTP_PORT))
            self.trace = []
        else:
            client = DvripClient(data[CONF_LOCAL_HOST], data.get(CONF_LOCAL_PORT, PORT))
            self.trace = client.trace
        self.client = client
        client.on_close = self._closed.set
        client.on_notify = self._handle_notify
        await client.async_connect(data[CONF_LOCAL_USER], data[CONF_LOCAL_PASSWORD])
        self.connected = True
        self.error = None
        self.connections += 1
        _LOGGER.info("Cámara conectada en forma local (%s)", data[CONF_LOCAL_HOST])
        try:
            await client.async_call("eventManager.attach", {"codes": ["All"]})
        except LocalError as err:
            self.trace.append(f"eventos: {err}")
            _LOGGER.warning("La cámara no aceptó los eventos locales: %s", err)

    @callback
    def _handle_notify(self, message: dict[str, Any]) -> None:
        params = message.get("params")
        events = params.get("eventList") if isinstance(params, dict) else None
        if not isinstance(events, list):
            self.events.append({"time": time.time(), "message": message})
            return
        for event in events:
            if isinstance(event, dict) and event.get("Code"):
                item = {"time": time.time(), "event": event}
                self.events.append(item)
                if len(self.latest) < 60 or event["Code"] in self.latest:
                    self.latest[event["Code"]] = item
                self._on_event(event)

    async def async_call(self, method: str, params: Any = None, object_id: int | None = None) -> dict[str, Any]:
        if self.client is None or not self.connected:
            raise LocalError("la cámara no está conectada en forma local")
        try:
            return await self.client.async_call(method, params, object_id=object_id)
        except LocalError as err:
            if err.code in SESSION_EXPIRED:
                self._closed.set()  # la conexión sigue abierta pero no sirve: se entra de nuevo
            raise
        except TimeoutError as err:
            raise LocalTimeoutError(f"{method}: sin respuesta") from err

    def diagnostics(self) -> dict[str, Any]:
        return {
            "connected": self.connected,
            "connections": self.connections,
            "error": self.error,
            "trace": list(self.trace),
            "events": [_hidden(item) for item in self.events],
            "latest": {code: _hidden(item) for code, item in self.latest.items()},
        }
