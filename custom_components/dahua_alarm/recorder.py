"""Grabador (NVR, XVR) por la red local, sin nube.

Copyright Guillermo Scarantino. Licencia Apache 2.0.

Una sola sesión por el puerto 37777 para el grabador y todos sus canales. Cada canal es un
coordinador propio que usa esa sesión, así tiene las mismas entidades que una cámara directa.
Medido con un DHI-NVR2108HS-I2 y un DHI-NVR4232-4KS2/L con 28 cámaras.
"""

from __future__ import annotations

import asyncio
from collections import defaultdict
from collections.abc import Awaitable
from copy import deepcopy
from dataclasses import asdict
from datetime import datetime, timedelta
import logging
import re
import time
from typing import Any
from urllib.parse import quote

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import CONF_LOCAL_HOST, CONF_LOCAL_PASSWORD, CONF_LOCAL_USER, DOMAIN
from .devices import async_register_child, child_info, info_fields
from .intercom import NOISE
from .ipc_base import ABILITIES, CameraBaseCoordinator, CameraData
from .ipc_control import (
    _MISSING,
    DETECTION_NUMBERS,
    IMAGE_NUMBERS,
    SETTINGS,
    CameraControl,
    Choice,
    Number,
    Table,
    _field,
)
from .ipc_lan import RTSP_PORT, LanCameraCoordinator
from .local.dhip import LocalClosedError, LocalError
from .local.legacy import LegacyClient

_LOGGER = logging.getLogger(__name__)

TITLE = "Dahua Recorder (Local)"
CLASSES = ("NVR", "XVR", "HCVR", "DVR", "EVS")
# Los ajustes de los canales se leen de fondo, de a una consulta: el grabador le pregunta a cada
# cámara, y con 28 llegó a tardar 9 s por tabla con el procesador al 90 %. Cada cuánto se repite
# depende de lo que le costó la última vuelta: uno chico, cada 5 min; uno grande, cada más de una hora.
DETAILS_INTERVAL = 300
DETAILS_COST = 120  # veces lo que duró la última vuelta
CHANGE_COST = 10  # lo mismo, cuando avisa que algo cambió
DETAILS_DELAY = 60  # con los ajustes guardados en disco no hay apuro al arrancar
DETAILS_TIMEOUT = 45
MAX_PAUSE = 5
SLOW_TTL = 900
STORE_VERSION = 1
OLDEST_INTERVAL = 6 * 3600
CLOCK_INTERVAL = 3600
CLOCK_DRIFT = 10  # segundos de diferencia que se dejan pasar
CLOCK_SHAPE = "%Y-%m-%d %H:%M:%S"
OLDEST_DAYS = 1024  # hasta cuántos días atrás se busca la primera grabación
FILES_PAGE = 64  # con más, contesta vacío sin avisar
FILES_MAX = 1500
NO_FILES = 285409284
OLD_NO_FILES = 268894210  # en los viejos, el mismo error que una función que no existe
# Nombre de fábrica de un canal: no dice nada.
DEFAULT_TITLE = re.compile(r"^(channel|canal|cam|camera|ch|通道)\s*\d*$", re.IGNORECASE)
TITLE_LENGTH = 63
RECORD_NOISE = {"recorddelete", "recordupdate", "rtspsessionstate"}
# Avisos del grabador que tienen interruptor y zumbador propios.
_ALERTS = {
    "NoDisk": "StorageNotExist", "DiskFailure": "StorageFailure", "DiskSpace": "StorageLowSpace",
    "Network": "NetAbort", "Ip": "IPConflict", "Login": "LoginFailureAlarm",
}
# Cosas de una cámara que en un canal no corresponden: la grabación la maneja el grabador y el audio es de cada cámara.
SKIPPED = ("localRecord", "noiseFilter")


def saved_store(hass: HomeAssistant, entry_id: str) -> Store[dict[str, Any]]:
    """Últimos ajustes leídos de los canales."""
    return Store(hass, STORE_VERSION, f"{DOMAIN}.recorder_{entry_id}", private=True)


def is_recorder(device_class: str, model: str) -> bool:
    name = model.upper().removeprefix("DHI-").removeprefix("DH-")
    return device_class.upper() in CLASSES or name.startswith(CLASSES)


