"""Ventana del portero: aviso en pantalla cuando tocan, permisos y registro de llamadas.

Copyright Guillermo Scarantino. Licencia Apache 2.0.

Las reglas están acá y no en la pantalla: quién recibe el aviso, en qué dispositivos, quién
puede abrir la puerta (también con el botón, un servicio o un script) y quién atendió.
door_prompt.js muestra la ventana y door_panel.js la configuración, que es solo para
administradores.

Dispositivo = un navegador (o la app): guarda un identificador propio, porque Home Assistant
no los distingue. Los nuevos aparecen en la lista con el aviso apagado.

Con "Siempre", esa PC avisa también con el navegador cerrado, con el programa de la carpeta
windows/. El programa no entra a Home Assistant: con su clave solo se entera de que están
tocando, y abre door.html, que usa la sesión del navegador.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
import hashlib
from http import HTTPStatus
import json
import logging
from pathlib import Path
import secrets
import time
from typing import TYPE_CHECKING, Any
import uuid

from aiohttp import web
import voluptuous as vol

from homeassistant.auth import EVENT_USER_REMOVED, EVENT_USER_UPDATED
from homeassistant.auth.models import User
from homeassistant.components import websocket_api
from homeassistant.components.http import HomeAssistantView
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import Context, Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.storage import Store
from homeassistant.loader import async_get_integration

from .const import CONF_CONNECTION, CONNECTION_INTERCOM, DOMAIN

if TYPE_CHECKING:
    from .intercom import IntercomCoordinator

_LOGGER = logging.getLogger(__name__)

DATA_PROMPT = f"{DOMAIN}_door_prompt"
SCRIPT = "door_prompt.js"
PANEL_SCRIPT = "door_panel.js"
WINDOW_PAGE = "door.html"  # la ventana sola, para el programa de Windows
WINDOW_SCRIPT = "door_window.js"
ICON = "door_icon.png"
PANEL_PATH = "dahua-portero"
MAX_LOG = 200
MAX_DEVICES = 100
SAVE_DELAY = 2
PAIR_TIME = 600  # segundos que sirve el código para conectar el programa
BEAT = 15  # segundos entre señales de vida al programa


@dataclass(eq=False)
class Screen:
    """Una página abierta. Dos pestañas del mismo navegador son el mismo dispositivo."""

    connection: websocket_api.ActiveConnection
    msg_id: int
    device: str
    label: str
    window: bool = False  # la abrió el programa de Windows
    visible: bool = True
    key: str = field(default_factory=lambda: uuid.uuid4().hex)

    @property
    def user(self) -> User:
        return self.connection.user


@dataclass(eq=False)
class Program:
    """El programa de Windows de un dispositivo, en escucha."""

    device: str
    user: User
    changed: asyncio.Event = field(default_factory=asyncio.Event)
    revoked: bool = False


@dataclass(eq=False)
class Call:
    """Una llamada del portero, desde que tocan hasta que termina."""

    entry: dict[str, Any]  # línea del registro
    ringing: bool = True
    missed: bool = False
    holder: Screen | None = None  # quién atendió desde Home Assistant
    connected: bool = False  # su voz ya está abierta
    hidden: set[str] = field(default_factory=set)  # dispositivos donde la cerraron con la ✕
    started: float = field(default_factory=time.monotonic)
    id: str = field(default_factory=lambda: uuid.uuid4().hex)


@dataclass(eq=False)
class Door:
    """Un portero cargado."""

    entry_id: str
    coordinator: IntercomCoordinator
    call: Call | None = None


class DoorPrompt:
    """Permisos, pantallas abiertas y llamadas de todos los porteros."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.door_prompt", private=True)
        self.users: dict[str, dict[str, bool]] = {}
        self.devices: dict[str, dict[str, Any]] = {}
        self.log: list[dict[str, Any]] = []
        self.doors: dict[str, Door] = {}
        self.screens: dict[str, Screen] = {}
        self.programs: list[Program] = []
        self._codes: dict[str, tuple[str, float]] = {}  # código -> (dispositivo, vence)
        self.version = ""

    async def async_load(self) -> None:
        data = await self._store.async_load() or {}
        self.users = data.get("users", {})
        self.devices = data.get("devices", {})
        self.log = data.get("log", [])
        for item in self.log:
            if item["result"] == "ringing":  # Home Assistant se reinició con esa llamada sonando
                item["result"] = "restarted"

    @callback
    def async_follow(self) -> None:
        """Usuarios que se borran o cambian, y el apagado de Home Assistant."""

        @callback
        def removed(event: Event) -> None:
            self.users.pop(event.data["user_id"], None)
            for key, device in self.devices.items():
                if device["user_id"] == event.data["user_id"]:
                    self._drop_program(key)
            self._save()
            self._send_all()

        @callback
        def refresh(_event: Event) -> None:
            self._send_all()

        self.hass.bus.async_listen(EVENT_USER_REMOVED, removed)
        self.hass.bus.async_listen(EVENT_USER_UPDATED, refresh)
        # Sin esto, el apagado espera 10 segundos a los programas en escucha.
        self.hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, refresh)

    @callback
    def _save(self) -> None:
        self._store.async_delay_save(
            lambda: {"users": self.users, "devices": self.devices, "log": self.log}, SAVE_DELAY
        )

    # Permisos

    def allows(self, user: User, right: str) -> bool:
        """right: "alert" (recibe el aviso) o "door" (abre). Sin elegir, solo administradores."""
        return bool(self.users.get(user.id, {}).get(right, user.is_admin))

    async def async_check_door(self, context: Context | None, right: str = "door") -> User | None:
        """Rechaza a quien no puede abrir o, con "alert", hablar y cortar. Las automatizaciones no llevan usuario: pasan."""
        if context is None or context.user_id is None:
            return None
        user = await self.hass.auth.async_get_user(context.user_id)
        if user is None or not user.is_active or not self.allows(user, right):
            key = "door_not_allowed" if right == "door" else "talk_not_allowed"
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key=key)
        return user

    def _gets(self, screen: Screen | Program) -> bool:
        return self.allows(screen.user, "alert") and bool(self.devices.get(screen.device, {}).get("alert"))

    def _always(self, device: str) -> bool:
        return bool(self.devices.get(device, {}).get("always"))

    def _listening(self, device: str) -> bool:
        return any(program.device == device for program in self.programs)

    # Registro

    def _device_name(self, screen: Screen) -> str:
        return self.devices.get(screen.device, {}).get("name") or screen.label

    def _write(self, door: Door, result: str, **extra: Any) -> dict[str, Any]:
        item = {"at": time.time(), "entry_id": door.entry_id, "door": self._name(door), "result": result,
                "user": None, "device": None, "opened": [], **extra}
        self.log = [item, *self.log][:MAX_LOG]
        self._save()
        return item

    @callback
    def note_open(self, entry_id: str, user: User | None) -> None:
        """Alguien abrió la puerta desde Home Assistant. Sin usuario: una automatización."""
        if (door := self.doors.get(entry_id)) is None:
            return
        who = (user.name if user else None) or ""
        if door.call is not None:
            if who not in door.call.entry["opened"]:
                door.call.entry["opened"].append(who)
            self._save()
        else:
            self._write(door, "opened", user=who)
        self._send_all()

    @callback
    def forget(self, entry_id: str) -> None:
        """Se borró la entrada del portero."""
        self.log = [item for item in self.log if item["entry_id"] != entry_id]
        self._save()
        if not any(
            entry.data.get(CONF_CONNECTION) == CONNECTION_INTERCOM and entry.entry_id != entry_id
            for entry in self.hass.config_entries.async_entries(DOMAIN)
        ):
            self._remove_panel()

    # Porteros y llamadas

    def _name(self, door: Door) -> str:
        camera = door.coordinator.cameras.get("camera")
        device = camera.device_entry if camera else None
        return (device and (device.name_by_user or device.name)) or "Dahua"

    @callback
    def async_attach(self, entry: ConfigEntry, coordinator: IntercomCoordinator) -> Callable[[], None]:
        door = self.doors[entry.entry_id] = Door(entry.entry_id, coordinator)
        for screen in self.screens.values():
            self._meet(screen)
        self._add_panel()
        stops = (
            coordinator.async_listen_rings(lambda: self._ring(door)),
            coordinator.async_listen_calls(lambda state: self._state(door, state)),
        )

        @callback
        def detach() -> None:
            for stop in stops:
                stop()
            if door.call is not None:
                self._finish(door)
            self.doors.pop(entry.entry_id, None)
            self._send_all()

        self._send_all()
        return detach

    @callback
    def _ring(self, door: Door) -> None:
        call = door.call
        if call is None:
            door.call = Call(self._write(door, "ringing"))
        else:  # volvieron a tocar: si alguien está hablando, avisa a los demás sin cortarle
            call.ringing, call.missed = True, False
        door.call.hidden.clear()
        self._send_all()

    @callback
    def _state(self, door: Door, state: str) -> None:
        call = door.call
        if call is None or not call.ringing or state == "ringing":
            return
        call.missed = state == "missed"
        call.ringing = False
        # Con alguien hablando desde acá, el portero igual queda "sin llamada": no es el final.
        if call.holder is None:
            self._finish(door)
        self._send_all()

    @callback
    def _finish(self, door: Door) -> None:
        call, door.call = door.call, None
        if call.entry["result"] == "ringing":
            call.entry["result"] = "missed" if call.missed else "elsewhere"
        self._save()

    def _holder(self, screen: Screen) -> Door | None:
        return next((d for d in self.doors.values() if d.call and d.call.holder is screen), None)

    async def async_action(self, screen: Screen, entry_id: str, action: str) -> None:
        """Un botón de la ventana."""
        door = self.doors.get(entry_id)
        if door is None:
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="door_call_over")
        call = door.call
        if action == "open":
            user = await self.async_check_door(Context(user_id=screen.user.id))
            await door.coordinator.async_open_door()
            self.note_open(entry_id, user)
            return
        mine = call is not None and call.holder is screen
        if call is None or not (mine or (call.ringing and self._gets(screen))):
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="door_call_over")
        if action == "hide":
            call.hidden.add(screen.device)
        elif action == "answer" and not mine:
            if (other := self._holder(screen)) is not None:  # una sola conversación por pantalla
                self._finish(other)
            call.holder, call.ringing, call.connected = screen, False, False
            call.entry.update(result="answered", user=screen.user.name, device=self._device_name(screen))
            self._save()
        elif action == "connected" and mine:
            # Abrir la voz no hace callar al monitor ni a los celulares: hay que cortarles a ellos.
            call.connected = True
            await door.coordinator.async_end_call()
        elif action == "release" and mine:
            self._release(door)
        elif action == "hangup":
            if not mine and call.holder is not None:
                # Volvieron a tocar mientras otro habla: se calla el timbre, sin cortarle a él.
                call.ringing = False
                self._send_all()
                await door.coordinator.async_end_call()
                return
            if not mine:
                call.entry.update(result="declined", user=screen.user.name, device=self._device_name(screen))
            self._finish(door)
            self._send_all()
            await door.coordinator.async_end_call()
            return
        self._send_all()

    @callback
    def _release(self, door: Door) -> None:
        """No pudo abrir el audio: si sigue sonando, los demás todavía pueden atender."""
        call = door.call
        call.holder = None
        call.entry.update(result="ringing", user=None, device=None)
        call.ringing = door.coordinator.call == "ringing"
        if not call.ringing:
            call.missed = door.coordinator.call == "missed"
            self._finish(door)

    # Pantallas

    @callback
    def _meet(self, screen: Screen) -> None:
        """Anota el dispositivo. Uno nuevo entra con el aviso apagado."""
        known = self.devices.get(screen.device)
        if known is None:
            known = self.devices[screen.device] = {"name": "", "alert": False, "sound": True}
            idle = sorted((d["seen"], key) for key, d in self.devices.items() if "seen" in d and not d["alert"])
            for _seen, key in idle[: max(0, len(self.devices) - MAX_DEVICES)]:
                del self.devices[key]
        known.update(label=screen.label, user_id=screen.user.id, seen=time.time())
        self._save()

    @callback
    def async_open_screen(self, screen: Screen) -> Callable[[], None]:
        self.screens[screen.key] = screen
        if self.doors:
            self._meet(screen)

        @callback
        def close() -> None:
            self.screens.pop(screen.key, None)
            if (door := self._holder(screen)) is None:
                return
            if door.call.connected:
                self._finish(door)
            else:
                self._release(door)
            self._send_all()

        return close

    @callback
    def _send_all(self) -> None:
        for screen in list(self.screens.values()):
            self.send(screen)
        for program in self.programs:
            program.changed.set()

    @callback
    def send(self, screen: Screen) -> None:
        """Le manda a una pantalla solo lo que le toca."""
        gets, calls = self._gets(screen), []
        for door in self.doors.values():
            call = door.call
            if call is None:
                continue
            mine = call.holder is screen
            if not mine and not (gets and call.ringing and screen.device not in call.hidden):
                continue
            view, talk = (door.coordinator.cameras.get(key) for key in ("camera", "camera_talk"))
            calls.append({
                "id": call.id,
                "entry_id": door.entry_id,
                "name": self._name(door),
                "state": "talking" if mine else "ringing",
                "age": round(time.monotonic() - call.started, 1),
                "camera": view.entity_id if view else None,
                "picture": view.entity_picture if view else None,
                "talk": talk.entity_id if talk and talk.talks_here() else None,
            })
        device = self.devices.get(screen.device, {})
        screen.connection.send_message(websocket_api.event_message(screen.msg_id, {
            "key": screen.key,
            "alert": gets and bool(self.doors),
            "sound": device.get("sound", True),
            "can_open": self.allows(screen.user, "door"),
            "always": gets and self._always(screen.device),
            "paired": bool(device.get("program")),
            "program": self._always(screen.device) and self._listening(screen.device),
            "calls": calls,
        }))

    # Programa de Windows

    @callback
    def async_see(self, screen: Screen, visible: bool) -> None:
        """La página quedó a la vista o no: si se ve, el aviso lo da ella y no el programa."""
        screen.visible = visible
        self._send_all()

    def program_state(self, program: Program) -> dict[str, Any]:
        """Lo único que sabe el programa: si están tocando, en qué portero y qué página abrir."""
        ringing = self._gets(program) and self._always(program.device) and program.user.is_active
        covered = any(
            s.device == program.device and s.visible and not s.window for s in self.screens.values()
        )
        return {
            "page": f"/{DOMAIN}/{WINDOW_PAGE}?v={self.version}",
            "sound": bool(self.devices.get(program.device, {}).get("sound", True)),
            "calls": [
                {"id": door.call.id, "name": self._name(door), "covered": covered}
                for door in self.doors.values()
                if ringing and door.call and door.call.ringing and program.device not in door.call.hidden
            ],
        }

    @callback
    def async_pair_code(self, screen: Screen) -> str:
        """Código de un solo uso para conectar el programa de esta PC."""
        if not (self._gets(screen) and self._always(screen.device)):
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="door_program_off")
        now = time.monotonic()
        self._codes = {c: item for c, item in self._codes.items() if item[1] > now and item[0] != screen.device}
        code = secrets.token_urlsafe(24)
        self._codes[code] = (screen.device, now + PAIR_TIME)
        return code

    @callback
    def async_pair(self, code: str, pc: str) -> str | None:
        """Cambia el código por la clave del programa. Se guarda solo su huella."""
        device, until = self._codes.pop(code, ("", 0.0))
        if until < time.monotonic() or device not in self.devices:
            return None
        self._drop_program(device)
        key = secrets.token_urlsafe(32)
        self.devices[device]["program"] = {"hash": _print(key), "pc": pc[:60]}
        self._save()
        self._send_all()
        return key

    def program_device(self, key: str) -> str | None:
        mark = _print(key)
        return next(
            (name for name, item in self.devices.items()
             if item.get("program") and secrets.compare_digest(item["program"]["hash"], mark)),
            None,
        )

    @callback
    def _drop_program(self, device: str) -> None:
        """La clave y el código pendiente dejan de servir, y el programa conectado se entera."""
        self._codes = {code: item for code, item in self._codes.items() if item[0] != device}
        self.devices.get(device, {}).pop("program", None)
        for program in self.programs:
            if program.device == device:
                program.revoked = True
                program.changed.set()

    @callback
    def async_unpair(self, device: str) -> None:
        self._drop_program(device)
        self._save()
        self._send_all()

    # Configuración

    async def async_config(self) -> dict[str, Any]:
        users = [
            user for user in await self.hass.auth.async_get_users() if user.is_active and not user.system_generated
        ]
        names = {user.id: user.name or "" for user in users}
        return {
            "users": [
                {"id": user.id, "name": user.name or "", "admin": user.is_admin,
                 "alert": self.allows(user, "alert"), "door": self.allows(user, "door")}
                for user in users
            ],
            "devices": [
                {"id": key, "name": item["name"] or item["label"], "user": names.get(item["user_id"], ""),
                 "alert": item["alert"], "sound": item["sound"], "seen": item["seen"],
                 "windows": "Windows" in item["label"], "always": bool(item.get("always")),
                 "pc": (item.get("program") or {}).get("pc"), "listening": self._listening(key),
                 "online": any(screen.device == key for screen in self.screens.values())}
                for key, item in sorted(
                    self.devices.items(), key=lambda pair: ((pair[1]["name"] or pair[1]["label"]).lower(), pair[0])
                )
            ],
            "log": self.log,
            "doors": [self._name(door) for door in self.doors.values()],
        }

    @callback
    def async_set(self, kind: str, key: str, changes: dict[str, Any]) -> None:
        if kind == "user":
            self.users.setdefault(key, {}).update(
                {name: bool(value) for name, value in changes.items() if name in ("alert", "door")}
            )
        elif (device := self.devices.get(key)) is not None:
            device.update({name: bool(value) for name, value in changes.items() if name in ("alert", "sound", "always")})
            if "name" in changes:
                device["name"] = str(changes["name"]).strip()[:60]
        self._save()
        self._send_all()

    @callback
    def async_forget_device(self, key: str) -> None:
        self._drop_program(key)
        self.devices.pop(key, None)
        self._save()
        self._send_all()

    @callback
    def _add_panel(self) -> None:
        if "frontend" not in self.hass.config.components:
            return
        from homeassistant.components import frontend

        spanish = self.hass.config.language.startswith("es")
        frontend.async_register_built_in_panel(
            self.hass, "custom", "Portero" if spanish else "Door phone", "mdi:doorbell-video",
            frontend_url_path=PANEL_PATH, require_admin=True, update=True,
            config={"_panel_custom": {
                "name": "dahua-door-panel", "embed_iframe": False, "trust_external": False,
                "js_url": f"/{DOMAIN}/{PANEL_SCRIPT}?v={self.version}",
            }},
        )

    @callback
    def _remove_panel(self) -> None:
        if "frontend" in self.hass.config.components:
            from homeassistant.components import frontend

            frontend.async_remove_panel(self.hass, PANEL_PATH, warn_if_unknown=False)


