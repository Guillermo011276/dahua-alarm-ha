"""Descarga de archivos de la central por la red local (fotos de la cámara con PIR).

Copyright Guillermo Scarantino. Licencia Apache 2.0.

FileManager.downloadFile contesta con paquetes DHIP que mezclan JSON y datos. Se usa una
conexión aparte, que se cierra al terminar: así una descarga cortada no afecta la lectura
del estado ni los eventos.
"""

from __future__ import annotations

import asyncio
import json
import logging

from .dhip import _HEADER, _MARK, LocalClient, LocalError

_LOGGER = logging.getLogger(__name__)

MAX_FILE = 8 * 1024 * 1024
FIRST_WAIT = 15  # segundos hasta el primer dato
IDLE_WAIT = 2  # sin datos nuevos: se da por terminada
_START, _END = b"\xff\xd8\xff", b"\xff\xd9"
_VIDEO = b"ftyp"  # marca de un MP4: los 4 bytes de adelante son su tamaño


class FileClient(LocalClient):
    """Conexión de un solo uso para bajar un archivo."""

    _raw: asyncio.Queue[tuple[int, bytes]] | None = None
    _raw_id = 0

    def _take_raw(self, packet_id: int, json_len: int, payload: bytes) -> bool:
        if self._raw is None or packet_id not in (0, self._raw_id):
            return False
        self._raw.put_nowait((json_len, payload))
        return True

    async def async_download(self, path: str, length: int | None = None) -> bytes:
        """Baja un archivo. `length` es el tamaño que avisó la central, si lo avisó."""
        if self._writer is None or not self.alive:
            raise LocalError("sin conexión con la central")
        self._raw = asyncio.Queue()
        try:
            async with self._lock:
                message = {**self._message("FileManager.downloadFile", {"fileName": path}, None), "magic": "0x1234"}
                self._raw_id = message["id"]
                body = json.dumps(message, separators=(",", ":")).encode()
                session = self.session if isinstance(self.session, int) else 0
                self._writer.write(_HEADER.pack(32, _MARK, session, self._raw_id, len(body), 0, len(body), 0) + body)
                await self._writer.drain()
            data = bytearray()
            wait: float = FIRST_WAIT
            while len(data) < MAX_FILE:
                try:
                    json_len, payload = await asyncio.wait_for(self._raw.get(), wait)
                except TimeoutError:
                    break
                reply, chunk = split_reply(json_len, payload)
                _LOGGER.debug("Descarga: %s bytes de datos, respuesta %s", len(chunk), reply)
                if reply is not None and (reply.get("error") or reply.get("result") is False):
                    error = reply.get("error") or {}
                    raise LocalError(f"la central no entregó el archivo: {error.get('message') or 'error'}", error.get("code"))
                data += chunk
                if chunk:
                    wait = IDLE_WAIT
                if length and is_complete(data, length):
                    break
            return bytes(data)
        finally:
            self._raw = None


def split_reply(json_len: int, payload: bytes) -> tuple[dict | None, bytes]:
    """Separa la respuesta JSON de los datos que vienen en el mismo paquete."""
    if json_len and payload[:1] == b"{":
        try:
            return json.loads(payload[:json_len]), payload[json_len:]
        except ValueError:
            pass
    return None, payload


def is_complete(data: bytes | bytearray, length: int) -> bool:
    starts = [i for i in (data.find(_START), data.find(_VIDEO) - 4) if i >= 0]
    return bool(starts) and len(data) - min(starts) >= length


def extract_jpeg(data: bytes, length: int | None = None) -> bytes | None:
    """La foto, sin lo que la central agregue adelante o atrás.

    Se corta en el último fin de imagen: el primero puede ser el de la miniatura.
    """
    start = data.find(_START)
    if start < 0:
        return None
    picture = data[start : start + length] if length else data[start:]
    end = picture.rfind(_END)
    return picture[: end + 2] if end > 0 else None


def extract_video(data: bytes, length: int | None = None) -> bytes | None:
    """El video MP4, sin lo que la central agregue adelante."""
    start = data.find(_VIDEO) - 4
    if start < 0:
        return None
    return data[start : start + length] if length else data[start:]


async def async_fetch(
    host: str, port: int, user: str, password: str, path: str, length: int | None = None
) -> bytes:
    """Se conecta, baja un archivo y cierra."""
    client = FileClient(host, port)
    try:
        await client.async_connect(user, password)
        return await client.async_download(path, length)
    finally:
        await client.async_close()
