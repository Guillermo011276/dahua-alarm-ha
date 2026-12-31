"""Tarjeta de la alarma con teclado propio: comandos para la pantalla y registro del archivo.

Copyright Guillermo Scarantino. Licencia Apache 2.0.

alarm_card.js muestra la tarjeta. Las reglas (código, errores y bloqueo) están en el panel y
en lockout.py; acá solo se traduce el pedido de la pantalla y se le cuenta cómo salió.
"""

from __future__ import annotations

import asyncio
import logging
import math
from pathlib import Path
from typing import TYPE_CHECKING, Any

import voluptuous as vol

from homeassistant.auth.permissions.const import POLICY_CONTROL, POLICY_READ
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError, Unauthorized
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.loader import async_get_integration

from .const import ARM_MODE_AWAY, ARM_MODE_DISARMED, ARM_MODE_HOME, DOMAIN
from .lockout import SIGNAL_LOCKOUT, get_lockout

if TYPE_CHECKING:
    from .alarm_control_panel import DahuaAreaPanel

_LOGGER = logging.getLogger(__name__)

SCRIPT = "alarm_card.js"
SCRIPT_URL = f"/{DOMAIN}/{SCRIPT}"
DATA_PANELS = f"{DOMAIN}_panels"  # entity_id -> panel del área
MODES = {"away": ARM_MODE_AWAY, "home": ARM_MODE_HOME, "disarm": ARM_MODE_DISARMED}


def _panels(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any], policy: str
) -> list[DahuaAreaPanel]:
    """Paneles pedidos, si el usuario tiene permiso sobre todos."""
    known = hass.data.get(DATA_PANELS, {})
    for entity_id in msg["entity_ids"]:
        if not connection.user.permissions.check_entity(entity_id, policy):
            raise Unauthorized(entity_id=entity_id)
    return [known[entity_id] for entity_id in msg["entity_ids"] if entity_id in known]


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/keypad", vol.Required("entity_ids"): cv.entity_ids}
)
@callback
def ws_keypad(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Le cuenta a la pantalla cómo está el teclado para su usuario, y cada cambio."""
    _panels(hass, connection, msg, POLICY_READ)
    lockout, user = get_lockout(hass), connection.user.id

    @callback
    def send() -> None:
        # En cada aviso se buscan de nuevo: al arrancar pueden no estar todos.
        entries = {panel.entry_id for panel in _panels(hass, connection, msg, POLICY_READ)}
        left = [lockout.left(entry, user) for entry in entries]
        locked = [item for item in left if item != 0]
        connection.send_message(
            websocket_api.event_message(
                msg["id"],
                {
                    "locked": bool(locked),
                    "full": None in left,
                    "seconds": math.ceil(max((item for item in locked if item is not None), default=0)),
                    "attempts": min((lockout.attempts(entry, user) for entry in entries), default=0),
                    # Con dos centrales puede estar bloqueada una sola: la otra pide el código para armar.
                    "arm_free": bool(locked) and len(locked) == len(left),
                },
            )
        )

    connection.subscriptions[msg["id"]] = async_dispatcher_connect(hass, SIGNAL_LOCKOUT, send)
    connection.send_result(msg["id"])
    send()


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/alarm_set",
        vol.Required("entity_ids"): cv.entity_ids,
        vol.Required("mode"): vol.In(list(MODES)),
        vol.Optional("code", default=""): str,
    }
)
@websocket_api.async_response
async def ws_alarm_set(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Arma o desarma varias áreas con un solo código.

    Primero valida todas, sin mover ninguna, y contesta enseguida (el teclado muestra el error
    en el momento). Después manda las órdenes y avisa cómo quedó cada área.
    """
    panels = _panels(hass, connection, msg, POLICY_CONTROL)
    if not panels:
        connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "No alarm areas")
        return
    context, mode = connection.context(msg), MODES[msg["mode"]]
    results: dict[str, dict[str, Any]] = {}
    ready: list[DahuaAreaPanel] = []
    error: ServiceValidationError | None = None
    for panel in panels:
        try:
            panel.authorize(mode, msg["code"], context)
        except ServiceValidationError as err:
            if err.translation_key == "locked_change":  # solo esa área: las demás se arman
                results[panel.entity_id] = {"ok": False, "error": err.translation_key}
            else:
                error = error or err
        else:
            ready.append(panel)
    if error is not None:
        connection.send_error(msg["id"], error.translation_key or "invalid_code", str(error))
        return
    connection.subscriptions[msg["id"]] = lambda: None
    connection.send_result(msg["id"])

    async def order(panel: DahuaAreaPanel) -> None:
        if mode != ARM_MODE_DISARMED and panel.is_in_mode(mode):
            results[panel.entity_id] = {"ok": True}
            return
        panel.async_set_context(context)
        try:
            await panel.async_order(mode, msg["code"])
        except HomeAssistantError as err:
            detail = (err.translation_placeholders or {}).get("error") or str(err)
            # Si quedó esperando respuesta, el cartel "¿Activar igual?" ya muestra el motivo.
            results[panel.entity_id] = {"ok": False, "error": detail, "asked": panel.is_asking}
        except Exception:
            _LOGGER.exception("No se pudo cambiar el modo de %s", panel.entity_id)
            results[panel.entity_id] = {"ok": False, "error": ""}
        else:
            results[panel.entity_id] = {"ok": True}

    await asyncio.gather(*(order(panel) for panel in ready))
    connection.send_message(websocket_api.event_message(msg["id"], {"results": results}))


async def async_register(hass: HomeAssistant) -> None:
    """Se llama una vez, al cargar la integración."""
    websocket_api.async_register_command(hass, ws_keypad)
    websocket_api.async_register_command(hass, ws_alarm_set)
    if "frontend" not in hass.config.components:
        return
    from homeassistant.components.frontend import add_extra_js_url
    from homeassistant.components.http import StaticPathConfig

    path = str(Path(__file__).parent / SCRIPT)
    await hass.http.async_register_static_paths([StaticPathConfig(SCRIPT_URL, path, True)])
    version = (await async_get_integration(hass, DOMAIN)).version
    add_extra_js_url(hass, f"{SCRIPT_URL}?v={version}")
