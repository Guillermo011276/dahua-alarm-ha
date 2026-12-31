"""Estado de una central por conexión local (lectura).

Copyright Guillermo Scarantino. Licencia Apache 2.0.

Datos fijos (se releen cada STATIC_INTERVAL):
- tabla "Alarm": una fila por zona; las usadas tienen dirección de radio (Level1),
  nombre y tipo (SenseMethod: DoorMagnetism, RemoteControl, AlarmBell, ...).
- tabla "AlarmSubSystem": una fila por área (nombre, habilitada, zonas).
- tabla "SmartDevList": configuración de cada equipo de radio (LED, potencia,
  sensibilidad, volumen, entrada auxiliar...), cruzada con la zona por la
  dirección de radio (ShortAddr = Level1).
- Una zona con Level2 = 1 es la entrada cableada (auxiliar) del equipo con el
  mismo Level1: su estado sale del ExternalAlarm de ese equipo.

Escritura de la configuración (de a un cambio por vez): los ajustes de un equipo van
por LowRateWPAN.setAccessoryParam (guardar SmartDevList no llega al equipo); los de una
zona o de la central, releyendo la tabla y guardándola con configManager.setConfig.
- magicBox: modelo, número de serie y versión.

Datos en vivo (cada POLL_INTERVAL):
- LowRateWPAN.getAccessoryStatus: puerta, alarma, tamper, en línea, batería,
  señal y temperatura de cada equipo. Se cruza con la zona por número de serie: la
  ARC3800H recorta el nombre a 16 bytes ("Cámara con PIR 0014" llega "Cámara con PIR ").
- AlarmRegion.getArmMode: modo de cada área (D, p1, T, ...).
"""

from __future__ import annotations

from dataclasses import dataclass, field
import asyncio
from collections import deque
from collections.abc import Awaitable, Callable
import copy
import logging
from math import inf
import time
from typing import Any

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.debounce import Debouncer
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from ..const import (
    DOMAIN,
    CONF_LOCAL_HOST,
    CONF_LOCAL_PASSWORD,
    CONF_LOCAL_PORT,
    CONF_LOCAL_TRANSPORT,
    CONF_LOCAL_USER,
    DEFAULT_LOCAL_PORT,
)
from ..devices import async_entry_devices
from ..catalog import DOOR, detect, is_known, traits_of
from ..emergency import Emergencies, is_emergency
from ..texts import shown
from .connect import async_open
from .dhip import BaseLocalClient, LocalAuthError, LocalBusyError, LocalClosedError, LocalError
from .triggers import TriggerMemory

# Señal con cada evento que manda la central (eventManager.attach).
SIGNAL_LOCAL_EVENT = "dahua_alarm_local_event_{}"

_LOGGER = logging.getLogger(__name__)

# Pausa entre una lectura del estado y la siguiente (cada una tarda ~50 ms). El ciclo es propio:
# DataUpdateCoordinator redondea al segundo entero y, con menos de 1 s, leía en ráfagas sin pausa
# y después quedaba hasta 0,7 s sin leer. Además, cada aviso de la central relee al instante.
POLL_INTERVAL = 0.2  # segundos
RETRY_FIRST = 1  # segundos hasta el primer reintento si la central no contesta (se duplica)
RETRY_MAX = 60
RETRY_BUSY = 300  # usuario bloqueado o en uso: insistir alarga el bloqueo
STATIC_INTERVAL = 300  # segundos
# Equipo nuevo en el estado que todavía no figura en las tablas: se releen cada tanto, pocas veces.
NEW_DEVICE_RETRY = 5  # segundos
NEW_DEVICE_TRIES = 12
# Equipo dado de baja en la central: lecturas completas seguidas sin él antes de borrarlo de HA.
REMOVED_READS = 2
EXTRA_INTERVAL = 5  # estado de la central (red, alimentación, tamper, batería)

# Tablas de configuración de la central que se leen con los datos fijos.
HUB_TABLES = (
    "LightGlobal", "DeviceWorkMode", "AreaArmMode", "PowerFault", "ChassisIntrusion",
    "CloudPlatform", "SystemStatusCheck", "DisableBeepLinkage", "Heartbeat", "SIAAlarmCenter",
    "_TalkbackInfo_", "Sound",
)

