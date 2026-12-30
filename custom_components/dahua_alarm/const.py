"""Constantes de la integración Dahua All-in-One."""

DOMAIN = "dahua_alarm"
DATA_AREAS = "dahua_alarm_areas"  # áreas elegidas en el alta, hasta que cargue cada equipo
MANUFACTURER = "Dahua"

CONF_ACCESS_KEY = "access_key"
CONF_SECRET_KEY = "secret_key"
CONF_PRODUCT_ID = "product_id"
CONF_REGION = "region"

# Opciones (botón Configurar en la tarjeta de la integración).
CONF_SCAN_INTERVAL = "scan_interval"
CONF_DEVICE_IDS = "device_ids"
CONF_HUB_PASSWORD = "hub_password"  # clave de la central (para armar/desarmar)
CONF_CODE = "code"  # código que pide el panel de HA
# Conexión local a la central (DHIP, puerto 5000).
CONF_LOCAL_HOST = "local_host"
CONF_LOCAL_PORT = "local_port"
CONF_LOCAL_USER = "local_user"
CONF_LOCAL_PASSWORD = "local_password"
DEFAULT_LOCAL_PORT = 5000
# Tipo de entrada: por DoLynk (nube) o directa a la central (local).
CONF_CONNECTION = "connection"
CONNECTION_LOCAL = "local"
# Entrada de una cámara por DoLynk (ver ipc.py).
CONNECTION_CAMERA = "camera"
# Cámara directa por la red local, sin DoLynk (ver ipc_lan.py).
CONNECTION_CAMERA_LOCAL = "camera_local"
# Portero y monitor por la red local (ver intercom.py): comparten las plataformas de las cámaras.
CONNECTION_INTERCOM = "intercom_local"
CONNECTION_MONITOR = "monitor_local"
INTERCOM_CONNECTIONS = (CONNECTION_INTERCOM, CONNECTION_MONITOR)
# Grabador con todos sus canales (ver recorder.py).
CONNECTION_RECORDER = "recorder_local"
CAMERA_LAN_CONNECTIONS = (CONNECTION_CAMERA_LOCAL, *INTERCOM_CONNECTIONS, CONNECTION_RECORDER)
CAMERA_CONNECTIONS = (CONNECTION_CAMERA, *CAMERA_LAN_CONNECTIONS)
DEFAULT_CAMERA_PORT = 37777
# Switch administrable por su página web (ver netswitch.py).
CONNECTION_SWITCH = "switch_local"
# Entradas directas al equipo, con su propia IP y clave.
LOCAL_CONNECTIONS = (CONNECTION_LOCAL, *CAMERA_LAN_CONNECTIONS, CONNECTION_SWITCH)
# Opciones de 0.15-0.17, cuando una entrada mezclaba DoLynk y local: se pasan a la local.
CONF_CAMERA_HOST = "camera_host"
CONF_CAMERA_USER = "camera_user"
CONF_CAMERA_PASSWORD = "camera_password"
# Transporte local detectado al dar de alta: "dhip" (TCP 5000) o "http" (/RPC2).
CONF_LOCAL_TRANSPORT = "local_transport"
CONF_FORCE_ARM = "force_arm"  # armar aunque haya zonas abiertas
# Si arma una automatización, un script automático o Alexa (sin usuario),
# arma forzado: no hay nadie para responder "¿Activar igual?".
CONF_FORCE_ARM_AUTOMATION = "force_arm_automation"
DEFAULT_FORCE_ARM_AUTOMATION = True
# Si nadie contesta "¿Activar igual?" en CONFIRM_WINDOW segundos, se arma igual.
CONF_ARM_UNANSWERED = "arm_unanswered"
DEFAULT_ARM_UNANSWERED = True
# Cada cuánto se consulta el estado a DoLynk. Lo elige el usuario en las opciones de la entrada;
# Dahua recomienda 60 s o más. Los mensajes de la central van aparte (EVENT_INTERVAL).
DEFAULT_SCAN_INTERVAL = 60  # segundos
MIN_SCAN_INTERVAL = 1
MAX_SCAN_INTERVAL = 3600

