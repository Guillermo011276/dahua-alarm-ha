"""Avisos de Reparaciones de la integración: firmware nuevo.

Copyright Guillermo Scarantino. Licencia Apache 2.0.
"""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.components.repairs import RepairsFlow
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers.selector import SelectOptionDict, SelectSelector, SelectSelectorConfig, SelectSelectorMode

from .firmware import async_get_manager

CONF_DEVICES = "devices"


class FirmwareFlow(RepairsFlow):
    """Informa las versiones nuevas y deja ignorar varias juntas. Acá no se instala nada."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        return await self.async_step_choose()  # HA llama al primer paso con el id del aviso

    async def async_step_choose(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        manager = async_get_manager(self.hass)
        await manager.async_load()
        errors: dict[str, str] = {}
        if user_input is not None:
            if chosen := user_input.get(CONF_DEVICES):
                await manager.async_ignore(chosen)
                if left := len(manager.pending()):
                    # Sin "create_entry": eso borraría el aviso, y todavía quedan equipos.
                    return self.async_abort(reason="some_left", description_placeholders={"count": str(left)})
                return self.async_create_entry(data={})
            errors[CONF_DEVICES] = "choose_one"
        pending = manager.pending()
        if not pending:
            return self.async_create_entry(data={})
        options = [
            SelectOptionDict(value=key, label=f"{item['name']} ({item['model']})") for key, item in pending.items()
        ]
        return self.async_show_form(
            step_id="choose",
            data_schema=vol.Schema({
                vol.Optional(CONF_DEVICES, default=[] if errors else list(pending)): SelectSelector(
                    SelectSelectorConfig(options=options, multiple=True, mode=SelectSelectorMode.LIST)
                )
            }),
            errors=errors,
            description_placeholders={"details": manager.details()},
        )


async def async_create_fix_flow(
    hass: HomeAssistant, issue_id: str, data: dict[str, Any] | None
) -> RepairsFlow:
    return FirmwareFlow()
