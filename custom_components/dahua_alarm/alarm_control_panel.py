"""Panel de alarma por área: estado, y armar/desarmar si hay clave configurada."""

from __future__ import annotations

from typing import Any

import asyncio
from collections.abc import Callable
import logging
import math
import time

import voluptuous as vol

from homeassistant.components.alarm_control_panel import (
    AlarmControlPanelEntity,
    AlarmControlPanelEntityFeature,
    AlarmControlPanelState,
    CodeFormat,
)
from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Context, HomeAssistant, SupportsResponse, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_platform
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .alarm_card import DATA_PANELS
from .api import DolynkError
from .arm_prompt import async_close as async_close_prompt
from .const import (
    ARM_MODE_AWAY,
    ARM_MODE_DISARMED,
    ARM_MODE_HOME,
    CONF_ARM_UNANSWERED,
    CONF_CODE,
    CONF_FORCE_ARM,
    CONF_FORCE_ARM_AUTOMATION,
    CONF_HUB_PASSWORD,
    CONFIRM_WINDOW,
    DEFAULT_ARM_UNANSWERED,
    DEFAULT_FORCE_ARM_AUTOMATION,
    DOMAIN,
    EVENT_ARM_REJECTED,
    SERVICE_ARM_WITH_CONFIRMATION,
    SERVICE_CANCEL_ARM,
    SERVICE_CONFIRM_ARM,
)
from .coordinator import DahuaAlarmCoordinator
from .entity import hub_device_info
from .lockout import get_lockout
from .texts import shown

_LOGGER = logging.getLogger(__name__)

MODE_TO_STATE = {
    ARM_MODE_AWAY: AlarmControlPanelState.ARMED_AWAY,
    ARM_MODE_HOME: AlarmControlPanelState.ARMED_HOME,
    ARM_MODE_DISARMED: AlarmControlPanelState.DISARMED,
}

# Texto cuando la central no cambia de modo y no informa el motivo.
NO_REASON_TEXT = "la central no confirmó el cambio y no informó el motivo"

OWN_ORDER = 60.0  # segundos en que un desarmado se toma como el que pidió Home Assistant

CONFIRM_TIMEOUT = 8.0  # segundos que se espera a que el área cambie de modo

# Modos que acepta el servicio de armado con confirmación.
SERVICE_MODES = {"away": ARM_MODE_AWAY, "home": ARM_MODE_HOME}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    from .const import CONF_CONNECTION, CONNECTION_LOCAL

    # Servicio por entidad: arma sin fallar y devuelve los motivos del rechazo,
    # para que el dashboard pregunte "¿Activar igual?".
    platform = entity_platform.async_get_current_platform()
    platform.async_register_entity_service(
        SERVICE_ARM_WITH_CONFIRMATION,
        {
            vol.Required("mode"): vol.In(list(SERVICE_MODES)),
            vol.Optional("code", default=""): cv.string,
            vol.Optional("force", default=False): cv.boolean,
        },
        "async_arm_with_confirmation",
        supports_response=SupportsResponse.ONLY,
    )
    # "¿Activar igual?" desde el celular o un popup, sin volver a pedir el código,
    # solo durante CONFIRM_WINDOW segundos después de un rechazo con código.
    platform.async_register_entity_service(
        SERVICE_CONFIRM_ARM, {}, "async_confirm_arm"
    )
    platform.async_register_entity_service(SERVICE_CANCEL_ARM, {}, "async_cancel_arm")

    if entry.data.get(CONF_CONNECTION) == CONNECTION_LOCAL:
        from .local.panel import async_setup_panels

        await async_setup_panels(hass, entry, async_add_entities)
        return
    coordinator: DahuaAlarmCoordinator = entry.runtime_data
    entities = [
        DahuaAreaPanel(coordinator, entry, device_id, area_id)
        for device_id, hub in coordinator.hubs.items()
        for area_id in sorted(hub.areas)
    ]
    async_add_entities(entities)
    _async_remove_stale_areas(hass, entry, coordinator)