# Cada cuánto se vuelve a buscar centrales y datos fijos (nombres, áreas).
DISCOVERY_INTERVAL = 600  # segundos
DISCOVERY_INTERVAL_EMPTY = 120  # si todavía no hay centrales compartidas
# Cada cuánto se revisa si se crearon, borraron o renombraron áreas.
AREA_CHECK_INTERVAL = 60  # segundos

# Servidores de DoLynk según la región donde están los equipos.
REGIONS = {
    "frankfurt": "https://open-api-fk.dolynkcloud.com",
    "oregon": "https://open-api-or.dolynkcloud.com",
    "singapore": "https://open-api-sg.dolynkcloud.com",
}
DEFAULT_REGION = "frankfurt"

API_VERSION = "V1"
SIGN_TYPE_SIMPLE = "simple"
REQUEST_TIMEOUT = 30  # segundos

PATH_TOKEN = "/open-api/api-base/auth/getAppAccessToken"
PATH_DEVICE_LIST = "/open-api/api-iot/device/getDeviceList"
PATH_ACCESSORY_INFO = "/open-api/api-iot/device/alarm/getAccessoryInfo"
PATH_ACCESSORY_STATUS = "/open-api/api-iot/device/alarm/getAccessoryStatus"
PATH_AREA_INFOS = "/open-api/api-iot/device/alarm/getAreaInfos"
PATH_AREA_ARM_MODE = "/open-api/api-iot/device/alarm/getAreaArmMode"
PATH_SET_AREA_ARM_MODE = "/open-api/api-iot/device/alarm/setAreaArmMode"
PATH_HUB_STATUS = "/open-api/api-iot/device/alarm/getStatus"

# Datos que exige setAreaArmMode para identificar quién armó.
TRIGGER_ID = "homeassistant"
TRIGGER_NAME = "Home Assistant"

# Cifrado de la clave de la central (documentación de setAreaArmMode).
DEV_CODE_IV = b"86E2DB6D77B5E9CD"

# Modos de armado que devuelve DoLynk.
ARM_MODE_AWAY = "T"
ARM_MODE_HOME = "p1"
ARM_MODE_DISARMED = "D"

# Servicio por entidad: arma con confirmación (devuelve los motivos del rechazo).
SERVICE_ARM_WITH_CONFIRMATION = "arm_with_confirmation"

# "¿Activar igual?" fuera del panel (celular, popup): tras un rechazo de un
# armado hecho con código, se puede confirmar sin volver a pedirlo durante
# este tiempo. Solo vale para ese rechazo.
SERVICE_CONFIRM_ARM = "confirm_arm"
SERVICE_CANCEL_ARM = "cancel_arm"
CONFIRM_WINDOW = 120  # segundos
EVENT_ARM_REJECTED = "dahua_alarm_arm_rejected"

# Configuración de accesorios (las mismas opciones que DMSS). Cada tipo tiene
# su propio endpoint; el genérico solo acepta nombre y estado.
PATH_SET_ACCESSORY_INFO = "/open-api/api-iot/device/alarm/setAccessoryInfo"
KEYPAD_TYPE = "LCDKeypad"
PIRCAM_TYPE = "PIRCam"
INTERCOM_SIREN_TYPE = "IntercomSiren"
# Foto de la cámara con PIR. Dahua recomienda no pedirla más seguido que cada 30 s.
PATH_PIRCAM_SNAPSHOT = "/open-api/api-iot/device/alarm/getPirCamSnapUrl"
PIRCAM_SNAPSHOT_MIN_INTERVAL = 30  # segundos
# Segundos de espera tras un cambio antes de releer la configuración de la central.
CONFIG_APPLY_DELAY = 3
# Tiempo máximo de espera a que DoLynk devuelva un cambio antes de reenviarlo una vez.
CONFIG_CONFIRM_TIMEOUT = 45  # segundos
# Tiempo máximo que se sostiene un cambio enviado que DoLynk todavía no devuelve.
PENDING_CHANGE_TIMEOUT = 150  # segundos

