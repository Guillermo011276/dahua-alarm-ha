"""Integración Dahua All-in-One para Home Assistant."""

from __future__ import annotations

from homeassistant.config_entries import SOURCE_IMPORT, SOURCE_INTEGRATION_DISCOVERY, ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_STOP, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import (
    config_validation as cv,
    device_registry as dr,
    discovery_flow,
    entity_registry as er,
    issue_registry as ir,
)
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.typing import ConfigType

from .api import DolynkClient
from .arm_prompt import async_register as async_register_arm_prompt
from .cache import HubCache
from .const import (
    CONF_ACCESS_KEY,
    CONF_CONNECTION,
    CONF_LOCAL_HOST,
    CONF_LOCAL_PASSWORD,
    CONF_LOCAL_PORT,
    CONF_LOCAL_TRANSPORT,
    CONF_LOCAL_USER,
    CAMERA_CONNECTIONS,
    CAMERA_LAN_CONNECTIONS,
    CONF_CAMERA_HOST,
    CONF_CAMERA_PASSWORD,
    CONF_CAMERA_USER,
    INTERCOM_CONNECTIONS,
    CONNECTION_RECORDER,
    DEFAULT_CAMERA_PORT,
    CONNECTION_LOCAL,
    CONNECTION_SWITCH,
    CONF_DEVICE_IDS,
    CONF_PRODUCT_ID,
    CONF_REGION,
    CONF_SCAN_INTERVAL,
    CONF_SECRET_KEY,
    DATA_AREAS,
    DEFAULT_REGION,
    DOMAIN,
    REGIONS,
)
from .devices import async_detach_children, async_register_child, async_register_main
from .coordinator import DahuaAlarmCoordinator, parse_device_ids
from .entity import async_register_devices
from .events import DahuaEventListener

PLATFORMS: list[Platform] = [
    Platform.ALARM_CONTROL_PANEL,
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.EVENT,
    Platform.IMAGE,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
]
# Central local: sensores, paneles por área y configuración de cada equipo.
LOCAL_PLATFORMS: list[Platform] = [
    Platform.ALARM_CONTROL_PANEL,
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.EVENT,
    Platform.IMAGE,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
]

# Cámara, por DoLynk o por la red local (Hero A1 y similares).
CAMERA_PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.CAMERA,
    Platform.EVENT,
    Platform.IMAGE,
    Platform.TEXT,
    Platform.LIGHT,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SIREN,
    Platform.SWITCH,
]

SWITCH_PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR, Platform.BUTTON, Platform.SENSOR, Platform.SWITCH, Platform.TEXT,
]


CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Busca equipos nuevos al arrancar Home Assistant y los ofrece como descubiertos."""

    from .firmware import async_get_manager, async_register as async_register_firmware

    async_register_firmware(hass)
    await async_register_arm_prompt(hass)

    async def search() -> None:
        from . import discovery

        entries = hass.config_entries.async_entries(DOMAIN)
        used = {str(entry.data[CONF_LOCAL_HOST]) for entry in entries if entry.data.get(CONF_LOCAL_HOST)}
        for found in await discovery.async_scan(hass, used):
            if found.serial:  # sin número de serie no se puede saber si ya está o si se lo ignoró
                discovery_flow.async_create_flow(
                    hass, DOMAIN, context={"source": SOURCE_INTEGRATION_DISCOVERY}, data={"found": found}
                )

    async def started(_hass: HomeAssistant) -> None:
        hass.async_create_background_task(search(), "dahua_alarm búsqueda")
        async_get_manager(hass).async_start()

    async_at_started(hass, started)
    return True


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """0.30.0: el intervalo de DoLynk viejo de fábrica (30 s) pasa al nuevo (60 s)."""
    if entry.version == 1 and entry.minor_version < 2:
        options = dict(entry.options)
        if options.get(CONF_SCAN_INTERVAL) == 30:
            del options[CONF_SCAN_INTERVAL]
        hass.config_entries.async_update_entry(entry, options=options, minor_version=2)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Carga la entrada y ubica el equipo en el área elegida al agregarlo."""
    loaded = await _async_setup(hass, entry)
    chosen = hass.data.get(DATA_AREAS, {}).pop(entry.unique_id, None) if loaded else None
    if chosen:
        registry = dr.async_get(hass)
        for device in dr.async_entries_for_config_entry(registry, entry.entry_id):
            if device.via_device_id is None and device.area_id is None and device.name_by_user is None:
                registry.async_update_device(device.id, area_id=chosen["area_id"], name_by_user=chosen["name"])
    return loaded


