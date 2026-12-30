"""Cliente local de la central Dahua (protocolo DHIP sobre TCP, puerto 5000).

Copyright Guillermo Scarantino. Licencia Apache 2.0.

Cada mensaje viaja con una cabecera fija de 32 bytes (ocho enteros de 32 bits,
little-endian) seguida de un JSON y, opcionalmente, datos binarios:

    0  tamaño de la cabecera (32)
    1  marca "DHIP"
    2  sesión
    3  número de pedido
    4  bytes de este paquete (JSON + datos)
    5  número de paquete (las respuestas grandes llegan partidas)
    6  bytes totales del JSON
    7  bytes de datos binarios

El ingreso es en dos pasos: la central responde con un desafío (realm y random)
y se contesta con MD5(usuario:random:MD5(usuario:realm:clave)) en mayúsculas.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import struct
from collections.abc import Callable
from typing import Any

_LOGGER = logging.getLogger(__name__)

PORT = 5000
_HEADER = struct.Struct("<8I")
_MARK = int.from_bytes(b"DHIP", "little")
MAX_PACKET = 16 * 1024 * 1024  # tope de un paquete: evita que una respuesta dañada agote la memoria

# Códigos de error conocidos de la central.
ERRORS = {
    268632079: "desafío de ingreso",
    268632080: "usuario o clave incorrectos",
    268632074: "ese usuario ya tiene una sesión abierta en el equipo",
    268632081: "usuario bloqueado",
    268632082: "usuario deshabilitado",
    268632083: "usuario en uso en otro lado",
    268894210: "sin permiso para esta función",
}


# Fuera del ingreso, este código no habla de la clave.
CALL_ERRORS = {268632080: "función no disponible"}


def error_details(error: Any) -> tuple[int | None, str]:
    """Código y texto del error: según el equipo, es un objeto, un número o un texto."""
    code, text = (error.get("code"), error.get("message")) if isinstance(error, dict) else (error, error)
    return (code if isinstance(code, int) else None), str(text or "")


class LocalError(Exception):
    """Error de comunicación o respuesta de error de la central."""

    def __init__(self, message: str, code: int | None = None, reply: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.reply = reply or {}  # respuesta completa: con el error pueden venir detalles


class LocalAuthError(LocalError):
    """Usuario o clave rechazados por la central."""


class LocalBusyError(LocalError):
    """El equipo no deja entrar ahora (bloqueado, en uso, sin lugar): la clave no es el problema."""


class LocalChallengeError(LocalError):
    """Contesta, pero no como se espera al empezar el ingreso."""


class LocalClosedError(LocalError):
    """La central cortó la conexión sin responder (modelo sin conexión local, o puerto equivocado)."""


def _md5(text: str) -> str:
    return hashlib.md5(text.encode()).hexdigest().upper()


class BaseLocalClient:
    """Ingreso y llamadas comunes. Cada transporte implementa _open, _request y _shutdown."""

    transport = ""
    legacy = False  # equipo viejo, con el ingreso anterior

    def __init__(self, host: str, port: int, timeout: float = 10) -> None:
        self.host = host
        self.port = port
        self.timeout = timeout
        self.session: Any = 0
        self.keepalive = 60
        self.authenticated = False
        self._next_id = 0
        self._lock = asyncio.Lock()

    async def _open(self) -> None:
        raise NotImplementedError

    async def _request(self, method: str, params: Any, object_id: int | None = None) -> dict[str, Any]:
        raise NotImplementedError

    async def _shutdown(self) -> None:
        raise NotImplementedError

    def _connected(self) -> bool:
        raise NotImplementedError

    async def async_connect(self, user: str, password: str) -> dict[str, Any]:
        """Abre la conexión e ingresa. Devuelve los parámetros del ingreso."""
        await self._open()
        base = {"userName": user, "clientType": "Web3.0", "loginType": "Direct"}
        first = await self._request("global.login", {**base, "password": ""})
        self.session = first.get("session") or 0
        challenge = first.get("params") or {}
        realm, random = challenge.get("realm"), challenge.get("random")
        if first.get("result") and not realm:
            self.authenticated = True
            return challenge
        if challenge.get("encryption") == "OldDigest" and not random:
            return await self._async_old_login(base, password)
        if not realm or not random:
            raise LocalChallengeError("la central no mandó el desafío de ingreso")
        answer = _md5(f"{user}:{random}:{_md5(f'{user}:{realm}:{password}')}")
        second = await self._request(
            "global.login",
            {
                **base,
                "password": answer,
                "authorityType": "Default",
                "passwordType": "Default",
                "realm": realm,
                "random": random,
            },
        )
        if not second.get("result"):
            code = error_details(second.get("error"))[0]
            # Bloqueado o en uso se arregla solo: no se trata como clave incorrecta.
            kind = LocalBusyError if code in (268632081, 268632083) else LocalAuthError
            raise kind(ERRORS.get(code, "ingreso rechazado"), code)
        self.session = second.get("session") or self.session
        params = second.get("params") or {}
        self.keepalive = int(params.get("keepAliveInterval") or 60)
        self.authenticated = True
        return params

    async def _async_old_login(self, base: dict[str, Any], password: str) -> dict[str, Any]:
        """Ingreso de los equipos viejos: resumen corto de la clave, sin número al azar."""
        from .dvrip import old_hash

        reply = await self._request(
            "global.login",
            {**base, "password": old_hash(password), "authorityType": "OldDigest", "passwordType": "OldDigest"},
        )
        if not reply.get("result"):
            code = error_details(reply.get("error"))[0]
            _LOGGER.warning("Ingreso viejo por %s: %s", self.transport, reply.get("error"))
            kind = LocalBusyError if code in (268632074, 268632081, 268632083) else LocalAuthError
            raise kind(ERRORS.get(code, "ingreso rechazado"), code)
        params = reply.get("params") or {}
        self.session = reply.get("session") or self.session
        self.keepalive = int(params.get("keepAliveInterval") or 60)
        self.authenticated = True
        self.legacy = True
        return params

    async def async_close(self) -> None:
        if not self._connected():
            return
        try:
            if self.session and self.authenticated:
                await asyncio.wait_for(self._request("global.logout", None), 3)
        except Exception:  # noqa: BLE001 - al cerrar, cualquier falla se ignora
            pass
        try:
            await self._shutdown()
        except Exception:  # noqa: BLE001
            pass
        self.session = 0
        self.authenticated = False

    async def async_call(
        self, method: str, params: Any = None, *, object_id: int | None = None
    ) -> dict[str, Any]:
        """Llama a una función de la central y devuelve la respuesta completa."""
        reply = await self._request(method, {} if params is None else params, object_id)
        error = reply.get("error") or reply.get("errCode")
        if not reply.get("result") and error:
            code, detail = error_details(error)
            raise LocalError(f"{method}: {CALL_ERRORS.get(code) or ERRORS.get(code) or detail or 'error'}", code, reply)
        return reply

    def _message(self, method: str, params: Any, object_id: int | None) -> dict[str, Any]:
        self._next_id += 1
        message: dict[str, Any] = {"method": method, "params": params, "id": self._next_id}
        if self.session:
            message["session"] = self.session
        if object_id is not None:
            message["object"] = object_id
        return message


class LocalClient(BaseLocalClient):
    """Conexión DHIP por TCP (puerto 5000).

    Un lector propio recibe todo lo que manda la central: las respuestas se
    entregan al pedido que las espera (por número de pedido) y los avisos que
    llegan solos (eventos de eventManager.attach) van a `on_notify`.
    """

    transport = "dhip"

    def __init__(self, host: str, port: int = PORT, timeout: float = 10) -> None:
        super().__init__(host, port, timeout)
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._reader_task: asyncio.Task | None = None
        self._keepalive_task: asyncio.Task | None = None
        self._pending: dict[int, asyncio.Future] = {}
        self._parts: dict[int, list[bytes]] = {}
        self.on_notify: Callable[[dict[str, Any]], None] | None = None
        self._notify_failed = False
        self.on_close: Callable[[], None] | None = None

    def _connected(self) -> bool:
        return self._writer is not None

    @property
    def alive(self) -> bool:
        return self._writer is not None and self._reader_task is not None and not self._reader_task.done()

    async def async_connect(self, user: str, password: str) -> dict[str, Any]:
        params = await super().async_connect(user, password)
        self._keepalive_task = asyncio.get_running_loop().create_task(self._keepalive_loop())
        return params

    async def _keepalive_loop(self) -> None:
        """Renueva la sesión: sin global.keepAlive la central la corta a los 4 minutos
        (4 veces keepAliveInterval), aunque se le estén haciendo pedidos."""
        interval = max(5, self.keepalive // 2 - 5)
        while self.alive:
            await asyncio.sleep(interval)
            try:
                await self._request("global.keepAlive", {"timeout": self.keepalive, "active": True})
            except (LocalError, TimeoutError, OSError):
                pass  # si la conexión se cortó, sale del ciclo por self.alive

    async def _open(self) -> None:
        self._reader, self._writer = await asyncio.wait_for(
            asyncio.open_connection(self.host, self.port), self.timeout
        )
        self._reader_task = asyncio.get_running_loop().create_task(self._read_loop())

    async def _shutdown(self) -> None:
        keepalive, self._keepalive_task = self._keepalive_task, None
        if keepalive is not None:
            keepalive.cancel()
        task, self._reader_task = self._reader_task, None
        if self._writer is not None:
            self._writer.close()
            try:
                await self._writer.wait_closed()
            except Exception:  # noqa: BLE001
                pass
            finally:
                self._reader = self._writer = None
        if task is not None:
            task.cancel()
        self._fail_pending(LocalClosedError("conexión cerrada"))

    def _fail_pending(self, err: Exception) -> None:
        pending, self._pending = self._pending, {}
        for future in pending.values():
            if not future.done():
                future.set_exception(err)

    async def _request(
        self, method: str, params: Any, object_id: int | None = None
    ) -> dict[str, Any]:
        if self._writer is None or not self.alive:
            raise LocalClosedError("sin conexión")
        future: asyncio.Future = asyncio.get_running_loop().create_future()
        async with self._lock:
            message = self._message(method, params, object_id)
            request_id = message["id"]
            self._pending[request_id] = future
            body = json.dumps(message, separators=(",", ":")).encode()
            session = self.session if isinstance(self.session, int) else 0
            header = _HEADER.pack(32, _MARK, session, request_id, len(body), 0, len(body), 0)
            try:
                self._writer.write(header + body)
                await self._writer.drain()
            except (ConnectionError, OSError) as err:
                self._pending.pop(request_id, None)
                raise LocalClosedError("la central cortó la conexión sin responder") from err
        try:
            return await asyncio.wait_for(future, self.timeout)
        finally:
            self._pending.pop(request_id, None)

    async def _read_loop(self) -> None:
        """Lee paquetes hasta que se corta la conexión."""
        assert self._reader is not None
        try:
            while True:
                raw = await self._reader.readexactly(_HEADER.size)
                size, mark, _session, packet_id, length, _index, json_len, _data_len = _HEADER.unpack(raw)
                if size != 32 or mark != _MARK or max(length, json_len) > MAX_PACKET:
                    raise LocalError("respuesta con cabecera inválida")
                payload = await self._reader.readexactly(length) if length else b""
                if self._take_raw(packet_id, json_len, payload):
                    continue
                parts = self._parts.setdefault(packet_id, [])
                parts.append(payload)
                joined = b"".join(parts)
                if len(joined) < json_len:
                    continue  # respuesta partida: faltan paquetes
                self._parts.pop(packet_id, None)
                try:
                    message = json.loads(joined[:json_len].decode()) if json_len else {}
                except ValueError:
                    continue
                self._dispatch(packet_id, message)
        except asyncio.CancelledError:
            raise
        except (asyncio.IncompleteReadError, ConnectionError, OSError, LocalError):
            pass
        finally:
            self._fail_pending(LocalClosedError("la central cortó la conexión sin responder"))
            if self.on_close is not None:
                try:
                    self.on_close()
                except Exception:  # noqa: BLE001
                    pass

    def _take_raw(self, packet_id: int, json_len: int, payload: bytes) -> bool:
        """Para las descargas de archivos (ver files.py): True si el paquete ya se usó."""
        return False

    def _dispatch(self, packet_id: int, message: dict[str, Any]) -> None:
        if isinstance(message, dict) and message.get("method") and "result" not in message:
            # Aviso de la central (por ejemplo client.notifyEventStream).
            if self.on_notify is not None:
                try:
                    self.on_notify(message)
                except Exception:  # noqa: BLE001 - un aviso mal armado no corta la conexión
                    level = logging.DEBUG if self._notify_failed else logging.WARNING
                    self._notify_failed = True  # una sola vez por conexión: pueden ser muchos
                    _LOGGER.log(level, "No se pudo procesar un aviso del equipo", exc_info=True)
            return
        reply_id = message.get("id") if isinstance(message, dict) else None
        future = self._pending.get(reply_id) or self._pending.get(packet_id)
        if future is not None and not future.done():
            future.set_result(message)
