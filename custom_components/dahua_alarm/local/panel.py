"""Panel de alarma por área en una central local: estado, armar y desarmar.

Copyright Guillermo Scarantino. Licencia Apache 2.0.

Es el mismo panel que por DoLynk (código de HA, "¿Activar igual?", armado forzado y
avisos de rechazo); solo cambia por dónde sale la orden: AlarmRegion.setArmMode.

La orden lleva, además del modo y las áreas, la clave del usuario de la central en
base64 y quién la pide (aparece en los eventos de la central). Sin la clave la central
contesta -267976701. Probado en ARC3800H y ARC3000H: el área cambia en unos 0,25 s.

Las órdenes salen de a una y cada una espera a que el área cambie: con varias a la vez la
central contesta que sí a todas, pero alguna área puede quedar como estaba. Armar se manda
una sola vez: si se pierde la respuesta, se mira en qué modo quedó el área. Desarmar se
repite una vez si la central lo aceptó y no lo aplicó.

Sin un código propio en las opciones de la entrada, el panel es de solo lectura.
"""

from __future__ import annotations

import asyncio
import base64
import logging
from typing import Any

from homeassistant.components.alarm_control_panel import AlarmControlPanelState
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from ..alarm_control_panel import CONFIRM_TIMEOUT, NO_REASON_TEXT, DahuaAreaPanel
from ..const import CONF_CODE, CONF_LOCAL_PASSWORD, DOMAIN
from ..texts import shown
from .coordinator import LocalCoordinator
from .dhip import LocalError
from .entities import _hub_device, _hub_id

_LOGGER = logging.getLogger(__name__)

# Modos que usa el panel (los de DoLynk) -> modos de la central, y al revés.
ARM_STATES = {
    "D": AlarmControlPanelState.DISARMED,
    "T": AlarmControlPanelState.ARMED_AWAY,
    "p1": AlarmControlPanelState.ARMED_HOME,
    "p2": AlarmControlPanelState.ARMED_NIGHT,
}
OPERATOR_BYTES = 31  # largo máximo del nombre de quien arma
DEFAULT_OPERATOR = "Home Assistant"
# Con algo abierto la central puede contestar este error en lugar de armResult.
NOT_ALLOWED = "operation not allowed"
# Modo pedido -> nombre en ArmProfiles (en qué modos cuenta cada zona).
PROFILES = {"T": "Outdoor", "p1": "AtHome"}
SETTLE_TIMEOUT = 2.5  # segundos que una orden espera su cambio antes de dejar pasar a la siguiente


def arm_params(password: str, mode: str, area: int, force: bool, operator: str) -> dict[str, Any]:
    """Datos de AlarmRegion.setArmMode. `area` es el índice de la tabla (0 = área 1)."""
    name = operator.strip().encode()[:OPERATOR_BYTES].decode(errors="ignore").strip()
    options = {
        "profile": "Force" if force and mode != "D" else "Auto",
        "triggerMode": "Remote",
        "id": 0,
        "name": name or DEFAULT_OPERATOR,
        "clientAddress": "",
    }
    return {
        "pwd": base64.b64encode(password.encode()).decode(),
        "mode": mode,
        "areas": [area + 1],
        "detail": {"armOptions": options},
    }


def reject_reasons(reply: dict[str, Any]) -> list[str]:
    """Motivos por los que la central no armó (vacío = aceptó la orden)."""
    params = reply.get("params")
    if not isinstance(params, dict) or not params.get("armResult"):
        return []
    reasons: list[str] = []

    def add(*parts: Any) -> None:
        text = ": ".join(str(p).strip() for p in parts if str(p or "").strip())
        if text and text not in reasons:
            reasons.append(text)

    for area in params.get("detail") or []:
        if not isinstance(area, dict):
            continue
        zones = [z for z in area.get("ZoneAbnormal") or [] if isinstance(z, dict)]
        for zone in zones:
            add(zone.get("Name"), zone.get("Reason"))
        if not zones:
            for source in area.get("AlarmSource") or []:
                add(source)
    for fault in params.get("DeviceFault") or []:
        if isinstance(fault, dict):
            add(fault.get("Name"), fault.get("Reason"))
    return reasons or [f"código {params['armResult']}"]


def live_reasons(coordinator: LocalCoordinator, area: int, mode: str) -> list[str]:
    """Lo que hoy impediría armar el área, según la lectura en vivo."""
    hub, data = coordinator.hub, coordinator.data
    if hub is None or data is None:
        return []
    reasons: list[str] = []
    for zone in hub.zones.values():
        status = data.statuses.get(zone.status_key)
        row = hub.zone_rows.get(zone.index) or {}
        profiles = row.get("ArmProfiles")
        if area not in zone.areas or not status or row.get("Enable") is False:
            continue
        if mode in PROFILES and isinstance(profiles, list) and PROFILES[mode] not in profiles:
            continue
        if (hub.devices.get(zone.address) or (0, {}))[1].get("BypassMode") == "Bypass":
            continue
        if zone.is_external:
            if status.get("ExternalAlarm") in (1, True, "on"):
                reasons.append(f"{zone.name}: Open")
            continue
        if zone.has_door and status.get("DoorState") == "on":
            reasons.append(f"{zone.name}: Open")
        if status.get("Tamper") == "on":
            reasons.append(f"{zone.name}: Tamper")
        if "Online" in status and status["Online"] != 2:
            reasons.append(f"{zone.name}: Offline")
    return list(dict.fromkeys(reasons))


