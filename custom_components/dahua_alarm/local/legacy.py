"""Grabadores Dahua viejos (alrededor de 2012), por su página web.

Copyright Guillermo Scarantino. Licencia Apache 2.0.

No atienden el puerto 5000 y por el 80 piden el ingreso anterior ("OldDigest"). Admiten una sola
sesión por usuario. Los avisos llegan por una conexión aparte que se abre con la sesión, sin la
clave. Medido con un DVR5104HE.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import logging
import re
from typing import Any

import aiohttp

from .dhip import LocalError
from .rpc_http import HTTP_PORT, LocalHttpClient

_LOGGER = logging.getLogger(__name__)
STREAM_RETRY = 5  # segundos
ROW_MAX = 4000
EVENT_CODE = re.compile(r"com_str\.(\w+)")
EVENT_CHANNEL = re.compile(r">\s*(\d+)\s*</span>\s*$")
FAILS = 3  # renovaciones seguidas sin respuesta para dar la sesión por perdida


class LegacyClient(LocalHttpClient):
    """La misma conexión por HTTP, pero sostenida: renueva la sesión y escucha avisos."""

    def __init__(self, host: str, port: int = HTTP_PORT, timeout: float = 15) -> None:
        super().__init__(host, port, timeout)
        self.on_notify: Callable[[dict[str, Any]], None] | None = None
        self.on_close: Callable[[], None] | None = None
        self._keepalive_task: asyncio.Task[None] | None = None
        self._stream_task: asyncio.Task[None] | None = None

    async def async_connect(self, user: str, password: str) -> dict[str, Any]:
        params = await super().async_connect(user, password)
        loop = asyncio.get_running_loop()
        self._keepalive_task = loop.create_task(self._keepalive_loop())
        self._stream_task = loop.create_task(self._stream_loop())
        return params

    async def _keepalive_loop(self) -> None:
        fails = 0
        while fails < FAILS:
            await asyncio.sleep(max(5, self.keepalive // 2 - 5))
            try:
                reply = await self._request("global.keepAlive", {"timeout": self.keepalive, "active": True})
                fails = 0 if reply.get("result") else fails + 1
            except (LocalError, OSError):
                fails += 1
        if self.on_close is not None:
            self.on_close()

    async def _stream_loop(self) -> None:
        """Avisos: una página web que no termina nunca, con un renglón por aviso."""
        url = f"http://{self.host}:{self.port}/cgi-bin/eventManager.cgi?action=notifyEventStream&sessionId={self.session}"
        timeout = aiohttp.ClientTimeout(total=None, sock_connect=self.timeout, sock_read=None)
        while self._http is not None:
            try:
                async with self._http.get(url, headers=self._headers(), timeout=timeout) as resp:
                    pending = ""
                    async for chunk in resp.content.iter_any():
                        *rows, pending = (pending + chunk.decode(errors="replace")).split("</div>")
                        pending = pending[-ROW_MAX:]
                        for row in rows:
                            self._notify(row)
            except (aiohttp.ClientError, TimeoutError, OSError) as err:
                _LOGGER.debug("Se cortaron los avisos: %s", type(err).__name__)
            await asyncio.sleep(STREAM_RETRY)

    def _notify(self, row: str) -> None:
        code, channel = EVENT_CODE.search(row), EVENT_CHANNEL.search(row)
        if code is None or channel is None or self.on_notify is None:
            return
        # Avisa cuando empieza y no cuando termina. El canal lo cuenta desde 1.
        event = {"Code": code[1], "Action": "Pulse", "Index": int(channel[1]) - 1}
        try:
            self.on_notify({"params": {"eventList": [event]}})
        except Exception:  # noqa: BLE001 - un aviso con problemas no puede cortar los demás
            _LOGGER.exception("No se pudo procesar un aviso")

    async def async_snapshot(self, channel: int) -> bytes | None:
        """Foto de un canal (acá se cuentan desde 0), con la sesión: no manda la clave."""
        if self._http is None:
            return None
        url = f"http://{self.host}:{self.port}/cgi-bin/Snapshot.cgi?channel={channel}&sessionId={self.session}"
        async with self._http.get(url, headers=self._headers()) as resp:
            content = await resp.read() if resp.status == 200 else b""
        return content if content.startswith(b"\xff\xd8") else None

    async def _shutdown(self) -> None:
        tasks, self._keepalive_task, self._stream_task = (self._keepalive_task, self._stream_task), None, None
        for task in tasks:
            if task is not None:
                task.cancel()
        await super()._shutdown()
