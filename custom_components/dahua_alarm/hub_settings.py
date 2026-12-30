"""Configuración de la central (no de un accesorio) y sus fallas del estado del sistema.

Solo se crean las entidades de lo que la central informa al leerla: si una
función no existe en esa central, no aparece.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable, Iterator
from functools import partial
from typing import Any

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import DolynkError
from .const import HUB_FUNCTIONS, SYSTEM_FAULTS, TAMPER_FIELDS
from .coordinator import DahuaAlarmCoordinator
from .dynamic import Candidate
from .entity import hub_device_info, whole
from .texts import config_error


def _snake(value: str) -> str:
    """camelCase de la API -> clave de traducción (minúsculas con guion bajo)."""
    return re.sub(r"(?<!^)(?=[A-Z])", "_", value).lower()


class DahuaHubEntity(CoordinatorEntity[DahuaAlarmCoordinator]):
    """Base de las entidades de la central."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(
        self,
        coordinator: DahuaAlarmCoordinator,
        device_id: str,
        key: str,
        translation_key: str | None = None,
    ) -> None:
        super().__init__(coordinator)
        self._device_id = device_id
        self._attr_unique_id = f"{device_id}_{key}"
        # Nombre traducido (es/en) según el idioma de HA; el entity_id no cambia.
        self._attr_translation_key = translation_key or key
        self._attr_device_info = hub_device_info(coordinator, device_id)

    @property
    def hub(self):
        """Datos fijos de la central (configuración leída)."""
        return self.coordinator.hubs.get(self._device_id)

    async def async_change(self, change: Callable[[], Awaitable[None]]) -> None:
        """Aplica un cambio en la central; si DoLynk lo rechaza, lo informa en HA."""
        try:
            await self.coordinator.async_set_hub_setting(self._device_id, change)
        except DolynkError as err:
            raise config_error(self.hass, err) from err


class DahuaHubFunctionSwitch(DahuaHubEntity, SwitchEntity):
    """Función on/off de la central (LED global, chequeo del sistema, red...)."""

    def __init__(self, coordinator, device_id: str, config: str) -> None:
        super().__init__(coordinator, device_id, f"fn_{HUB_FUNCTIONS[config][0]}")
        self._config = config

    @property
    def is_on(self) -> bool | None:
        hub = self.hub
        return hub.functions.get(self._config) if hub is not None else None

    @property
    def available(self) -> bool:
        return super().available and self.is_on is not None

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._set(False)

    async def _set(self, value: bool) -> None:
        client = self.coordinator.client
        await self.async_change(
            lambda: client.async_set_hub_function(self._device_id, self._config, value)
        )


class DahuaTamperSwitch(DahuaHubEntity, SwitchEntity):
    """Uno de los tres ajustes del tamper de la central (alarma, sirena, sirena desarmada)."""

    def __init__(self, coordinator, device_id: str, field: str) -> None:
        key, _name = TAMPER_FIELDS[field]
        super().__init__(coordinator, device_id, key)
        self._field = field

    @property
    def is_on(self) -> bool | None:
        hub = self.hub
        return hub.tamper_siren.get(self._field) if hub is not None else None

    @property
    def available(self) -> bool:
        return super().available and self.is_on is not None

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._set(False)

    async def _set(self, value: bool) -> None:
        client = self.coordinator.client
        hub = self.hub
        # Se mandan los tres valores: los que se omiten la API los pone en false.
        values = {**(hub.tamper_siren if hub is not None else {}), self._field: value}
        await self.async_change(lambda: client.async_set_tamper_siren(self._device_id, values))


class DahuaHeartbeatNumber(DahuaHubEntity, NumberEntity):
    """Heartbeat de la central: intervalo (s) o cantidad de pérdidas antes de dar offline."""

    _attr_mode = NumberMode.BOX

    def __init__(self, coordinator, device_id: str, field: str,
                 minimum: float, maximum: float, unit: str | None) -> None:
        super().__init__(
            coordinator, device_id, f"heartbeat_{field}", f"heartbeat_{_snake(field)}"
        )
        self._field = field
        self._attr_native_min_value = minimum
        self._attr_native_max_value = maximum
        self._attr_native_step = 1
        self._attr_native_unit_of_measurement = unit

    @property
    def native_value(self) -> float | None:
        hub = self.hub
        value = hub.heartbeat.get(self._field) if hub is not None else None
        return whole(value)

    async def async_set_native_value(self, value: float) -> None:
        hub = self.hub
        current = dict(hub.heartbeat) if hub is not None else {}
        interval = int(value) if self._field == "interval" else int(current.get("interval") or 0)
        offline = int(value) if self._field == "offlineTimes" else int(current.get("offlineTimes") or 0)
        if interval <= 0 or offline <= 0:
            # Se mandan los dos valores juntos: con el otro desconocido se borraría la supervisión.
            raise config_error(self.hass, "la central no informó este ajuste")
        client = self.coordinator.client
        await self.async_change(
            lambda: client.async_set_heartbeat(self._device_id, interval, offline)
        )