class LocalAreaPanel(DahuaAreaPanel):
    """Panel de un área por la conexión local."""

    coordinator: LocalCoordinator
    _settle = 0.0  # la central muestra el modo real en el momento
    _unrecorded_attributes = frozenset({"blockers_away", "blockers_home"})

    def __init__(self, coordinator: LocalCoordinator, entry: ConfigEntry, index: int, name: str) -> None:
        CoordinatorEntity.__init__(self, coordinator)
        self.index = index
        self._device_id = _hub_id(coordinator)
        self._area_id = index + 1
        self._attr_unique_id = f"{self._device_id}_area{index}"
        self._attr_name = name
        self._attr_device_info = _hub_device(coordinator)
        # Sin código propio no se arma ni desarma: la clave de la central no se usa.
        code = entry.options.get(CONF_CODE)
        self._init_access(entry, entry.data.get(CONF_LOCAL_PASSWORD) if code else None)

    @property
    def _mode(self) -> str | None:
        data = self.coordinator.data
        return None if data is None else data.arm_modes.get(self.index)

    def _hub_modes(self) -> dict[int, str]:
        return self.coordinator.data.arm_modes if self.coordinator.data is not None else {}

    @property
    def _area_key(self) -> Any:
        return self.index

    @property
    def alarm_state(self) -> AlarmControlPanelState | None:
        if self._mode == "D" and self.coordinator.emergencies.active(self._area_key):
            return AlarmControlPanelState.TRIGGERED
        if self._mode not in (None, "D") and self.index in self.coordinator.triggered_areas:
            return AlarmControlPanelState.TRIGGERED
        return ARM_STATES.get(self._mode or "")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """El modo de la central y lo que hoy impediría armar en cada modo (para la tarjeta)."""

        def blockers(mode: str) -> list[str]:
            return [shown(self.hass, reason) for reason in live_reasons(self.coordinator, self.index, mode)]

        return {"modo_central": self._mode, "blockers_away": blockers("T"), "blockers_home": blockers("p1")}

    async def _async_operator(self) -> str:
        """Nombre de quien pide el cambio, para los registros de la central."""
        context = getattr(self, "_context", None)
        user = await self.hass.auth.async_get_user(context.user_id) if context and context.user_id else None
        return (user.name if user else None) or DEFAULT_OPERATOR

    async def _async_send_mode(self, mode: str, force: bool) -> list[str]:
        seq = self._request_seq
        params = arm_params(self._hub_password, mode, self.index, force, await self._async_operator())
        client = self.coordinator.client
        try:
            async with self.coordinator.arm_lock:
                if mode != "D" and seq != self._request_seq:
                    return []  # mientras esperaba su turno llegó otro pedido (por ejemplo, desarmar)
                client = self.coordinator.client
                reasons = await self._async_order(client, params, mode, force)
        except (LocalError, OSError, TimeoutError) as err:
            if mode != "D" and not force and (reasons := self._refused(err, mode)):
                return reasons  # rechazo por algo abierto: se pregunta "¿Activar igual?"
            # Con un código de error la central rechazó la orden. Sin código, se perdió
            # la respuesta: pudo haberla aplicado, así que se mira cómo quedó.
            if getattr(err, "code", None) is None and client is not None and await self._async_wait_mode(mode):
                return []
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="arm_failed",
                translation_placeholders={"error": shown(self.hass, str(err) or "sin respuesta de la central")},
            ) from err
        if not reasons or force:
            await self._async_wait_mode(mode)
        return reasons

    async def _async_order(self, client: Any, params: dict[str, Any], mode: str, force: bool) -> list[str]:
        """Manda la orden y espera a que se aplique, para no superponerla con la siguiente."""
        for attempt in range(2 if mode == "D" else 1):
            if client is None:
                raise LocalError("sin conexión con la central")
            if attempt:
                _LOGGER.warning("Área %s: la central aceptó desarmar y no lo aplicó; se repite", self._area_id)
            reasons = reject_reasons(await client.async_call("AlarmRegion.setArmMode", params))
            if (reasons and not force) or await self._async_wait_mode(mode, SETTLE_TIMEOUT):
                break
        return reasons

    def _refused(self, err: Exception, mode: str) -> list[str]:
        """Motivos si el error es un armado no permitido (vacío = es otra falla)."""
        reply = getattr(err, "reply", None) or {}
        params = reply.get("params")
        told = isinstance(params, dict) and bool(params.get("armResult"))
        if not told and NOT_ALLOWED not in str(err).lower():
            return []
        _LOGGER.debug("Armado no permitido por la central: %s", reply)
        reasons = reject_reasons(reply) if told else []
        if told and (params.get("detail") or params.get("DeviceFault")):
            return reasons
        return live_reasons(self.coordinator, self.index, mode) or reasons or [NO_REASON_TEXT]

    async def _async_wait_mode(self, mode: str, timeout: float = CONFIRM_TIMEOUT) -> bool:
        """Espera a que la lectura en vivo muestre el modo pedido."""
        loop = asyncio.get_running_loop()
        end = loop.time() + timeout
        while self._mode != mode:
            if loop.time() > end:
                return False
            await asyncio.sleep(0.1)
        return True

    async def _async_quick_mode_check(self) -> None:
        """La lectura en vivo ya trae el modo: no hace falta otra consulta."""

    async def _async_refresh_mode(self, mode: str) -> None:
        """Ídem."""


async def async_setup_panels(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: LocalCoordinator = entry.runtime_data
    async_add_entities(
        LocalAreaPanel(coordinator, entry, index, name) for index, name in coordinator.hub.areas.items()
    )
