"""Cliente local de la central Dahua por HTTP (JSON-RPC en /RPC2).

Copyright Guillermo Scarantino. Licencia Apache 2.0.

Es el mismo juego de funciones que por DHIP, pero cada pedido viaja como un
POST con JSON: el ingreso va a /RPC2_Login y el resto a /RPC2, con la sesión
en el cuerpo. Así responde la ARC3000H, que no atiende DHIP en el puerto 5000.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import aiohttp

from .dhip import BaseLocalClient, LocalClosedError, LocalError

HTTP_PORT = 80


class LocalHttpClient(BaseLocalClient):
    """Conexión por HTTP. La sesión de aiohttp es propia y se cierra al terminar."""

    transport = "http"

    def __init__(self, host: str, port: int = HTTP_PORT, timeout: float = 10) -> None:
        super().__init__(host, port, timeout)
        self._http: aiohttp.ClientSession | None = None

    def _connected(self) -> bool:
        return self._http is not None

    async def _open(self) -> None:
        self._http = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=self.timeout))

    async def _shutdown(self) -> None:
        if self._http is not None:
            await self._http.close()
            self._http = None

    def _headers(self) -> dict[str, str]:
        """Los equipos viejos atienden /RPC2 solo con la sesión también en la cookie de su página."""
        if not self.legacy:
            return {}
        return {"X-Request": "JSON", "Cookie": f"DhWebClientSessionID={self.session}"}

    async def _request(
        self, method: str, params: Any, object_id: int | None = None
    ) -> dict[str, Any]:
        if self._http is None:
            raise LocalError("sin conexión")
        async with self._lock:
            message = self._message(method, params, object_id)
            path = "/RPC2" if self.authenticated else "/RPC2_Login"
            host = f"[{self.host}]" if ":" in self.host else self.host
            url = f"http://{host}:{self.port}{path}"
            try:
                async with self._http.post(url, json=message, headers=self._headers()) as resp:
                    if resp.status != 200:
                        raise LocalError(f"{method}: HTTP {resp.status}")
                    # Los equipos viejos mandan la marca BOM delante del JSON.
                    return json.loads((await resp.read()).decode("utf-8-sig", errors="replace"))
            except (aiohttp.ServerDisconnectedError, aiohttp.ClientOSError) as err:
                raise LocalClosedError("la central cortó la conexión sin responder") from err
            except (aiohttp.ClientError, ValueError) as err:
                raise LocalError(f"{method}: {err}") from err
            except asyncio.TimeoutError as err:
                raise LocalError(f"{method}: sin respuesta") from err