# Tipos de accesorio con contacto de puerta (binario "Puerta"). Los demás no lo tienen
# (PIR, llavero, humo, gas...).
DOOR_TYPES = {"DoorMagnetism", "DoorDetector", "DoorDetectorPlus"}
# Tipos que nunca tienen contacto de puerta aunque la API informe doorState.
NO_DOOR_TYPES = {
    "PassiveInfrared", "PIRCam", "RemoteControl", "AlarmBell", "LCDKeypad", "UrgencyButton",
    "IntercomSiren",
}
# Tipos sin sensor de temperatura aunque la API informe ambientTemperature (siempre 0).
NO_TEMPERATURE_TYPES = {"UrgencyButton"}
# Equipos sin tamper físico (20/12/2026: el botón de pánico ARD821-W2 no tiene).
NO_TAMPER_TYPES = {"UrgencyButton"}

# Configuración de la central (DoLynk: "Alarm Hub Function Configuration",
# "Heartbeat", "Main Power Failure Delay Time", "Tamper Alarm Enable", "System Status").
PATH_HUB_ENABLE_SET = "/open-api/api-iot/device/alarm/setEnable"
PATH_HUB_ENABLE_GET = "/open-api/api-iot/device/alarm/getEnable"
PATH_HUB_HEARTBEAT_SET = "/open-api/api-iot/device/alarm/setHeartbeat"
PATH_HUB_HEARTBEAT_GET = "/open-api/api-iot/device/alarm/getHeartbeat"
PATH_HUB_POWER_DELAY_SET = "/open-api/api-iot/device/alarm/setMainPowerFaultDelayTime"
PATH_HUB_POWER_DELAY_GET = "/open-api/api-iot/device/alarm/getMainPowerFaultDelayTime"
PATH_HUB_TAMPER_SIREN_SET = "/open-api/api-iot/device/alarm/setChassisIntrusionEnable"
PATH_HUB_TAMPER_SIREN_GET = "/open-api/api-iot/device/alarm/getChassisIntrusionEnable"
# Servicio de intercomunicador de la central (ARC3800H).
PATH_HUB_TALKBACK_SET = "/open-api/api-aiot/alarm/setTalkbackInfo"
PATH_HUB_TALKBACK_GET = "/open-api/api-aiot/alarm/getTalkbackInfo"
PATH_SYSTEM_STATUS = "/open-api/api-iot/device/alarm/getSystemStatus"
PATH_HUB_ARC_GET = "/open-api/api-iot/device/alarm/getArcConfig"
PATH_MESSAGES = "/open-api/api-message/getMessage"

# Mensajes de la central (eventos casi en tiempo real).
EVENT_INTERVAL = 2  # segundos entre consultas de mensajes
EVENT_LOOKBACK = 60  # al arrancar, mensajes de hasta 60 s atrás
EVENT_BUS_NAME = "dahua_alarm_event"
SIGNAL_EVENT = "dahua_alarm_message"
# Tipos de mensaje de una central de alarma (Get Supported Message Types, categoría ARC).
MESSAGE_TYPES = (
    "AlarmLocal", "AlarmInputSourceSignal", "SOSAlert", "RCEmergencyCall", "TiltAlarm",
    "ShockAlarm", "OverTemperatureAlarm", "SensorAbnormal", "DevShiftAlarm",
    "BatteryLowPower", "PowerFault", "ATSFault", "ATPFault", "ModuleLost",
    "WireLessDevBatteryLoss", "WireLessDevPowerLoss", "KeypadLock", "OverLimitProtection",
    "AreaArmModeChange", "ArmingFailure", "AlarmOutput", "ManualTest", "SIAEvent",
    "ChassisIntruded", "online", "offline", "RFJamming", "UserModified",
    "WireLessDevLowPower", "CardInfo", "DeviceModified", "SubmoduleLost", "VideoTalkLog",
)
# Mensajes de disparo: prenden el sensor de alarma del accesorio y disparan el área.
EVENT_ALARM_TYPES = {
    "AlarmLocal", "AlarmInputSourceSignal", "SOSAlert", "RCEmergencyCall", "TiltAlarm",
    "ShockAlarm", "DevShiftAlarm", "OverTemperatureAlarm",
}
# Segundos que el sensor de alarma queda prendido tras un disparo sin mensaje de fin.
EVENT_ALARM_HOLD = 10
# Mensajes que cambian el estado: se actualiza el estado enseguida.
EVENT_REFRESH_TYPES = {
    "AlarmLocal", "AlarmInputSourceSignal", "SOSAlert", "RCEmergencyCall", "TiltAlarm",
    "ShockAlarm", "SensorAbnormal", "DevShiftAlarm", "PowerFault", "ModuleLost",
    "AreaArmModeChange", "ChassisIntruded", "online", "offline", "OverTemperatureAlarm",
}

