"""Domos con zoom óptico (PTZ profesional): zoom, enfoque, posición exacta y recorridos.

Copyright Guillermo Scarantino. Licencia Apache 2.0.

Las cámaras hogareñas que giran no pasan por acá: solo las que declaran zoom óptico y posición
absoluta. Medido con un DH-SD49225DB-HNY.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from homeassistant.components.button import ButtonEntity
from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.components.select import SelectEntity
from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.components.switch import SwitchEntity
from homeassistant.const import DEGREE, EntityCategory
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.restore_state import RestoreEntity

from .ipc_entities import CameraBase
from .local.dhip import LocalClosedError, LocalError

if TYPE_CHECKING:
    from .ipc_control import CameraControl

STOPPED = "stopped"
ZOOM_SCALE = 127  # la orden lleva el zoom de 1 a 128, sin importar cuántos aumentos tenga
MAX_SPEED = 8
STEP = 0.4  # segundos de zoom o enfoque por pulsación
SETTLE = 1.5  # segundos entre lecturas mientras se mueve
SETTLE_READS = 10  # un zoom largo lleva varios segundos
# Recorrido → (orden para iniciar, orden para parar, cómo lo informa el estado).
PATROLS = {
    "scan": ("AutoScanOn", "AutoScanOff", "Scan"),
    "pattern": ("StartPattern", "StopPattern", "Pattern"),
    "tour": ("StartTour", "StopTour", "Tour"),
}
DIAGONALS = {
    "ptz_left_up": "LeftUp", "ptz_right_up": "RightUp", "ptz_left_down": "LeftDown", "ptz_right_down": "RightDown",
}
_MISSING = (KeyError, IndexError, TypeError, ValueError, AttributeError)


@dataclass
class DomeState:
    """Dónde apunta y qué está haciendo."""

    pan: float | None = None
    tilt: float | None = None
    zoom: float | None = None
    patrol: str = STOPPED
    patrols: list[str] = field(default_factory=lambda: [STOPPED])
    idle: bool | None = None  # vuelve sola a su tarea cuando nadie la mueve


class Dome:
    """Órdenes y lectura, sobre la sesión de la cámara."""

    def __init__(self, control: CameraControl, caps: dict[str, Any]) -> None:
        self._control = control
        self.max_zoom = caps["ZoomMaxEx"] / 100
        limits = (caps.get("PtzMotionRange") or {}).get("VerticalAngle") or [-90, 90]
        self.min_tilt, self.max_tilt = float(limits[0]), float(limits[1])
        self.speed = 4
        self.state = DomeState()
        self._extra: set[str] = set()

    @staticmethod
    def supported(caps: dict[str, Any]) -> bool:
        """Declara zoom óptico y que puede ir a una posición con zoom incluido."""
        try:
            return bool(
                caps["Zoom"] and caps["ZoomMaxEx"] > 100 and "Zoom" in caps["MoveAbsolutely"]["PTZ"]
            )
        except _MISSING:
            return False

    async def async_read(self) -> DomeState:
        reply = await self._control.async_ptz("getStatus")
        status = (reply.get("params") or {}).get("status") or {}
        state = DomeState()
        try:
            state.pan, state.tilt = (round(value / 100, 1) for value in status["AbsPosition"][:2])
            state.zoom = round(status["AbsPosition"][2] / 100, 1)
        except _MISSING:
            pass
        for kind, (_start, _stop, name) in PATROLS.items():
            if status.get("Action") == name and status.get("ActionID"):
                state.patrol = f"{kind}_{status['ActionID']}"
        found = {"scan_1", state.patrol, *self._extra} - {STOPPED}
        found |= await self._async_saved("getPatterns", "patterns", "pattern")
        found |= await self._async_saved("getTours", "tours", "tour")
        try:
            idle = (await self._control.async_table("IdleMotion"))[0]
            state.idle = bool(idle["Enable"])
            if (kind := str(idle.get("Function") or "").lower()) in PATROLS:
                found.add(f"{kind}_{idle[kind.capitalize() + 'Id']}")
        except LocalClosedError:
            raise
        except (LocalError, *_MISSING):
            pass
        self._extra = found  # lo que ya se ofreció no desaparece
        state.patrols = [STOPPED, *sorted(found)]
        self.state = state
        return state

    async def _async_saved(self, method: str, key: str, kind: str) -> set[str]:
        try:
            items = ((await self._control.async_ptz(method)).get("params") or {}).get(key) or []
            return {f"{kind}_{item['Index']}" for item in items if item.get("Index")}
        except LocalClosedError:
            raise
        except (LocalError, *_MISSING):
            return set()

    async def async_follow(self) -> AsyncIterator[None]:
        """Relee hasta que se queda quieta, o hasta que se sabe que está en un recorrido."""
        before = None
        for _ in range(SETTLE_READS):
            await asyncio.sleep(SETTLE)
            now = await self.async_read()
            yield
            if now.patrol != STOPPED or before == (now.pan, now.tilt, now.zoom):
                return
            before = (now.pan, now.tilt, now.zoom)

    async def async_goto(self, pan: float | None = None, tilt: float | None = None, zoom: float | None = None) -> None:
        """Lo que no se indica queda como está en este momento."""
        if pan is None or tilt is None or zoom is None:
            now = await self.async_read()
            pan, tilt, zoom = (new if new is not None else old for new, old in ((pan, now.pan), (tilt, now.tilt), (zoom, now.zoom)))
        if pan is None or tilt is None or zoom is None:
            raise LocalError("la cámara no informó su posición")
        tilt = min(max(tilt, self.min_tilt), self.max_tilt)
        zoom = min(max(zoom, 1), self.max_zoom)
        scaled = round(1 + (zoom - 1) * ZOOM_SCALE / (self.max_zoom - 1))
        await self._control.async_ptz_order("PositionABS", round(pan % 360 * 10), round(tilt * 10), scaled)

    async def async_patrol(self, option: str) -> None:
        if option == STOPPED:
            if (now := (await self.async_read()).patrol) != STOPPED:
                kind, number = now.split("_")
                await self._control.async_ptz_order(PATROLS[kind][1], int(number))
            return
        kind, number = option.split("_")
        await self._control.async_ptz_order(PATROLS[kind][0], int(number))

    async def async_set_idle(self, enable: bool) -> None:
        await self._control.async_set_field("IdleMotion", "Enable", enable)


class _DomeEntity(CameraBase):
    @property
    def dome(self) -> Dome:
        return self.coordinator.dome


class DomeButton(_DomeEntity, ButtonEntity):
    def __init__(self, coordinator: Any, key: str, code: str) -> None:
        super().__init__(coordinator, key)
        self._code = code
        self._attr_entity_registry_enabled_default = key not in DIAGONALS

    async def async_press(self) -> None:
        await self.coordinator.async_dome_move(self._code)


class DomeZoom(_DomeEntity, NumberEntity):
    """Aumentos del zoom óptico. Mantiene hacia dónde apunta."""

    _attr_native_min_value = 1
    _attr_native_step = 0.1
    _attr_native_unit_of_measurement = "x"
    _attr_mode = NumberMode.SLIDER

    def __init__(self, coordinator: Any) -> None:
        super().__init__(coordinator, "ptz_zoom")
        self._attr_native_max_value = coordinator.dome.max_zoom

    @property
    def native_value(self) -> float | None:
        return self.dome.state.zoom

    async def async_set_native_value(self, value: float) -> None:
        await self.coordinator.async_dome(self.dome.async_goto(zoom=value))


class DomeSpeed(_DomeEntity, NumberEntity, RestoreEntity):
    """Velocidad de los botones de movimiento. Es de Home Assistant, no se guarda en la cámara."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_native_min_value = 1
    _attr_native_max_value = MAX_SPEED
    _attr_native_step = 1

    def __init__(self, coordinator: Any) -> None:
        super().__init__(coordinator, "ptz_speed")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (last := await self.async_get_last_state()) is not None and last.state.replace(".", "", 1).isdigit():
            self.dome.speed = min(max(int(float(last.state)), 1), MAX_SPEED)

    @property
    def native_value(self) -> int:
        return self.dome.speed

    async def async_set_native_value(self, value: float) -> None:
        self.dome.speed = int(value)
        self.async_write_ha_state()


