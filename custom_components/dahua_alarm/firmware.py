"""Búsqueda de firmware nuevo en la página de Dahua, equipo por equipo.

Copyright Guillermo Scarantino. Licencia Apache 2.0.

Se consulta el centro de descargas de Dahua y no lo que diga el equipo: el equipo (o DMSS)
puede contestar "última versión" aunque haya una más nueva publicada, y un equipo sin salida
a internet no puede averiguarlo. Nunca instala nada: solo avisa, y el usuario decide.

Un mismo modelo puede tener placas distintas con archivos distintos. Por eso, siempre que se
puede, se reconoce la familia del archivo por la versión y la fecha que el equipo ya tiene
instaladas; si no figura publicada, se busca por modelo y se avisa que hay que confirmarlo.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
import logging
import re
from typing import Any

import voluptuous as vol

from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import Event, HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv, issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_call_later, async_track_time_interval
from homeassistant.helpers.service import async_register_admin_service
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import (
    CAMERA_LAN_CONNECTIONS,
    CONF_CONNECTION,
    CONNECTION_LOCAL,
    CONNECTION_SWITCH,
    DEFAULT_FIRMWARE_CHECK,
    DOMAIN,
    FIRMWARE_CHECKS,
)
from .local.dhip import LocalError
from .texts import shown

_LOGGER = logging.getLogger(__name__)

SERVICE = "check_firmware"
DATA_FIRMWARE = f"{DOMAIN}_firmware"
API_URL = "https://www.dahuatech.com/api/en/downloadCenter/firmware/list"
PAGE_URL = "https://www.dahuatech.com/global/download-center/firmware"
NOTIFICATION = f"{DOMAIN}_firmware"
ISSUE = "firmware"  # un solo aviso en Reparaciones, con todos los equipos

FIRST_DELAY = 600  # al arrancar HA no se compite con la carga de los equipos
REVIEW = timedelta(days=1)  # revisión de avisos, sin internet
AUTO_GAP = 100  # segundos entre consultas: lo que pide la página a los programas
MANUAL_GAP = 2
MAX_PAGES = 3
MAX_KEYWORDS = 5

_NAME = re.compile(r"^(?P<family>.+?)_?V(?P<version>\d+(?:\.\d+){2,4})\.R\.(?P<date>\d{8}|\d{6})$")
_INSTALLED = re.compile(r"V?(\d+(?:\.\d+){2,4})(?:\.[A-Z])?(?:\.(\d{8}|\d{6})(?!\d))?")
_TAG = re.compile(r"<[^>]*>")


@dataclass
class Device:
    """Un equipo cargado, con lo que tiene instalado."""

    key: str
    entry_id: str
    name: str
    model: str
    version: tuple[int, ...]
    date: str  # AAAAMMDD, vacío si no lo informa
    text: str
    region: str = ""


@dataclass
class Release:
    """Un archivo publicado por Dahua."""

    family: str
    version: tuple[int, ...]
    date: str
    name: str
    url: str = ""
    notes: str = ""
    sha256: str = ""
    products: set[str] = field(default_factory=set)


@dataclass
class Match:
    status: str  # available, current, unknown
    release: Release | None = None
    exact: bool = False
    family: str = ""  # solo si se la reconoció sin dudas


class SearchError(Exception):
    """La página de Dahua no contestó o contestó algo que no se entiende."""


def _date(text: str | None) -> str:
    digits = re.sub(r"\D", "", text or "")[:8]
    return f"20{digits}" if len(digits) == 6 else digits if len(digits) == 8 else ""


def parse_installed(text: str, build: str | None = None) -> tuple[tuple[int, ...], str]:
    """Versión y fecha de "V1.000.0000003.0.R.20220916" o de "2.860.0000000.40.R" más la fecha."""
    if not (found := _INSTALLED.search(text or "")):
        return (), ""
    return tuple(int(part) for part in found[1].split(".")), _date(build) or _date(found[2])


def clean_model(model: str) -> str:
    """El modelo como lo nombra la página: sin DH-, sin IPC- y sin la medida del lente."""
    text = re.sub(r"^(DHI|DH)-", "", model.strip().upper())
    text = re.sub(r"^IPC-", "", text)
    return re.sub(r"-\d{4}[A-Z](?=-|$)", "", text)


def keywords(model: str) -> list[str]:
    """Qué buscar, de lo más preciso a lo más general."""
    text = clean_model(model)
    found = [text] if text else []
    if series := re.match(r"H[A-Z]{1,3}W?(\d)\d{3}", text):  # HFW1239 → HX1XXX
        found.append(f"HX{series[1]}XXX")
    if base := re.match(r"[A-Z]+\d+[A-Z]*", text):
        found.append(base[0])
        if len(short := re.match(r"[A-Z]+\d+", text)[0]) >= 5:  # type: ignore[index]
            found.append(short)
    return list(dict.fromkeys(found))[:MAX_KEYWORDS]


def parse_release(row: Any) -> Release | None:
    if not isinstance(row, dict):
        return None
    name = _TAG.sub("", str(row.get("firmware_name") or "")).strip()
    if not (found := _NAME.match(name)):
        return None
    products: set[str] = set()
    for item in row.get("product") or []:
        if isinstance(item, dict) and item.get("product_name"):
            edition = str(item.get("edition") or "").upper()
            for text in _TAG.sub("", str(item["product_name"])).split("/"):  # a veces van dos juntos
                product = clean_model(text)
                products.update({product, f"{product}-{edition}"} if edition else {product})
    return Release(
        found["family"], tuple(int(part) for part in found["version"].split(".")), _date(found["date"]), name,
        _web(row.get("firmware_url")), _web(row.get("firmware_note")), str(row.get("hash") or ""), products,
    )


def _web(value: Any) -> str:
    """Solo direcciones https de Dahua: el texto termina en un enlace que toca el usuario."""
    text = str(value or "").strip()
    return text if re.match(r"https://([\w-]+\.)*(dahuasecurity|dahuatech)\.com/[^\s<>()\"]+$", text) else ""


def is_newer(release: Release, version: tuple[int, ...], date: str) -> bool:
    size = max(len(release.version), len(version))
    new, old = (value + (0,) * (size - len(value)) for value in (release.version, version))
    if not date or not release.date:
        return new > old
    return (new > old and release.date >= date) or (new == old and release.date > date)


def match(device: Device, releases: Iterable[Release], known: str = "") -> Match:
    """Qué hay publicado para este equipo. Ante la duda no dice que está al día."""
    releases = list(releases)
    families: dict[str, list[Release]] = {}
    for release in releases:
        families.setdefault(release.family, []).append(release)
    model = clean_model(device.model)

    def for_model(names: set[str]) -> set[str]:
        return {
            name for name in names
            if any(model in release.products for release in families[name])
            or re.search(rf"(^|_){re.escape(model)}(_|$)", name.upper())
        }

    def for_region(names: set[str]) -> set[str]:
        region = device.region.upper()
        return {name for name in names if region and region in name.upper().split("_")}

    exact = True
    chosen = {known} if known in families else set()
    if not chosen:
        chosen = {
            release.family for release in releases
            if release.version == device.version and (not device.date or release.date == device.date)
        }
    if not chosen:
        exact, chosen = False, for_model(set(families))
    for narrow in (for_region, for_model):
        if len(chosen) > 1:
            chosen = narrow(chosen) or chosen
    if not chosen:
        return Match("unknown")
    newest = [max(families[name], key=lambda item: (item.version, item.date)) for name in sorted(chosen)]
    newer = [item for item in newest if is_newer(item, device.version, device.date)]
    family = next(iter(chosen)) if exact and len(chosen) == 1 else ""
    if not newer:
        return Match("current", newest[0], exact, family)
    if len(newer) != len(newest):
        return Match("unknown")  # para una placa hay algo nuevo y para otra no: no se puede saber
    return Match("available", newer[0], exact and len(chosen) == 1, family)


async def async_devices(entry: ConfigEntry) -> list[Device]:
    """Los equipos de una entrada cargada, con la versión que tienen ahora."""
    if entry.state is not ConfigEntryState.LOADED:
        return []
    kind, coordinator = entry.data.get(CONF_CONNECTION), entry.runtime_data
    if kind == CONNECTION_SWITCH:
        info = coordinator.info
        version, date = parse_installed(info["version"] or "", info["build"])
        return [Device(
            str(info["serial"]), entry.entry_id, info["name"] or info["model"], info["model"], version, date, info["version"]
        )] if version else []
    if kind == CONNECTION_LOCAL:
        client, serial, model = coordinator.client, coordinator.hub.serial, coordinator.hub.model
        name = model
        if client is None:
            return []
    elif kind in CAMERA_LAN_CONNECTIONS:
        client, details = coordinator.local, coordinator.data.details
        serial, model = coordinator.device_id, details.get("deviceModel") or ""
        name = details.get("deviceName") or model
    else:
        return []

    async def ask(method: str, params: Any = None) -> dict[str, Any]:
        reply = (await client.async_call(method, params)).get("params")
        return reply if isinstance(reply, dict) else {}

    try:
        found = (await ask("magicBox.getSoftwareVersion")).get("version")
    except (LocalError, OSError, TimeoutError):
        return []
    found = found if isinstance(found, dict) else {"Version": found}
    text = str(found.get("Version") or "")
    version, date = parse_installed(text, found.get("BuildDate"))
    region = ""
    try:
        record = (await ask("configManager.getConfig", {"name": "_DHCloudUpgradeRecord_"})).get("table")
        region = str((record or {}).get("LastSubVersion") or "") if isinstance(record, dict) else ""
    except (LocalError, OSError, TimeoutError):
        pass  # no todos la tienen: solo sirve para elegir entre regiones
    if not re.fullmatch(r"[\w-]+", region):
        region = ""
    devices = [Device(str(serial), entry.entry_id, name, model, version, date, text, region)] if version else []
    if kind == CONNECTION_LOCAL:
        names = {zone.address: zone.name for zone in coordinator.hub.zones.values() if not zone.is_external}
        for address, (_index, row) in coordinator.hub.devices.items():
            text = str(row.get("Version") or "")
            version, date = parse_installed(text)
            if version and row.get("SN") and row.get("Model") and address in names:
                devices.append(Device(
                    str(row["SN"]), entry.entry_id, names[address], str(row["Model"]), version, date, text, region
                ))
    return devices


class FirmwareManager:
    """Una sola recorrida para todos los equipos de la integración."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.firmware")
        self._lock = asyncio.Lock()
        self.data: dict[str, dict[str, Any]] = {}
        self._loaded = False

    async def async_load(self) -> None:
        if self._loaded:
            return
        saved = await self._store.async_load()
        saved = saved if isinstance(saved, dict) else {}
        # checked: entrada → última búsqueda completa · found: equipo → versión nueva
        # settings: ajustes generales · families: equipo → familia reconocida · decisions: equipo → qué eligió el usuario
        self.data = {key: dict(saved.get(key) or {}) for key in ("checked", "found", "families", "decisions", "settings")}
        self._loaded = True

    @callback
    def async_start(self) -> None:
        """Se llama una vez, con HA ya arrancado."""

        @callback
        def tick(_now: datetime) -> None:
            self.hass.async_create_background_task(self.async_review(), "dahua_alarm firmware")

        cancel = [
            async_call_later(self.hass, FIRST_DELAY, tick),
            async_track_time_interval(self.hass, tick, REVIEW),
        ]

        @callback
        def stop(_event: Event) -> None:
            for unsubscribe in cancel:
                unsubscribe()

        self.hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, stop)

    @property
    def check(self) -> str:
        """Cada cuánto se busca. Es uno solo para todos los equipos de la integración."""
        choice = self.data.get("settings", {}).get("check")
        return choice if choice in FIRMWARE_CHECKS else DEFAULT_FIRMWARE_CHECK

    async def async_set_check(self, choice: str) -> None:
        await self.async_load()
        if choice in FIRMWARE_CHECKS and choice != self.check:
            self.data["settings"]["check"] = choice
            await self._store.async_save(self.data)

    def _period(self) -> timedelta | None:
        """El plazo elegido; None si no se busca nunca."""
        months = FIRMWARE_CHECKS[self.check]
        return timedelta(days=months * 30) if months else None

    def _due(self, entry: ConfigEntry) -> bool:
        if (period := self._period()) is None:
            return False
        last = dt_util.parse_datetime(self.data["checked"].get(entry.entry_id) or "")
        return last is None or dt_util.utcnow() - last >= period

    async def async_review(self) -> None:
        """Una vez por día: actualiza los avisos y busca lo que ya cumplió su plazo."""
        async with self._lock:
            await self.async_load()
            entries = self.hass.config_entries.async_entries(DOMAIN)
            valid = {entry.entry_id for entry in entries}
            self.data["checked"] = {key: when for key, when in self.data["checked"].items() if key in valid}
            for key in [key for key, item in self.data["found"].items() if item.get("entry_id") not in valid]:
                self._forget(key)
            devices = {entry.entry_id: await async_devices(entry) for entry in entries}
            for device in (item for group in devices.values() for item in group):
                self._refresh(device)
            await self._async_publish()
            due = [entry for entry in entries if self._due(entry) and devices[entry.entry_id]]
            if due:
                await self._async_search({entry.entry_id: devices[entry.entry_id] for entry in due}, AUTO_GAP)

    async def async_check(self, entry_id: str | None = None) -> list[dict[str, Any]]:
        """Búsqueda pedida por el usuario."""
        async with self._lock:
            await self.async_load()
            groups = {
                entry.entry_id: await async_devices(entry)
                for entry in self.hass.config_entries.async_loaded_entries(DOMAIN)
                if entry_id in (None, entry.entry_id)
            }
            return await self._async_search(groups, MANUAL_GAP)

    async def _async_search(self, groups: dict[str, list[Device]], gap: float) -> list[dict[str, Any]]:
        cache: dict[str, list[Release]] = {}
        report: list[dict[str, Any]] = []
        for entry_id, devices in groups.items():
            complete = bool(devices)
            for device in devices:
                try:
                    result = await self._async_match(device, cache, gap)
                except SearchError as err:
                    _LOGGER.debug("Firmware de %s: %s", device.model, err)
                    complete = False
                    result = Match("error")
                if result.family:
                    self.data["families"][device.key] = result.family
                if result.status == "available" and result.release:
                    self.data["found"][device.key] = {
                        "entry_id": entry_id, "name": device.name, "model": device.model, "installed": device.text,
                        "version": list(result.release.version), "date": result.release.date,
                        "release": result.release.name, "url": result.release.url, "notes": result.release.notes,
                        "sha256": result.release.sha256, "exact": result.exact,
                    }
                elif result.status == "current":
                    self._forget(device.key)
                report.append({
                    "name": device.name, "model": device.model, "installed": device.text, "installed_date": device.date,
                    "status": result.status, "latest": result.release.name if result.release else None,
                    "exact": result.exact,
                })
            if complete:
                self.data["checked"][entry_id] = dt_util.utcnow().isoformat()
            await self._async_publish()
        return report

    async def _async_match(self, device: Device, cache: dict[str, list[Release]], gap: float) -> Match:
        known = self.data["families"].get(device.key, "")
        seen: dict[str, Release] = {}
        for word in keywords(device.model):
            if word not in cache:
                cache[word] = await self._async_query(word, gap)
            seen.update({release.name: release for release in cache[word]})
            result = match(device, seen.values(), known)
            if result.exact and result.status != "unknown":
                return result
        return match(device, seen.values(), known)

    async def _async_query(self, word: str, gap: float) -> list[Release]:
        session, rows, page = async_get_clientsession(self.hass), [], 1
        while True:
            await asyncio.sleep(gap)
            try:
                async with asyncio.timeout(30):
                    async with session.get(
                        API_URL, params={"page": page, "child_menu_id": "", "keyword": word}
                    ) as response:
                        response.raise_for_status()
                        body = await response.json(content_type=None)
                data = body["data"]
                rows += data["list"]
                total = int(data["total"])
            except Exception as err:  # noqa: BLE001 - página ajena: puede cambiar o fallar de cualquier forma
                raise SearchError(f"{type(err).__name__} {err}") from err
            if page >= MAX_PAGES or len(rows) >= total or not data["list"]:
                return [release for row in rows if (release := parse_release(row))]
            page += 1

    def _forget(self, key: str) -> None:
        self.data["found"].pop(key, None)
        self.data["decisions"].pop(key, None)

    def _refresh(self, device: Device) -> None:
        """Si el equipo ya se actualizó, el aviso se borra solo."""
        if not (item := self.data["found"].get(device.key)):
            return
        release = Release("", tuple(item["version"]), item["date"], item["release"])
        if is_newer(release, device.version, device.date):
            item.update(name=device.name, installed=device.text)
        else:
            self._forget(device.key)

    def _silenced(self, key: str, item: dict[str, Any]) -> bool:
        choice = self.data["decisions"].get(key)
        if not choice or choice.get("release") != item["release"]:
            return False  # salió otra más nueva: se vuelve a preguntar
        until = dt_util.parse_datetime(choice.get("until") or "")
        return until is None or dt_util.utcnow() < until

    def pending(self) -> dict[str, dict[str, Any]]:
        """Equipos con versión nueva que el usuario no ignoró."""
        return {key: item for key, item in self.data["found"].items() if not self._silenced(key, item)}

    async def _async_publish(self) -> None:
        """Un aviso en Reparaciones con todos los equipos y una notificación que lleva hasta ahí."""
        pending, fresh = self.pending(), False
        for item in pending.values():
            fresh = fresh or item.get("notified") != item["release"]
            item["notified"] = item["release"]
        if pending:
            ir.async_create_issue(
                self.hass, DOMAIN, ISSUE, is_fixable=True, severity=ir.IssueSeverity.WARNING,
                translation_key="firmware_update", translation_placeholders={"count": str(len(pending))},
            )
        else:
            ir.async_delete_issue(self.hass, DOMAIN, ISSUE)
            persistent_notification.async_dismiss(self.hass, NOTIFICATION)
        if fresh:
            spanish = (self.hass.config.language or "en").startswith("es")
            text = (
                "Hay versiones nuevas para actualizar. El detalle está en [Reparaciones](/config/repairs)."
                if spanish else
                "There are new versions to install. See the details in [Repairs](/config/repairs)."
            )
            lines = [f"- {item['name']} ({item['model']}): {item['release']}" for item in pending.values()]
            persistent_notification.async_create(
                self.hass, text + "\n\n" + "\n".join(lines),
                "Firmware nuevo disponible" if spanish else "New firmware available", NOTIFICATION,
            )
        await self._store.async_save(self.data)

    def details(self) -> str:
        """La lista del aviso: qué tiene cada equipo, qué hay publicado y los enlaces."""
        lines = []
        for item in self.pending().values():
            name = re.sub(r"([\\`*_\[\]<>])", r"\\\1", item["name"])
            entry = self.hass.config_entries.async_get_entry(item["entry_id"])
            place = ""
            if entry and entry.data.get(CONF_CONNECTION) == CONNECTION_SWITCH:
                place = ". " + shown(self.hass, "Se actualiza desde la página web del switch")
            lines.append(
                f"- **{name}** ({item['model']}): {item['installed']} → [{item['release']}]({item['url'] or PAGE_URL})"
                f" · [{shown(self.hass, 'novedades')}]({item['notes'] or PAGE_URL}){place}"
            )
        return "\n".join(lines)

    async def async_ignore(self, keys: Iterable[str]) -> None:
        """Calla el aviso de esos equipos hasta el próximo plazo, o hasta que salga otra versión."""
        await self.async_load()
        period = self._period()
        for key in keys:
            if not (item := self.data["found"].get(key)):
                continue
            self.data["decisions"][key] = {
                "release": item["release"], "until": (dt_util.utcnow() + period).isoformat() if period else None,
            }
            item.pop("notified", None)  # si vuelve a aparecer, se notifica de nuevo
        await self._async_publish()


@callback
def async_get_manager(hass: HomeAssistant) -> FirmwareManager:
    if DATA_FIRMWARE not in hass.data:
        hass.data[DATA_FIRMWARE] = FirmwareManager(hass)
    return hass.data[DATA_FIRMWARE]


@callback
def async_register(hass: HomeAssistant) -> None:
    """Acción para buscar en el momento, sin esperar el plazo."""

    async def handle(call: ServiceCall) -> ServiceResponse:
        entry_id = call.data.get("entry_id")
        entry = hass.config_entries.async_get_entry(entry_id) if entry_id else None
        if entry_id and (entry is None or entry.domain != DOMAIN):
            raise HomeAssistantError(shown(hass, "no hay un equipo cargado con ese entry_id"))
        return {"devices": await async_get_manager(hass).async_check(entry_id)}

    async_register_admin_service(
        hass, DOMAIN, SERVICE, handle, schema=vol.Schema({vol.Optional("entry_id"): cv.string}),
        supports_response=SupportsResponse.OPTIONAL,
    )