class RebootDay(Choice):
    """Reinicio programado: el día y el permiso son dos campos y tienen que ir juntos."""

    def read(self, table: Table) -> str | None:
        return super().read(table) if table["AutoRebootEnable"] else "never"

    def write(self, table: Table, option: str) -> None:
        super().write(table, option)
        table["AutoRebootEnable"] = option != "never"


REBOOT_DAYS = {
    -1: "never", 7: "daily", 1: "monday", 2: "tuesday", 3: "wednesday", 4: "thursday", 5: "friday", 6: "saturday",
    0: "sunday",
}


class RecorderControl(CameraControl):
    """Ajustes del propio grabador."""

    settings = {
        **{f"alert{key}": (table, *_field("Enable")) for key, table in _ALERTS.items()},
        **{f"beep{key}": (table, *_field("EventHandler", "BeepEnable")) for key, table in _ALERTS.items()},
        "overwrite": ("StorageGroup", *_field(0, "OverWrite")),
        # Al agregar una cámara, el grabador se la pasa sola a H.265.
        "autoH265": ("SyncLocalityConfig", *_field("H265Enable")),
    }
    number_fields = {
        "nvr_low_space": Number("StorageLowSpace", ("LowerLimit",), 1, 99),
        "nvr_keep_days": Number("StorageGroup", (0, "FileHoldTime"), 0, 400),
        "nvr_reboot_hour": Number("AutoMaintain", ("AutoRebootHour",), 0, 23),
    }
    choice_fields: dict[str, Choice] = {
        "nvr_reboot_day": RebootDay("AutoMaintain", REBOOT_DAYS, lambda table: [table], "AutoRebootDay")
    }
    extra_tables = ()

    async def async_read(self) -> tuple[dict[str, bool], int | None]:
        if self._offered is None:
            choices = {key: list(field.options.values()) for key, field in self.choice_fields.items()}
            self._offered = choices, set(self.number_fields)
        return await super().async_read()


class ChannelControl(CameraControl):
    """Ajustes de una cámara a través del grabador."""

    has_lenses = False

    settings = {key: item for key, item in SETTINGS.items() if key not in SKIPPED}
    number_fields = {**IMAGE_NUMBERS, **DETECTION_NUMBERS}  # el audio es de la cámara: directo
    choice_fields = {
        **CameraControl.choice_fields,
        "nvr_record_mode": Choice("RecordMode", {0: "auto", 1: "on", 2: "off"}, lambda table: [table[0]]),
    }

    def __init__(self, recorder: RecorderCoordinator, channel: int) -> None:
        super().__init__(recorder.local)
        self.channel = channel
        self._recorder = recorder
        self._speaker: bool | None = None
        self._presets: dict[int, str] | None = None
        self._presets_at = 0.0

    async def _table(self, name: str) -> Any:
        """La fila de este canal, como si fuera la tabla de una cámara sola."""
        return [await self._recorder.async_row(name, self.channel)]

    async def _save(self, name: str, table: Any) -> None:
        # El grabador rechaza por tamaño la tabla de todos los canales: va solo la de este.
        await self._call(
            "configManager.setConfig", {"name": name, "table": table[0], "channel": self.channel, "options": []}
        )
        self._recorder.forget(name, self.channel)

    def _forget(self, name: str) -> None:
        self._recorder.forget(name, self.channel)

    async def _async_change(self, name: str, change: Any, done: Any) -> None:
        def fresh(table: Any) -> bool:
            if done(table):
                return True
            self._recorder.forget(name, self.channel)
            return False

        self._recorder.forget(name, self.channel)
        await super()._async_change(name, change, fresh)

    async def async_rename(self, name: str) -> None:
        def write(table: Any) -> None:
            table[0]["Name"] = name

        await self._async_change("ChannelTitle", write, lambda table: table[0]["Name"] == name)

    async def async_read(self) -> tuple[dict[str, bool], int | None]:
        found = await super().async_read()
        mode = self.choice_fields["nvr_record_mode"]
        try:
            self.choices["nvr_record_mode"] = mode.read(await self._table("RecordMode"))
            self.options = {**self.options, "nvr_record_mode": list(mode.options.values())}
        except LocalClosedError:
            raise
        except (LocalError, *_MISSING):
            pass
        return found

    async def async_has_speaker(self) -> bool:
        if self._speaker is None:
            self._speaker = await super().async_has_speaker()
        return self._speaker

    async def async_presets(self) -> dict[int, str]:
        """Solo se le pregunta de vez en cuando: son dos consultas por canal."""
        if not self._presets_at or time.monotonic() - self._presets_at > SLOW_TTL:
            self._presets_at = time.monotonic()
            self._presets = None
            caps = await self._declared("ptz.getCurrentProtocolCaps", {"channel": self.channel}, "caps")
            if caps.get("Pan") or caps.get("Tile"):
                self._presets = await super().async_presets()
        if self._presets is None:
            raise LocalError("no se mueve")
        return self._presets

    async def async_save_preset(self, index: int, name: str) -> None:
        await super().async_save_preset(index, name)
        self._presets_at = 0.0

    async def async_storage(self) -> tuple[str, float | None]:
        raise LocalError("el disco es del grabador")

    async def async_restart(self) -> None:
        raise LocalError("reiniciaría el grabador")