class DahuaPowerDelayNumber(DahuaHubEntity, NumberEntity):
    """Demora antes de avisar que se cortó la alimentación de 220 V."""

    _attr_mode = NumberMode.BOX

    def __init__(self, coordinator, device_id: str) -> None:
        super().__init__(coordinator, device_id, "power_delay")
        # La API indica segundos y no documenta el rango (consultado a Dahua).
        self._attr_native_min_value = 0
        self._attr_native_max_value = 3600
        self._attr_native_step = 1
        self._attr_native_unit_of_measurement = "s"

    @property
    def native_value(self) -> float | None:
        hub = self.hub
        return whole(hub.power_delay) if hub is not None else None

    async def async_set_native_value(self, value: float) -> None:
        client = self.coordinator.client
        delay = int(value)
        await self.async_change(lambda: client.async_set_power_delay(self._device_id, delay))


class DahuaTalkbackSwitch(DahuaHubEntity, SwitchEntity):
    """Servicio de intercomunicador de la central (centrales con sirena con intercomunicador)."""

    def __init__(self, coordinator, device_id: str) -> None:
        super().__init__(coordinator, device_id, "talkback_service")

    @property
    def is_on(self) -> bool | None:
        hub = self.hub
        return hub.talkback.get("enable") if hub is not None else None

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._set(False)

    async def _set(self, value: bool) -> None:
        client = self.coordinator.client
        await self.async_change(lambda: client.async_set_talkback(self._device_id, {"enable": value}))


class DahuaTalkbackLimitNumber(DahuaHubEntity, NumberEntity):
    """Minutos después de una alarma en los que se puede iniciar el intercomunicador."""

    _attr_mode = NumberMode.BOX
    # La documentación dice 1-5 pero el valor de fábrica es 10.
    _attr_native_min_value = 1
    _attr_native_max_value = 10
    _attr_native_step = 1
    _attr_native_unit_of_measurement = "min"

    def __init__(self, coordinator, device_id: str) -> None:
        super().__init__(coordinator, device_id, "talkback_time_limit")

    @property
    def native_value(self) -> float | None:
        hub = self.hub
        return hub.talkback.get("timeLimit") if hub is not None else None

    async def async_set_native_value(self, value: float) -> None:
        client = self.coordinator.client
        limit = int(value)
        await self.async_change(lambda: client.async_set_talkback(self._device_id, {"timeLimit": limit}))


class DahuaSystemFaultSensor(DahuaHubEntity, BinarySensorEntity):
    """Chequeo del sistema: si esta condición impide armar (configuración, solo lectura)."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator, device_id: str, flag: str) -> None:
        super().__init__(coordinator, device_id, f"fault_{flag}", f"fault_{_snake(flag)}")
        self._flag = flag

    def _flags(self) -> dict[str, Any]:
        state = (self.coordinator.data or {}).get(self._device_id)
        return state.system_status if state is not None else {}

    @property
    def is_on(self) -> bool | None:
        value = self._flags().get(self._flag)
        return None if value is None else bool(value)

    @property
    def available(self) -> bool:
        return super().available and self._flag in self._flags()


class DahuaSiaReportSensor(DahuaHubEntity, BinarySensorEntity):
    """Envío a la receptora 1 (en DoLynk solo lectura: cambiarlo pide toda la configuración)."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator, device_id: str) -> None:
        super().__init__(coordinator, device_id, "sia_report")

    @property
    def is_on(self) -> bool | None:
        hub = self.hub
        return hub.sia_report if hub is not None else None


def hub_switch_entities(coordinator: DahuaAlarmCoordinator) -> list[SwitchEntity]:
    """Funciones on/off y sirena del tamper de cada central (solo las que informa)."""
    entities: list[SwitchEntity] = []
    for device_id, hub in coordinator.hubs.items():
        for config in HUB_FUNCTIONS:
            if config in hub.functions:
                entities.append(DahuaHubFunctionSwitch(coordinator, device_id, config))
        # Solo si la central informa los tres: si falta uno, cambiar otro lo apagaría.
        if all(field in hub.tamper_siren for field in TAMPER_FIELDS):
            for field in TAMPER_FIELDS:
                entities.append(DahuaTamperSwitch(coordinator, device_id, field))
        if "enable" in hub.talkback:
            entities.append(DahuaTalkbackSwitch(coordinator, device_id))
    return entities


def hub_number_entities(coordinator: DahuaAlarmCoordinator) -> list[NumberEntity]:
    """Heartbeat y demora por corte de 220 V de cada central."""
    entities: list[NumberEntity] = []
    for device_id, hub in coordinator.hubs.items():
        if "interval" in hub.heartbeat:
            entities.append(DahuaHeartbeatNumber(
                coordinator, device_id, "interval", 12, 300, "s"))
        if "offlineTimes" in hub.heartbeat:
            entities.append(DahuaHeartbeatNumber(
                coordinator, device_id, "offlineTimes", 3, 60, None))
        if hub.power_delay is not None:
            entities.append(DahuaPowerDelayNumber(coordinator, device_id))
        if "timeLimit" in hub.talkback:
            entities.append(DahuaTalkbackLimitNumber(coordinator, device_id))
    return entities


def hub_fault_candidates(coordinator: DahuaAlarmCoordinator) -> Iterator[Candidate]:
    """Una entidad por cada condición del chequeo del sistema que la central soporta."""
    for device_id, state in (coordinator.data or {}).items():
        for flag in SYSTEM_FAULTS:
            if flag in state.system_status:
                yield f"{device_id}_fault_{flag}", partial(DahuaSystemFaultSensor, coordinator, device_id, flag)
    for device_id, hub in coordinator.hubs.items():
        if hub.sia_report is not None:
            yield f"{device_id}_sia_report", partial(DahuaSiaReportSensor, coordinator, device_id)