def _async_remove_stale_areas(
    hass: HomeAssistant, entry: ConfigEntry, coordinator: DahuaAlarmCoordinator
) -> None:
    """Borra las entidades de áreas que la central ya no informa.

    Solo toca centrales que respondieron con al menos un área, para no borrar
    nada si DoLynk no contestó.
    """
    valid = {
        f"{device_id}_area_{area_id}"
        for device_id, hub in coordinator.hubs.items()
        for area_id in hub.areas
    }
    checked = [device_id for device_id, hub in coordinator.hubs.items() if hub.areas]
    registry = er.async_get(hass)
    for reg_entry in er.async_entries_for_config_entry(registry, entry.entry_id):
        if reg_entry.domain != "alarm_control_panel" or reg_entry.unique_id in valid:
            continue
        if any(reg_entry.unique_id.startswith(f"{d}_area_") for d in checked):
            _LOGGER.info("Se borra %s: el área ya no existe en la central", reg_entry.entity_id)
            registry.async_remove(reg_entry.entity_id)


class DahuaAreaPanel(CoordinatorEntity[DahuaAlarmCoordinator], AlarmControlPanelEntity):
    """Estado de armado de un área; arma y desarma si hay clave de la central."""

    _attr_has_entity_name = True
    # DoLynk puede mostrar por un rato el modo anterior: un "desarmada" recién armada desde
    # Home Assistant no cuenta como desarmado de afuera hasta que pase este tiempo.
    _settle = 60.0

    def __init__(
        self,
        coordinator: DahuaAlarmCoordinator,
        entry: ConfigEntry,
        device_id: str,
        area_id: int,
    ) -> None:
        super().__init__(coordinator)
        self._device_id = device_id
        self._area_id = area_id
        self._attr_unique_id = f"{device_id}_area_{area_id}"
        self._attr_name = coordinator.hubs[device_id].areas.get(area_id) or f"Área {area_id}"
        self._attr_device_info = hub_device_info(coordinator, device_id)
        self._init_access(entry, entry.options.get(CONF_HUB_PASSWORD))

    def _init_access(self, entry: ConfigEntry, hub_password: str | None) -> None:
        """Claves y opciones de armado (también las usa el panel de la conexión local)."""
        self.entry_id = entry.entry_id
        # Para reconocer un desarmado hecho desde afuera (libera el teclado bloqueado).
        self._seen_armed = False
        self._own_arm = self._own_disarm = float("-inf")
        self._hub_password: str = hub_password or ""
        self._code: str = entry.options.get(CONF_CODE) or ""
        self._force: bool = bool(entry.options.get(CONF_FORCE_ARM, False))
        self._force_automation: bool = bool(
            entry.options.get(CONF_FORCE_ARM_AUTOMATION, DEFAULT_FORCE_ARM_AUTOMATION)
        )
        self._arm_unanswered: bool = bool(entry.options.get(CONF_ARM_UNANSWERED, DEFAULT_ARM_UNANSWERED))
        # Rechazo pendiente de confirmar: (modo, vence en time.monotonic()).
        self._pending: tuple[str, float] | None = None
        self._pending_timer: Callable[[], None] | None = None
        self._armed_areas: set[int] = set()  # áreas armadas vistas durante el rechazo
        # Cada pedido de cambio tiene un número: si llega uno nuevo (p. ej. desarmar),
        # el resultado del anterior ya no avisa ni deja un "¿Activar igual?" pendiente.
        self._request_seq = 0

        if self._hub_password:
            # "Bypass personalizado" = armar total aunque la central avise
            # (zonas abiertas, tamper, batería): es el "Activar igual" del panel
            # estándar de HA, y también pide el código.
            self._attr_supported_features = (
                AlarmControlPanelEntityFeature.ARM_AWAY
                | AlarmControlPanelEntityFeature.ARM_HOME
                | AlarmControlPanelEntityFeature.ARM_CUSTOM_BYPASS
            )
            # El código se pide para armar y para desarmar.
            self._attr_code_arm_required = True
            self._attr_code_format = (
                CodeFormat.NUMBER if self._code.isdigit() else CodeFormat.TEXT
            )
        else:
            # Sin clave de la central: solo lectura.
            self._attr_supported_features = AlarmControlPanelEntityFeature(0)
            self._attr_code_arm_required = False
            self._attr_code_format = None

    @property
    def _mode(self) -> str | None:
        state = (self.coordinator.data or {}).get(self._device_id)
        if state is None:
            return None
        return state.arm_modes.get(self._area_id)

    @property
    def available(self) -> bool:
        return super().available and self._mode is not None

    @property
    def _area_key(self) -> Any:
        """Identificador del área en coordinator.emergencies."""
        return (self._device_id, self._area_id)

    @property
    def alarm_state(self) -> AlarmControlPanelState | None:
        if self._mode == ARM_MODE_DISARMED and self.coordinator.emergencies.active(self._area_key):
            return AlarmControlPanelState.TRIGGERED
        if self._mode != ARM_MODE_DISARMED and self.coordinator.is_area_triggered(
            self._device_id, self._area_id
        ):
            return AlarmControlPanelState.TRIGGERED
        return MODE_TO_STATE.get(self._mode or "")

    @property
    def extra_state_attributes(self) -> dict[str, str | int | None]:
        return {"area_id": self._area_id, "dolynk_mode": self._mode}

    async def async_alarm_disarm(self, code: str | None = None) -> None:
        await self._async_set_mode(ARM_MODE_DISARMED, code)

    async def async_alarm_arm_home(self, code: str | None = None) -> None:
        await self._async_set_mode(ARM_MODE_HOME, code)

    async def async_alarm_arm_away(self, code: str | None = None) -> None:
        await self._async_set_mode(ARM_MODE_AWAY, code)

    async def async_alarm_arm_custom_bypass(self, code: str | None = None) -> None:
        """Activar igual: arma total forzando aunque la central avise."""
        await self._async_set_mode(ARM_MODE_AWAY, code, force=True)

    @property
    def _notification_id(self) -> str:
        return f"{DOMAIN}_rechazo_{self._device_id}_{self._area_id}"

    def _notify_rejected(self, mode: str, reasons: list[str]) -> None:
        """Avisa en HA por qué no armó y cómo activar igual."""
        motivos = ", ".join(reasons) or shown(self.hass, NO_REASON_TEXT)
        if self.hass.config.language.startswith("es"):
            title = f"{self.name}: no se activó la alarma"
            message = f"La central rechazó el armado. Motivos: {motivos}."
            if mode != ARM_MODE_DISARMED:
                message += (
                    "\n\nPara activarla igual, abrí la alarma y elegí "
                    "**Personalizado** (el escudo; pide el código)."
                )
        else:
            title = f"{self.name}: alarm not armed"
            message = f"The alarm hub rejected the request. Reasons: {motivos}."
            if mode != ARM_MODE_DISARMED:
                message += (
                    "\n\nTo arm anyway, open the alarm and choose "
                    "**Custom** (the shield; the code is required)."
                )
        persistent_notification.async_create(
            self.hass, message, title=title, notification_id=self._notification_id
        )

    def _remember_rejection(self, mode: str, reasons: list[str], context: Any = None) -> None:
        """Guarda el rechazo y avisa con un evento (para el celular o un popup)."""
        self._stop_pending_timer()
        self._pending = (mode, time.monotonic() + CONFIRM_WINDOW)
        self._armed_areas = self._armed_now()
        if self._arm_unanswered:
            self._pending_timer = async_call_later(
                self.hass, max(CONFIRM_WINDOW, 0), self._async_unanswered(mode, list(reasons))
            )
        self.hass.bus.async_fire(
            EVENT_ARM_REJECTED,
            {
                "entity_id": self.entity_id,
                "area": self.name,
                "mode": "away" if mode == ARM_MODE_AWAY else "home",
                "reasons": reasons or [shown(self.hass, NO_REASON_TEXT)],
                "expires_in": CONFIRM_WINDOW,
                "user_id": context.user_id if context else None,
                "arms_unanswered": self._arm_unanswered,
            },
            context=context,
        )

    def _stop_pending_timer(self) -> None:
        if self._pending_timer is not None:
            self._pending_timer()
            self._pending_timer = None

    def _hub_modes(self) -> dict[int, str]:
        """Modo de cada área de la central."""
        state = (self.coordinator.data or {}).get(self._device_id)
        return state.arm_modes if state is not None else {}

    def _armed_now(self) -> set[int]:
        return {area for area, mode in self._hub_modes().items() if mode and mode != ARM_MODE_DISARMED}

    @callback
    def _watch_outside(self) -> None:
        """Si desarmaron desde DMSS, el teclado físico o el llavero, libera el teclado bloqueado."""
        mode, now = self._mode, time.monotonic()
        if mode is None:
            return
        if mode != ARM_MODE_DISARMED:
            self._seen_armed = True
        elif self._seen_armed and now - self._own_arm >= self._settle:
            self._seen_armed = False
            if now - self._own_disarm > OWN_ORDER:
                get_lockout(self.hass).release(self.entry_id)

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.hass.data.setdefault(DATA_PANELS, {})[self.entity_id] = self
        self._watch_outside()

    @callback
    def _handle_coordinator_update(self) -> None:
        self._watch_outside()
        if self._pending is not None:
            armed = self._armed_now()
            if self._armed_areas - armed:
                # Alguien desarmó algo de esta central (llavero, teclado, app): hay gente.
                # Lo que quedó sin contestar ya no se arma solo.
                self._forget_rejection()
            else:
                self._armed_areas = armed
        super()._handle_coordinator_update()

    async def async_will_remove_from_hass(self) -> None:
        self._stop_pending_timer()
        self.hass.data.get(DATA_PANELS, {}).pop(self.entity_id, None)
        await super().async_will_remove_from_hass()

    def _async_unanswered(self, mode: str, reasons: list[str]) -> Callable[[Any], Any]:
        """Nadie contestó "¿Activar igual?": quien armó ya se fue creyendo que quedó armada."""

        async def arm(_now: Any) -> None:
            self._pending_timer = None
            pending = self._pending is not None
            self._forget_rejection()
            if not pending or self._mode != ARM_MODE_DISARMED:
                return
            _LOGGER.warning("Área %s de %s: sin respuesta, se activa igual", self._area_id, self._device_id)
            try:
                await self.async_order(mode, self._code, force=True)
            except HomeAssistantError as err:
                _LOGGER.error("Área %s de %s: no se pudo activar: %s", self._area_id, self._device_id, err)
                self._notify_rejected(mode, reasons)
                return
            if self._mode == mode:
                self._notify_unanswered(reasons)

        return arm

    def _notify_unanswered(self, reasons: list[str]) -> None:
        motivos = ", ".join(reasons) or shown(self.hass, NO_REASON_TEXT)
        if self.hass.config.language.startswith("es"):
            title = f"{self.name}: se activó sin respuesta"
            message = f"Nadie contestó «¿Activar igual?» y la alarma se activó. Revisar: {motivos}."
        else:
            title = f"{self.name}: armed without an answer"
            message = f"Nobody answered “Arm anyway?”, so the alarm was armed. Check: {motivos}."
        persistent_notification.async_create(
            self.hass, message, title=title, notification_id=self._notification_id
        )

    def _forget_rejection(self) -> None:
        """Descarta el rechazo pendiente y cierra su cartel en todas las pantallas."""
        self._stop_pending_timer()
        if self._pending is not None:
            self._pending = None
            async_close_prompt(self.hass, self.entity_id)

    async def async_confirm_arm(self) -> None:
        """Activar igual el último armado rechazado (sin código, dentro del plazo)."""
        pending = self._pending
        self._forget_rejection()
        if pending is None or time.monotonic() > pending[1]:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="confirm_expired"
            )
        # El código ya se validó en el intento rechazado.
        await self.async_order(pending[0], self._code, force=True)

    async def async_cancel_arm(self) -> None:
        """No activar: descarta el rechazo pendiente y su notificación."""
        self._forget_rejection()
        persistent_notification.async_dismiss(self.hass, self._notification_id)

    @property
    def is_asking(self) -> bool:
        """True si un armado rechazado espera respuesta en el cartel "¿Activar igual?"."""
        return self._pending is not None

    def is_in_mode(self, mode: str) -> bool:
        return self._mode == mode

    def _is_locked(self, context: Context | None) -> bool:
        """True si el teclado está bloqueado para quien hizo el pedido."""
        user = context.user_id if context else None
        return bool(user and self._code and get_lockout(self.hass).is_locked(self.entry_id, user))

    def authorize(self, mode: str, code: str | None, context: Context | None) -> None:
        """Valida que haya clave de la central y que el código de HA sea correcto.

        Los errores de una persona se cuentan y bloquean el teclado (ver lockout.py). Los de una
        automatización, no: no hay nadie probando códigos.
        """
        if not self._hub_password:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="no_hub_password"
            )
        code = code or ""
        user = context.user_id if context and self._code else None
        lockout = get_lockout(self.hass)
        if user and lockout.is_repeated(self.entry_id, user, context, code):
            # El mismo intento ya falló en otra área: no se cuenta otra vez ni, si con él se
            # bloqueó el teclado, se arma sin código.
            raise self._code_error("invalid_code")
        if self._is_locked(context):
            self._authorize_locked(mode, user)
            return
        if code == self._code:
            if user:
                lockout.reset(self.entry_id, user)
            return
        if user and code:  # sin código no es un intento de adivinarlo
            lockout.fail(self.entry_id, user, context, code)
            if self._is_locked(context):
                raise self._lock_error(user)
            raise self._code_error("wrong_code", left=lockout.attempts(self.entry_id, user))
        raise self._code_error("invalid_code")

    def _authorize_locked(self, mode: str, user: str) -> None:
        """Con el teclado bloqueado solo se puede armar, sin mirar el código."""
        if mode == ARM_MODE_DISARMED:
            raise self._lock_error(user)
        if self._mode == mode:
            return
        # Pasar de Ausente a En casa apaga sensores, y rearmar un área disparada podría callarla.
        armed = self._mode != ARM_MODE_DISARMED
        if armed and (mode != ARM_MODE_AWAY or self.alarm_state == AlarmControlPanelState.TRIGGERED):
            raise self._code_error("locked_change")

    def _code_error(self, key: str, **values: Any) -> ServiceValidationError:
        return ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key=key,
            translation_placeholders={name: str(value) for name, value in values.items()} or None,
        )

    def _lock_error(self, user: str) -> ServiceValidationError:
        left = get_lockout(self.hass).left(self.entry_id, user)
        if left is None:
            return self._code_error("code_locked_full")
        return self._code_error("code_locked", minutes=max(1, math.ceil(left / 60)))

    def _called_by_person(self, context: Any = None) -> bool:
        """True si el pedido viene de una persona (tiene usuario en el contexto)."""
        context = context if context is not None else getattr(self, "_context", None)
        return bool(context and context.user_id)

    async def _async_send_mode(self, mode: str, force: bool) -> list[str]:
        """Manda la orden y devuelve los motivos si la central la rechazó."""
        try:
            return await self.coordinator.client.async_set_area_arm_mode(
                self._device_id, self._hub_password, mode, [self._area_id], force=force
            )
        except DolynkError as err:
            if err.code is None and await self._async_wait_mode(mode):
                return []  # se perdió la respuesta, pero la central aplicó la orden
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="arm_failed",
                translation_placeholders={"error": shown(self.hass, str(err))},
            ) from err

    async def _async_wait_mode(self, mode: str) -> bool:
        """Relee el modo de las áreas hasta que muestre el pedido (hasta CONFIRM_TIMEOUT s).

        DoLynk puede tardar en reflejar el cambio o fallar justo en esa lectura: con una sola
        lectura se avisaba "no se activó" con la alarma ya activada.
        """
        end = time.monotonic() + CONFIRM_TIMEOUT
        while True:
            await self._async_quick_mode_check()
            if self._mode == mode:
                return True
            if time.monotonic() >= end:
                return False
            await asyncio.sleep(1)

    async def _async_refresh_mode(self, mode: str) -> None:
        await self._async_wait_mode(mode)
        self.hass.async_create_task(self.coordinator.async_request_refresh())

    async def _async_quick_mode_check(self) -> None:
        """Lee solo el modo de las áreas de la central y actualiza el estado.

        Se usa cuando la central rechaza un armado con motivos: evita esperar la
        lectura completa para mostrar "¿Activar igual?".
        """
        state = (self.coordinator.data or {}).get(self._device_id)
        try:
            modes = await self.coordinator.client.async_get_area_arm_mode(
                self._device_id
            )
        except DolynkError as err:
            _LOGGER.debug("Lectura rápida de áreas de %s falló: %s", self._device_id, err)
            return
        if state is None:
            await self.coordinator.async_refresh()
            return
        fresh: dict[int, str] = {}
        for item in modes:
            try:
                fresh[int(item["areaId"])] = str(item.get("mode"))
            except (KeyError, TypeError, ValueError):
                continue
        self.coordinator.async_set_modes(self._device_id, fresh)

    async def _async_set_mode(
        self, mode: str, code: str | None, force: bool = False
    ) -> None:
        context = getattr(self, "_context", None)
        self.authorize(mode, code, context)
        if mode != ARM_MODE_DISARMED and self._mode == mode and self._is_locked(context):
            return  # ya está así: sin código no se le repite la orden a la central
        await self.async_order(mode, code, force)

    def _mark_own(self, mode: str) -> None:
        """Anota que el cambio lo pide Home Assistant."""
        if mode == ARM_MODE_DISARMED:
            self._own_disarm = time.monotonic()
        else:
            self._own_arm = time.monotonic()

    async def async_order(self, mode: str, code: str | None, force: bool = False) -> None:
        """Manda la orden a la central. El pedido ya tiene que estar autorizado."""
        self._mark_own(mode)
        self._request_seq += 1
        seq = self._request_seq
        if mode == ARM_MODE_DISARMED:
            # Desarmar anula cualquier "¿Activar igual?" pendiente.
            self._forget_rejection()
        # Quién pidió el cambio: se guarda ahora porque HA olvida el contexto a los
        # pocos segundos y las actualizaciones durante el armado lo pueden borrar.
        context = getattr(self, "_context", None)
        if (
            not force
            and mode != ARM_MODE_DISARMED
            and self._force_automation
            and not self._called_by_person(context)
        ):
            # Automatización, script automático o Alexa: no hay nadie para
            # contestar "¿Activar igual?", así que se arma forzado.
            _LOGGER.info(
                "Área %s de %s: armado sin usuario (automatización); se fuerza",
                self._area_id,
                self._device_id,
            )
            force = True
        effective_force = (force or self._force) and mode != ARM_MODE_DISARMED
        reasons = [shown(self.hass, r) for r in await self._async_send_mode(mode, effective_force)]
        if reasons and not effective_force and mode != ARM_MODE_DISARMED:
            # La central contestó con motivos: se confirma solo el modo de las áreas
            # (una consulta liviana) para avisar "¿Activar igual?" enseguida.
            await self._async_quick_mode_check()
        else:
            await self._async_refresh_mode(mode)
        if seq != self._request_seq:
            # Llegó otro pedido mientras tanto (por ejemplo, desarmar): este ya no cuenta.
            return
        if self._mode != mode:
            # Cualquier rechazo cuenta, aunque la central no mande motivos.
            _LOGGER.warning(
                "Área %s de %s: la central no cambió a %s (quedó en %s). Motivos: %s",
                self._area_id,
                self._device_id,
                mode,
                self._mode,
                reasons or "ninguno",
            )
            self._notify_rejected(mode, reasons)
            if mode != ARM_MODE_DISARMED and not force:
                self._remember_rejection(mode, reasons, context)
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="arm_failed",
                translation_placeholders={
                    "error": ", ".join(reasons) or shown(self.hass, NO_REASON_TEXT)
                },
            )
        persistent_notification.async_dismiss(self.hass, self._notification_id)
        self._forget_rejection()
        # Desarmar (o armar) da por atendido un pánico o una zona de 24 horas.
        # Con el teclado bloqueado no: se armó sin código.
        if not self._is_locked(context):
            self.coordinator.emergencies.clear(self._area_key)
        if reasons:
            _LOGGER.warning(
                "Área %s de %s: DoLynk informó avisos al cambiar el modo: %s",
                self._area_id,
                self._device_id,
                ", ".join(reasons),
            )

    async def async_arm_with_confirmation(
        self, mode: str, code: str = "", force: bool = False
    ) -> dict[str, object]:
        """Arma el área; si la central rechaza, devuelve los motivos sin fallar.

        Con force=True arma aunque haya avisos (batería baja, Wi-Fi, zonas abiertas).
        Desde una automatización o script (sin usuario) se puede omitir el código de
        HA: armar no abre nada y la clave de la central ya está en las opciones.
        Desarmar siempre pide el código.
        """
        if not code and not self._called_by_person():
            if not self._hub_password:
                raise ServiceValidationError(
                    translation_domain=DOMAIN, translation_key="no_hub_password"
                )
        else:
            context = getattr(self, "_context", None)
            self.authorize(SERVICE_MODES[mode], code, context)
            if self._mode == SERVICE_MODES[mode] and self._is_locked(context):
                return {"armed": True, "reasons": []}
        arm_mode = SERVICE_MODES[mode]
        self._mark_own(arm_mode)
        reasons = [shown(self.hass, r) for r in await self._async_send_mode(arm_mode, force)]
        if not reasons or force:
            await self._async_refresh_mode(arm_mode)
        else:
            await self._async_quick_mode_check()
        armed = self._mode == arm_mode
        if not armed:
            # Cualquier rechazo cuenta, aunque la central no mande motivos.
            _LOGGER.warning(
                "Área %s de %s: la central no armó (force=%s, quedó en %s). Motivos: %s",
                self._area_id,
                self._device_id,
                force,
                self._mode,
                reasons or "ninguno",
            )
            if not reasons:
                reasons = [shown(self.hass, NO_REASON_TEXT)]
        return {
            "armed": armed,
            "reasons": reasons,
        }
