"""Textos que se arman en el código y se muestran en HA (motivos y detalles de error).

Copyright Guillermo Scarantino. Licencia Apache 2.0.

Los nombres y estados de las entidades están en translations/. Acá va solo lo que
llega de la central (en inglés) o se redacta en el código (en español).
"""

from __future__ import annotations

import re

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from .const import DOMAIN

# Motivo que manda la central ("Puerta Fondo: Open") -> español.
_REASONS_ES = {
    "Open": "abierta",
    "Tamper": "tamper abierto",
    "Offline": "sin conexión",
    "LowBattery": "batería baja",
}

# Detalles redactados en español -> inglés.
_DETAILS_EN = {
    "la central no confirmó el cambio y no informó el motivo": "the hub did not confirm the change or give a reason",
    "La central rechazó el cambio": "The hub rejected the change",
    "el grabador ya toma la hora de internet (NTP)": "the recorder already gets the time from the internet (NTP)",
    "el grabador no aplicó la hora": "the recorder did not apply the time",
    "el grabador no informa la hora": "the recorder does not report the time",
    "la central no aplicó el cambio": "the hub did not apply the change",
    "la central no la informa": "not reported by the hub",
    "la central no informa el número de serie del equipo": "the hub does not report the device serial number",
    "la central no informó la lista de equipos": "the hub did not report the device list",
    "sin respuesta de la central": "no answer from the hub",
    "sin conexión con la central": "no connection to the hub",
    "la central no entregó el archivo": "the hub did not deliver the file",
    "Esperá 30 segundos entre fotos": "Wait 30 seconds between snapshots",
    "sin conexión con la cámara": "no connection to the camera",
    "la central no informó este ajuste": "the hub did not report this setting",
    "no quedan posiciones libres en la cámara": "there are no free positions left on the camera",
    "esta cámara no tiene zoom óptico ni posición exacta": "this camera has no optical zoom or exact positioning",
    "la cámara no informó su posición": "the camera did not report its position",
    "DoLynk devolvió error": "DoLynk returned error",
    "Sin conexión con DoLynk": "No connection to DoLynk",
    "Respuesta inesperada de DoLynk": "Unexpected answer from DoLynk",
    "la cámara no aceptó la orden": "the camera did not accept the command",
    "la cámara no tiene esta configuración": "the camera does not have this setting",
    "formato no conocido en esta cámara": "unknown format on this camera",
    "la cámara no guardó el cambio": "the camera did not save the change",
    "la cámara no admite ese valor y dejó": "the camera does not support that value and set",
    "no está disponible por la red local": "not available over the local network",
    "la cámara no informa la tarjeta SD": "the camera does not report the SD card",
    "la cámara no prendió la sirena": "the camera did not turn on the siren",
    "la cámara no está conectada en forma local": "the camera is not connected locally",
    "La central rechazó el ingreso": "The hub rejected the login",
    "La cámara rechazó el ingreso": "The camera rejected the login",
    "Sin respuesta de la central": "No answer from the hub",
    "La cámara no contestó": "The camera did not answer",
    "el grabador no está conectado": "the recorder is not connected",
    "el disco es del grabador": "the disk belongs to the recorder",
    "reiniciaría el grabador": "it would restart the recorder",
    "Movimiento": "Motion",
    "Persona": "Person",
    "Vehículo": "Vehicle",
    "Cruce de línea": "Line crossing",
    "Intrusión": "Intrusion",
    "Alarma": "Alarm",
    "No hay una llamada activa": "There is no active call",
    "no se mueve": "it does not move",
    "función no disponible": "function not available",
    "la cámara no contesta": "the camera does not answer",
    "No se pudo listar los equipos": "Could not list the devices",
    "la cámara no figura en DoLynk (¿sigue compartida?)":
        "the camera is not listed in DoLynk (is it still shared?)",
    "la cámara no informó su número de serie": "the camera did not report its serial number",
    "la central no mandó el desafío de ingreso": "the hub did not send the login challenge",
    "la cámara no mandó el desafío de ingreso": "the camera did not send the login challenge",
    "la central cortó la conexión sin responder": "the hub closed the connection without answering",
    "la cámara cortó la conexión en el ingreso": "the camera closed the connection during login",
    "la cámara cortó la conexión": "the camera closed the connection",
    "conexión cerrada": "connection closed",
    "respuesta con cabecera inválida": "answer with an invalid header",
    "respuesta de ingreso inválida": "invalid login answer",
    "respuesta de ingreso desconocida": "unknown login answer",
    "paquete inválido": "invalid packet",
    "usuario o clave incorrectos": "wrong user or password",
    "usuario bloqueado": "user locked",
    "usuario deshabilitado": "user disabled",
    "usuario en uso en otro lado": "user in use elsewhere",
    "sin permiso para esta función": "no permission for this function",
    "ingreso rechazado": "login rejected",
    "Autenticación rechazada": "Authentication rejected",
    "Respuesta de token inesperada": "Unexpected token answer",
    "fila inexistente": "row does not exist",
    "solo se permiten funciones de lectura": "only read functions are allowed",
    "no hay una central local cargada con ese entry_id": "no local hub is loaded with that entry_id",
    "la central local no está conectada": "the local hub is not connected",
    "sin respuesta del switch": "no answer from the switch",
    "respuesta incompleta del switch": "incomplete answer from the switch",
    "el equipo no contestó como un switch Dahua": "the device did not answer like a Dahua switch",
    "el switch no aceptó el ingreso": "the switch did not accept the login",
    "el switch no tiene sesiones libres": "the switch has no free sessions",
    "clave del switch incorrecta": "wrong switch password",
    "usuario del switch bloqueado por varios ingresos fallidos":
        "switch user locked after several failed logins",
    "el switch no abrió la sesión": "the switch did not open the session",
    "el switch rechazó el pedido": "the switch rejected the request",
    "el switch no informó su número de serie": "the switch did not report its serial number",
    "el switch no informó sus puertos": "the switch did not report its ports",
    "la vigilancia no se puede usar con el PoE forzado": "the watchdog cannot be used with forced PoE",
    "el switch no guardó el cambio": "the switch did not save the change",
    "el switch no informó todos los ajustes PoE del puerto": "the switch did not report all the PoE settings of the port",
    "el puerto no tiene PoE": "the port has no PoE",
    "no hay un equipo cargado con ese entry_id": "no loaded device has that entry_id",
    "Se actualiza desde la página web del switch": "Updated from the switch web page",
    "novedades": "release notes",
    "no llegan las respuestas largas; si se entra por VPN, bajar su MTU a 1280":
        "long answers do not arrive; over a VPN, lower its MTU to 1280",
    "sin respuesta": "no answer",
    "sin conexión": "no connection",
    "código": "code",
}


def shown(hass: HomeAssistant, text: str) -> str:
    """El texto en el idioma de Home Assistant (español o inglés)."""
    if (hass.config.language or "en").startswith("es"):
        head, sep, reason = text.rpartition(": ")
        return f"{head}{sep}{_REASONS_ES[reason]}" if reason in _REASONS_ES else text
    for spanish, english in _DETAILS_EN.items():
        text = re.sub(rf"(?<!\w){re.escape(spanish)}(?!\w)", english, text)
    return text


def config_error(hass: HomeAssistant, detail: Exception | str) -> HomeAssistantError:
    """Error "No se pudo cambiar la configuración: ..." en el idioma de Home Assistant."""
    return HomeAssistantError(
        translation_domain=DOMAIN,
        translation_key="config_failed",
        translation_placeholders={"error": shown(hass, str(detail) or type(detail).__name__)},
    )