def _print(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def get_prompt(hass: HomeAssistant) -> DoorPrompt:
    return hass.data[DATA_PROMPT]


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/door_screen",
        vol.Required("device"): vol.All(str, vol.Match(r"^[\w-]{16,64}$")),
        vol.Optional("label", default=""): vol.All(str, vol.Length(max=60)),
        vol.Optional("window", default=False): bool,
        vol.Optional("visible", default=True): bool,
    }
)
@callback
def ws_screen(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Una página abierta: recibe las llamadas que le tocan y cada cambio."""
    prompt = get_prompt(hass)
    screen = Screen(connection, msg["id"], msg["device"], msg["label"], msg["window"], msg["visible"])
    connection.subscriptions[msg["id"]] = prompt.async_open_screen(screen)
    connection.send_result(msg["id"])
    prompt._send_all()


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/door_visible",
        vol.Required("key"): str,
        vol.Required("visible"): bool,
    }
)
@callback
def ws_visible(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    prompt = get_prompt(hass)
    if (screen := _screen(prompt, connection, msg)) is not None:
        prompt.async_see(screen, msg["visible"])
        connection.send_result(msg["id"])


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/door_pair", vol.Required("key"): str})
@callback
def ws_pair(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Código para conectar el programa de Windows a esta PC."""
    prompt = get_prompt(hass)
    if (screen := _screen(prompt, connection, msg)) is not None:
        connection.send_result(msg["id"], {"code": prompt.async_pair_code(screen)})


def _screen(
    prompt: DoorPrompt, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> Screen | None:
    """La página que pide, si es de esta misma conexión."""
    screen = prompt.screens.get(msg["key"])
    if screen is None or screen.connection is not connection:
        connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "Unknown screen")
        return None
    return screen


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/door_action",
        vol.Required("key"): str,
        vol.Required("entry_id"): str,
        vol.Required("action"): vol.In(["answer", "connected", "release", "hangup", "open", "hide"]),
    }
)
@websocket_api.async_response
async def ws_action(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Un botón de la ventana."""
    prompt = get_prompt(hass)
    if (screen := _screen(prompt, connection, msg)) is None:
        return
    await prompt.async_action(screen, msg["entry_id"], msg["action"])
    connection.send_result(msg["id"])


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/door_config"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_config(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    connection.send_result(msg["id"], await get_prompt(hass).async_config())


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/door_config_set",
        vol.Required("kind"): vol.In(["user", "device"]),
        vol.Required("target"): str,
        vol.Optional("alert"): bool,
        vol.Optional("door"): bool,
        vol.Optional("sound"): bool,
        vol.Optional("always"): bool,
        vol.Optional("unpair"): bool,
        vol.Optional("name"): str,
        vol.Optional("forget"): bool,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_config_set(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    prompt = get_prompt(hass)
    if msg["kind"] == "device" and msg.get("forget"):
        prompt.async_forget_device(msg["target"])
    elif msg["kind"] == "device" and msg.get("unpair"):
        prompt.async_unpair(msg["target"])
    else:
        changes = {name: msg[name] for name in ("alert", "door", "sound", "always", "name") if name in msg}
        prompt.async_set(msg["kind"], msg["target"], changes)
    connection.send_result(msg["id"], await prompt.async_config())


class PairView(HomeAssistantView):
    """El programa cambia el código de un solo uso por su clave."""

    url = f"/api/{DOMAIN}/door_pair"
    name = f"api:{DOMAIN}:door_pair"
    requires_auth = False

    async def post(self, request: web.Request) -> web.Response:
        try:
            data = await request.json()
            code, pc = str(data["code"]), str(data.get("pc") or "")
        except (ValueError, KeyError, TypeError):
            return self.json_message("Invalid request", HTTPStatus.BAD_REQUEST)
        if (key := get_prompt(request.app["hass"]).async_pair(code, pc)) is None:
            return self.json_message("Code expired", HTTPStatus.GONE)
        return self.json({"key": key})


class WatchView(HomeAssistantView):
    """El programa queda en escucha: una línea JSON por cada cambio y una vacía cada tanto.

    La clave va en un encabezado propio. Una que ya no sirve se contesta con 410 y no con 401:
    Home Assistant podría bloquear la dirección de esa PC.
    """

    url = f"/api/{DOMAIN}/door_watch"
    name = f"api:{DOMAIN}:door_watch"
    requires_auth = False

    async def get(self, request: web.Request) -> web.StreamResponse:
        hass: HomeAssistant = request.app["hass"]
        prompt = get_prompt(hass)
        device = prompt.program_device(request.headers.get("X-Door-Key", ""))
        user = await hass.auth.async_get_user(prompt.devices[device]["user_id"]) if device else None
        if device is None or user is None:
            return self.json_message("Not paired", HTTPStatus.GONE)
        program = Program(device, user)
        response = web.StreamResponse(
            headers={"Content-Type": "application/x-ndjson", "Cache-Control": "no-store", "X-Accel-Buffering": "no"}
        )
        await response.prepare(request)
        prompt.programs.append(program)
        prompt._send_all()
        try:
            while not program.revoked and not hass.is_stopping:
                program.changed.clear()
                await response.write(json.dumps(prompt.program_state(program)).encode() + b"\n")
                while not program.changed.is_set():
                    try:
                        async with asyncio.timeout(BEAT):
                            await program.changed.wait()
                    except TimeoutError:
                        await response.write(b"\n")
        except (ConnectionError, TimeoutError):
            pass
        finally:
            prompt.programs.remove(program)
            prompt._send_all()
        return response

    async def delete(self, request: web.Request) -> web.Response:
        """Quitaron el programa de la PC."""
        prompt = get_prompt(request.app["hass"])
        if device := prompt.program_device(request.headers.get("X-Door-Key", "")):
            prompt.async_unpair(device)
        return self.json({})


async def async_setup_door_prompt(hass: HomeAssistant) -> None:
    """Se llama una vez, al cargar la integración."""
    prompt = hass.data[DATA_PROMPT] = DoorPrompt(hass)
    await prompt.async_load()
    prompt.async_follow()
    for command in (ws_screen, ws_visible, ws_pair, ws_action, ws_config, ws_config_set):
        websocket_api.async_register_command(hass, command)
    if "http" in hass.config.components:
        hass.http.register_view(PairView())
        hass.http.register_view(WatchView())
    if "frontend" not in hass.config.components:
        return
    from homeassistant.components.frontend import add_extra_js_url
    from homeassistant.components.http import StaticPathConfig

    here = Path(__file__).parent
    await hass.http.async_register_static_paths([
        StaticPathConfig(f"/{DOMAIN}/{SCRIPT}", str(here / SCRIPT), True),
        StaticPathConfig(f"/{DOMAIN}/{PANEL_SCRIPT}", str(here / PANEL_SCRIPT), True),
        StaticPathConfig(f"/{DOMAIN}/{WINDOW_SCRIPT}", str(here / WINDOW_SCRIPT), True),
        StaticPathConfig(f"/{DOMAIN}/{WINDOW_PAGE}", str(here / WINDOW_PAGE), False),
        StaticPathConfig(f"/{DOMAIN}/{ICON}", str(here / "brand" / "icon.png"), True),
    ])
    prompt.version = str((await async_get_integration(hass, DOMAIN)).version)
    add_extra_js_url(hass, f"/{DOMAIN}/{SCRIPT}?v={prompt.version}")
