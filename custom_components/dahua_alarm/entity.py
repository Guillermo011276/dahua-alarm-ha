"""Entidades base de la integración Dahua All-in-One."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .accessory import ConfigField, has_external_input
from .api import DolynkError
from .const import DOMAIN, MANUFACTURER
from .coordinator import DahuaAlarmCoordinator
from .devices import async_entry_devices, async_register_child, async_register_main, child_info
from .texts import config_error


def whole(value: Any) -> int | float | None:
    """Número sin decimales de más (100, no 100.0), igual que en la conexión local."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return int(number) if number.is_integer() else number


def hub_device_info(coordinator: DahuaAlarmCoordinator, device_id: str) -> DeviceInfo:
    """Dispositivo de Home Assistant para la central."""
    hub = coordinator.hubs[device_id]
    return DeviceInfo(
        identifiers={(DOMAIN, device_id)},
        name=hub.name,
        manufacturer=MANUFACTURER,
        model=hub.model,
        sw_version=hub.version,
        serial_number=device_id,
    )


class DahuaAccessoryEntity(CoordinatorEntity[DahuaAlarmCoordinator]):
    """Entidad ligada a un accesorio de la central."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: DahuaAlarmCoordinator,
        device_id: str,
        accessory_id: str,
        key: str,
        external: bool = False,
    ) -> None:
        super().__init__(coordinator)
        self._device_id = device_id
        self._accessory_id = accessory_id
        self._attr_unique_id = f"{device_id}_{accessory_id}_{key}"
        if external:
            self._attr_device_info = external_device_info(coordinator, device_id, accessory_id)
        else:
            self._attr_device_info = accessory_device_info(coordinator, device_id, accessory_id)

    @property
    def _status(self) -> dict[str, Any] | None:
        state = (self.coordinator.data or {}).get(self._device_id)
        if state is None:
            return None
        return state.accessories.get(self._accessory_id)

    @property
    def available(self) -> bool:
        return super().available and self._status is not None

    @property
    def info(self) -> dict[str, Any]:
        """Configuración del accesorio (getAccessoryInfo)."""
        hub = self.coordinator.hubs.get(self._device_id)
        return hub.accessories.get(self._accessory_id, {}) if hub is not None else {}


def hub_status_value(
    coordinator: DahuaAlarmCoordinator, device_id: str, path: tuple[str, ...]
) -> Any:
    """Valor de un campo del estado de la central (getStatus), o None."""
    state = (coordinator.data or {}).get(device_id)
    value: Any = state.hub_status if state is not None else None
    for key in path:
        if not isinstance(value, dict):
            return None
        value = value.get(key)
    return value


NETWORK_OPTIONS = ["ethernet", "wifi", "mobile"]


def active_network(raw: Any) -> str | None:
    """Red que usa la central, con las mismas opciones en DoLynk y en local.

    Local: LAN / Wifi; DoLynk: network / wirelessNetwork / mobileNetwork.
    """
    text = str(raw or "").lower()
    if not text:
        return None
    if "wireless" in text or "wifi" in text:
        return "wifi"
    if any(mark in text for mark in ("mobile", "cellul", "3g", "4g", "lte")):
        return "mobile"
    if text in ("lan", "network") or "wired" in text or "eth" in text:
        return "ethernet"
    return None


def accessory_device_info(
    coordinator: DahuaAlarmCoordinator, device_id: str, accessory_id: str
) -> DeviceInfo:
    """Home Assistant device for an accessory (detector, siren, keypad...)."""
    info = coordinator.hubs[device_id].accessories.get(accessory_id, {})
    state = (coordinator.data or {}).get(device_id)
    status = (state.accessories.get(accessory_id) if state is not None else None) or {}
    return child_info(coordinator.hass, coordinator.main_devices.get(device_id), DeviceInfo(
        identifiers={(DOMAIN, f"{device_id}_{accessory_id}")},
        name=info.get("name") or status.get("name") or accessory_id,
        manufacturer=MANUFACTURER,
        model=info.get("model") or info.get("type") or None,
        sw_version=info.get("version") or status.get("version") or None,
        serial_number=accessory_id,
    ))


def external_device_info(
    coordinator: DahuaAlarmCoordinator, device_id: str, accessory_id: str
) -> DeviceInfo:
    """Device for the wired input of an accessory ("<accessory> auxiliary input")."""
    info = coordinator.hubs[device_id].accessories.get(accessory_id, {})
    return child_info(coordinator.hass, coordinator.main_devices.get(device_id), DeviceInfo(
        identifiers={(DOMAIN, f"{device_id}_{accessory_id}_ext")},
        translation_key="external_input",
        translation_placeholders={"name": str(info.get("name") or accessory_id)},
        manufacturer=MANUFACTURER,
    ))


def remove_stale_entities(
    hass: HomeAssistant,
    entry: ConfigEntry,
    coordinator: DahuaAlarmCoordinator,
    domain: str,
    wanted: set[str],
) -> None:
    """Removes settings entities that no longer apply (for example, pulse options in NC mode).

    Only touches entities of known hubs, so a hub that is offline at start-up keeps its entries.
    """
    # Solo ajustes de accesorios que la central informó recién: si una lectura falló, el
    # registro (nombres, área y personalización del usuario) no se toca.
    prefixes = tuple(
        f"{device_id}_{accessory_id}_"
        for device_id, hub in coordinator.hubs.items()
        if not hub.incomplete
        for accessory_id in hub.accessories
    )
    registry = er.async_get(hass)
    for item in er.async_entries_for_config_entry(registry, entry.entry_id):
        if item.domain == domain and item.unique_id.startswith(prefixes) and item.unique_id not in wanted:
            registry.async_remove(item.entity_id)


def async_register_devices(
    hass: HomeAssistant, entry: ConfigEntry, coordinator: DahuaAlarmCoordinator
) -> None:
    """Creates the hub first and then what hangs from it (accessories and their wired inputs).

    Wired-input devices that no longer exist (input disabled in DMSS) are removed.
    """
    wanted_ext: set[str] = set()
    for device_id, hub in coordinator.hubs.items():
        main = async_register_main(hass, entry.entry_id, hub_device_info(coordinator, device_id))
        coordinator.main_devices[device_id] = main
        state = (coordinator.data or {}).get(device_id)
        for accessory_id in set(hub.accessories) | set(state.accessories if state is not None else ()):
            async_register_child(
                hass, entry.entry_id, main, accessory_device_info(coordinator, device_id, accessory_id)
            )
            if has_external_input(hub.accessories.get(accessory_id, {})):
                wanted_ext.add(f"{device_id}_{accessory_id}_ext")
                async_register_child(
                    hass, entry.entry_id, main, external_device_info(coordinator, device_id, accessory_id)
                )
    for device in async_entry_devices(hass, entry.entry_id):
        for domain, identifier in device.identifiers:
            if domain == DOMAIN and identifier.endswith("_ext") and identifier not in wanted_ext:
                dr.async_get(hass).async_remove_device(device.id)


class DahuaConfigEntity(DahuaAccessoryEntity):
    """Setting of an accessory, as in DMSS (switch, select or number)."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(
        self,
        coordinator: DahuaAlarmCoordinator,
        device_id: str,
        accessory_id: str,
        config: ConfigField,
    ) -> None:
        super().__init__(
            coordinator, device_id, accessory_id, config.key, external=config.external
        )
        self._config = config
        self._attr_translation_key = config.key

    @property
    def config_value(self) -> Any:
        return self._config.getter(self.info)

    @property
    def available(self) -> bool:
        if self._config.external and not has_external_input(self.info):
            return False
        return (
            super().available
            and self.config_value is not None
            and self._config.applies_fn(self.info)
        )

    async def async_apply(self, value: Any) -> None:
        """Sends the new value to the hub."""
        try:
            await self.coordinator.async_set_accessory_info(
                self._device_id,
                self._accessory_id,
                self._config.builder(self.info, value),
            )
        except DolynkError as err:
            raise config_error(self.hass, err) from err
