"""Cliente local por el puerto privado de Dahua (TCP 37777), para cámaras.

Copyright Guillermo Scarantino. Licencia Apache 2.0.

Misma idea que dhip.py (JSON con método, parámetros y sesión) con otro sobre: una
cabecera de 32 bytes cuyo primer byte es la orden.

    0xA0  ingreso (primero se pide el desafío; después se manda la respuesta)
    0xB0  respuesta del ingreso: byte 8 = resultado, bytes 16-19 = sesión
    0xA1  señal de vida, sin datos (la contesta con 0xB1)
    0xF6  pedido o respuesta JSON: 4-7 bytes del paquete, 8-11 número de pedido,
          16-19 bytes totales del JSON, 24-27 sesión
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import struct
from typing import Any

from .dhip import ERRORS, LocalAuthError, LocalBusyError, LocalClient, LocalClosedError, LocalError, _md5

PORT = 37777
_CMD_LOGIN = 0xA0
_CMD_LOGIN_REPLY = 0xB0
_CMD_ALIVE = 0xA1
_CMD_JSON = 0xF6
KEEPALIVE = 20  # segundos entre señales de vida
_TAIL_CHALLENGE = bytes.fromhex("050201010000a1aa")
_TAIL_LOGIN = bytes.fromhex("050200080000a1aa")
_CHARSET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
_LOGIN_ERRORS = {
    0: "usuario o clave incorrectos",
    1: "usuario o clave incorrectos",
    3: "el usuario ya está conectado",
    4: "usuario bloqueado",
    5: "usuario en lista negra",
    6: "la cámara está ocupada",
    7: "límite de conexiones alcanzado",
}
MAX_PACKET = 8 * 1024 * 1024
_BUSY_ERRORS = {3, 4, 6, 7}  # se arreglan solos: no son una clave incorrecta


def old_hash(password: str) -> str:
    """Resumen corto de 8 letras que usa el ingreso clásico."""
    digest = hashlib.md5(password.encode()).digest()
    return "".join(_CHARSET[(digest[i] + digest[i + 1]) % 62] for i in range(0, 16, 2))


def login_answer(user: str, password: str, realm: str, random: str) -> str:
    """Respuesta al desafío: los dos resúmenes (nuevo y clásico) juntos."""
    new = _md5(f"{user}:{random}:{_md5(f'{user}:{realm}:{password}')}")
    old = _md5(f"{user}:{random}:{old_hash(password)}")
    return f"{user}&&{new}{old}"


class LocalTimeoutError(LocalError):
    """La orden salió pero la cámara no contestó a tiempo."""


class DvripClient(LocalClient):
    """Conexión por el puerto 37777, con aviso periódico para que no se corte."""

    transport = "dvrip"

    def __init__(self, host: str, port: int = PORT, timeout: float = 10) -> None:
        super().__init__(host, port, timeout)
        self.trace: list[str] = []  # pasos del ingreso, sin claves
        self._keepalive_task: asyncio.Task | None = None

    async def _open(self) -> None:
        self._reader, self._writer = await asyncio.wait_for(
            asyncio.open_connection(self.host, self.port), self.timeout
        )

    async def _exchange_login(self, tail: bytes, data: bytes, kind: int) -> tuple[bytes, bytes]:
        assert self._reader is not None and self._writer is not None
        header = struct.pack("<BBHI", _CMD_LOGIN, kind, 0, len(data)) + bytes(16) + tail
        self._writer.write(header + data)
        await self._writer.drain()
        try:
            raw = await asyncio.wait_for(self._reader.readexactly(32), self.timeout)
            length = struct.unpack_from("<I", raw, 4)[0]
            if length > MAX_PACKET:
                raise LocalError("respuesta de ingreso inválida")
            body = await asyncio.wait_for(self._reader.readexactly(length), self.timeout) if length else b""
        except asyncio.IncompleteReadError as err:
            raise LocalClosedError("la cámara cortó la conexión en el ingreso") from err
        self.trace.append(f"respuesta {raw[:20].hex()} + {length} bytes")
        if raw[0] != _CMD_LOGIN_REPLY:
            raise LocalError(f"respuesta de ingreso desconocida (0x{raw[0]:02x})")
        return raw, body

    async def async_connect(self, user: str, password: str) -> dict[str, Any]:
        await self._open()
        self.trace.append("conectado")
        raw, body = await self._exchange_login(_TAIL_CHALLENGE, b"", 1)
        fields = dict(
            line.split(":", 1) for line in body.decode(errors="replace").splitlines() if ":" in line
        )
        realm, random = fields.get("Realm"), fields.get("Random")
        self.trace.append(f"desafío: {sorted(fields)}")
        if not realm or not random:
            raise LocalError("la cámara no mandó el desafío de ingreso")
        answer = login_answer(user, password, realm, random).encode()
        raw, body = await self._exchange_login(_TAIL_LOGIN, answer, 5)
        session = struct.unpack_from("<I", raw, 16)[0]
        if raw[8] != 0 or not session:
            kind = LocalBusyError if raw[9] in _BUSY_ERRORS else LocalAuthError
            raise kind(_LOGIN_ERRORS.get(raw[9], f"ingreso rechazado ({raw[8]}/{raw[9]})"), raw[9])
        self.session = session
        self.authenticated = True
        loop = asyncio.get_running_loop()
        self._reader_task = loop.create_task(self._read_loop())
        self._keepalive_task = loop.create_task(self._keepalive_loop())
        return {}

    async def _shutdown(self) -> None:
        task, self._keepalive_task = self._keepalive_task, None
        if task is not None:
            task.cancel()
        await super()._shutdown()

    async def _keepalive_loop(self) -> None:
        while True:
            await asyncio.sleep(KEEPALIVE)
            try:
                # El firmware 2.800 no toma global.keepAlive y corta a los 60 s: necesita esta.
                async with self._lock:
                    if self._writer is None:
                        return
                    self._writer.write(bytes([_CMD_ALIVE]) + bytes(31))
                    await self._writer.drain()
                await self._request("global.keepAlive", {"timeout": 60, "active": True})
            except (LocalError, TimeoutError, OSError):
                if not self.alive:
                    return

    async def _request(self, method: str, params: Any, object_id: int | None = None) -> dict[str, Any]:
        if self._writer is None or not self.alive:
            raise LocalClosedError("sin conexión")
        future: asyncio.Future = asyncio.get_running_loop().create_future()
        async with self._lock:
            message = self._message(method, params, object_id)
            request_id = message["id"]
            self._pending[request_id] = future
            body = json.dumps(message, separators=(",", ":")).encode()
            header = struct.pack(
                "<8I", _CMD_JSON, len(body), request_id, 0, len(body), 0, int(self.session), 0
            )
            try:
                self._writer.write(header + body)
                await self._writer.drain()
            except (ConnectionError, OSError) as err:
                self._pending.pop(request_id, None)
                raise LocalClosedError("la cámara cortó la conexión") from err
        try:
            return await asyncio.wait_for(future, self.timeout)
        except TimeoutError as err:
            raise LocalTimeoutError(f"{method}: sin respuesta") from err
        finally:
            self._pending.pop(request_id, None)

    async def _read_loop(self) -> None:
        assert self._reader is not None
        parts: dict[int, bytearray] = {}
        try:
            while True:
                raw = await self._reader.readexactly(32)
                _cmd, length, packet_id, _index, total = struct.unpack_from("<5I", raw)
                if length > MAX_PACKET:
                    raise LocalError("paquete inválido")
                payload = await self._reader.readexactly(length) if length else b""
                if raw[0] != _CMD_JSON:
                    continue  # otros paquetes del protocolo (no se usan)
                joined = parts.setdefault(packet_id, bytearray())
                joined += payload
                if len(joined) < total:
                    continue
                parts.pop(packet_id, None)
                try:
                    message = json.loads(bytes(joined[: total or None]).rstrip(b"\x00\r\n ").decode(errors="replace"))
                except ValueError:
                    continue
                self._dispatch(packet_id, message)
        except asyncio.CancelledError:
            raise
        except (asyncio.IncompleteReadError, ConnectionError, OSError, LocalError):
            pass
        finally:
            self._fail_pending(LocalClosedError("la cámara cortó la conexión"))
            if self.on_close is not None:
                self.on_close()


__all__ = ["ERRORS", "PORT", "DvripClient", "login_answer", "old_hash"]
