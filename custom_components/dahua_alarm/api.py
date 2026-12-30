"""Cliente de la API Open IoT de DoLynk (firma en modo simple).

Las credenciales (AccessKey, SecretAccessKey, ProductId) llegan desde la
configuración de la integración. Nunca se guardan en el código.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import re
import time
import uuid
from collections.abc import Awaitable
from typing import Any

import aiohttp
from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from .accessory import pircam_payload
from .catalog import OBJECT_FAMILIES, SET_ACCESSORY_PATHS
from .const import (
    API_VERSION,
    DEV_CODE_IV,
    PATH_HUB_ENABLE_GET,
    PATH_HUB_ENABLE_SET,
    PATH_HUB_ARC_GET,
    PATH_HUB_HEARTBEAT_GET,
    PATH_HUB_HEARTBEAT_SET,
    PATH_HUB_POWER_DELAY_GET,
    PATH_HUB_POWER_DELAY_SET,
    PATH_HUB_TAMPER_SIREN_GET,
    PATH_HUB_TAMPER_SIREN_SET,
    PATH_HUB_TALKBACK_GET,
    PATH_HUB_TALKBACK_SET,
    PATH_SYSTEM_STATUS,
    PATH_MESSAGES,
    TAMPER_FIELDS,
    PATH_ACCESSORY_INFO,
    PATH_ACCESSORY_STATUS,
    PATH_AREA_ARM_MODE,
    PATH_AREA_INFOS,
    PATH_DEVICE_LIST,
    PATH_HUB_STATUS,
    PATH_PIRCAM_SNAPSHOT,
    PATH_SET_ACCESSORY_INFO,
    PIRCAM_TYPE,
    PATH_SET_AREA_ARM_MODE,
    PATH_TOKEN,
    REQUEST_TIMEOUT,
    SIGN_TYPE_SIMPLE,
    TRIGGER_ID,
    TRIGGER_NAME,
)

# Errores de token o de firma: la orden no llegó a ejecutarse, así que se puede repetir.
_TOKEN_ERROR = re.compile(r"token|sign error|signature|unauthori|expired", re.I)
_CREDENTIAL_ERROR = re.compile(r"sign|access ?key|secret|product|unauthori|credential|not exist", re.I)
_READ = re.compile(r"/(get|list|query|current)\w*$")
# Empieza con "get" pero es una acción: la cámara saca una foto.
_NOT_REPEATABLE = {PATH_PIRCAM_SNAPSHOT}
# Un token más nuevo que esto no puede estar vencido: el error es de la consulta.
TOKEN_FRESH = 60  # segundos

# Duración que se asume para el token si DoLynk no informa el vencimiento.
DEFAULT_TOKEN_TTL = 3600


# Consultas a DoLynk al mismo tiempo cuando se leen muchas juntas (arranque, ajustes).
PARALLEL_CALLS = 4


async def gather_limited(*calls: Awaitable[Any], limit: int = PARALLEL_CALLS) -> list[Any]:
    """Como asyncio.gather, pero sin pasar de `limit` a la vez. Respeta el orden."""
    slots = asyncio.Semaphore(limit)

    async def run(call: Awaitable[Any]) -> Any:
        async with slots:
            return await call

    return await asyncio.gather(*(run(call) for call in calls))


class DolynkError(Exception):
    """Error al comunicarse con DoLynk."""

    def __init__(self, message: str, code: str | None = None) -> None:
        super().__init__(message)
        self.code = code


class DolynkAuthError(DolynkError):
    """DoLynk rechazó las credenciales o el token."""


def _sign(secret_key: str, factor: str) -> str:
    """HMAC-SHA512 en mayúsculas, según la documentación de DoLynk."""
    return hmac.new(
        secret_key.encode("utf-8"), factor.encode("utf-8"), hashlib.sha512
    ).hexdigest().upper()


def build_headers(
    access_key: str,
    product_id: str,
    secret_key: str,
    token: str | None = None,
) -> dict[str, str]:
    """Arma los encabezados firmados.

    Sin token: firma para la petición de AppAccessToken.
    Con token: firma para una llamada de negocio (modo simple).
    """
    timestamp = int(time.time() * 1000)
    nonce = str(uuid.uuid4())

    if token is None:
        factor = f"{access_key}{timestamp}{nonce}"
    else:
        factor = f"{access_key}{token}{timestamp}{nonce}"

    headers = {
        "Content-Type": "application/json",
        "Accept-Language": "en-US",
        "Version": API_VERSION,
        # Obligatorio también en getAppAccessToken: sin este encabezado DoLynk
        # valida en modo estándar y responde PRM0016 (Sign error).
        "Sign-Type": SIGN_TYPE_SIMPLE,
        "AccessKey": access_key,
        "ProductId": str(product_id),
        "Timestamp": str(timestamp),
        "Nonce": nonce,
        "Sign": _sign(secret_key, factor),
        "X-TraceId-Header": str(uuid.uuid4()),
    }
    if token is not None:
        headers["AppAccessToken"] = token
    return headers


def _check(data: dict[str, Any], auth: bool = False) -> dict[str, Any]:
    """Valida la respuesta; lanza error si DoLynk no dio success."""
    if data.get("success") is True:
        return data
    code = data.get("code")
    msg = data.get("msg") or data.get("message") or "sin detalle"
    payload = data.get("data")
    fails = payload.get("accessoryInfoSetFails") if isinstance(payload, dict) else None
    if fails:
        # El motivo real del rechazo viene acá (p. ej. un valor no soportado).
        detail = "; ".join(
            str(item.get("failMsg") or item.get("failCode"))
            for item in fails
            if isinstance(item, dict)
        )
        if detail:
            msg = f"{msg}: {detail}"
    if auth and _CREDENTIAL_ERROR.search(str(msg)):
        # Solo si el motivo son las claves: un error pasajero del servidor no lo es.
        raise DolynkAuthError(f"Autenticación rechazada ({code}): {msg}", code)
    raise DolynkError(f"DoLynk devolvió error ({code}): {msg}", code)


def _check_fails(data: Any) -> None:
    """DoLynk puede contestar success y, adentro, que la central rechazó el cambio."""
    fails = data.get("accessoryInfoSetFails") if isinstance(data, dict) else None
    if fails:
        detail = "; ".join(
            f"{item.get('failCode')}: {item.get('failMsg')}" for item in fails if isinstance(item, dict)
        )
        raise DolynkError(f"La central rechazó el cambio ({detail})")


def _token_ttl(data: dict[str, Any]) -> float:
    """Segundos de vida del token, según lo que informe DoLynk."""
    for key in ("expireTime", "expiresIn", "expireIn", "expires"):
        value = data.get(key)
        if value in (None, ""):
            continue
        try:
            number = float(value)
        except (TypeError, ValueError):
            continue
        if number > 1e12:  # marca de tiempo en milisegundos
            number = number / 1000 - time.time()
        elif number > 1e9:  # marca de tiempo en segundos
            number = number - time.time()
        if number > 0:
            return number
    return DEFAULT_TOKEN_TTL


def encrypt_dev_code(password: str, secret_key: str) -> str:
    """Cifra la clave de la central como pide setAreaArmMode.

    Base64(AES-256-CBC(clave, AesKey, IV)), con
    AesKey = MAYÚS(MD5 en hexadecimal(MAYÚS(SecretAccessKey))) y el IV fijo
    de la documentación de DoLynk. Relleno PKCS#7.
    """
    aes_key = hashlib.md5(secret_key.upper().encode("utf-8")).hexdigest().upper()
    padder = padding.PKCS7(128).padder()
    data = padder.update(password.encode("utf-8")) + padder.finalize()
    encryptor = Cipher(
        algorithms.AES(aes_key.encode("utf-8")), modes.CBC(DEV_CODE_IV)
    ).encryptor()
    encrypted = encryptor.update(data) + encryptor.finalize()
    return base64.b64encode(encrypted).decode("ascii")


def find_devices(obj: Any) -> list[dict[str, Any]]:
    """Busca, a cualquier profundidad, los objetos que tienen deviceId."""
    found: list[dict[str, Any]] = []
    if isinstance(obj, dict):
        if obj.get("deviceId"):
            found.append(obj)
        for value in obj.values():
            if isinstance(value, (dict, list)):
                found.extend(find_devices(value))
    elif isinstance(obj, list):
        for item in obj:
            found.extend(find_devices(item))
    return found


class DolynkClient:
    """Cliente asíncrono para Home Assistant (usa la sesión de aiohttp de HA)."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        base_url: str,
        access_key: str,
        secret_key: str,
        product_id: str,
    ) -> None:
        self._session = session
        self._base_url = base_url.rstrip("/")
        self._access_key = access_key
        self._secret_key = secret_key
        self._product_id = product_id
        self._token: str | None = None
        self._token_expires = 0.0
        self._token_at = 0.0
        self._token_lock = asyncio.Lock()

    async def _post(
        self,
        path: str,
        body: dict[str, Any] | None = None,
        token: str | None = None,
    ) -> dict[str, Any]:
        headers = build_headers(
            self._access_key, self._product_id, self._secret_key, token
        )
        try:
            async with self._session.post(
                f"{self._base_url}{path}",
                headers=headers,
                json=body,
                timeout=aiohttp.ClientTimeout(total=REQUEST_TIMEOUT),
            ) as resp:
                data = await resp.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            raise DolynkError(f"Sin conexión con DoLynk: {type(err).__name__} {err!r}") from err
        if not isinstance(data, dict):
            raise DolynkError("Respuesta inesperada de DoLynk")
        return data

    async def async_get_token(self, stale: str | None = None) -> str:
        """Pide el AppAccessToken (con caché). También valida las credenciales.

        `stale` es el token que DoLynk acaba de rechazar: se pide otro, salvo que otra
        consulta simultánea ya lo haya renovado.
        """
        async with self._token_lock:
            if self._token and self._token != stale and time.monotonic() < self._token_expires:
                return self._token
            return await self._async_new_token()

    async def _async_new_token(self) -> str:
        data = _check(await self._post(PATH_TOKEN), auth=True)
        payload = data.get("data") or {}
        token = payload.get("appAccessToken") if isinstance(payload, dict) else None
        if not token:
            raise DolynkAuthError("Respuesta de token inesperada")
        ttl = _token_ttl(payload)
        # Se renueva un poco antes de que venza.
        self._token = token
        self._token_at = time.monotonic()
        self._token_expires = time.monotonic() + max(60.0, min(ttl, 86400) - 120)
        return token

    async def async_call_raw(self, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        """Llamada de negocio con la respuesta completa.

        Se repite una sola vez, con token nuevo, si DoLynk rechazó el token. Con otro
        error solo se repiten las lecturas, y únicamente si el token puede haber
        vencido: una orden (armar, sirena, ajuste) nunca se manda dos veces.
        """
        token = await self.async_get_token()
        data = await self._post(path, body, token)
        if data.get("success") is True:
            return data
        old = time.monotonic() - self._token_at > TOKEN_FRESH
        rejected = _TOKEN_ERROR.search(f"{data.get('msg') or data.get('message') or ''}") is not None
        read = _READ.search(path) is not None and path not in _NOT_REPEATABLE
        if rejected or (read and old):
            data = await self._post(path, body, await self.async_get_token(stale=token))
        elif old:
            # Por si el motivo era el token: la próxima llamada pide uno nuevo.
            self._token_expires = 0.0
        return _check(data)

    async def async_probe(self, path: str, body: dict[str, Any] | None = None) -> Any:
        """Lectura que puede no estar soportada: un solo intento, sin renovar el token."""
        return _check(await self._post(path, body, await self.async_get_token())).get("data")

    async def async_call(self, path: str, body: dict[str, Any] | None = None) -> Any:
        """Llamada de negocio. Devuelve solo el campo data."""
        return (await self.async_call_raw(path, body)).get("data")

    async def async_get_devices(self) -> list[dict[str, Any]]:
        """Equipos compartidos con el producto (todas las páginas)."""
        devices: list[dict[str, Any]] = []
        page = 1
        while page <= 20:
            data = await self.async_call(
                PATH_DEVICE_LIST, {"pageNum": str(page), "pageSize": "100"}
            )
            batch = find_devices(data)
            devices.extend(batch)
            total_pages = 1
            if isinstance(data, dict):
                try:
                    total_pages = int(data.get("totalPage") or 1)
                except (TypeError, ValueError):
                    total_pages = 1
            if page >= total_pages or not batch:
                break
            page += 1
        # Sin duplicados, conservando el orden.
        unique: dict[str, dict[str, Any]] = {}
        for device in devices:
            unique.setdefault(str(device["deviceId"]), device)
        return list(unique.values())

    async def async_get_accessory_info(self, device_id: str) -> list[dict[str, Any]]:
        """Nombre, tipo y área de cada accesorio de la central."""
        data = await self.async_call(PATH_ACCESSORY_INFO, {"deviceId": device_id})
        return list((data or {}).get("accessoryInfos") or [])

    async def async_get_accessory_status(
        self, device_id: str
    ) -> list[dict[str, Any]]:
        """Estado de todos los accesorios de la central."""
        data = await self.async_call(PATH_ACCESSORY_STATUS, {"deviceId": device_id})
        return list((data or {}).get("accessoryStatus") or [])

    async def async_get_hub_status(self, device_id: str) -> dict[str, Any]:
        """Estado de la central: batería, red, SIM y tamper (getStatus)."""
        data = await self.async_call(PATH_HUB_STATUS, {"deviceId": device_id}) or {}
        if not isinstance(data, dict):
            return {}
        return data.get("deviceStatus") or data

    async def async_get_area_infos(self, device_id: str) -> list[dict[str, Any]]:
        """Áreas de la central (nombre y si están habilitadas)."""
        data = await self.async_call(PATH_AREA_INFOS, {"deviceId": device_id})
        return list((data or {}).get("areaInfos") or [])

    async def async_get_area_arm_mode(self, device_id: str) -> list[dict[str, Any]]:
        """Modo de armado de cada área (T, p1 o D)."""
        data = await self.async_call(PATH_AREA_ARM_MODE, {"deviceId": device_id})
        return list((data or {}).get("armModes") or [])

    async def async_set_area_arm_mode(
        self,
        device_id: str,
        hub_password: str,
        arm_mode: str,
        area_ids: list[int],
        force: bool = False,
    ) -> list[str]:
        """Arma o desarma áreas. Devuelve los motivos de falla, si los hay."""
        body = {
            "deviceId": device_id,
            "devCode": encrypt_dev_code(hub_password, self._secret_key),
            "armMode": arm_mode,
            "areaIds": area_ids,
            "armOptions": {
                "profile": "Force" if force else "Auto",
                "triggerId": TRIGGER_ID,
                "triggerName": TRIGGER_NAME,
            },
        }
        data = await self.async_call(PATH_SET_AREA_ARM_MODE, body) or {}
        reasons: list[str] = [str(r) for r in data.get("failReasons") or []]
        for detail in data.get("detailReasons") or []:
            for item in detail.get("accessoryReasons") or []:
                name = item.get("accessoryName") or item.get("channel")
                reasons.append(f"{name}: {item.get('reason')}")
        return reasons

    async def async_set_accessory_info(
        self,
        device_id: str,
        accessory_type: str | None,
        accessory_id: str,
        changes: dict[str, Any],
    ) -> None:
        """Cambia la configuración de un accesorio (las mismas opciones que DMSS).

        Cada tipo de accesorio tiene su propio endpoint; el genérico solo acepta
        nombre y estado. La central no acepta cambios con un área armada.
        """
        path = SET_ACCESSORY_PATHS.get(str(accessory_type), PATH_SET_ACCESSORY_INFO)
        by_object = str(accessory_type) in OBJECT_FAMILIES
        if by_object and set(changes) <= {"state", "name"}:
            # Estas interfaces no tienen "state": se usa la genérica.
            path = PATH_SET_ACCESSORY_INFO
        elif by_object:
            # Cámara con PIR y sirena con intercomunicador: accessoryId aparte y
            # accessoryInfos como objeto.
            body = {
                "deviceId": device_id,
                "accessoryId": accessory_id,
                "accessoryInfos": pircam_payload(changes) if str(accessory_type) == PIRCAM_TYPE else changes,
            }
            _check_fails(await self.async_call(path, body))
            return
        body = {"deviceId": device_id, "accessoryInfos": [{"id": accessory_id, **changes}]}
        _check_fails(await self.async_call(path, body))

    async def async_get_pircam_snapshot(
        self, device_id: str, accessory_id: str, channel: Any
    ) -> str | None:
        """Pide una foto a la cámara con PIR y devuelve su URL (vale un día)."""
        data = await self.async_call(
            PATH_PIRCAM_SNAPSHOT,
            {"deviceId": device_id, "accessoryId": accessory_id, "channel": channel},
        )
        url = data.get("picUrl") if isinstance(data, dict) else None
        return str(url) if url else None

    # --- Configuración de la central ---

    async def async_get_hub_function(self, device_id: str, config: str) -> bool:
        """Estado de una función on/off de la central (getEnable)."""
        return bool(await self.async_call(PATH_HUB_ENABLE_GET, {"deviceId": device_id, "config": config}))

    async def async_set_hub_function(self, device_id: str, config: str, enable: bool) -> None:
        """Activa o desactiva una función de la central (setEnable)."""
        await self.async_call(
            PATH_HUB_ENABLE_SET, {"deviceId": device_id, "enable": enable, "config": config}
        )

    async def async_get_sia_report(self, device_id: str) -> bool | None:
        """Si la central manda sus eventos a la receptora 1 (getArcConfig).

        Solo se toma "enable": la cuenta, la clave y la dirección no se guardan.
        """
        data = await self.async_call(PATH_HUB_ARC_GET, {"deviceId": device_id})
        value = data.get("enable") if isinstance(data, dict) else None
        return value if isinstance(value, bool) else None

    async def async_get_heartbeat(self, device_id: str) -> dict[str, Any]:
        """Heartbeat de la central: intervalo (s) y cantidad de pérdidas antes de dar offline."""
        raw = await self.async_call_raw(PATH_HUB_HEARTBEAT_GET, {"deviceId": device_id})
        data = raw.get("data", raw)
        if isinstance(data, list):
            # La API devuelve una lista por accesorio; solo se toma la entrada de la central.
            # Es un ajuste único de la central (setHeartbeat solo recibe deviceId) que se
            # aplica a todos los accesorios, así que cualquier fila sirve.
            rows = [row for row in data if isinstance(row, dict)]
            hub_rows = [row for row in rows if row.get("accessoryId") in (None, "", device_id)]
            source = (hub_rows or rows or [{}])[0]
        else:
            source = data if isinstance(data, dict) else {}
        return {"interval": source.get("interval"), "offlineTimes": source.get("offlineTimes")}

    async def async_set_heartbeat(self, device_id: str, interval: int, offline_times: int) -> None:
        """Cambia el heartbeat de la central (setHeartbeat)."""
        await self.async_call(
            PATH_HUB_HEARTBEAT_SET,
            {"deviceId": device_id, "interval": interval, "offlineTimes": offline_times},
        )

    async def async_get_power_delay(self, device_id: str) -> int | None:
        """Demora por corte de 220 V de la central (getMainPowerFaultDelayTime)."""
        value = await self.async_call(PATH_HUB_POWER_DELAY_GET, {"deviceId": device_id})
        return value if isinstance(value, int) else None

    async def async_set_power_delay(self, device_id: str, delay: int) -> None:
        """Cambia la demora por corte de 220 V (setMainPowerFaultDelayTime)."""
        await self.async_call(PATH_HUB_POWER_DELAY_SET, {"deviceId": device_id, "delayTime": delay})

    async def async_get_tamper_siren(self, device_id: str) -> dict[str, Any]:
        """Tamper de la central (getChassisIntrusionEnable): alarma, sirena y sirena desarmada."""
        raw = await self.async_call_raw(PATH_HUB_TAMPER_SIREN_GET, {"deviceId": device_id})
        source = raw.get("data") if isinstance(raw.get("data"), dict) else {}
        return {key: source.get(key) for key in TAMPER_FIELDS if source.get(key) is not None}

    async def async_set_tamper_siren(self, device_id: str, values: dict[str, bool]) -> None:
        """Cambia el tamper de la central (setChassisIntrusionEnable).

        Los tres campos son opcionales pero valen false si se omiten: siempre se mandan todos.
        """
        body: dict[str, Any] = {"deviceId": device_id}
        body.update({key: bool(values.get(key)) for key in TAMPER_FIELDS})
        await self.async_call(PATH_HUB_TAMPER_SIREN_SET, body)

    async def async_get_talkback(self, device_id: str) -> dict[str, Any]:
        """Servicio de intercomunicador de la central: activo y límite de tiempo (min)."""
        data = await self.async_probe(PATH_HUB_TALKBACK_GET, {"deviceId": device_id})
        if not isinstance(data, dict):
            return {}
        return {key: data[key] for key in ("enable", "timeLimit") if data.get(key) is not None}

    async def async_set_talkback(self, device_id: str, values: dict[str, Any]) -> None:
        """Cambia el servicio de intercomunicador (un campo por vez, como pide Dahua)."""
        await self.async_call(PATH_HUB_TALKBACK_SET, {"deviceId": device_id, **values})

    async def async_get_messages(
        self, device_ids: list[str], begin_ms: int, end_ms: int, page: int = 1
    ) -> dict[str, Any]:
        """Mensajes de las centrales entre dos horas UTC en ms, del más viejo al más nuevo."""
        data = await self.async_call(
            PATH_MESSAGES,
            {
                "deviceList": [{"deviceId": device_id} for device_id in device_ids],
                "beginTime": begin_ms,
                "endTime": end_ms,
                "sortOrder": "asc",
                "pageNum": page,
                "pageSize": 50,
            },
        )
        return data if isinstance(data, dict) else {}

    async def async_get_system_status(self, device_id: str) -> dict[str, Any]:
        """Chequeo del estado del sistema: qué condiciones impiden armar (getSystemStatus).

        Devuelve solo las condiciones que la central soporta (las null se omiten).
        """
        data = await self.async_call(PATH_SYSTEM_STATUS, {"deviceId": device_id})
        status = data.get("systemStatus") if isinstance(data, dict) else None
        checks = status.get("preventionOfArming") if isinstance(status, dict) else None
        if not isinstance(checks, dict):
            return {}
        return {key: value for key, value in checks.items() if value is not None}
