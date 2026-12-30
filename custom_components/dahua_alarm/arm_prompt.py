"""Cartel "¿Activar igual?" en pantalla, sin automatizaciones ni componentes extra.

Copyright Guillermo Scarantino. Licencia Apache 2.0.

Cuando la central rechaza un armado hecho por una persona, el panel dispara el evento
dahua_alarm_arm_rejected. Acá se lo pasa a las pantallas abiertas de esa misma persona,
donde arm_prompt.js muestra el cartel. "Sí" y "No" llaman a los servicios confirm_arm y
cancel_arm, que controlan el plazo. Si nadie contesta, arma el panel (no la pantalla).
"""

from __future__ import annotations

import logging
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect, async_dispatcher_send
from homeassistant.loader import async_get_integration

from .const import CONFIRM_WINDOW, DOMAIN, EVENT_ARM_REJECTED

_LOGGER = logging.getLogger(__name__)

SCRIPT = "arm_prompt.js"
SCRIPT_URL = f"/{DOMAIN}/{SCRIPT}"
SIGNAL_CLOSED = f"{DOMAIN}_arm_prompt_closed"
# Rechazos sin contestar: entity_id -> (datos del evento, vence en time.monotonic()).
DATA_OPEN = f"{DOMAIN}_arm_prompts"


@callback
def async_close(hass: HomeAssistant, entity_id: str) -> None:
    """El rechazo de esa área ya no espera respuesta: se cierra en todas las pantallas."""
    hass.data.get(DATA_OPEN, {}).pop(entity_id, None)
    async_dispatcher_send(hass, SIGNAL_CLOSED, entity_id)


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/arm_prompts"})
@callback
def ws_arm_prompts(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Avisa a esta pantalla los armados rechazados de su usuario."""

    @callback
    def ask(data: Mapping[str, Any], expires_in: float) -> None:
        if data.get("user_id") == connection.user.id:
            info = {key: data.get(key) for key in ("entity_id", "area", "reasons", "arms_unanswered")}
            connection.send_message(
                websocket_api.event_message(msg["id"], {"action": "ask", **info, "expires_in": round(expires_in)})
            )

    @callback
    def rejected(event: Event) -> None:
        ask(event.data, event.data.get("expires_in") or CONFIRM_WINDOW)

    @callback
    def closed(entity_id: str) -> None:
        connection.send_message(
            websocket_api.event_message(msg["id"], {"action": "close", "entity_id": entity_id})
        )

    stops = (
        hass.bus.async_listen(EVENT_ARM_REJECTED, rejected),
        async_dispatcher_connect(hass, SIGNAL_CLOSED, closed),
    )

    @callback
    def stop() -> None:
        for item in stops:
            item()

    connection.subscriptions[msg["id"]] = stop
    connection.send_result(msg["id"])
    # Si la página se recargó o se reconectó con una pregunta sin contestar, se vuelve a mostrar.
    for data, end in list(hass.data.get(DATA_OPEN, {}).values()):
        if (left := end - time.monotonic()) >= 1:
            ask(data, left)


async def async_register(hass: HomeAssistant) -> None:
    """Se llama una vez, al cargar la integración."""
    pending: dict[str, tuple[Mapping[str, Any], float]] = hass.data.setdefault(DATA_OPEN, {})

    @callback
    def remember(event: Event) -> None:
        if entity_id := event.data.get("entity_id"):
            pending[entity_id] = (event.data, time.monotonic() + (event.data.get("expires_in") or CONFIRM_WINDOW))

    hass.bus.async_listen(EVENT_ARM_REJECTED, remember)
    websocket_api.async_register_command(hass, ws_arm_prompts)
    if "frontend" not in hass.config.components:
        _LOGGER.debug("Home Assistant sin pantallas: no se carga el cartel")
        return
    from homeassistant.components.frontend import add_extra_js_url
    from homeassistant.components.http import StaticPathConfig

    path = str(Path(__file__).parent / SCRIPT)
    await hass.http.async_register_static_paths([StaticPathConfig(SCRIPT_URL, path, True)])
    # La versión en la dirección obliga al navegador a bajar el archivo nuevo al actualizar.
    version = (await async_get_integration(hass, DOMAIN)).version
    add_extra_js_url(hass, f"{SCRIPT_URL}?v={version}")