async def _async_setup(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Crea el cliente, hace la primera consulta y carga las plataformas."""
    from .intercom import async_adopt

    if _is_local(entry) and not async_adopt(hass, entry):
        return await _async_setup_local(hass, entry)
    if entry.data.get(CONF_CONNECTION) in CAMERA_LAN_CONNECTIONS:
        return await _async_setup_camera_local(hass, entry)
    if _is_switch(entry):
        return await _async_setup_switch(hass, entry)
    client = DolynkClient(
        async_get_clientsession(hass),
        REGIONS[entry.data.get(CONF_REGION, DEFAULT_REGION)],
        entry.data[CONF_ACCESS_KEY],
        entry.data[CONF_SECRET_KEY],
        entry.data[CONF_PRODUCT_ID],
    )
    if _is_camera(entry):
        from .ipc import CameraCoordinator

        camera = CameraCoordinator(hass, entry, client)
        await camera.async_config_entry_first_refresh()
        entry.runtime_data = camera
        _async_release_camera(hass, entry, camera.device_id)
        await hass.config_entries.async_forward_entry_setups(entry, CAMERA_PLATFORMS)
        entry.async_on_unload(camera.async_start_messages())
        _async_split_camera(hass, entry)
        entry.async_on_unload(entry.add_update_listener(_async_options_updated))
        return True
    coordinator = DahuaAlarmCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    _async_adopt_hubs(hass, entry, coordinator)
    async_register_devices(hass, entry, coordinator)
    _async_remove_old_entities(hass, entry)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    # Mensajes de la central casi en tiempo real (después de crear las entidades de evento).
    entry.async_on_unload(DahuaEventListener(hass, coordinator).async_start())
    entry.async_on_unload(coordinator.emergencies.async_stop)
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    return True


async def _async_options_updated(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Al cambiar las opciones, se recarga la integración."""
    await hass.config_entries.async_reload(entry.entry_id)


def _is_local(entry: ConfigEntry) -> bool:
    return entry.data.get(CONF_CONNECTION) == CONNECTION_LOCAL


def _async_release_camera(hass: HomeAssistant, entry: ConfigEntry, device_id: str) -> None:
    """Borra lo que otra entrada creó al tomar la cámara como si fuera una central."""
    ent_reg = er.async_get(hass)
    dev_reg = dr.async_get(hass)
    for other in hass.config_entries.async_entries(DOMAIN):
        if other.entry_id == entry.entry_id:
            continue
        for item in er.async_entries_for_config_entry(ent_reg, other.entry_id):
            if item.unique_id.startswith(f"{device_id}_"):
                ent_reg.async_remove(item.entity_id)
        for device in dr.async_entries_for_config_entry(dev_reg, other.entry_id):
            if (DOMAIN, device_id) in device.identifiers:
                dev_reg.async_update_device(device.id, remove_config_entry_id=other.entry_id)


def _is_camera(entry: ConfigEntry) -> bool:
    return entry.data.get(CONF_CONNECTION) in CAMERA_CONNECTIONS


def _is_switch(entry: ConfigEntry) -> bool:
    return entry.data.get(CONF_CONNECTION) == CONNECTION_SWITCH


async def _async_setup_switch(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Switch administrable, por su página web."""
    from .netswitch import SwitchCoordinator
    from .netswitch_entities import async_register_devices as async_register_ports

    coordinator = SwitchCoordinator(hass, entry)
    entry.async_on_unload(coordinator.async_stop)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    # Al apagar HA no se descargan las entradas: sin esto quedaría la sesión tomada.
    entry.async_on_unload(
        hass.bus.async_listen(EVENT_HOMEASSISTANT_STOP, coordinator.async_handle_stop)
    )
    async_register_ports(hass, entry)
    await hass.config_entries.async_forward_entry_setups(entry, SWITCH_PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    return True


def _async_remove_microphone(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Antes de la 0.54.1 se ofrecía el micrófono también a las cámaras que no tienen."""
    from .ipc_control import MICROPHONE_SETTINGS, MICROPHONE_VOLUME

    ends = (*(f"_ability_{name}" for name in MICROPHONE_SETTINGS), f"_{MICROPHONE_VOLUME}", "_detect_sound")
    registry = er.async_get(hass)
    for item in er.async_entries_for_config_entry(registry, entry.entry_id):
        if item.unique_id.endswith(ends):
            registry.async_remove(item.entity_id)


async def _async_setup_camera_local(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Cámara directa por la red local, sin DoLynk."""
    from .ipc_lan import LanCameraCoordinator
    from .local.query import async_register as async_register_query

    if (kind := entry.data[CONF_CONNECTION]) in INTERCOM_CONNECTIONS:
        from .intercom import COORDINATORS

        camera = COORDINATORS[kind](hass, entry)
    elif kind == CONNECTION_RECORDER:
        from .recorder import RecorderCoordinator

        camera = RecorderCoordinator(hass, entry)
    else:
        camera = LanCameraCoordinator(hass, entry)
    entry.async_on_unload(camera.local.async_stop)
    entry.async_on_unload(camera.async_stop)
    await camera.async_open()
    if kind == CONNECTION_RECORDER:
        await camera.async_load_saved()
    await camera.async_config_entry_first_refresh()
    entry.runtime_data = camera
    if getattr(getattr(camera, "control", None), "no_microphone", False):
        _async_remove_microphone(hass, entry)
    if kind == CONNECTION_RECORDER:  # el grabador primero: los canales cuelgan de él
        from .ipc_entities import CameraOnline

        camera.main_device_id = async_register_main(hass, entry.entry_id, CameraOnline(camera).device_info)
        camera.async_name_channels()
    await hass.config_entries.async_forward_entry_setups(entry, CAMERA_PLATFORMS)
    async_register_query(hass)
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    return True


def _async_split_camera(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Hasta 0.17 una entrada mezclaba DoLynk y local: la parte local pasa a su propia entrada."""
    registry = er.async_get(hass)
    old = f"{entry.runtime_data.uid}_camera_sub"
    if entity_id := registry.async_get_entity_id(Platform.CAMERA, DOMAIN, old):
        registry.async_remove(entity_id)
    options = dict(entry.options)
    host, password = options.pop(CONF_CAMERA_HOST, None), options.pop(CONF_CAMERA_PASSWORD, None)
    user = options.pop(CONF_CAMERA_USER, None) or "admin"
    if options == dict(entry.options):
        return

    async def split() -> None:
        if host and password:
            result = await hass.config_entries.flow.async_init(
                DOMAIN,
                context={"source": SOURCE_IMPORT},
                data={
                    CONF_LOCAL_HOST: host,
                    CONF_LOCAL_PORT: DEFAULT_CAMERA_PORT,
                    CONF_LOCAL_USER: user,
                    CONF_LOCAL_PASSWORD: password,
                },
            )
            if result.get("type") != "create_entry" and result.get("reason") != "already_configured":
                return  # la cámara no contestó: se vuelve a intentar en el próximo arranque
        hass.config_entries.async_update_entry(entry, options=options)

    entry.async_create_background_task(hass, split(), "dahua_alarm separar cámara")


async def _async_setup_local(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Central por conexión local: lectura cada segundo, sensores y paneles por área."""
    from .local.coordinator import LocalCoordinator

    coordinator = LocalCoordinator(hass, entry)
    try:
        await coordinator.async_config_entry_first_refresh()
    except BaseException:
        await coordinator.async_stop()
        raise
    hub = coordinator.hub
    client = coordinator.client
    if client is not None and (
        entry.data.get(CONF_LOCAL_TRANSPORT) != client.transport
        or entry.data.get(CONF_LOCAL_PORT) != client.port
    ):
        hass.config_entries.async_update_entry(
            entry,
            data={**entry.data, CONF_LOCAL_TRANSPORT: client.transport, CONF_LOCAL_PORT: client.port},
        )
    entry.runtime_data = coordinator
    from .local.migrate import async_migrate_zone_ids

    async_migrate_zone_ids(hass, entry, hub)
    _async_remove_repeated_signal(hass, entry)
    # La central primero: los equipos cuelgan de ella.
    from .local.entities import _hub_device, _zone_device

    coordinator.main_device_id = main = async_register_main(hass, entry.entry_id, _hub_device(coordinator))
    for zone in hub.zones.values():
        async_register_child(hass, entry.entry_id, main, _zone_device(coordinator, zone))
    # Se cierra al descargar y también si falla algo de acá en adelante.
    entry.async_on_unload(coordinator.async_stop)
    entry.async_on_unload(coordinator.emergencies.async_stop)
    await hass.config_entries.async_forward_entry_setups(entry, LOCAL_PLATFORMS)
    await coordinator.triggers.async_start()
    coordinator.async_start_polling()
    from .local.query import async_register as async_register_query

    async_register_query(hass)
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    return True


def _async_remove_repeated_signal(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """0.49.0: "Señal" mostraba lo mismo que "Señal (barras)"; queda solo la de barras."""
    registry = er.async_get(hass)
    for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
        if entity.domain == Platform.SENSOR and entity.unique_id.endswith("_signal") and not (
            entity.unique_id.endswith(("_hub_cellular_signal", "_hub_wifi_signal", "_hub_gsm_signal"))
        ):
            registry.async_remove(entity.entity_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Descarga la integración."""
    if _is_local(entry):
        return await hass.config_entries.async_unload_platforms(entry, LOCAL_PLATFORMS)
    if _is_camera(entry):
        return await hass.config_entries.async_unload_platforms(entry, CAMERA_PLATFORMS)
    if _is_switch(entry):
        return await hass.config_entries.async_unload_platforms(entry, SWITCH_PLATFORMS)
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


def _async_adopt_hubs(
    hass: HomeAssistant, entry: ConfigEntry, coordinator: DahuaAlarmCoordinator
) -> None:
    """Pasa a esta entrada las centrales que antes estaban en otra (una entrada por central).

    Mueve dispositivos y entidades sin borrarlos, así se conservan los entity_id,
    los nombres y lo que los use (automatizaciones, paneles).
    """
    hubs = set(coordinator.hubs)
    if not hubs:
        return
    prefixes = tuple(f"{hub}_" for hub in hubs)

    def ours(identifier: str) -> bool:
        return identifier in hubs or identifier.startswith(prefixes)

    ent_reg = er.async_get(hass)
    dev_reg = dr.async_get(hass)
    for other in hass.config_entries.async_entries(DOMAIN):
        if other.entry_id == entry.entry_id:
            continue
        for item in er.async_entries_for_config_entry(ent_reg, other.entry_id):
            if ours(item.unique_id):
                ent_reg.async_update_entity(item.entity_id, config_entry_id=entry.entry_id)
        for device in dr.async_entries_for_config_entry(dev_reg, other.entry_id):
            if any(domain == DOMAIN and ours(ident) for domain, ident in device.identifiers):
                # Si esta entrada ya creó un duplicado, se borra y se conserva el original.
                for mine in dr.async_entries_for_config_entry(dev_reg, entry.entry_id):
                    if mine.id != device.id and mine.identifiers & device.identifiers:
                        dev_reg.async_remove_device(mine.id)
                async_detach_children(hass, other.entry_id, device.id)
                dev_reg.async_update_device(
                    device.id,
                    add_config_entry_id=entry.entry_id,
                    remove_config_entry_id=other.entry_id,
                )


def _async_remove_old_entities(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Borra entidades reemplazadas en 0.7.0 (la entrada cableada ahora es un dispositivo)."""
    registry = er.async_get(hass)
    for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
        if entity.unique_id.endswith("_external_alarm"):
            registry.async_remove(entity.entity_id)


async def async_remove_config_entry_device(
    hass: HomeAssistant, entry: ConfigEntry, device: dr.DeviceEntry
) -> bool:
    """Permite borrar desde HA una central que ya no está compartida, o un accesorio que ya no existe."""
    if _is_local(entry):
        # Mientras siga en la central volvería a aparecer: solo se borra lo que ya no está.
        hub = getattr(entry, "runtime_data", None) and entry.runtime_data.hub
        if hub is None:
            return False
        base = f"local_{hub.serial}"
        current = {(DOMAIN, base), *((DOMAIN, f"{base}_{zone.key}") for zone in hub.zones.values())}
        return not current & device.identifiers
    if _is_camera(entry):
        return False  # una entrada = una cámara: se borra la entrada
    if _is_switch(entry):
        return False  # el switch y sus puertos se borran con la entrada
    coordinator: DahuaAlarmCoordinator = entry.runtime_data
    data = coordinator.data or {}
    for domain, identifier in device.identifiers:
        if domain != DOMAIN:
            continue
        for hub_id in coordinator.hubs:
            if hub_id in coordinator.not_listed:
                continue  # ya no figura en DoLynk: se puede borrar (central y accesorios)
            if identifier == hub_id:
                return False  # la central sigue compartida
            if identifier.startswith(f"{hub_id}_"):
                accessory_id = identifier[len(hub_id) + 1 :].removesuffix("_ext")
                state = data.get(hub_id)
                if state is None or accessory_id in state.accessories:
                    return False  # el accesorio sigue en la central
    return True


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Al borrar una entrada, se borran sus datos guardados y sus avisos "Central no compartida"."""
    from .local.triggers import trigger_store

    if entry.data.get(CONF_CONNECTION) == CONNECTION_RECORDER:
        from .recorder import saved_store

        await saved_store(hass, entry.entry_id).async_remove()
    await HubCache(hass, entry.entry_id).async_remove()
    await trigger_store(hass, entry.entry_id).async_remove()
    for device_id in parse_device_ids(entry.options.get(CONF_DEVICE_IDS)):
        ir.async_delete_issue(hass, DOMAIN, f"hub_not_shared_{device_id}")