class DomePatrol(_DomeEntity, SelectEntity):
    """Barrido, patrón o recorrido en marcha."""

    def __init__(self, coordinator: Any) -> None:
        super().__init__(coordinator, "ptz_patrol")

    @property
    def options(self) -> list[str]:
        return self.dome.state.patrols

    @property
    def current_option(self) -> str:
        return self.dome.state.patrol

    async def async_select_option(self, option: str) -> None:
        await self.coordinator.async_dome(self.dome.async_patrol(option))


class DomeAngle(_DomeEntity, SensorEntity):
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_native_unit_of_measurement = DEGREE

    def __init__(self, coordinator: Any, axis: str) -> None:
        super().__init__(coordinator, f"ptz_{axis}")
        self._axis = axis
        if axis == "tilt":
            self._attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self) -> float | None:
        return getattr(self.dome.state, self._axis)


class DomeIdle(_DomeEntity, SwitchEntity):
    """Si nadie la mueve por un rato, vuelve sola a la tarea elegida en la cámara."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: Any) -> None:
        super().__init__(coordinator, "ptz_idle")

    @property
    def is_on(self) -> bool | None:
        return self.dome.state.idle

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_dome(self.dome.async_set_idle(True))

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_dome(self.dome.async_set_idle(False))


def dome_entities(coordinator: Any, platform: str) -> list[Entity]:
    if getattr(coordinator, "dome", None) is None:
        return []
    if platform == "button":
        codes = {
            "ptz_zoom_in": "ZoomTele", "ptz_zoom_out": "ZoomWide",
            "ptz_focus_near": "FocusNear", "ptz_focus_far": "FocusFar", **DIAGONALS,
        }
        return [DomeButton(coordinator, key, code) for key, code in codes.items()]
    if platform == "number":
        return [DomeZoom(coordinator), DomeSpeed(coordinator)]
    if platform == "select":
        return [DomePatrol(coordinator)]
    if platform == "sensor":
        return [DomeAngle(coordinator, "pan"), DomeAngle(coordinator, "tilt")]
    if platform == "switch" and coordinator.dome.state.idle is not None:
        return [DomeIdle(coordinator)]
    return []

