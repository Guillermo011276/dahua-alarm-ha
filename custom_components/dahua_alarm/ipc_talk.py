"""Video y voz de una cámara por una sola conexión RTSP, para poder hablar por su parlante.

Copyright Guillermo Scarantino. Licencia Apache 2.0.

La cámara admite una única conexión que pida el canal de voz: mientras está abierta, a otra
que también lo pida la rechaza. El servidor de video de Home Assistant abre una segunda al
tocar "Comenzar a hablar", y por eso la voz no llegaba. Este puente escucha solo en el propio
equipo (127.0.0.1), mantiene una conexión con la cámara y ahí junta a todos: reparte el video
y el audio, y suma la voz sin cortar la imagen.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import re
import secrets
import socket
import struct
import sys
import time
from array import array
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit

_LOGGER = logging.getLogger(__name__)

ONVIF_VOICE = "Require: www.onvif.org/ver20/backchannel\r\n"
AGENT = "Home Assistant"
TIMEOUT = 5  # segundos por respuesta de la cámara
SILENCE = 15  # segundos sin nada de la cámara: conexión perdida
KEEPALIVE = 25
RETRIES = (0.0, 0.4, 0.8, 1.2)  # recién cerrada otra conexión, tarda un poco en liberar la voz
MAX_PENDING = 4_000_000  # bytes sin leer de un cliente trabado: se lo desconecta
VOICE_RATE = 8000
MAX_LATE = 0.5  # segundos de voz sin reproducir en el equipo: lo que pase de ahí se descarta
SPARE = 0.15  # si en los últimos STEADY paquetes siempre sobró más que esto, se saltea uno
STEADY = 16  # unos 2 segundos
SEND_BUFFER = 16384  # chico: con la red trabada, que la voz vieja no quede en cola
_PCM = re.compile(r"^a=rtpmap:(\d+) L16/(8000|16000)\b(?:/1\b)?", re.M)
_HEADER = re.compile(r"^([\w-]+) *: *(.*?)\r?$", re.M)


def _from_g711a(byte: int) -> int:
    """Una muestra de G.711A a 16 bits."""
    byte ^= 0x55
    value, step = (byte & 0x0F) << 4 | 8, byte >> 4 & 7
    if step:
        value = (value | 0x100) << (step - 1)
    return value if byte & 0x80 else -value


_G711A = [_from_g711a(byte) for byte in range(256)]


class TalkError(Exception):
    """La cámara no aceptó un paso del video."""


def _headers(text: str) -> dict[str, str]:
    return {name.lower(): value for name, value in _HEADER.findall(text)}


async def _read_message(reader: asyncio.StreamReader, first: bytes) -> tuple[str, dict[str, str], bytes]:
    """Primera línea, encabezados y cuerpo de un mensaje RTSP."""
    text = (first + await reader.readuntil(b"\r\n\r\n")).decode(errors="replace").lstrip("\r\n")
    line, _, rest = text.partition("\r\n")
    headers = _headers(rest)
    length = int(headers.get("content-length") or 0)
    return line, headers, await reader.readexactly(length) if length else b""


class _Track:
    def __init__(self, control: str, voice: bool, pcm: tuple[int, int] | None = None) -> None:
        self.control = control
        self.voice = voice
        self.pcm = pcm  # pide la voz sin comprimir: tipo de paquete y muestras por segundo
        self.ready = False
        self.channel = 0  # canal en la conexión con la cámara


def _tracks(sdp: str) -> list[_Track]:
    found = []
    for block in re.split(r"(?=^m=)", sdp, flags=re.M)[1:]:
        control = re.search(r"^a=control:(\S+)", block, re.M)
        if control:
            voice = bool(re.search(r"^a=sendonly\b", block, re.M))
            pcm = _PCM.search(block) if voice else None
            found.append(_Track(control[1], voice, (int(pcm[1]), int(pcm[2])) if pcm else None))
    return found


def _offer(sdp: bytes) -> bytes:
    """Lo que se le ofrece al servidor de video.

    El portero pide la voz sin comprimir a 16 kHz y el servidor de video no la manda así:
    se le ofrece G.711A, que sí manda, y el puente la convierte (ver talk).
    """
    blocks = re.split(r"(?=^m=)", sdp.decode(errors="replace"), flags=re.M)
    for index, block in enumerate(blocks):
        if re.search(r"^a=sendonly\b", block, re.M) and (pcm := _PCM.search(block)):
            block = re.sub(r"^a=fmtp:.*\n", "", block, flags=re.M).replace(pcm[0], f"a=rtpmap:8 PCMA/{VOICE_RATE}")
            blocks[index] = re.sub(r"^(m=audio \S+ \S+) \d+", r"\1 8", block, flags=re.M)
    return "".join(blocks).encode()


class _Camera:
    """La única conexión con la cámara."""

    def __init__(self, url: str, user: str, password: str, on_data: Callable[[int, bytes], None]) -> None:
        self._url, self._user, self._password = url, user, password
        self._on_data = on_data
        self._auth: tuple[str, str] | None = None
        self._session = ""
        self._sequence = 0
        self._voice = True
        self._lock = asyncio.Lock()
        self._reply: asyncio.Future[tuple[int, dict[str, str], bytes]] | None = None
        self._tasks: list[asyncio.Task[None]] = []
        self._writer: asyncio.StreamWriter | None = None
        self._base = url
        self._playing = False
        self._pending = False  # hay un canal nuevo que espera el PLAY
        self._rtp = [secrets.randbelow(1 << 15), secrets.randbelow(1 << 31), secrets.randbits(32)]
        self._source: tuple[Any, int, float] | None = None
        self._queued = 0.0  # hasta cuándo tiene voz para reproducir el equipo
        self._spare: list[float] = []  # voz que le quedaba al llegar cada paquete
        self._skipped = 0
        self._last = 0  # última muestra, para unir un paquete con el siguiente
        self._loud = self._count = 0  # solo para el registro de depuración
        self.sdp = b""
        self.tracks: list[_Track] = []
        self.closed = asyncio.Event()

    async def async_open(self) -> None:
        for wait in RETRIES:
            await asyncio.sleep(wait)
            if await self._async_describe():
                return
        self._voice = False  # otro equipo tiene tomada la voz: al menos, que se vea
        if not await self._async_describe():
            raise TalkError("la cámara no entregó el video")

    async def _async_describe(self) -> bool:
        parts = urlsplit(self._url)
        reader, self._writer = await asyncio.wait_for(
            asyncio.open_connection(parts.hostname, parts.port or 554), TIMEOUT
        )
        if (sock := self._writer.get_extra_info("socket")) is not None:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, SEND_BUFFER)
        self._tasks = [asyncio.create_task(self._async_listen(reader))]
        self._auth, self._session = None, ""
        try:
            status, headers, body = await self._async_ask("DESCRIBE", self._url, "Accept: application/sdp\r\n")
        except TalkError:
            status, headers, body = 0, {}, b""
        tracks = _tracks(body.decode(errors="replace")) if status == 200 else []
        if status == 401:
            await self._async_drop()
            raise TalkError("la cámara rechazó el usuario")
        if not tracks or self._voice and not any(track.voice for track in tracks):
            await self._async_drop()
            return False
        self.sdp, self.tracks = body, tracks
        self._base = headers.get("content-base") or self._url
        self._tasks.append(asyncio.create_task(self._async_keepalive()))
        return True

    async def _async_drop(self) -> None:
        tasks, self._tasks = self._tasks, []
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)  # su final marca la conexión como cerrada
        if self._writer is not None:
            self._writer.close()
            self._writer = None
        self.closed.clear()

    def _authorization(self, method: str, url: str) -> str:
        if self._auth is None:
            return ""
        realm, nonce = self._auth

        def digest(text: str) -> str:
            return hashlib.md5(text.encode()).hexdigest()  # noqa: S324 - lo pide el protocolo

        secret = digest(f"{self._user}:{realm}:{self._password}")
        response = digest(f"{secret}:{nonce}:{digest(f'{method}:{url}')}")
        return (
            f'Authorization: Digest username="{self._user}", realm="{realm}", nonce="{nonce}", '
            f'uri="{url}", response="{response}"\r\n'
        )

    async def _async_ask(self, method: str, url: str, extra: str = "") -> tuple[int, dict[str, str], bytes]:
        """Una orden por vez, con su respuesta."""
        async with self._lock:
            status, headers, body = 0, {}, b""
            for _attempt in range(2):
                if self._writer is None or self.closed.is_set():
                    raise TalkError("sin conexión con la cámara")
                self._sequence += 1
                session = f"Session: {self._session}\r\n" if self._session else ""
                voice = ONVIF_VOICE if self._voice else ""
                self._reply = asyncio.get_running_loop().create_future()
                self._writer.write(
                    f"{method} {url} RTSP/1.0\r\nCSeq: {self._sequence}\r\nUser-Agent: {AGENT}\r\n"
                    f"{voice}{self._authorization(method, url)}{session}{extra}\r\n".encode()
                )
                try:
                    status, headers, body = await asyncio.wait_for(self._reply, TIMEOUT)
                except TimeoutError as err:
                    raise TalkError(f"{method}: la cámara no contestó") from err
                finally:
                    self._reply = None
                if status != 401:
                    break
                asked = headers.get("www-authenticate", "")
                realm, nonce = re.search(r'realm="([^"]*)"', asked), re.search(r'nonce="([^"]*)"', asked)
                if realm is None or nonce is None:
                    break
                self._auth = realm[1], nonce[1]
            return status, headers, body

    async def _async_listen(self, reader: asyncio.StreamReader) -> None:
        try:
            while True:
                first = await asyncio.wait_for(reader.readexactly(1), SILENCE + KEEPALIVE)
                if first == b"$":
                    channel, size = struct.unpack(">BH", await reader.readexactly(3))
                    self._on_data(channel, await asyncio.wait_for(reader.readexactly(size), SILENCE))
                    continue
                line, headers, body = await _read_message(reader, first)
                if line.startswith("RTSP/") and self._reply is not None and not self._reply.done():
                    self._reply.set_result((int(line.split()[1]), headers, body))
        except (OSError, EOFError, ValueError, IndexError, TimeoutError, asyncio.LimitOverrunError) as err:
            _LOGGER.debug("Se cortó el video de la cámara: %s", type(err).__name__)
        finally:
            if self._reply is not None and not self._reply.done():
                self._reply.set_exception(TalkError("la cámara cortó"))
            self.closed.set()

    async def _async_keepalive(self) -> None:
        while True:
            await asyncio.sleep(KEEPALIVE)
            try:
                await self._async_ask("OPTIONS", self._base)
            except TalkError as err:
                _LOGGER.debug("Video de la cámara: %s", err)

    async def async_setup(self, track: _Track) -> None:
        if track.ready:
            return
        index = self.tracks.index(track) * 2
        control = track.control
        url = control if "://" in control else f"{self._base.rstrip('/')}/{control}"
        status, headers, _body = await self._async_ask(
            "SETUP", url, f"Transport: RTP/AVP/TCP;unicast;interleaved={index}-{index + 1}\r\n"
        )
        if status != 200:
            raise TalkError(f"SETUP: {status}")
        self._session = self._session or headers.get("session", "").partition(";")[0]
        given = re.search(r"interleaved=(\d+)", headers.get("transport", ""))
        track.channel = int(given[1]) if given else index
        track.ready = self._pending = True

    async def async_play(self) -> None:
        """Hace falta de nuevo cada vez que se suma un canal; no corta los que ya andan."""
        if not self._pending:
            return
        if not self._playing:
            # Sumada con el video andando, la cámara la acepta pero no la reproduce.
            for track in self.tracks:
                if track.voice:
                    await self.async_setup(track)
        status, _headers_, _body = await self._async_ask("PLAY", self._base)
        if status != 200:
            raise TalkError(f"PLAY: {status}")
        self._pending = False
        self._playing = True

    def talk(self, source: Any, track: _Track, packet: bytes) -> None:
        """Voz hacia la cámara. Numeración propia y corrida: puede hablar uno y después otro."""
        if self._writer is None or len(packet) <= 12 or self.closed.is_set():
            return
        stamp = struct.unpack(">I", packet[4:8])[0]
        now = time.monotonic()
        # Tras una pausa la voz llega toda junta, y el equipo la reproduce entera y tarde:
        # se saltea lo atrasado, para no arrastrar la demora el resto de la charla.
        self._queued = max(self._queued, now)
        spare = self._queued - now
        self._spare = [*self._spare[1 - STEADY:], spare]
        steady = len(self._spare) == STEADY and min(self._spare) > SPARE  # demora de más, que ya no baja sola
        if spare > MAX_LATE or steady or self._writer.transport.get_write_buffer_size():
            self._skipped += 1
            self._spare = []
            if self._source is not None and self._source[0] is source:
                self._source = source, stamp, now
            return
        self._queued += (len(packet) - 12) / VOICE_RATE
        times = track.pcm[1] // VOICE_RATE if track.pcm else 1
        if self._source is not None and self._source[0] is source:
            self._rtp[1] += ((stamp - self._source[1]) & 0xFFFFFFFF) * times
        else:
            self._last = 0
            if self._source is not None:
                self._rtp[1] += int((now - self._source[2]) * VOICE_RATE) * times
            _LOGGER.debug("Empieza la voz: canal %s, %s bytes, encabezado %s", track.channel, len(packet), packet[:2].hex())
        self._source = source, stamp, now
        self._rtp[0] = (self._rtp[0] + 1) & 0xFFFF
        self._rtp[1] &= 0xFFFFFFFF
        if _LOGGER.isEnabledFor(logging.DEBUG):
            self._loud = max(self._loud, max((byte ^ 0x55) & 0x7F for byte in packet[12:]))
            self._count += 1
            if self._count % 25 == 0:
                _LOGGER.debug(
                    "Voz: %s paquetes, %s salteados, %.2f s en cola, volumen %s de 127",
                    self._count, self._skipped, spare, self._loud,
                )
                self._loud = 0
        head, voice = packet[:2], packet[12:]
        if track.pcm:
            head, voice = bytes((packet[0], packet[1] & 0x80 | track.pcm[0])), self._plain(voice, times)
        data = head + struct.pack(">HII", *self._rtp) + voice
        self._writer.write(struct.pack(">cBH", b"$", track.channel, len(data)) + data)

    def _plain(self, voice: bytes, times: int) -> bytes:
        """G.711A a 16 bits; al doble de muestras, la del medio es el promedio."""
        samples = array("h")
        for byte in voice:
            value = _G711A[byte]
            if times == 2:
                samples.append((self._last + value) >> 1)
            samples.append(value)
            self._last = value
        if sys.byteorder == "little":
            samples.byteswap()
        return samples.tobytes()

    async def async_close(self) -> None:
        if self._session and not self.closed.is_set():
            try:
                await self._async_ask("TEARDOWN", self._base)
            except (TalkError, OSError):
                pass
        await self._async_drop()
        self.closed.set()


class _Client:
    """Una conexión del servidor de video de Home Assistant."""

    def __init__(self, writer: asyncio.StreamWriter) -> None:
        self.writer = writer
        self.playing = False
        self.channels: dict[int, int] = {}  # canal en la cámara → canal pedido
        self.voice: dict[int, _Track] = {}  # canal pedido → voz

    def send(self, channel: int, data: bytes) -> None:
        if not self.playing or (wanted := self.channels.get(channel)) is None:
            return
        if self.writer.transport.get_write_buffer_size() > MAX_PENDING:
            self.writer.transport.abort()
            return
        self.writer.write(struct.pack(">cBH", b"$", wanted, len(data)) + data)

    def answer(self, sequence: str, status: str = "200 OK", extra: str = "", body: bytes = b"") -> None:
        length = f"Content-Length: {len(body)}\r\n" if body else ""
        self.writer.write(f"RTSP/1.0 {status}\r\nCSeq: {sequence}\r\n{extra}{length}\r\n".encode() + body)


class TalkBridge:
    """Puente local: una conexión con la cámara para todos los que miran o hablan."""

    def __init__(self, url: str, user: str, password: str) -> None:
        self._url, self._user, self._password = url, user, password
        self._path = f"/{secrets.token_urlsafe(16)}"  # nadie más del equipo puede adivinarla
        self._server: asyncio.Server | None = None
        self._camera: _Camera | None = None
        self._clients: set[_Client] = set()
        self._tasks: set[asyncio.Task[Any]] = set()
        self._lock = asyncio.Lock()
        self._stopped = False

    async def async_url(self) -> str | None:
        """Dirección para el servidor de video. None si no se pudo abrir."""
        async with self._lock:
            if self._stopped:
                return None
            if self._server is None:
                try:
                    self._server = await asyncio.start_server(self._async_client, "127.0.0.1", 0)
                except OSError as err:
                    _LOGGER.debug("No se pudo abrir el puente de voz: %s", err)
                    return None
            port = self._server.sockets[0].getsockname()[1]
        return f"rtsp://127.0.0.1:{port}{self._path}"

    async def async_stop(self) -> None:
        self._stopped = True
        if self._server is not None:
            self._server.close()
            self._server = None
        for client in list(self._clients):
            client.writer.close()
        for task in list(self._tasks):
            task.cancel()
        async with self._lock:
            await self._async_release(force=True)

    def _deliver(self, channel: int, data: bytes) -> None:
        for client in list(self._clients):
            client.send(channel, data)

    async def _async_camera(self) -> _Camera:
        """La conexión con la cámara; se abre con el primero que llega."""
        async with self._lock:
            if self._camera is not None and not self._camera.closed.is_set():
                return self._camera
            await self._async_release(force=True)
            camera = _Camera(self._url, self._user, self._password, self._deliver)
            try:
                await camera.async_open()
            except BaseException:
                await camera.async_close()
                raise
            self._camera = camera
            _LOGGER.debug("Puente conectado a la cámara, voz disponible: %s", any(t.voice for t in camera.tracks))
            _LOGGER.debug("Ofrece: %s", re.findall(r"^(?:m=|a=rtpmap:|a=fmtp:|a=control:|a=\w+only)\S*(?: [\w/ ]+)?", camera.sdp.decode(errors="replace"), re.M))
            task = asyncio.create_task(self._async_watch(camera))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)
            return camera

    async def _async_watch(self, camera: _Camera) -> None:
        """Si la cámara corta, se corta a los que miran: el servidor de video vuelve a llamar."""
        await camera.closed.wait()
        if self._camera is camera:
            for client in list(self._clients):
                client.writer.close()

    async def _async_release(self, force: bool = False) -> None:
        """Con el lock tomado: sin nadie mirando, se libera la cámara."""
        if self._camera is not None and (force or not self._clients):
            camera, self._camera = self._camera, None
            await camera.async_close()

    async def _async_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        client = _Client(writer)
        task = asyncio.current_task()
        if task is not None:
            self._tasks.add(task)
        self._clients.add(client)
        _LOGGER.debug("Entra un cliente al puente (%s)", len(self._clients))
        try:
            while await self._async_serve(client, reader):
                await writer.drain()
        except (OSError, EOFError, ValueError, IndexError, asyncio.LimitOverrunError):
            pass
        except (TalkError, TimeoutError) as err:
            _LOGGER.debug("Puente de voz: %s", err or type(err).__name__)
        finally:
            self._clients.discard(client)
            _LOGGER.debug("Sale un cliente del puente: quedan %s", len(self._clients))
            writer.close()
            if task is not None:
                self._tasks.discard(task)
            if not self._stopped:
                async with self._lock:
                    await self._async_release()

    async def _async_serve(self, client: _Client, reader: asyncio.StreamReader) -> bool:
        """Atiende un mensaje. False: terminó."""
        first = await reader.readexactly(1)
        if first == b"$":
            channel, size = struct.unpack(">BH", await reader.readexactly(3))
            data = await reader.readexactly(size)
            if (track := client.voice.get(channel)) is not None and self._camera is not None:
                self._camera.talk(client, track, data)
            return True
        line, headers, _body = await _read_message(reader, first)
        method, url = line.split()[:2]
        sequence = headers.get("cseq", "0")
        if not secrets.compare_digest(urlsplit(url).path[: len(self._path)].encode(), self._path.encode()):
            client.answer(sequence, "404 Not Found")
            return False
        try:
            return await self._async_order(client, method, url, sequence, headers)
        except (TalkError, OSError, TimeoutError):
            client.answer(sequence, "503 Service Unavailable")
            await client.writer.drain()
            raise

    async def _async_order(
        self, client: _Client, method: str, url: str, sequence: str, headers: dict[str, str]
    ) -> bool:
        session = f"Session: {id(client):x};timeout=60\r\n"
        if method == "TEARDOWN":
            client.answer(sequence)
            return False
        if method == "DESCRIBE":
            camera = await self._async_camera()
            client.answer(
                sequence, extra=f"Content-Base: {url}/\r\nContent-Type: application/sdp\r\n", body=_offer(camera.sdp)
            )
        elif method == "SETUP":
            camera = await self._async_camera()
            track = next((item for item in camera.tracks if url.endswith(item.control)), None)
            wanted = re.search(r"interleaved=(\d+)-(\d+)", headers.get("transport", ""))
            if track is None or wanted is None:
                client.answer(sequence, "461 Unsupported Transport")
                return True
            await camera.async_setup(track)
            channel = int(wanted[1])
            if track.voice:
                client.voice[channel] = track
                _LOGGER.debug("Un cliente pidió hablar: canal %s", channel)
            else:
                client.channels |= {track.channel: channel, track.channel + 1: channel + 1}
            client.answer(sequence, extra=f"Transport: RTP/AVP/TCP;unicast;{wanted[0]}\r\n{session}")
        elif method == "PLAY":
            camera = await self._async_camera()
            client.answer(sequence, extra=session)
            client.playing = True
            await camera.async_play()
        else:  # OPTIONS y GET_PARAMETER: mantienen viva la conexión
            client.answer(sequence, extra="Public: OPTIONS, DESCRIBE, SETUP, PLAY, TEARDOWN, GET_PARAMETER\r\n")
        return True