class ChannelCoordinator(LanCameraCoordinator):
    """Una cámara vista a través del grabador."""

    def __init__(self, recorder: RecorderCoordinator, channel: int) -> None:
        entry = recorder.config_entry
        CameraBaseCoordinator.__init__(self, recorder.hass, entry, f"canal {channel + 1}", 0)
        self.update_interval = None  # lo actualiza el grabador
        self.recorder = recorder
        self.channel = channel
        self.local = recorder.local
        self.control = ChannelControl(recorder, channel)
        self.device_id = f"{recorder.device_id}_{channel + 1}"
        self.uid = f"{recorder.uid}_ch{channel + 1}"
        self._identity: dict[str, Any] = {}
        self._reread = None
        self._picture_at = 0.0
        self._light_until = {}
        self._lens_pictures = {}
        self.recording: bool | None = None
        self.detailed = False  # ya se leyeron sus ajustes
        self.dome = None  # el zoom óptico se maneja agregando la cámara directa
        self._dome_unknown = False

    @property
    def online(self) -> bool:
        return self.recorder.states.get(self.channel) in ("Connected", None)

    @callback
    def async_status(self) -> None:
        """Lo que ya se sabe sin preguntarle nada a la cámara. Los ajustes llegan después."""
        self._identity = self.recorder.identity(self.channel)
        data = self.data or self.recorder.restore(self) or CameraData()
        data.details = {
            **self._identity,
            "deviceStatus": "online" if self.online else "offline",
            "deviceAbility": data.details.get("deviceAbility") or "Recorded",
        }
        self.async_set_updated_data(data)

    @callback
    def _check_rules(self, data: CameraData) -> None:
        """Con un nombre de regla nuevo se vuelve a cargar, pero recién con todo leído y guardado."""
        old = self.data.rules if self.data is not None else {}
        if any(index in old and old[index][0] != name for index, (name, _on) in data.rules.items()):
            self.recorder.reload_after_details = True

    @property
    def analog(self) -> bool:
        return self.channel in self.recorder.analog

    @property
    def serial(self) -> str:
        return str(self._identity.get("serial") or "")

    @property
    def direct(self) -> bool:
        """La misma cámara ya está agregada directa: acá sus ajustes vienen deshabilitados."""
        return bool(self.serial) and any(
            entry.unique_id == f"local_{self.serial}" for entry in self.hass.config_entries.async_entries(DOMAIN)
        )

    def device_info_for(self, info: DeviceInfo) -> DeviceInfo:
        """"Canal 1 · Vereda", o solo "Canal 1" si nadie le puso nombre."""
        name = (self.recorder.titles.get(self.channel) or self.recorder.remote_name(self.channel)).strip()
        named = bool(name) and not DEFAULT_TITLE.match(name)
        placeholders = {"channel": str(self.channel + 1), **({"name": name} if named else {})}
        found = DeviceInfo(
            identifiers=info_fields(info)["identifiers"],
            translation_key="recorder_channel_named" if named else "recorder_channel",
            translation_placeholders=placeholders,
        )
        return child_info(self.hass, self.recorder.main_device_id, found)

    async def async_rename(self, name: str) -> None:
        await self._async_order(self.control.async_rename(name))
        self.recorder.titles[self.channel] = name
        self.recorder.async_name_channels()
        self.async_update_listeners()

    async def _async_read(self, data: CameraData) -> None:
        self._identity = self.recorder.identity(self.channel)
        if not self.online:
            previous = self.data
            data.details = {**(previous.details if previous else self._identity), "deviceStatus": "offline"}
            if previous is not None:
                for name in ("abilities", "choices", "options", "numbers", "limits", "presets", "light", "flipped", "rules"):
                    setattr(data, name, getattr(previous, name))
            return
        await super()._async_read(data)
        names = [name for name in data.details["deviceAbility"].split(",") if name != "Reboot"]
        data.details["deviceAbility"] = ",".join([*names, "Recorded"])
        self.detailed = True

    async def _async_take_picture(self, lens: int = 0) -> bytes | None:
        client = self.local.client
        if not isinstance(client, LegacyClient):
            return await super()._async_take_picture(lens)
        try:
            return await client.async_snapshot(self.channel)
        except (aiohttp.ClientError, TimeoutError, OSError) as err:
            _LOGGER.debug("No se pudo sacar la foto: %s", type(err).__name__)
            return None

    def stream_url(self, sub_stream: bool = False) -> str | None:
        return self.recorder.rtsp(f"realmonitor?channel={self.channel + 1}&subtype={1 if sub_stream else 0}")


