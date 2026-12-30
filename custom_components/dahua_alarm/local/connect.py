"""Apertura de la conexión local eligiendo el transporte que atiende la central.

Copyright Guillermo Scarantino. Licencia Apache 2.0.
"""

from __future__ import annotations

from .dhip import PORT, BaseLocalClient, LocalChallengeError, LocalClient, LocalClosedError
from .rpc_http import HTTP_PORT, LocalHttpClient

TRANSPORT_DHIP = "dhip"
TRANSPORT_HTTP = "http"


async def async_open(
    host: str, port: int, user: str, password: str, transport: str | None = None
) -> BaseLocalClient:
    """Conecta e ingresa. Devuelve el cliente ya abierto (cerrarlo con async_close).

    Sin transporte elegido: prueba DHIP en el puerto indicado y, si la central corta
    la conexión o no atiende ese puerto, prueba HTTP (puerto 80 si se indicó el 5000).
    """
    if transport == TRANSPORT_HTTP:
        return await _connect(LocalHttpClient(host, port), user, password)
    if transport == TRANSPORT_DHIP:
        return await _connect(LocalClient(host, port), user, password)
    try:
        return await _connect(LocalClient(host, port), user, password)
    except (LocalClosedError, LocalChallengeError, ConnectionRefusedError):
        http_port = HTTP_PORT if port == PORT else port
        return await _connect(LocalHttpClient(host, http_port), user, password)


async def _connect(client: BaseLocalClient, user: str, password: str) -> BaseLocalClient:
    try:
        await client.async_connect(user, password)
    except BaseException:
        await client.async_close()
        raise
    return client