# Tamper de la central (get/setChassisIntrusionEnable): campo -> (clave, nombre).
TAMPER_FIELDS = {
    "enable": ("tamper_alarm", "Alarma por tamper de la central"),
    "alarmBellEnable": ("tamper_siren", "Sirena ante tamper de la central"),
    "disarmLinkageAlarmBellEnable": ("tamper_siren_disarmed", "Sirena ante tamper con la alarma desarmada"),
}

# Funciones on/off de la central (config de setEnable): código -> (clave, nombre).
# DHCP y WirelessNetwork no se exponen: cambiarlas puede cortar la conexión de la central.
HUB_FUNCTIONS = {
    "LEDGlobal": ("led_global", "LED global"),
    "AttenuationMode": ("attenuation_mode", "Modo atenuación"),
    "SystemStatusCheck": ("system_status_check", "Chequeo del sistema"),
    "MainPowerFault": ("main_power_fault", "Detección de corte de 220 V"),
    "ChassisIntrusion": ("chassis_intrusion", "Detección de tamper de la central"),
    "CloudPlatform": ("cloud_platform", "Detección de conexión a la nube"),
    "WiredAndWirelessNetworkFailure": ("network_failure", "Falla de red cableada y Wi-Fi"),
    "MobileNetworkFailure": ("mobile_network_failure", "Falla de red móvil"),
    "RFJamming": ("rf_jamming", "Detección de interferencia RF"),
    "DisableBeepLinkage": ("disable_beep", "Desactivar sonidos de la central"),
}

# Chequeo del estado del sistema (getSystemStatus -> systemStatus.preventionOfArming).
# No son fallas actuales: es la configuración de qué condiciones impiden armar
# (true = activa, null = la central no la soporta). La API no permite cambiarla.
SYSTEM_FAULTS = {
    "intrusionDetectorActivated": "Impide armar: detector de intrusión activado",
    "holdupDeviceActivated": "Impide armar: dispositivo de atraco activado",
    "movementDetectorMasked": "Impide armar: detector de movimiento enmascarado",
    "movementDetectorRangeReduction": "Impide armar: alcance del detector reducido",
    "intrusionDetectorFault": "Impide armar: falla de detector de intrusión",
    "tamperCondition": "Impide armar: tamper",
    "interconnectionFaults": "Impide armar: falla de interconexión",
    "primaryPowerSourceFault": "Impide armar: falla de alimentación principal",
    "alternativePowerSourceFault": "Impide armar: falla de alimentación de respaldo",
    "alternativePowerLoss": "Impide armar: sin alimentación de respaldo",
    "alternativePowerLow": "Impide armar: batería de respaldo baja",
    "alarmTransmissionSystemFault": "Impide armar: falla del sistema de transmisión",
    "warningDeviceFault": "Impide armar: falla de sirena",
    "alarmServerConnectFault": "Impide armar: sin conexión con el servidor de alarmas",
    "siaConnectFault": "Impide armar: sin conexión SIA",
    "atsFault": "Impide armar: falla ATS",
    "atpPrimaryFault": "Impide armar: falla ATP principal",
    "atpAlternativeFault": "Impide armar: falla ATP alternativa",
    "hubOnApMode": "Impide armar: central en modo AP",
}

# Cada cuánto se busca firmware nuevo en la página de Dahua (meses). Dahua publica pocas
# versiones por año: no se ofrecen plazos cortos.
CONF_FIRMWARE_CHECK = "firmware_check"
FIRMWARE_CHECKS = {"m3": 3, "m6": 6, "m12": 12, "never": 0}
DEFAULT_FIRMWARE_CHECK = "m3"