class RecorderCoordinator(LanCameraCoordinator):
    """El grabador: disco, avisos y canales."""

    has_video = False

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(hass, entry)
        self.control = RecorderControl(self.local)
        self.channels: dict[int, ChannelCoordinator] = {}
        self.states: dict[int, str] = {}
        self.analog: set[int] = set()  # canales con cable coaxil (XVR)
        self.info: dict[str, Any] = {}  # disco, procesador, memoria
        self.titles: dict[int, str] = {}
        self._devices: dict[int, dict[str, Any]] = {}
        self._tables: dict[str, Any] = {}
        self._stale: set[tuple[str, int]] = set()  # filas que cambiaron: se piden solas
        self._single: set[str] = set()  # tablas que solo entrega canal por canal
        self._table_locks: defaultdict[str, asyncio.Lock] = defaultdict(asyncio.Lock)
        self._store = saved_store(hass, entry.entry_id)
        self._saved: dict[str, Any] = {}
        self._details_task: asyncio.Task[None] | None = None
        self._details_at = 0.0
        self._cost = 0.0  # segundos de trabajo que le dio la última vuelta
        self._changed = False
        self.reload_after_details = False
        self._oldest_at = 0.0
        self.sync_clock = False  # lo prende su interruptor
        self._clock_at: tuple[int, float] | None = None
        self.main_device_id: str | None = None
        self._named: dict[int, str] = {}
        self._find_lock = asyncio.Lock()

    # --- Datos comunes a todos los canales ---

    @callback
    def async_name_channels(self) -> None:
        """Los nombres de los canales, también si se cambian en el propio grabador."""
        names = {number: self.titles.get(number, "") for number in self.channels}
        if self.main_device_id is None or names == self._named:
            return
        self._named = names
        for channel in self.channels.values():
            info = channel.device_info_for(DeviceInfo(identifiers={(DOMAIN, channel.uid)}))
            async_register_child(self.hass, self.config_entry.entry_id, self.main_device_id, info)

    @callback
    def forget(self, name: str, channel: int) -> None:
        """Cambió la fila de ese canal: las demás siguen valiendo."""
        if name in self._tables:
            self._stale.add((name, channel))

    async def async_row(self, name: str, channel: int) -> Any:
        """Una copia de la fila de ese canal. LocalError si el canal no la tiene."""
        async with self._table_locks[name]:
            table = self._tables.get(name)
            if table is None or (name, channel) in self._stale:
                row = await self._async_config({"name": name, "channel": channel})
                if isinstance(table, list) and channel < len(table):
                    table[channel] = row
                self._stale.discard((name, channel))
            else:
                row = table[channel] if isinstance(table, list) and channel < len(table) else None
        if row is None:
            raise LocalError(f"{name}: el canal no tiene esta configuración")
        return deepcopy(row)

    async def _async_config(self, params: dict[str, Any]) -> Any:
        reply = await self.local.async_call("configManager.getConfig", params)
        if reply.get("result") is False:
            raise LocalError(f"{params['name']}: sin respuesta útil")
        return (reply.get("params") or {}).get("table")

    # --- Ajustes de los canales, de fondo ---

    async def async_load_saved(self) -> None:
        """Lo leído la última vez, para mostrarlo sin esperar."""
        try:
            self._saved = (await self._store.async_load() or {}).get("channels") or {}
        except Exception:  # noqa: BLE001 - un archivo dañado no puede impedir el arranque
            self._saved = {}

    def restore(self, channel: ChannelCoordinator) -> CameraData | None:
        try:
            saved = self._saved.get(str(channel.channel))
            if not saved or saved.get("serial") != channel.serial:
                return None  # hay otra cámara en ese canal
            fields = dict(saved["data"])
            fields["presets"] = {int(key): name for key, name in fields["presets"].items()}
            fields["limits"] = {key: tuple(value) for key, value in fields["limits"].items()}
            fields["rules"] = {int(key): tuple(value) for key, value in fields["rules"].items()}
            data = CameraData(**fields)
            channel.control.codecs = dict(saved["codecs"])
        except (AttributeError, KeyError, TypeError, ValueError):
            return None
        return data

    async def _async_save_details(self) -> None:
        channels = {
            str(number): {"serial": channel.serial, "data": asdict(channel.data), "codecs": channel.control.codecs}
            for number, channel in self.channels.items()
            if channel.detailed and channel.data is not None
        }
        self._saved = {**self._saved, **channels}
        await self._store.async_save({"channels": self._saved})

    @callback
    def _async_check_details(self) -> None:
        """Empieza una vuelta de fondo si hace falta."""
        if self._details_task is not None and not self._details_task.done():
            return
        since = time.monotonic() - self._details_at
        if not self._details_at:
            delay = DETAILS_DELAY if self._saved else 0
        elif (
            since > max(DETAILS_INTERVAL, self._cost * DETAILS_COST)
            or since > self._cost * CHANGE_COST
            and (self._changed or any(channel.online and not channel.detailed for channel in self.channels.values()))
        ):
            delay = 0
        else:
            return
        self._details_task = self.config_entry.async_create_background_task(
            self.hass, self._async_background(delay), "dahua_alarm ajustes del grabador"
        )

    async def _async_background(self, delay: float) -> None:
        await asyncio.sleep(delay)
        try:
            await self.async_details()
        except (LocalError, TimeoutError, OSError) as err:
            self._changed = True  # se reintenta
            _LOGGER.debug("No se pudieron leer los ajustes de los canales: %s", err)

    async def _async_gently(self, order: Awaitable[Any]) -> None:
        """Después de cada consulta espera lo mismo que tardó: al grabador le queda tiempo para grabar."""
        started = time.monotonic()
        try:
            await order
        finally:
            spent = time.monotonic() - started
            self._cost += spent
        await asyncio.sleep(min(spent, MAX_PAUSE))

    async def async_details(self) -> None:
        """Una vuelta completa: las tablas de todos los canales y después canal por canal."""
        self._cost, self._changed = 0.0, False
        self._details_at = time.monotonic()
        if self.local.client is not None:
            self.local.client.timeout = max(self.local.client.timeout, DETAILS_TIMEOUT)
        fields = (*ChannelControl.choice_fields.values(), *ChannelControl.number_fields.values())
        names = {item[0] for item in ChannelControl.settings.values()} | {field.table for field in fields}
        for name in sorted((names | set(ChannelControl.extra_tables)) - self._single):
            await self._async_gently(self._async_table(name))
        for channel in list(self.channels.values()):
            if channel.online:
                await self._async_gently(channel.async_refresh())
        self._details_at = time.monotonic()
        await self._async_save_details()
        _LOGGER.debug("Ajustes de los canales leídos: %.1f s de trabajo del grabador", self._cost)
        if self.reload_after_details:
            _LOGGER.info("Cambió el nombre de una regla: se vuelve a cargar")
            self.hass.config_entries.async_schedule_reload(self.config_entry.entry_id)

    async def _async_table(self, name: str) -> None:
        async with self._table_locks[name]:
            try:
                table = await self._async_config({"name": name})
            except LocalClosedError:
                raise
            except LocalError:
                self._single.add(name)
                self._tables.pop(name, None)
                return
            self._tables[name] = table
            self._stale = {item for item in self._stale if item[0] != name}

    def remote_name(self, channel: int) -> str:
        return str((self._devices.get(channel) or {}).get("Name") or "")

    def identity(self, channel: int) -> dict[str, Any]:
        device = self._devices.get(channel) or {}
        name = self.titles.get(channel) or device.get("Name") or f"{channel + 1}"
        return {
            "deviceId": f"{self.device_id}_{channel + 1}",
            "catalog": "IPC",
            "deviceModel": device.get("DeviceType"),
            "deviceVersion": str(device.get("Version") or "").split(",")[0] or None,
            "deviceName": f"{name} (NVR)",
            "serial": device.get("SerialNo"),
        }

    # --- Lectura ---

    async def _async_params(self, method: str, params: Any = None) -> dict[str, Any]:
        """Lo que contesta, o {} si no tiene esa función."""
        try:
            reply = await self.local.async_call(method, params)
        except LocalClosedError:
            raise
        except LocalError as err:
            _LOGGER.debug("%s: %s", method, err)
            return {}
        found = reply.get("params")
        return found if isinstance(found, dict) else {}

    async def _async_read(self, data: CameraData) -> None:
        values, _level = await self.control.async_read()
        data.abilities = values
        self._read_control(data)
        await self._async_read_channels()
        await self._async_read_info()
        names = [ABILITIES[name][0] for name in values] + [f"set_{key}" for key in (*data.choices, *data.numbers)]
        names += [f"info_{key}" for key, value in self.info.items() if value is not None]
        data.details = {**self._identity, "deviceStatus": "online", "deviceAbility": ",".join(["Reboot", *names])}
        for channel in self.channels.values():
            channel.async_status()
        self._async_check_details()
        await self._async_check_clock()

    async def _async_read_channels(self) -> None:
        cameras = (await self._async_params("LogicDeviceManager.getCameraAll")).get("camera") or []
        used = {
            int(item["UniqueChannel"])
            for item in cameras
            if isinstance(item, dict) and item.get("Enable") and item.get("UniqueChannel") is not None
        }
        self.analog = {
            int(item["UniqueChannel"])
            for item in cameras
            if isinstance(item, dict) and item.get("Type") == "Local" and item.get("UniqueChannel") is not None
        }
        states = (await self._async_params("LogicDeviceManager.getCameraState", {"uniqueChannels": [-1]})).get("states")
        self.states = {
            int(item["channel"]): str(item.get("connectionState")) for item in states or [] if isinstance(item, dict)
        }
        used -= {channel for channel, state in self.states.items() if state == "Empty"}
        remote = (await self._async_params("configManager.getConfig", {"name": "RemoteDevice"})).get("table")
        for key, item in (remote if isinstance(remote, dict) else {}).items():
            number = key.rsplit("_", 1)[-1]
            if number.isdigit() and isinstance(item, dict):
                # Trae también usuario y clave de cada cámara: no se guardan.
                self._devices[int(number)] = {k: item.get(k) for k in ("Name", "DeviceType", "SerialNo", "Version")}
        titles = (await self._async_params("configManager.getConfig", {"name": "ChannelTitle"})).get("table")
        self.titles = {
            index: str(item.get("Name") or "") for index, item in enumerate(titles or []) if isinstance(item, dict)
        }
        self.async_name_channels()
        if isinstance(self.local.client, LegacyClient):
            # Los grabadores viejos no dicen qué cámaras tienen: son todas por cable, una por canal.
            used = self.analog = set(self.titles)
        recording = (await self._async_params("recordManager.getStateAll")).get("state") or []
        if not self.channels:
            self.channels = {channel: ChannelCoordinator(self, channel) for channel in sorted(used)}
        elif used - self.channels.keys():
            _LOGGER.info("El grabador tiene canales nuevos: se vuelve a cargar")
            self.hass.config_entries.async_schedule_reload(self.config_entry.entry_id)
        for number, channel in self.channels.items():
            row = recording[number] if number < len(recording) else None
            channel.recording = (
                channel.online and bool((row.get("Main") or {}).get("State")) if isinstance(row, dict) else None
            )  # sin cámara conectada, el XVR igual dice que graba

    async def _async_read_info(self) -> None:
        info: dict[str, Any] = {}
        storage = await self._async_params("storage.getDeviceAllInfo")
        disks = [disk for disk in storage.get("info") or [] if isinstance(disk, dict)]
        parts = [part for disk in disks for part in disk.get("Detail") or [] if isinstance(part, dict)]
        total = sum(part.get("TotalBytes") or 0 for part in parts)
        if "info" in storage:
            info["disks"] = len(disks)
            info["disk"] = "empty" if not disks else "abnormal" if not total or any(p.get("IsError") for p in parts) else "normal"
        if total:
            info["disk_total"] = round(total / 1e12, 2)
            info["disk_used"] = round(100 * sum(part.get("UsedBytes") or 0 for part in parts) / total, 1)
        info["cpu"] = (await self._async_params("magicBox.getCPUUsage", {"index": 0})).get("usage")
        memory = await self._async_params("magicBox.getMemoryInfo")
        if memory.get("total"):
            info["memory"] = round(100 * (1 - memory.get("free", 0) / memory["total"]), 1)
        if not isinstance(self.local.client, LegacyClient):  # los viejos no lo informan
            info["connected"] = sum(self.states.get(channel) == "Connected" for channel in self.channels)
        info["recording"] = sum(bool(channel.recording) for channel in self.channels.values())
        info["oldest"] = self.info.get("oldest")
        if (disks or isinstance(self.local.client, LegacyClient)) and self.channels and (not self._oldest_at or time.monotonic() - self._oldest_at > OLDEST_INTERVAL):
            self._oldest_at = time.monotonic()
            self.config_entry.async_create_background_task(self.hass, self._async_oldest(), "dahua_alarm grabaciones")
        self.info = info

    # --- Hora ---

    async def _async_check_clock(self) -> None:
        """Cada una hora y al volver de un corte, que es cuando los viejos la pierden."""
        if not self.sync_clock:
            return
        now, session = time.monotonic(), self.local.connections
        if self._clock_at is not None and self._clock_at[0] == session and now - self._clock_at[1] < CLOCK_INTERVAL:
            return
        self._clock_at = session, now
        try:
            await self.async_set_clock()
        except LocalClosedError:
            raise
        except LocalError as err:
            _LOGGER.warning("No se pudo corregir la hora del grabador: %s", err)

    async def async_set_clock(self) -> None:
        """Pone el grabador en hora, salvo que ya la tome de internet: pelearían entre los dos."""
        table = (await self._async_params("configManager.getConfig", {"name": "NTP"})).get("table")
        if isinstance(table, dict) and table.get("Enable"):
            raise LocalError("el grabador ya toma la hora de internet (NTP)")
        if await self._async_drift() <= CLOCK_DRIFT:
            return
        moment = dt_util.now().strftime(CLOCK_SHAPE)
        await self.local.async_call("global.setCurrentTime", {"time": moment, "tolerance": 0})
        if await self._async_drift() > CLOCK_DRIFT:
            raise LocalError("el grabador no aplicó la hora")
        _LOGGER.info("Hora del grabador corregida")

    async def _async_drift(self) -> float:
        reply = await self.local.async_call("global.getCurrentTime")
        try:
            moment = datetime.strptime(str((reply.get("params") or {}).get("time")), CLOCK_SHAPE)
        except ValueError as err:
            raise LocalError("el grabador no informa la hora") from err
        return abs((dt_util.now().replace(tzinfo=None) - moment).total_seconds())

    # --- Grabaciones ---

    async def async_files(
        self, channel: int, start: datetime, end: datetime, limit: int = FILES_MAX
    ) -> list[dict[str, Any]]:
        """Grabaciones de un canal entre dos horas (locales del grabador), en orden."""
        shape = "%Y-%m-%d %H:%M:%S"
        condition = {
            "Channel": channel, "StartTime": start.strftime(shape), "EndTime": end.strftime(shape),
            "Types": ["dav"], "Order": "Ascent",
        }
        found: list[dict[str, Any]] = []
        old = isinstance(self.local.client, LegacyClient)
        async with self._find_lock:  # el grabador admite pocas búsquedas a la vez
            created = (await self.local.async_call("mediaFileFind.factory.create"))["result"]
            try:
                try:
                    reply = await self.local.async_call("mediaFileFind.findFile", {"condition": condition}, created)
                except LocalClosedError:
                    raise
                except LocalError as err:
                    if err.code == NO_FILES or old and err.code == OLD_NO_FILES:
                        return []
                    raise
                while reply.get("result") and len(found) < limit:
                    try:
                        page = await self.local.async_call(
                            "mediaFileFind.findNextFile", {"count": min(FILES_PAGE, limit)}, created
                        )
                    except LocalClosedError:
                        raise
                    except LocalError as err:
                        if old and err.code == OLD_NO_FILES:
                            break  # así avisan que no hay más
                        raise
                    items = (page.get("params") or {}).get("infos") or []
                    if not items:
                        break
                    found += [item for item in items if isinstance(item, dict) and item.get("StartTime")]
                    for item in items if old else ():
                        for key in ("StartTime", "EndTime"):  # "2001- 3-18 16: 0: 0"
                            if isinstance(item, dict) and item.get(key):
                                item[key] = re.sub(r"(?<=[-:]) (?=\d)", "0", item[key])
            finally:
                for method in ("close", "destroy"):
                    try:
                        await self.local.async_call(f"mediaFileFind.{method}", None, created)
                    except (LocalError, TimeoutError):
                        pass
        unique = {(item["StartTime"], item.get("EndTime")): item for item in found}
        return [unique[key] for key in sorted(unique, key=lambda key: key[0])]

    async def _async_oldest(self) -> None:
        """Desde cuándo hay grabaciones: se parte el período por la mitad hasta encontrar el primer día."""
        channel = next(iter(self.channels))
        today = dt_util.now().replace(hour=0, minute=0, second=0, microsecond=0)
        start = today - timedelta(days=OLDEST_DAYS)
        try:
            low, high = 0, OLDEST_DAYS + 1  # días desde start: el primero con grabaciones está en [low, high)
            while high - low > 1:
                middle = (low + high) // 2
                if await self.async_files(channel, start, start + timedelta(days=middle), 1):
                    high = middle
                else:
                    low = middle
            day = start + timedelta(days=low)
            files = await self.async_files(channel, day, day + timedelta(days=1))
        except (LocalError, TimeoutError, OSError) as err:
            _LOGGER.debug("No se pudo buscar la primera grabación: %s", err)
            return
        if files:
            moment = datetime.strptime(files[0]["StartTime"], "%Y-%m-%d %H:%M:%S")
            self.info["oldest"] = moment.replace(tzinfo=dt_util.get_default_time_zone())
            await self.async_refresh()

    def rtsp(self, path: str) -> str:
        data = self.config_entry.data
        user, password = quote(data[CONF_LOCAL_USER], safe=""), quote(data[CONF_LOCAL_PASSWORD], safe="")
        return f"rtsp://{user}:{password}@{data[CONF_LOCAL_HOST]}:{RTSP_PORT}/cam/{path}"

    def playback_url(self, channel: int, start: datetime, end: datetime) -> str:
        shape = "%Y_%m_%d_%H_%M_%S"
        return self.rtsp(
            f"playback?channel={channel + 1}&starttime={start.strftime(shape)}&endtime={end.strftime(shape)}"
        )

    # --- Video y avisos ---

    def stream_url(self, sub_stream: bool = False) -> str | None:
        return None

    @callback
    def async_stop(self) -> None:
        super().async_stop()
        for channel in self.channels.values():
            channel.async_stop()

    @callback
    def _handle_event(self, event: dict[str, Any]) -> None:
        code = str(event.get("Code") or "").lower()
        if code == "configchange":
            self._changed = True
            self._schedule_reread()
            return
        if code in NOISE or code in RECORD_NOISE:
            return
        index = event.get("Index")
        if code.startswith("storage") or code in ("netabort", "ipconflict", "loginfailure") or index not in self.channels:
            details = event.get("Data") if isinstance(event.get("Data"), dict) else {}
            self._emit_event({
                "type": str(event.get("Code")), "action": event.get("Action"), "index": index,
                "time": int(time.time() * 1000), **details,
            })
            self.async_update_listeners()
            return
        self.channels[index]._handle_event(event)

    async def async_diagnostics(self) -> dict[str, Any]:
        found = await super().async_diagnostics()
        found["info"] = {key: str(value) for key, value in self.info.items()}
        found["states"] = self.states
        found["channels"] = {
            str(number + 1): {
                "model": (self._devices.get(number) or {}).get("DeviceType"), "recording": channel.recording,
                "abilities": channel.data.abilities if channel.data else None,
                "details": channel.data.capabilities and sorted(channel.data.capabilities) if channel.data else None,
            }
            for number, channel in self.channels.items()
        }
        return found