# Eventos que son un disparo. AlarmInputSourceSignal no: en local avisa cada puerta que se abre.
TRIGGER_EVENTS = {
    "AlarmLocal", "SOSAlert", "RCEmergencyCall", "TiltAlarm", "ShockAlarm", "DevShiftAlarm", "OverTemperatureAlarm",
}

# Campos de SmartDevList que se escriben con otro nombre (el de getAccessoryInfo).
DEVICE_FIELDS = {
    "RSSI": "PowerRegulation",
    "Sensitivity": "Sensentivity",  # así lo escribe la central
    "Duration": "AlarmDuring",
    "SubSystems": "ControlAreaNum",
}
SUB_1G_RESOLUTIONS = ("640x480", "320x240", "160x120")


@dataclass
class LocalZone:
    """Una zona con equipo de radio emparejado."""

    index: int  # posición en la tabla Alarm (0 = zona 1)
    name: str
    kind: str  # SenseMethod
    address: int  # dirección de radio (Level1)
    areas: list[int] = field(default_factory=list)  # índices de área (0 = área 1)
    level2: int = 0  # 1 = entrada cableada (auxiliar) del equipo con la misma dirección
    parent: str | None = None  # nombre del equipo dueño de la entrada cableada
    model: str = ""
    traits: frozenset[str] = frozenset()  # qué es y qué tiene (catalog.py)
    serial: str = ""  # número de serie del equipo (en una entrada cableada, el del dueño)

    @property
    def is_external(self) -> bool:
        return self.level2 > 0

    @property
    def has_door(self) -> bool:
        """Contacto de puerta. El magnético Plus llega como sensor de golpes: va por modelo."""
        return DOOR in self.traits or self.model.upper().startswith("ARD324")

    @property
    def key(self) -> str:
        """Identificador del equipo en HA: su número de serie.

        El número de zona cambia si se vuelve a emparejar en otro orden; solo se usa
        si la central no informa el número de serie.
        """
        return zone_key(self.serial, self.index, self.level2)

    @property
    def status_key(self) -> str:
        """Clave del estado en LocalState.statuses (la entrada cableada usa la del dueño)."""
        return self.serial or (self.parent if self.is_external else self.name) or ""


def zone_key(serial: str, index: int, level2: int = 0) -> str:
    if not serial:
        return f"zone{index}"
    return serial if not level2 else f"{serial}_ext{level2 if level2 > 1 else ''}"


@dataclass
class LocalHub:
    serial: str
    model: str
    version: str
    zones: dict[int, LocalZone]
    areas: dict[int, str]  # índice -> nombre (solo las habilitadas)
    zone_rows: dict[int, dict[str, Any]] = field(default_factory=dict)  # tabla Alarm
    devices: dict[int, tuple[int, dict[str, Any]]] = field(default_factory=dict)  # dirección -> (fila, SmartDevList)
    extra: dict[str, Any] = field(default_factory=dict)  # estado de la central (getDevStatus, batería, señal)
    # Equipos de tipo nuevo que no contestaron qué son: no se les borra ninguna entidad.
    partial: set[str] = field(default_factory=set)
    config: dict[str, Any] = field(default_factory=dict)  # tablas de configuración de la central


@dataclass
class LocalState:
    statuses: dict[str, dict[str, Any]]  # número de serie (o nombre, si no lo informa) -> estado
    arm_modes: dict[int, str]  # índice de área -> modo
    # Cambia cada vez que se releen datos de la central (fijos, red/batería o un ajuste
    # escrito), para que las entidades se actualicen aunque los equipos no cambien.
    hub_version: int = 0


class LocalCoordinator(DataUpdateCoordinator[LocalState]):
    """Mantiene una conexión abierta y lee la central cada 0,2 s."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=f"Dahua local {entry.data[CONF_LOCAL_HOST]}",
            update_interval=None,  # ver async_start_polling
            config_entry=entry,
            # Releer apenas llega un aviso, sin la espera de 10 s que HA pone por defecto.
            request_refresh_debouncer=Debouncer(hass, _LOGGER, cooldown=0, immediate=True),
            # Solo avisa a las entidades si algo cambió (con 5 lecturas por segundo).
            always_update=False,
        )
        self._entry = entry
        self.client: BaseLocalClient | None = None
        self.hub: LocalHub | None = None
        self.main_device_id: str | None = None
        # -inf y no 0: time.monotonic() cuenta desde que arrancó la máquina, así que con 0 lo
        # vencido no se notaba durante los primeros STATIC_INTERVAL segundos.
        self._static_at = -inf
        self._connect_lock = asyncio.Lock()  # una sola conexión, aunque dos tareas la pidan juntas
        self._stopped = False
        self._busy = False
        self._write_lock = asyncio.Lock()
        self.arm_lock = asyncio.Lock()  # armar y desarmar: una orden por vez (ver panel.py)
        self.notifications: deque[dict[str, Any]] = deque(maxlen=30)
        self._extra_at = -inf
        self._hub_version = 0
        self.triggered_areas: set[int] = set()  # áreas armadas con un disparo, hasta que se desarman
        self.triggers = TriggerMemory(hass, self, entry.entry_id)
        self.emergencies = Emergencies(hass, self.async_update_listeners)
        self._new_tries: dict[str, int] = {}  # SN sin zona -> relecturas hechas
        self._known_serials: set[str] = set()  # equipos de esta central que HA tiene registrados
        self._missing: dict[str, int] = {}  # SN que la central ya no informa -> lecturas completas sin él
        self._missing_tries: dict[str, int] = {}  # SN -> relecturas adelantadas

    @property
    def event_signal(self) -> str:
        return SIGNAL_LOCAL_EVENT.format(self._entry.entry_id)

    @callback
    def async_start_polling(self) -> None:
        """Lee el estado sin parar, con pausas parejas; si la central no contesta, espera cada vez más."""
        if self._entry.pref_disable_polling:
            return
        self._entry.async_create_background_task(self.hass, self._async_poll(), f"{self.name} lectura")

    async def _async_poll(self) -> None:
        wait: float = RETRY_FIRST
        while not self._stopped:
            if self.last_update_success:
                await asyncio.sleep(POLL_INTERVAL)
                wait = RETRY_FIRST
            else:
                if isinstance(self.last_exception, ConfigEntryAuthFailed):
                    return  # clave incorrecta: HA pide la nueva y recarga la entrada
                await asyncio.sleep(RETRY_BUSY if self._busy else wait)
                wait = min(wait * 2, RETRY_MAX)
            await self.async_refresh()
            self.triggers.async_check()

    async def async_stop(self) -> None:
        """Cierra la conexión y no deja que nadie la vuelva a abrir (entrada descargada)."""
        self._stopped = True
        async with self._connect_lock:
            await self.async_close()

    async def _async_client(self) -> BaseLocalClient:
        async with self._connect_lock:
            if self._stopped:
                raise LocalClosedError("sin conexión con la central")
            if self.client is not None and getattr(self.client, "alive", True) is False:
                await self.async_close()
            if self.client is None:
                data = self._entry.data
                self._busy = False
                try:
                    client = await async_open(
                        data[CONF_LOCAL_HOST],
                        int(data.get(CONF_LOCAL_PORT) or DEFAULT_LOCAL_PORT),
                        data[CONF_LOCAL_USER],
                        data[CONF_LOCAL_PASSWORD],
                        data.get(CONF_LOCAL_TRANSPORT),
                    )
                except LocalBusyError:
                    self._busy = True
                    raise
                self.client = client
                await self._async_attach_events(client)
            return self.client

    async def _async_attach_events(self, client: BaseLocalClient) -> None:
        """Pide a la central que mande cada evento en el momento (solo DHIP)."""
        if not hasattr(client, "on_notify"):
            return
        client.on_notify = self._on_notify
        try:
            await client.async_call("eventManager.attach", {"codes": ["All"]})
            _LOGGER.debug("Central local: eventos en vivo activados")
        except LocalError as err:
            _LOGGER.warning("La central no aceptó los eventos en vivo: %s", err)
        # Avisos de cambios en los equipos (para relevar el formato de la configuración).
        for method, params in (("LowRateWPAN.attachAccessoryInfo", {}), ("LowRateWPAN.attach", {})):
            try:
                reply = await client.async_call(method, params)
                self.notifications.append({"attach": method, "reply": reply})
            except LocalError as err:
                self.notifications.append({"attach": method, "error": str(err), "code": err.code})

    def _on_notify(self, message: dict[str, Any]) -> None:
        """Aviso de la central (lo llama el lector de la conexión, en el loop de HA)."""
        params = message.get("params") or {}
        events = params.get("eventList") if isinstance(params, dict) else None
        if not isinstance(events, list):
            # Otro aviso (por ejemplo, cambios en un equipo): se guarda para relevarlo.
            self.notifications.append({"time": time.time(), "message": message})
            # Un equipo cambió (ej. puerta abierta): releer ya.
            self._entry.async_create_task(self.hass, self.async_request_refresh())
            return
        for event in events:
            if isinstance(event, dict) and event.get("Code"):
                self._track_trigger(event)
                async_dispatcher_send(self.hass, self.event_signal, event)
        # Relee el estado ya (sin esperar la próxima vuelta).
        self._entry.async_create_task(self.hass, self.async_request_refresh())

    def _track_trigger(self, event: dict[str, Any]) -> None:
        """Disparo con el área armada: el panel queda en "Disparada" hasta desarmar, como por DoLynk."""
        if event.get("Code") in ("AreaArmModeChange", "AlarmClear") and self.hub is not None:
            details = event.get("Data") if isinstance(event.get("Data"), dict) else {}
            for index, name in self.hub.areas.items():
                # Desde el llavero viene sin el nombre: "Index" es el número de área.
                if name == details.get("AreaName") if details.get("AreaName") else index == event.get("Index"):
                    self.emergencies.clear(index)
            return
        if event.get("Code") not in TRIGGER_EVENTS or event.get("Action") == "Stop":
            return
        if self.hub is None or self.data is None:
            return
        from .events import event_zone  # events.py importa de este archivo

        details = event.get("Data") if isinstance(event.get("Data"), dict) else {}
        areas = [index for index, name in self.hub.areas.items() if name == details.get("AreaName")]
        zone = event_zone(self, event)
        if not areas:
            areas = list(zone.areas) if zone is not None else []
        zone_24h = zone is not None and self.hub.zone_rows.get(zone.index, {}).get("DefenceAreaType") == "Fullday"
        if is_emergency(str(event.get("Code")), zone.kind if zone is not None else "", zone_24h):
            for index in areas:
                if self.data.arm_modes.get(index, "D") == "D":
                    self.emergencies.start(index)
        armed = {index for index in areas if self.data.arm_modes.get(index, "D") != "D"}
        if armed - self.triggered_areas:
            self.triggered_areas |= armed
            self.triggers.async_check()
            self.async_update_listeners()

    async def async_close(self) -> None:
        if self.client is not None:
            client, self.client = self.client, None
            await client.async_close()

    async def _async_update_data(self) -> LocalState:
        try:
            client = await self._async_client()
            fresh = False  # en esta vuelta se releyeron las tablas de la central
            if self.hub is None or time.monotonic() - self._static_at > STATIC_INTERVAL:
                previous = self.hub
                self.hub = await self._async_read_static(client)
                self.hub.extra = previous.extra if previous is not None else {}
                self._reload_if_changed(previous)
                self._static_at = time.monotonic()
                fresh = True
                if self.hub != previous:
                    self._hub_version += 1
            status = await client.async_call("LowRateWPAN.getAccessoryStatus")
            arm = await client.async_call("AlarmRegion.getArmMode")
            if time.monotonic() - self._extra_at > EXTRA_INTERVAL:
                self._extra_at = time.monotonic()
                extra = await self._async_read_extra(client)
                if extra != self.hub.extra:
                    self.hub.extra = extra
                    self._hub_version += 1
        except LocalAuthError as err:
            # Sin reintentos: insistir con una clave mala puede bloquear el usuario de la central.
            await self.async_close()
            raise ConfigEntryAuthFailed(shown(self.hass, f"La central rechazó el ingreso: {err}")) from err
        except (LocalError, OSError, TimeoutError) as err:
            # Se cierra y en la próxima vuelta se reconecta.
            await self.async_close()
            raise UpdateFailed(shown(self.hass, f"Sin respuesta de la central: {err}")) from err
        items = (status.get("params") or {}).get("Status") or []
        self._drop_removed(items, fresh)
        statuses = self._match_statuses(items)
        modes = {
            index: str(item.get("Mode"))
            for index, item in enumerate((arm.get("params") or {}).get("armMode") or [])
            if isinstance(item, dict)
        }
        self.triggered_areas = {index for index in self.triggered_areas if modes.get(index, "D") != "D"}
        return LocalState(statuses=statuses, arm_modes=modes, hub_version=self._hub_version)

    def _match_statuses(self, items: list[Any]) -> dict[str, dict[str, Any]]:
        """Estado de cada equipo por número de serie.

        El nombre puede venir recortado o estar repetido, así que solo se usa si la
        central no informa los números de serie. Un equipo sin zona es uno recién
        emparejado: se adelanta la relectura de las tablas.
        """
        known = {z.status_key for z in self.hub.zones.values() if not z.is_external}
        statuses: dict[str, dict[str, Any]] = {}
        for item in items:
            if not isinstance(item, dict):
                continue
            serial = str(item.get("SN") or "")
            key = serial if serial in known else str(item.get("Name") or serial)
            if not key:
                continue
            if key not in known and serial:
                key = serial
            statuses[key] = item
            if serial and key not in known:
                tries = self._new_tries.get(serial, 0)
                if tries < NEW_DEVICE_TRIES and time.monotonic() - self._static_at > NEW_DEVICE_RETRY:
                    self._new_tries[serial] = tries + 1
                    self._static_at = -inf
        return statuses

    def _registered_devices(self) -> dict[str, list[str]]:
        """Dispositivos de HA de cada equipo de la central, por número de serie (el equipo y su entrada cableada)."""
        found: dict[str, list[str]] = {}
        if self.hub is None or not self.hub.serial:
            return found
        base = f"local_{self.hub.serial}_"
        for device in async_entry_devices(self.hass, self._entry.entry_id):
            for domain, ident in device.identifiers:
                key = ident.removeprefix(base)
                # Sin número de serie (identificado por zona) no se puede saber si es el mismo.
                if domain == DOMAIN and key != ident and not key.startswith("zone"):
                    found.setdefault(key.split("_ext")[0], []).append(device.id)
        return found

    @callback
    def _drop_removed(self, items: list[Any], fresh: bool) -> None:
        """Borra de HA los equipos que se dieron de baja en la central (DMSS).

        Un equipo sin señal o sin pila sigue en las tablas de la central: ese no se borra. Se
        borra solo si falta a la vez en el estado, en las zonas y en SmartDevList, en
        REMOVED_READS lecturas completas seguidas. Si la central contesta una lista vacía no se
        borra nada: puede ser una respuesta incompleta. Una lectura fallida no llega hasta acá.
        """
        listed = {str(item["SN"]) for item in items if isinstance(item, dict) and item.get("SN")}
        in_tables = {str(row.get("SN")) for _index, row in self.hub.devices.values()}
        in_tables |= {zone.serial for zone in self.hub.zones.values() if zone.serial}
        if fresh:
            self._known_serials = in_tables | set(self._registered_devices())
        if not listed or not self.hub.devices:
            self._missing.clear()
            return
        gone = self._known_serials - listed
        for serial in set(self._missing) | set(self._missing_tries):
            if serial not in gone:
                self._missing.pop(serial, None)
                self._missing_tries.pop(serial, None)
        if not gone:
            return
        if fresh:
            for serial in gone:
                if serial in in_tables:
                    self._missing.pop(serial, None)
                    continue
                self._missing[serial] = self._missing.get(serial, 0) + 1
                if self._missing[serial] >= REMOVED_READS:
                    self._remove_accessory(serial)
            return
        # Se adelanta la relectura de las tablas, para no esperar STATIC_INTERVAL.
        if time.monotonic() - self._static_at > NEW_DEVICE_RETRY:
            pending = [serial for serial in gone if self._missing_tries.get(serial, 0) < NEW_DEVICE_TRIES]
            for serial in pending:
                self._missing_tries[serial] = self._missing_tries.get(serial, 0) + 1
            if pending:
                self._static_at = -inf

    @callback
    def _remove_accessory(self, serial: str) -> None:
        """Borra el equipo y sus entidades. HA recuerda sus nombres por si se vuelve a emparejar."""
        registry = dr.async_get(self.hass)
        for device_id in self._registered_devices().get(serial, []):
            _LOGGER.info("Central local: el equipo %s ya no está en la central; se borra de Home Assistant", serial)
            registry.async_remove_device(device_id)
        self._known_serials.discard(serial)
        self._missing.pop(serial, None)
        self._missing_tries.pop(serial, None)

    def _reload_if_changed(self, previous: LocalHub | None) -> None:
        """Equipo agregado, borrado o renombrado, o área nueva: se recarga la entrada para crear lo que falte."""

        from .settings import applicable_settings  # settings.py importa de este archivo

        def layout(hub: LocalHub) -> tuple[Any, ...]:
            return (
                # Un ajuste que empieza o deja de aplicar (bloqueo del teclado, vía de las fotos...).
                applicable_settings(hub),
                sorted((z.index, z.name, z.kind, z.address, z.level2, z.serial) for z in hub.zones.values()),
                sorted(hub.areas.items()),
            )

        if previous is None or layout(previous) == layout(self.hub):
            return
        if self._entry.state is ConfigEntryState.LOADED:
            _LOGGER.info("Central local: cambiaron los equipos o las áreas; se recarga la entrada")
            self.hass.config_entries.async_schedule_reload(self._entry.entry_id)

    async def _async_read_extra(self, client: BaseLocalClient) -> dict[str, Any]:
        """Estado de la central: red, alimentación, tamper, SIM, batería y señales.

        UnifiedInfoCollect.getDevStatus trae lo mismo que DoLynk informa de la central
        (y además el piso de ruido de radio).
        """
        extra: dict[str, Any] = {}
        try:
            extra["dev"] = ((await client.async_call("UnifiedInfoCollect.getDevStatus")).get("params") or {}).get("Status") or {}
        except LocalError:
            pass
        for key, method in (("battery", "LowRateWPAN.getHostBattery"), ("cellular", "LowRateWPAN.getHostCellulSignal")):
            try:
                extra[key] = (await client.async_call(method)).get("params") or {}
            except LocalError:
                pass
        return extra

    async def _async_read_static(self, client: BaseLocalClient) -> LocalHub:
        async def params(method: str, args: Any = None) -> dict[str, Any]:
            return (await client.async_call(method, args)).get("params") or {}

        serial = str((await params("magicBox.getSerialNo")).get("sn") or "")
        model = str((await params("magicBox.getDeviceType")).get("type") or "")
        version = (await params("magicBox.getSoftwareVersion")).get("version") or {}
        version_text = str(version.get("Version") or "") if isinstance(version, dict) else str(version)
        zone_rows = (await params("configManager.getConfig", {"name": "Alarm"})).get("table") or []
        dev_rows = await self._async_read_devices(params)
        area_rows = (await params("configManager.getConfig", {"name": "AlarmSubSystem"})).get("table") or []
        hub_config: dict[str, Any] = {}
        for table in HUB_TABLES:
            try:
                hub_config[table] = (await params("configManager.getConfig", {"name": table})).get("table")
            except LocalError:
                pass

        zones: dict[int, LocalZone] = {}
        for index, row in enumerate(zone_rows):
            if not isinstance(row, dict):
                continue
            address = row.get("Level1")
            kind = row.get("SenseMethod")
            if not isinstance(address, int) or address < 0 or not kind:
                continue
            zones[index] = LocalZone(
                index,
                str(row.get("Name") or f"Zona {index + 1}"),
                str(kind),
                address,
                level2=int(row.get("Level2") or 0),
            )
        devices: dict[int, tuple[int, dict[str, Any]]] = {}
        for index, row in enumerate(dev_rows):
            if isinstance(row, dict) and row.get("SN") and isinstance(row.get("ShortAddr"), int):
                devices[row["ShortAddr"]] = (index, row)
        owners = {z.address: z.name for z in zones.values() if not z.is_external}
        for zone in zones.values():
            if zone.address in devices:
                zone.serial = str(devices[zone.address][1]["SN"])
                zone.model = str(devices[zone.address][1].get("Model") or "")
            if zone.is_external:
                zone.parent = owners.get(zone.address)
        partial = await self._async_read_traits(params, zones, devices)
        areas: dict[int, str] = {}
        for index, row in enumerate(area_rows):
            if not isinstance(row, dict) or not row.get("Enable"):
                continue
            areas[index] = str(row.get("Name") or f"Área {index + 1}")
            for zone_index in row.get("Zone") or []:
                if zone_index in zones:
                    zones[zone_index].areas.append(index)
        _LOGGER.info(
            "Central local %s (%s): %s equipos, %s áreas", model, serial, len(zones), len(areas)
        )
        return LocalHub(
            serial,
            model,
            version_text,
            zones,
            areas,
            zone_rows={i: r for i, r in enumerate(zone_rows) if i in zones and isinstance(r, dict)},
            devices=devices,
            partial=partial,
            config=hub_config,
        )

    async def _async_read_traits(
        self,
        params: Callable[..., Awaitable[dict[str, Any]]],
        zones: dict[int, LocalZone],
        devices: dict[int, tuple[int, dict[str, Any]]],
    ) -> set[str]:
        """Completa los rasgos de cada equipo. Devuelve los de tipo nuevo que no contestaron.

        A un equipo de tipo desconocido se le pide además getAccessoryInfo, que dice si es una
        zona de detección. Si esa lectura falla se conservan los rasgos que ya se le conocían.
        """
        partial: set[str] = set()
        before = {z.serial: z.traits for z in self.hub.zones.values() if z.serial} if self.hub is not None else {}
        for zone in zones.values():
            if zone.is_external:
                continue
            row = devices.get(zone.address, (0, {}))[1]
            info: dict[str, Any] = {}
            if zone.serial and not is_known(zone.kind):
                try:
                    reply = await params("LowRateWPAN.getAccessoryInfo", {"Condition": {"SN": [zone.serial]}})
                    info = next((x for x in reply.get("Info") or [] if isinstance(x, dict)), {})
                except LocalClosedError:
                    raise
                except LocalError as err:
                    _LOGGER.debug("%s: sin getAccessoryInfo: %s", zone.name, err)
                if not info:
                    partial.add(zone.serial)
            zone.traits = traits_of(zone.kind, detect(row, info))
            if zone.serial in partial:
                zone.traits |= before.get(zone.serial, frozenset())
        return partial

    async def _async_read_devices(self, params: Callable[..., Awaitable[dict[str, Any]]]) -> list[Any]:
        """Tabla SmartDevList. De ahí sale el número de serie que identifica a cada equipo en HA.

        Si falla y los equipos ya eran conocidos, no se sigue: sin la serie, HA los tomaría
        por equipos nuevos y duplicaría todas las entidades.
        """
        for attempt in range(2):
            try:
                return (await params("configManager.getConfig", {"name": "SmartDevList"})).get("table") or []
            except LocalClosedError:
                raise
            except LocalError as err:
                _LOGGER.debug("Sin tabla SmartDevList: %s", err)
                if attempt == 0:
                    await asyncio.sleep(0.5)
        if self.hub is not None and self.hub.devices:
            return self._device_rows(self.hub)
        if any(
            domain == DOMAIN and "_" in (key := ident.removeprefix("local_")) and "_zone" not in key
            for device in async_entry_devices(self.hass, self._entry.entry_id)
            for domain, ident in device.identifiers
        ):
            raise LocalError("la central no informó la lista de equipos")
        return []

    @staticmethod
    def _device_rows(hub: LocalHub) -> list[Any]:
        rows: list[Any] = [None] * (max(index for index, _row in hub.devices.values()) + 1)
        for index, row in hub.devices.values():
            rows[index] = row
        return rows

    # ---- escritura de configuración ----

    async def _async_reread(self, table: str) -> Any:
        """Relee una tabla después de guardarla (la central a veces corta justo después)."""
        for attempt in range(2):
            try:
                client = await self._async_client()
                return ((await client.async_call("configManager.getConfig", {"name": table})).get("params") or {}).get("table")
            except (LocalClosedError, TimeoutError, OSError):
                await self.async_close()
                if attempt:
                    raise
                await asyncio.sleep(1)
        return None

    async def async_write_table(self, table: str, mutate) -> Any:
        """Cambia una tabla de la central completa (las de la central: funciones, heartbeat...)."""
        async with self._write_lock:
            client = await self._async_client()
            current = ((await client.async_call("configManager.getConfig", {"name": table})).get("params") or {}).get("table")
            if current is None:
                raise LocalError(f"{table}: la central no la informa")
            new = copy.deepcopy(current)
            mutate(new)
            await client.async_call("configManager.setConfig", {"name": table, "table": new, "options": []})
            saved = await self._async_reread(table)
            if self.hub is not None:
                self.hub.config[table] = saved
                self._hub_version += 1
            _LOGGER.info("Central local: %s guardada", table)
            return saved

    async def async_write_device(self, address: int, field: str, mutate, applied) -> dict[str, Any]:
        """Cambia un ajuste de un equipo con LowRateWPAN.setAccessoryParam (llega al equipo).

        Se lee el valor actual del campo, se cambia y se manda solo ese campo. La central
        contesta que sí aunque no conozca el campo, así que se relee la tabla y `applied`
        dice si el cambio quedó. Devuelve la fila guardada de SmartDevList.
        """
        async with self._write_lock:
            client = await self._async_client()
            row = (self.hub.devices.get(address) if self.hub else None) or (0, {})
            serial = str(row[1].get("SN") or "")
            if not serial:
                raise LocalError("la central no informa el número de serie del equipo")
            reply = await client.async_call("LowRateWPAN.getAccessoryInfo", {"Condition": {"SN": [serial]}})
            infos = (reply.get("params") or {}).get("Info") or [{}]
            name = DEVICE_FIELDS.get(field, field)
            source = infos[0] if name in infos[0] else row[1]
            value = {field: copy.deepcopy(source.get(name if source is infos[0] else field))}
            mutate(value)
            sent = value[field]
            if field == "OverTemperatureAlarm":
                # La central solo acepta prender o apagar; los límites los rechaza.
                sent = {"Enable": bool(sent.get("Enable"))}
            elif field == "ImageInfo" and sent.get("TransmissionPath") == "Sub-1G":
                if sent.get("ResolutionName") not in SUB_1G_RESOLUTIONS:
                    sent["ResolutionName"] = SUB_1G_RESOLUTIONS[0]
            # En la lectura la serie va en una lista; al escribir, como texto suelto.
            await client.async_call(
                "LowRateWPAN.setAccessoryParam", {"Condition": {"SN": serial}, "Info": {name: sent}}
            )
            for wait in (0, 0.5, 1, 2):
                await asyncio.sleep(wait)
                rows = await self._async_reread("SmartDevList") or []
                for index, saved in enumerate(rows):
                    if isinstance(saved, dict) and saved.get("SN") == serial:
                        if self.hub is not None:
                            self.hub.devices[address] = (index, saved)
                        if applied(saved):
                            self._hub_version += 1
                            _LOGGER.info("Central local: %s de %s guardado", field, serial)
                            return saved
            raise LocalError("la central no aplicó el cambio")

    async def async_write_row(self, table: str, index: int, mutate) -> dict[str, Any]:
        """Cambia una fila de una tabla de configuración y devuelve la fila guardada.

        Se hace de a un cambio por vez: se relee la tabla completa, se aplica el
        cambio sobre la fila y se guarda. Primero se intenta guardar solo la fila
        ("Tabla[i]"); si la central no lo acepta, se guarda la tabla entera.
        """
        async with self._write_lock:
            client = await self._async_client()
            reply = await client.async_call("configManager.getConfig", {"name": table})
            rows = (reply.get("params") or {}).get("table")
            if not isinstance(rows, list) or index >= len(rows) or not isinstance(rows[index], dict):
                raise LocalError(f"{table}[{index}]: fila inexistente")
            row = copy.deepcopy(rows[index])
            mutate(row)
            try:
                await client.async_call(
                    "configManager.setConfig", {"name": f"{table}[{index}]", "table": row, "options": []}
                )
            except LocalError as err:
                _LOGGER.debug("%s[%s] por fila rechazado (%s); se guarda la tabla", table, index, err)
                rows[index] = row
                await client.async_call(
                    "configManager.setConfig", {"name": table, "table": rows, "options": []}
                )
            saved = (await self._async_reread(table))[index]
            if self.hub is not None:
                if table == "SmartDevList" and isinstance(saved.get("ShortAddr"), int):
                    self.hub.devices[saved["ShortAddr"]] = (index, saved)
                elif table == "Alarm":
                    self.hub.zone_rows[index] = saved
                self._hub_version += 1
            _LOGGER.info("Central local: %s[%s] guardada", table, index)
            return saved
