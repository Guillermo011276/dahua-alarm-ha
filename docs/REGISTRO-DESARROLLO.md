# Registro de desarrollo · Dahua All-in-One

Bitácora técnica para armar el manual y para que otros colaboradores entiendan cada decisión. Sin datos personales.

## 02/01/2027 · Versión 0.66.0b2: segunda revisión del portero

Revisión del código de la 0.62 a la 0.66, sin equipos reales. Cada falla se reprodujo con una prueba antes de corregirla.

- **Usuario borrado o desactivado:** el programa de Windows que ya estaba en escucha seguía enterándose de los timbres. Ahora se desconecta al borrarlo y se calla al desactivarlo. Un usuario desactivado tampoco abre la puerta, aunque la orden llegue por otro camino.
- **Desconectar un programa** también anula el código de conexión que hubiera quedado pendiente.
- **Vuelven a tocar mientras alguien habla:** si otro tocaba *Cortar*, se cortaba esa conversación y el registro decía que había cortado él. Ahora solo calla el timbre.
- **Sin conexión con Home Assistant:** el aviso se calla, y vuelve si la llamada sigue. Antes sonaba hasta reconectar y después no volvía a salir.
- **Página suelta (`door_window.js`):** sin conexión, cada intento fallido pedía dos más (255 en 17 segundos). Ahora es uno cada 2 segundos.
- **Permiso del micrófono sin contestar:** a los 20 segundos la llamada queda libre para los demás.
- **Apagado de Home Assistant:** ya no espera a los programas en escucha.
- **Reinicio durante una llamada:** en el registro quedaba "Están tocando" para siempre. Ahora dice que Home Assistant se reinició.
- 411 pruebas: 7 nuevas.
- **Sin control por usuario, a propósito o por decidir:** hablar por la cámara *Hablar* y el botón *Cortar llamada* los puede usar cualquier usuario que llegue a esas entidades. Una automatización que abre la puerta abre también si la dispara un usuario sin permiso.

## 02/01/2027 · Versión 0.66.0b1: resolución, y todo en una sola rama

- **Une** la 0.64.0b1 (ventana del portero) y la 0.65.0b1 (línea de tiempo), que salían por separado de la 0.63.0b1.
- **Resolución (`Encode`: `Width`, `Height` y `CustomResolutionName`):** las opciones salen de `magicBox.getProductDefinition`, campo `EncodingResolutionLimit`, con una lista por video (0 el principal, 1 el de baja resolución). Los nombres (1080P, 720P, D1, VGA, CIF, QVGA) se pasan a medidas; D1 y CIF cambian con la norma. Un nombre desconocido no se ofrece, y con una sola opción no aparece el ajuste.
- **Ajustes de la 0.63.0b1 probados con una DH-H3A y una DH-P3F-PV:** guardan todos y vuelven al valor anterior, comparando las tablas enteras. G.711 queda a 8000 Hz; AAC y PCM, a 16000.
- **Medido:** al subir los FPS, la DH-H3A sube sola el bitrate (de 1536 a 2560) y no lo baja al volver. Fuera de rango, las dos guardan el límite más cercano. `encode.getConfigCaps` da error en las dos.
- **Resolución probada con las mismas dos cámaras:** ofrecen 2304x1296, 1920x1080 y 1280x720, y 640x360 y 320x240 en baja resolución, y guardan todas. Al cambiarla, la cámara puede ajustar el bitrate (a 252 en 320x240, a 1536 desde 1080P) y no lo repone al volver. Ese valor puede tardar hasta 30 s en verse en Home Assistant.
- **Falta** comprobar que se pueda seguir hablando después de cambiar el formato del audio, y que tomen la hora de un servidor.
- 404 pruebas: 6 nuevas de la resolución.

## 02/01/2027 · Versión 0.65.0b1: línea de tiempo de las grabaciones

- **Tarjeta `custom:dahua-timeline-card`** (`timeline_card.js`), sin librerías ni cambios en el grabador. `timeline.py` tiene los comandos `timeline_cameras`, `timeline_day` y `timeline_play`.
- **El día:** los archivos de `mediaFileFind` y el historial de `detect_*`, del canal y de la cámara directa con el mismo número de serie. Medido en un DHI-NVR2108HS-I2: graba de corrido, corta un archivo en cada evento (896 en un día) y en algunos canales marcó solo `VideoMotion` donde la cámara directa había visto personas; en otros sí marca personas o cruces de línea. Los códigos desconocidos de `Events` salen como "Otro aviso".
- **Lecturas:** un día terminado no se vuelve a pedir durante una hora; del de hoy se pide desde el último archivo. Hasta 6000 archivos por día.
- **Reproducir:** `cam/playback` acepta una hora en medio de un archivo y pasa de un archivo a otro sin cortes (medido). El reproductor de Home Assistant se saltea unos 5 s al abrir: se pide esa diferencia de más, y 5 s más en un evento. Cada pedido llega hasta el final del tramo corrido; en un hueco se abre otro.
- **Cortar:** la reproducción es una suscripción. Al saltar, cambiar de cámara o cerrar la página se corta. Cuando se termina el video, Home Assistant espera 10 s y lo vuelve a pedir desde el principio: se cierra a los 8 s y la tarjeta sigue con lo que viene.
- **Medios:** el grabador queda leyendo 60 s después de cerrar un video, no una hora.
- **Reproductor:** Chrome no reproduce ese HLS por su cuenta. Se usa `ha-hls-player`, que se baja recién cuando una pantalla crea una tarjeta con video.
- **Límites:** cada salto demora lo que tarda en abrir (unos 8 s medidos). No hay cámara rápida. Supone que el grabador y Home Assistant están en la misma hora.
- **Al cortar un video que todavía se está abriendo,** Home Assistant no puede interrumpirlo: el grabador se libera cuando termina de abrir (30 s como mucho). Por eso la tarjeta espera 0,35 s antes de pedir: con varios toques seguidos sale uno solo.
- 394 pruebas: 8 nuevas, una con la tarjeta en la pantalla real de Home Assistant y otra con el video de Home Assistant y un grabador simulado. Falta ver los `Events` de otros modelos.
- **Probada con un DHI-NVR2108HS-I2 real,** sin cambios en el código: un día con 333 marcas se lee en 1,9 s y los demás en menos de 1 s, sin códigos desconocidos. Al tocar un evento arranca antes de la marca, a unos 9 s del toque, y la hora de la tarjeta coincide con la impresa en la imagen (diferencia de hasta 4 s). Siguió sola en un hueco de 47 s, al pasar de día y al alcanzar lo último grabado de hoy; cada paso demora unos 20 s, porque Home Assistant tarda en dar por terminado un video. Al saltar o cerrar la tarjeta, Home Assistant cortó todas las reproducciones en 2 s o menos, también las que se estaban abriendo.
- **En el registro de Home Assistant** queda "Error from stream worker: Stream ended" cada vez que un tramo llega a su fin. Lo escribe Home Assistant y no es una falla.

## 02/01/2027 · Versión 0.63.0b1: ajustes de video, audio, hora y reinicio en las cámaras

- **Solo en cámaras directas** (`DIRECT_CHOICES`, `DIRECT_NUMBERS` y `ntp` en `ipc_control.py`). En un canal o un portero esas tablas son del equipo.
- **Video (`Encode`):** `FPS`, `BitRate` y `BitRateControl`. En el principal se escriben todas las filas de `MainFormat` (tipos de grabación); en el de baja resolución, solo `ExtraFormat[0]`, porque las otras son de videos que la cámara no tiene. Al cambiar `FPS` se ajusta `GOP` en proporción, para que el cuadro completo siga saliendo cada la misma cantidad de segundos.
- **Límites:** la cámara no informa el máximo de FPS ni el rango de bitrate por red local. El control ofrece hasta 25 o 30 FPS según la norma que declara (PAL o NTSC) y hasta 8192 kbit/s (4096 en baja resolución). Si la cámara guarda otro valor, se muestra ese y se avisa.
- **Audio:** los formatos salen de `devAudioEncode.getCaps` (`SourceType`), que necesita antes `devAudioEncode.factory.instance` con `{"channel": 0, "stream": 0}`. Sin esa respuesta no se ofrece. G.711 va con 8000 Hz y AAC con 16000; en PCM no se toca la frecuencia.
- **Hora (`NTP`):** `Enable`, `Address` y `TimeZone`, un número de 0 a 32 (22 = GMT-3) según la documentación de la API HTTP de Dahua. Al prenderla se escribe también la zona de Home Assistant sin horario de verano: con la zona equivocada, la hora quedaría mal. `TimeZoneDesc` no se toca.
- **Reinicio (`AutoMaintain`):** lo mismo que en el grabador, más el minuto. `RebootDay` pasó a `ipc_control.py`.
- 386 pruebas: 13 nuevas.


## 02/01/2027 · Versión 0.62.0b1: ventana del portero

- **`door_prompt.py` lleva las reglas** (permisos, llamada, registro) y las guarda en `.storage`; `door_prompt.js` es la ventana y `door_panel.js` el panel, solo para administradores.
- **Permisos:** sin elegir, avisan y abren solo los administradores; los dispositivos entran apagados. `OpenDoorButton` controla el `user_id` del contexto, así que vale para el botón, los servicios y los scripts. Sin usuario (automatizaciones) se permite.
- **Dispositivo:** identificador al azar en el navegador. Cada página abierta tiene además su clave, atada a su conexión: dos pestañas son un dispositivo, pero atiende una sola.
- **Atender:** la primera se queda con la llamada y el aviso se cierra en las demás. Cuando su voz ya está abierta (`connected`) se manda el corte (`hc`), que calla al monitor y a los celulares sin cortar la voz. Desde ahí el portero dice "sin llamada" y se ignora: la llamada termina con *Cortar* o al cerrarse la página. Si el audio no abre, se libera y los demás pueden atender.
- **"Perdida" dura un instante** (`State` 6 y enseguida `HungupPhone`): `async_listen_calls` avisa cada estado. Terminada sin 6 y sin nadie de acá, se anota como atendida o cortada afuera.
- **Si vuelven a tocar mientras alguien habla,** avisa a los demás sin cortarle.
- **Minimizado:** Home Assistant corta la conexión a los 5 minutos y no la retoma hasta volver. En los dispositivos autorizados la página anula ese corte en su propia conexión, sin tocar el ajuste de la persona.
- **Demora:** `jitterBufferTarget = 0` en los receptores. Queda por averiguar la causa de los huecos de audio medidos en una máquina virtual.
- 373 pruebas: 8 nuevas, una con dos navegadores sobre la pantalla real de Home Assistant y video simulado. Falta probar la ventana con un portero real.

## 02/01/2027 · Versión 0.61.0b2: correcciones de las pruebas con equipos reales

- **Probado con una ARC3800H:** armar y desarmar con el código, tres errores, bloqueo de 1 minuto y liberación al desarmar con el llavero.
- **Teclado abierto:** si mientras tanto el área ya quedó como se iba a pedir (llavero, DMSS u otra pantalla), se cierra solo y avisa.
- **Luz blanca de la DH-P3F-PV:** declara `ConfigVersion` 2 y trae dos filas `WhiteLight` por perfil, una `Auto` y otra `Manual`. Escribir `Mode` en las dos no se guarda, así que prender daba error. Ahora se pone primera la fila del modo pedido; en la DH-P3F-PV real tampoco lo guarda. En ese caso se pasa la iluminación a `WhiteMode`: comprobado con la cámara y la entidad `light` que así prende a oscuras, y que al apagar vuelve a `AIMode`. Con luz ambiente no prende, porque sigue en automático, aunque la entidad figure prendida.
- 365 pruebas: 2 nuevas.

## 31/12/2026 · Versión 0.61.0b1: teclado y tarjeta propios

- **Tarjeta `custom:dahua-alarm-card`** (`alarm_card.js`), sin ayudantes ni componentes extra: "Toda la casa" y cada área. Verde = armada, gris = desarmada y lista, naranja = para mirar (algo abierto, armado parcial o sin conexión), rojo = disparada. Se carga sola, como el cartel "¿Activar igual?", que sigue igual.
- **Teclado:** cada dígito se ve un segundo y se tapa, el error sale en rojo y las teclas se leen con `event.code`, así anda el numérico con Bloq Num apagado.
- **Bloqueo por códigos incorrectos (`lockout.py`):** 3 errores bloquean 1 minuto; después 5, 10, 30 y 60, y después del todo. Lo controla la integración, no la tarjeta: vale también para el teclado de Home Assistant y los servicios. Se cuenta por usuario y por entrada, y se guarda en `.storage` (sin el código): reiniciar no lo borra.
  - Un pedido con el mismo código a varias áreas es un solo intento: se compara el `context.id`. Ese mismo pedido tampoco arma "gratis" el resto de las áreas si con él se llegó al bloqueo.
  - Bloqueado no se desarma ni con el código correcto. Armar sí, **sin validar el código**: si se validara, la respuesta serviría para adivinarlo. No se cambia un área armada a "En casa" ni se rearma una disparada, y armar sin código no da por atendido un pánico.
  - Sin usuario (automatizaciones) no cuenta, no se bloquea y no libera. Sin código tampoco cuenta.
  - Lo libera un desarmado de afuera (DMSS, teclado físico, llavero): un área pasa a desarmada sin que Home Assistant lo haya pedido en los últimos 60 s. Por DoLynk se esperan además 60 s después de un armado propio, porque la nube puede mostrar el modo anterior.
  - Con el área ya desarmada, desarmar desde afuera no manda ningún aviso (medido en una ARC3800H): para liberar, primero hay que armar.
- **Atributos `blockers_away` y `blockers_home`** en los paneles locales: lo que hoy impediría armar en cada modo (`live_reasons`). No van al historial. No incluyen fallas de la central (batería, red). Por DoLynk no están: la tarjeta dice "Desarmada", sin "lista para armar".
- **Comandos de la pantalla (`alarm_card.py`):** `dahua_alarm/keypad` (estado del bloqueo) y `dahua_alarm/alarm_set`, que valida todas las áreas antes de mover alguna, contesta enseguida y después informa cómo quedó cada una. Respetan los permisos del usuario.
- **Orden de carga:** el archivo puede correr antes que Home Assistant, que al arrancar reemplaza el registro de elementos y pierde lo anotado antes. Por eso se espera a que exista `home-assistant`. Visto en la prueba con navegador.
- 363 pruebas: 19 nuevas, 2 de ellas con la pantalla real de Home Assistant en Chromium. Falta probarlo con una central real.

## 31/12/2026 · Versión 0.60.0b1: audio en los dos sentidos

- **Hablar por la cámara** desde el video en vivo, con el botón de Home Assistant (2026.11 o posterior, opción del Laboratorio). Se ofrece en cámaras directas que declaran `AudioOutputChannels`, con el video principal en H.264. La voz va en G.711A a 8 kHz.
- **Formato del video principal** (`cam_video_format`, tabla `Encode`): H.264 o H.265, en todas las filas de `MainFormat`. Solo en cámaras directas.
- **Medido en la DH-H3A y la DH-P3F-PV:** aceptan una sola conexión RTSP que pida el canal de voz (`Require: www.onvif.org/ver20/backchannel`); a otra con el mismo pedido no le entregan la descripción. go2rtc abre una segunda si el video ya está andando, falla y la voz se pierde. Con `&proto=Onvif` en la dirección, la DH-P3F-PV rechaza el usuario: se usa la común.
- **`ipc_talk.py` (nuevo):** puente RTSP en `127.0.0.1`, con dirección al azar, que mantiene una sola conexión con la cámara y reparte video, audio y voz. Se abre con el primero que mira y libera la cámara con el último. La voz sale con numeración propia, para que puedan hablar uno y después otro.
- **El canal de voz se pide antes del primer PLAY.** Sumado con el video andando, la cámara contesta 200 y no reproduce nada.
- Si otro equipo tiene tomada la voz, el video se ve igual, sin poder hablar. HLS, grabaciones y un go2rtc en otro equipo siguen con la dirección directa.
- **Portero, cámara aparte `camera_talk` ("Hablar"):** la común sigue con `#backchannel=0`; el canal de voz se pide solo mientras la otra está abierta. Medido en un VTO2211G-WP: con el canal abierto no manda `BackKeyLight` de llamada.
- **El VTO2211G-WP pide la voz en L16 a 16 kHz** y go2rtc no la manda: contesta que sí y no envía nada. El puente le ofrece G.711A a 8 kHz y la convierte (`_offer`, `_plain`), sin tocar el formato de audio del portero.
- **Demora que se acumula:** tras una pausa (Wi-Fi flojo, máquina virtual trabada) la voz llega toda junta y el equipo la reproduce entera, tarde, el resto de la charla. En el VTO2211G-WP llegó a 6 a 9 s. El puente calcula cuánto le queda por reproducir y saltea lo que pasa de `MAX_LATE` (0,5 s); si durante unos 2 s siempre sobró voz (`SPARE`), saltea un paquete más, hasta volver a la demora mínima; el búfer de envío es chico para que la cola no se esconda en el sistema. Medido con un tono: 0,9 s a los 6 s de abrir (antes del cambio) y 1,8 s a los 22 s (con el cambio), ida y vuelta.
- **H.265 forzado por el grabador** (`SyncLocalityConfig.H265Enable`, general, no por canal): cambia las cámaras solo, no únicamente al agregarlas, aunque en ellas se elija H.264. Al elegir H.264 en una cámara directa que también está en un grabador cargado con ese ajuste prendido, sale una notificación; no se cambia nada del grabador. El ajuste pasa a llamarse "Pasar las cámaras a H.265".
- 344 pruebas: 18 nuevas.

## 30/12/2026 · Versión 0.59.0b2: sin código de versiones viejas

- **Sale lo que solo servía para actualizar desde versiones que nunca se publicaron:** `local/migrate.py` (número de zona a número de serie), `async_migrate_entry` (intervalo de 30 a 60 s), la separación de la cámara que mezclaba DoLynk y local, la corrección de porteros cargados como central y los borrados de entidades reemplazadas (señal repetida, micrófono, entrada cableada, temperatura del botón de pánico). `MINOR_VERSION` sigue en 2: las entradas actuales no cambian.
- **Límite:** una instalación anterior a la 0.54.1 tiene que pasar primero por la 0.59.0b1.
- **Falla corregida, `local/coordinator.py`:** al emparejar o dar de baja un accesorio en los primeros 5 minutos después de prender la máquina, no se adelantaba la relectura de las tablas y el cambio podía demorar hasta 5 minutos. `time.monotonic()` cuenta desde el arranque de la máquina y se comparaba contra 0; ahora se parte de `-inf`.
- `manifest.json` suma las categorías (alarmas, cámaras y porteros) que pide el Marketplace.
- Comparativa del README revisada. Los ejemplos de IP usan `192.168.1.x`.
- **Correcciones pedidas por la revisión de HACS (31/12):**
  - La clave de DoLynk no se ve al escribirla.
  - Los avisos de cámaras, porteros y grabadores pasan solo los campos de una lista fija (`EVENT_FIELDS`): el `AccessControl` de un portero traía la clave y la tarjeta. Si hace falta un campo nuevo, se suma a esa lista. En el diagnóstico quedan los nombres de los demás campos, con el valor tapado. La central tampoco pasa claves ni tarjetas.
  - Al cambiar la clave de un grabador se prueba por el 37777, como al cargarlo; los viejos siguen por HTTP. Cambiar su IP en las opciones ya no borra que es de los viejos.
  - Una cámara por DoLynk con las claves rechazadas pide las nuevas.
  - No se escriben valores que el equipo no informó: la luz blanca repone solo lo leído al prenderla (si no, se apaga y nada más), el PoE del switch no se cambia si falta un ajuste, y los botones de la sirena y del teclado van sin los campos que faltan.
- 326 pruebas: se sacan las de migración y se suman la de la máquina recién prendida y las de la revisión.

## 30/12/2026 · Versión 0.59.0b1: primera beta pública
- Mismo código que la 0.59.0; solo cambia el número de versión.
- Documentación: aviso de beta, sin las capturas viejas, y equipos probados al día. `hacs.json` sin `render_readme`. Controles automáticos (hassfest y HACS), formulario de reportes y `FUNDING.yml`.

## 28/12/2026 · Versión 0.59.0: el accesorio dado de baja en la central se borra solo

- **Por qué:** al quitar un accesorio en DMSS, sus entidades quedaban "no disponibles" para siempre. La entrada se recargaba sin él, pero el registro de Home Assistant lo conservaba.
- **Medido con una ARC3800H real:** al darlo de baja desaparece a la vez de `LowRateWPAN.getAccessoryStatus`, de `SmartDevList` (la fila queda sin `SN`) y de la tabla `Alarm` (`Level1` negativo).
- **`local/coordinator.py`:** `_drop_removed` borra el dispositivo si falta en las tres listas en `REMOVED_READS` (2) lecturas completas seguidas. Cuando falta en el estado, adelanta la relectura de las tablas (cada 5 s, hasta 12 veces). Vale también para lo que quedó de versiones anteriores.
- **No borra** si la lectura falla, si el estado o `SmartDevList` llegan vacíos, si sigue en alguna de las tres listas, ni los dispositivos sin número de serie. Límite: el último accesorio de una central se quita con "Eliminar".
- Solo conexión local. Por DoLynk sigue el botón "Eliminar".
- 10 pruebas nuevas (312 en total).

## 28/12/2026 · Versión 0.58.0: grabadores viejos

- Medido con un DVR5104HE real (firmware 3.200.0001.2, 2014). No cambia nada para los demás equipos: todo cuelga de que el equipo pida el ingreso `OldDigest`.
- **Ingreso:** el puerto 5000 no da desafío (`LocalChallengeError`, prueba por HTTP) y por el 80 contesta `encryption: OldDigest` con `random` vacío. Se manda el resumen corto de la clave (`old_hash`) con `authorityType` y `passwordType` en `OldDigest`. Un solo intento, nunca la clave sin cifrar.
- **`/RPC2`** exige la sesión también en la cookie `DhWebClientSessionID`; si no, devuelve la página web. Las respuestas traen BOM.
- **`local/legacy.py` (nuevo):** sesión sostenida, avisos y fotos. Los avisos llegan por `eventManager.cgi?action=notifyEventStream`, como HTML, solo al empezar: se pasan como `Pulse`. La foto sale de `Snapshot.cgi` (canal desde 0) con la sesión.
- **Una sesión por usuario** si no es "Reutilizable" (error 268632074, se trata como ocupado). Se cierra al apagar Home Assistant.
- **`recorder.py`:** canales según `ChannelTitle`. Error 268894210 = función inexistente, sin grabaciones o fin de la lista. Las horas vienen con espacios (`2001- 3-18 16: 0: 0`).
- **RTSP** solo ofrece `Basic`.
- **Hora, para cualquier grabador:** interruptor `nvr_sync_clock`, apagado de fábrica. Lo guarda Home Assistant, no el equipo. Usa `global.setCurrentTime` si la diferencia pasa de 10 s: al prenderlo, cada hora y al reconectar. Con NTP prendido en el equipo no lo toca y avisa.
- 10 pruebas nuevas (302 en total), con un grabador viejo simulado.

## 28/12/2026 · Versión 0.57.0: sin respuesta, la alarma se activa igual

- **Por qué:** al vencer los 2 minutos del cartel, el área quedaba desarmada. Quien armó y se fue creía que había quedado activada.
- **`alarm_control_panel.py`:** el rechazo programa un armado forzado a los `CONFIRM_WINDOW` segundos. Lo hace el servidor, no la pantalla. Después queda una notificación con los motivos. Vale para la conexión local y DoLynk.
- **Lo cancelan:** "No", desarmar, que el área ya esté armada, descargar la entrada, o que cualquier área de esa central pase de armada a desarmada (llavero, teclado, DMSS): hay gente. Límite: si no había ninguna armada, la central no avisa el desarmado.
- **Opción nueva** `arm_unanswered`, prendida de fábrica. El evento `dahua_alarm_arm_rejected` suma `arms_unanswered`.
- **`arm_prompt.js`:** la cuenta dice que se activa sola. Escape y el botón Atrás ya no equivalen a "No": cierran sin contestar.
- 9 pruebas nuevas (292 en total).

## 28/12/2026 · Versión 0.56.2: órdenes de armado de a una

- **Falla (vista en una ARC3000H-FW2 real, conexión local):** al desarmar las cuatro áreas a la vez, la central aceptó las cuatro órdenes y mandó los cuatro avisos `AreaArmModeChange` con modo `D`, en 1,1 s, pero dos áreas quedaron armadas. Las órdenes superpuestas se pisan.
- **`local/panel.py`:** `AlarmRegion.setArmMode` sale de a una por central (`arm_lock` en `local/coordinator.py`). Cada orden espera hasta 2,5 s a que la lectura en vivo muestre el modo nuevo antes de dejar pasar a la siguiente.
- **Desarmar se repite una vez** si la central lo aceptó y no lo aplicó. Armar no se repite.
- Un armado que espera su turno se descarta si mientras tanto se pidió otra cosa para esa área, por ejemplo desarmar.
- 6 pruebas nuevas (283 en total); la central simulada ahora pisa las órdenes superpuestas, como la real. Falta confirmarlo con "Toda la casa" en la central real.

## 26/12/2026 · Versión 0.56.1: el cartel también cuando la central rechaza con un error

- **Falla (vista en una ARC3000H-FW2 real, conexión local):** con una puerta abierta, `AlarmRegion.setArmMode` contestó con el error "Operation Not Allowed" en lugar de `armResult` con los motivos. Se trataba como falla de comunicación: salía el error crudo, sin "¿Activar igual?". Las pruebas solo simulaban la otra forma.
- **`local/dhip.py`:** `LocalError` lleva la respuesta completa (`reply`), porque junto con el error pueden venir detalles.
- **`local/panel.py`:** ese error, al armar sin forzar, cuenta como rechazo. Los motivos salen de la respuesta si los trae; si no, de la lectura en vivo (`live_reasons`): puertas abiertas, tamper abierto y equipos sin conexión del área, sin contar los omitidos ni los que no participan en ese modo. Los demás errores siguen mostrándose como error.
- La respuesta completa queda en el registro con nivel `debug`.
- 7 pruebas nuevas (277 en total). Falta confirmarlo con un rechazo real.

## 26/12/2026 · Versión 0.56.0: el cartel "¿Activar igual?" viene con la integración

- **Por qué:** dependía de una automatización copiada a mano y de browser_mod. Quien no la copiaba podía creer que la alarma había quedado armada.
- **`arm_prompt.py` (nuevo):** comando de websocket `dahua_alarm/arm_prompts`. Cada pantalla se suscribe y recibe `ask` (solo los rechazos de su usuario) y `close` (contestado o desarmado). Al suscribirse también llegan los que siguen sin contestar, por si la página se recargó. Se apoya en el evento `dahua_alarm_arm_rejected`, que no cambió.
- **`arm_prompt.js` (nuevo):** el cartel, sin librerías. Se sirve en `/dahua_alarm/arm_prompt.js` y se agrega con `add_extra_js_url`; la versión va en la dirección para que el navegador baje el nuevo al actualizar. Usa `<dialog>` para quedar encima de los diálogos de Home Assistant, y textos en español o inglés según el usuario. "Sí" y "No" llaman a `confirm_arm` y `cancel_arm`: el plazo lo controla el servidor. El foco arranca en el título, para que un Enter de más no conteste.
- **Tras un reinicio de Home Assistant** la pantalla vuelve a entrar antes de que cargue la integración: insiste cada 5 s hasta 5 minutos.
- **`alarm_control_panel.py`:** `_forget_rejection` junta los lugares donde se descartaba el rechazo y avisa a las pantallas.
- `frontend` y `http` van en `after_dependencies`. No crea automatizaciones.
- 7 pruebas nuevas (270 en total), más una pasada con un Home Assistant 2026.10.4 y Chrome reales, con rechazos simulados: celular, computadora, tema oscuro, dos pantallas, vencimiento, error, recarga y reinicio.

## 26/12/2026 · Versión 0.55.0: XVR, cámara de dos lentes y fotos rápidas

- **XVR (DH-XVR5108HS-I3):** los canales analógicos llegan en `LogicDeviceManager.getCameraAll` con `Type` `Local`. `ptz.getCurrentProtocolCaps` declara movimiento en todos porque describe el protocolo (`HDCVI3.0`), no la cámara: sus botones y posiciones se crean deshabilitados. No informan modelo: no se crea ese sensor. Un canal sin cámara conectada figura grabando en `recordManager.getStateAll`; ahora cuenta como que no graba. Si el canal no tiene título, se usa el nombre de `RemoteDevice`.
- **Dos lentes (DH-P3D-3F-PV):** `VideoInputChannels` mayor a 1 y los nombres de `ChannelTitle`. El segundo lente suma video (`channel=2`) y foto; la foto de la última detección sale del lente que avisó (`Index`). Sus ajustes propios siguen siendo los del primer lente; por el grabador, cada lente es un canal completo.
- **Fotos (`ipc_lan.py`, `PICTURE_QUICK`):** ffmpeg analizaba 5 s de video antes del primer cuadro. Con `-allowed_media_types video -analyzeduration 500000 -fpsprobesize 0`, por el mismo enlace: P3D de 5,2 a 1,2 s; canales del XVR de más de 10 s (sin foto) a unos 3 s. Si igual no llega en 9 s, durante una hora la foto sale del video liviano. Sin ninguna foto previa, se vuelve a probar enseguida.
- **Respuestas largas que no llegan:** por una VPN con el MTU alto, el equipo contesta quién es y se calla con las tablas. Se corta al segundo ajuste sin respuesta (antes, 10 s por cada uno) y el mensaje dice qué hacer.
- "Grabando en el NVR" pasa a llamarse "Grabando". Los identificadores no cambian.
- 7 pruebas nuevas (263 en total).

## 26/12/2026 · Versión 0.54.1: correcciones

- **Varias fotos juntas (cámara con PIR, red local):** con `ManualSnapshotNumber` mayor a 1 la central avisa `FileType` 2 y entrega un MP4; antes se ignoraba. `local/files.py` reconoce el MP4 (`ftyp`), `image.py` lo guarda (últimos 50) y `local/photos.py` saca el último cuadro con el ffmpeg de Home Assistant. Vale también si un disparo llega como video (sin probar). Medido en la ARC3800H: 8,4 s con 3 fotos.
- **Límites de temperatura (red local):** la central los rechaza, así que pasan de `number` a `sensor` de diagnóstico; los `number` viejos se borran solos. Por DoLynk no cambian.
- **Micrófono:** con `AudioInputChannels` 0 en `magicBox.getProductDefinition` no se crean micrófono, volumen, filtro de ruido, detección de sonido ni su sensor, y se borran los que ya estaban. En un grabador no se mira: ese dato es del grabador.
- 5 pruebas nuevas (256 en total).

## 26/12/2026 · Versión 0.54.0: domos con zoom óptico

- **`ipc_dome.py` (nuevo):** solo para las que declaran, en `ptz.getCurrentProtocolCaps`, zoom óptico (`ZoomMaxEx` > 100) y posición absoluta con zoom (`MoveAbsolutely.PTZ`). Las hogareñas que giran no cambian.
- **Órdenes por `ptz.start`:** `ZoomTele`, `ZoomWide`, `FocusNear`, `FocusFar` (0, 1, 0) y diagonales, siempre con `ptz.stop`; `PositionABS` (giro ×10, inclinación ×10, zoom de 1 a 128 repartido en los aumentos de la cámara); `AutoScanOn`/`AutoScanOff`, `StartPattern`/`StopPattern`, `StartTour`/`StopTour`.
- **Estado:** `ptz.getStatus` trae `AbsPosition` en centésimas, `Action` y `ActionID`. Después de cada orden se relee cada 1,5 s hasta que se detiene (máximo 10 lecturas).
- **`IdleMotion`:** el interruptor cambia solo `Enable`; la tarea y el tiempo (`Timer`, en minutos) se eligen en la cámara.
- **Probado con un DH-SD49225DB-HNY real:** todo menos los recorridos (`Tour`), que no tenía ninguno guardado. Una cámara sola; por el grabador no se ofrece.
- Sin hacer: entradas y salida de alarma, calefactor del vidrio.
- 8 pruebas nuevas (251 en total).

## 26/12/2026 · Versión 0.53.0: muchas cámaras juntas

- **Luz blanca (`ipc_control.py`, `_light_modes`):** las HDW1239T1P-LED con firmware 2.800 declaran sus luces con `Modes` y `LightTypeComplex` en `devVideoInput.getCapsEx`, y en `getProductDefinition` traen un `LightingControl` incompleto que tapaba al otro. Ahora se usa el primero que esté completo, en cualquiera de los tres formatos.
- **Alta de varios (`config_flow.py`):** se ingresa a 8 equipos a la vez, un solo intento en cada uno, y se agregan también de a 8.
- **Nombre:** si el equipo no tiene uno propio (de fábrica es el número de serie), se propone el modelo y la dirección. Los ya agregados cambian de nombre, pero no de identificadores.
- **Probado** con 27 HDW1239T1P-LED, un DH-SD49225DB-HNY y un DHI-NVR4232-4KS2/L. El mismo modelo da distintas entidades según el firmware: 2.800 no distingue personas ni vehículos; 2.840, sí.
- 4 pruebas nuevas (243 en total).

## 26/12/2026 · Versión 0.52.0: grabadores grandes

- **Problema:** con un DHI-NVR4232-4KS2/L y 28 cámaras, la entrada tardaba 188 s en cargar y la relectura cada 5 min mantenía el procesador del grabador entre 76 y 92 %. Algunas tablas (`Lighting_V2` 9,3 s, `MotionDetect` 5 s) las arma consultando a cada cámara; pedidas juntas vencían a los 10 s y se repetían canal por canal. Pedir en paralelo no ayuda: el límite es el procesador del grabador.
- **`recorder.py`:** la carga solo lee canales, estado, grabación y disco. Los ajustes (`async_details`) van de fondo, de a una consulta, con una pausa igual a lo que tardó cada una (hasta 5 s) y 45 s de espera. Las entidades aparecen a medida que se conocen.
- **Cada cuánto:** según lo que costó la última vuelta. Periódica, 120 veces ese tiempo (mínimo 5 min); con `ConfigChange`, 10 veces.
- **Guardado:** `dahua_alarm.recorder_<entrada>` conserva lo último de cada canal, atado al número de serie de la cámara; se borra con la entrada. Con datos guardados, la primera vuelta espera 60 s.
- **Cambios desde HA:** se relee solo la fila de ese canal, no la tabla de todos.
- El nombre nuevo de una regla recarga la entrada recién al terminar la vuelta, para no entrar en bucle con lo guardado.
- **Medido:** 3,1 s de carga; ajustes completos a los ~4,5 min (133 s de trabajo); después, procesador entre 66 y 73 %. 5 pruebas nuevas (239 en total).

## 26/12/2026 · Versión 0.51.0: switches aparte y qué es cada equipo

- **Listado de la búsqueda (`devices`):** dos listas, equipos con usuario y clave (`local_host`) y switches, que solo piden clave (`switches`). Se puede elegir de las dos: primero va cada switch y se guarda al momento con un flujo `import`; después sigue el resto (`_async_next`). Se quitó el error `switch_alone`.
- **Etiquetas:** empiezan por el tipo de equipo, en el idioma de HA (español o inglés), y la lista va ordenada por tipo.
- 5 pruebas nuevas (234 en total).

## 26/12/2026 · Versión 0.50.0: elegir en qué red buscar

- **`config_flow.py`, `discovery.py`:** "Buscar en la red" pregunta antes en qué red (campo opcional). Vacío: las redes habilitadas en HA (`network.async_get_enabled_source_ips`) más las redes donde ya se conoce un equipo Dahua. Con una dirección: solo su /24, y se acepta `192.168.1.15`, `.0`, `.x` o `/24`. Solo redes privadas. Si no encuentra nada, queda en la misma pantalla para probar otra red. El listado pasó al paso `devices`.
- **Cámaras domo:** la búsqueda descartaba las que informan clase `SD` (cámaras con movimiento, por ejemplo la DH-P3F-PV). Corregido en `kind_of`, que también se usa al agregar por IP.
- **Cuándo busca sola:** `async_setup` corre recién al cargar la primera entrada. En una instalación nueva, los "Descubierto" aparecen después de agregar el primer equipo.
- El cartel de alta nombra también a los grabadores.
- Probado en una instalación desde cero (HA 2026.12.3) contra equipos reales en dos redes. 21 pruebas nuevas (229 en total).

## 26/12/2026 · Versión 0.49.1: diagnóstico desde cualquier dispositivo

- **`diagnostics.py`:** "Descargar diagnóstico" desde el dispositivo de una cámara, portero, monitor, grabador, switch o de la propia central entregaba un archivo vacío; ahora entrega el de su entrada, con los mismos datos tapados. Los accesorios de la central no cambian. Cuatro pruebas nuevas (208 en total).
- README y manuales: apartado "Si un equipo no funciona como debería", con los datos a mandar. No se pide el número de serie, porque los reportes son públicos y no hace falta.

## 25/12/2026 · Versión 0.49.0: "Disparada" después de un reinicio y una sola señal

- **`local/triggers.py` (nuevo):** la central informa el modo del área, no que esté disparada. Se guardan las áreas disparadas con su modo y, cuando HA terminó de arrancar (`async_at_started`), se reponen si la central las muestra en el mismo modo y no están desarmadas. Antes de ese momento no se guarda nada, para no pisar lo anterior al reinicio. No cubre el pánico con el área desarmada, los disparos que empiezan con HA apagado ni DoLynk. Falta verlo con un disparo real.
- **Señal de los accesorios en local:** se quitó el sensor "Señal", que repetía "Señal (barras)"; las entidades viejas se borran solas. "Señal (barras)" cambia de ícono según las barras. Las señales de la central no cambian.

## 25/12/2026 · Versión 0.48.0: un solo plazo para buscar firmware

- El plazo se guarda en el archivo de la búsqueda y no en las opciones de cada entrada: se ve en el engranaje de cualquier equipo local y vale para todos.

## 25/12/2026 · Versiones 0.47.0 a 0.47.3: búsqueda de firmware nuevo

- **`firmware.py` (nuevo):** consulta el centro de descargas público de Dahua (`/api/en/downloadCenter/firmware/list`, con `page`, `child_menu_id` vacío y `keyword`). No es una API documentada y puede cambiar. Cada 3 meses, con 100 s entre consultas (lo que pide su `robots.txt`); a pedido, con `dahua_alarm.check_firmware`.
- **Cómo se reconoce el archivo:** un modelo puede tener varias placas con archivos distintos. Si la versión y la fecha instaladas coinciden con un archivo publicado, se toma esa familia y se recuerda. Si no, se busca por modelo y el aviso dice que hay que confirmarlo. Ante la duda, `unknown`; nunca "al día".
- **`repairs.py` (nuevo):** un aviso con todos los equipos y selección múltiple para ignorar. `create_entry` en el flujo borra el aviso: si quedan equipos se termina con `async_abort`. HA llama al primer paso con el id del aviso como datos, por eso la pantalla es un paso aparte.
- Una revisión diaria, sin internet, borra el aviso de los equipos ya actualizados.
- **Instalar desde HA: no se ofrece.** El servicio `CloudUpgrader` contesta `check` con `{"way": 0}` en la ARC3800H, y `getState` muestra el avance de una actualización iniciada desde DMSS (también la de un accesorio), pero no se conoce el formato de `execute`. `CloudUpgrader.check` quedó habilitado en `local_query` con `allow_write`.

## 24/12/2026 · Versión 0.46.1

- La regla de fábrica `FullScreen` se muestra como "Pantalla completa" ("Full screen" en inglés).

## 24/12/2026 · Versión 0.46.0: sonido de las cámaras

- `AudioInputVolume` y `AudioOutputVolume` (lista con un volumen de 0 a 100) y `AudioInDenoise[0].enable`, en cámaras directas y portero. El parlante se ofrece solo si la cámara dice que lo tiene: la DH-IPC-HDW1439VP-A-IL trae la tabla y no tiene parlante. En los canales de un grabador no se ofrecen: son de la cámara.

## 24/12/2026 · Versión 0.45.0: revisión general

- **Grabador, menos consultas:** las tablas de los canales se piden todas juntas al empezar (de a una, algunas tardan 2 a 4 s porque el grabador le pregunta a cada cámara) y se releen cada 5 min, o enseguida si avisa `ConfigChange`. Carga del DHI-NVR2108HS-I2: de 26 a 19 s, sin trabar HA.
- **Reglas:** si cambia el nombre de una regla en el grabador, la entrada se recarga y las entidades toman el nombre nuevo. `FullScreen` (de fábrica) se muestra como "Pantalla completa" y viene deshabilitada si está apagada.
- **Reinicio programado:** `AutoMaintain` (`AutoRebootEnable`, `AutoRebootDay`: −1 nunca, 0 domingo … 6 sábado, 7 todos los días; `AutoRebootHour`). El día y el permiso se escriben juntos. El DHI-NVR2108HS-I2 guarda el 7 y el 0; que signifiquen "todos los días" y "domingo" sigue la numeración habitual de Dahua y **falta comprobarlo viendo el reinicio**.
- **H.265 al agregar cámaras:** `SyncLocalityConfig.H265Enable`. Los otros campos de esa tabla (idioma, norma de video, zona horaria) no se tocan.
- **"Eliminar" en local:** no se puede borrar una central ni un accesorio que la central todavía informa. Si la central no contestó, tampoco.
- **`local/dhip.py`:** un error al procesar un aviso se descartaba en silencio; ahora queda registrado una vez por conexión.
- **`local_query`:** nombre, descripción y campos explicados en los dos idiomas.

## 24/12/2026 · Versión 0.44.0: la central primero y HA sin trabas

- **Falla corregida (0.42.0 y 0.43.0):** al cargar un grabador, HA quedaba trabado unos 35 s. Desde HA 2026.12 `DeviceInfo` es una dataclass; leerla como diccionario (`info["x"]`, `"x" in info`, `**info`) sigue andando, pero cada lectura recorre `sys.modules` para avisar que está en desuso (deja de andar en 2027.12). Ahora se usa `as_dict()` (`info_fields`) y se devuelve `ChildDeviceInfo`.
- **Accesorios de la central como dispositivos hijos**, en la conexión local y en DoLynk; también la entrada cableada, que antes colgaba del accesorio (un hijo no puede tener hijos). Conservan id, área, nombre propio y entity_id. En una instalación nueva, HA antepone el nombre de la central al entity_id.
- **Sensor "Modelo"** en cada accesorio, con número de serie y versión: la ficha de un hijo no los muestra.
- **Cambio de entrada de DoLynk:** HA no mueve un equipo del que cuelgan otros. Se sueltan y se vuelven a crear con su área y su nombre (`async_detach_children`).
- `dr.async_entries_for_config_entry` ya no trae los hijos: usar `async_entry_devices`.

## 24/12/2026 · Versión 0.43.0: un sensor por regla

- `CrossLineDetection` trae el nombre de la regla en `Data.Name` y el objeto (`ObjectType`): cada regla prende su propio sensor. Medido con un DHI-NVR2108HS-I2 (reglas del grabador, un solo canal a la vez).

## 24/12/2026 · Versión 0.42.0: principal primero, nombre de los canales y reglas

- **`devices.py` (nuevo):** los canales y los puertos del switch son dispositivos hijos (`async_get_or_create_child`): Home Assistant los muestra debajo del principal. Conservan id, área y nombre propio. En versiones sin esa función quedan vinculados como antes. Un hijo no tiene modelo ni versión: la cámara de cada canal va en un sensor.
- **Nombre del canal:** `ChannelTitle`. Los nombres de fábrica ("Channel7") se omiten.
- **Reglas:** `VideoAnalyseRule` con `Class` Normal. Se prende y apaga un solo campo (`VideoAnalyseRule[canal][n].Enable`): la tabla entera es demasiado grande para mandarla.

## 24/12/2026 · Versión 0.41.0: puerta del portero

- Tabla `AccessControl[0]`: `SensorEnable`, `DoorNotClosedAlarmEnable`, `CloseTimeout`, `BreakInAlarmEnable`, `DuressAlarmEnable`, `UnlockHoldInterval`. Falta probarlo con un contacto de puerta real.
- El VTO2211G-WP declara una sola salida (`alarm.getOutSlots`). Falta comprobar si es el mismo relé de la puerta antes de ofrecerla.

## 24/12/2026 · Versión 0.40.0: grabador (NVR) con sus canales y grabaciones

- **`recorder.py`, `recorder_entities.py`, `media_source.py` (nuevos).** Una sola sesión por el 37777. Cada canal es un coordinador propio sobre esa sesión (`ChannelCoordinator`), que reutiliza todo lo de las cámaras con `CameraControl.channel`.
- **Lecturas:** cada tabla se pide una vez para todos los canales y se guarda 20 s (`VideoAnalyseRule`, 185 KB, 15 min). `LightingScheme` solo se entrega canal por canal.
- **Escritura:** `configManager.setConfig` con `channel` y solo la fila de ese canal.
- **Canales:** `LogicDeviceManager.getCameraAll` y `getCameraState` (`Empty` = libre); `RemoteDevice` trae también las claves de las cámaras: no se guardan. Grabando: `recordManager.getStateAll`. Modo: `RecordMode.Mode` 0 automática, 1 siempre, 2 apagada.
- **Grabaciones:** `mediaFileFind` (hasta 64 por página). La más vieja se busca partiendo el período por la mitad. Se reproducen por RTSP (`cam/playback`) con el HLS de Home Assistant.
- Cada servicio del NVR contesta `listMethod` con sus funciones: útil para relevar equipos.

## 24/12/2026 · Versión 0.39.0: gamma, tono y umbral de movimiento

- `VideoColor.Gamma` y `Hue` (el tono, solo si la cámara lo declara) y `MotionDetectWindow.Threshold`.

## 24/12/2026 · Versión 0.38.1: espejo solo si la cámara lo declara

- La DH-P3F guarda `Mirror` y la imagen no cambia. Se ofrece si `getCapsEx` trae `VideoImageControl.Mirror`.

## 24/12/2026 · Versión 0.38.0: ajustes de imagen que faltaban

- **Cámaras que no contestan `getCapsEx`** (DH-P3F, DH-H3A): brillo, contraste, saturación y día/noche se ofrecen si traen la tabla. Las luces siguen exigiendo que las declaren.
- **Nuevos:** espejo (`VideoImageControl`; invertir la imagen usa `Mirror` y `Flip` juntos, así que hay espejo cuando no coinciden), fecha y hora y nombre sobre la imagen (`VideoWidget`: `EncodeBlend` y `PreviewBlend`) y sensibilidad de personas y vehículos (`SmartMotionDetect.Sensitivity`).
- **Búsqueda al arrancar**, sin repetición periódica: los equipos no se agregan tan seguido y se puede forzar.
- **SOS del llavero:** al cortarlo, la central manda `AlarmClear` y, desde el llavero, los avisos vienen sin `AreaName`: el área es `Index`. Antes el panel seguía en "Disparada" 3 minutos. La tecla se informa también con `ArmingFailure`.
- **Cortar llamada** sin llamada: el equipo contesta con un error genérico; se muestra "No hay una llamada activa".

## 24/12/2026 · Versión 0.37.0: alta más simple y tecla del llavero

- **Alta (`config_flow.py`):** buscar en la red, por IP o por la nube. Por IP se le pregunta al equipo qué es; el switch dejó de tener opción propia. El paso `areas` pide nombre y área de todos en una pantalla. La pantalla final de Home Assistant solo admite el dispositivo de la última entrada.
- **`discovery.neighbors()`** pregunta a cada dirección de las redes donde ya hay equipos Dahua (hasta 4 redes /24): el aviso general no cruza VLAN.
- **Llavero:** en local, `TriggerMode: RemoteControl` identifica la orden: `AreaArmModeChange` con `T`, `p1` o `D`, y `AlarmLocal` con `Panic`. Desarmar estando desarmada no manda nada.
- **Portero y monitor:** volúmenes, sonido, pantalla y no molestar (`VideoTalkPhoneGeneral`, `AudioInputVolume`, `AudioOutputVolume`, `GUISet`). Se escribe siempre la tabla completa.

## 24/12/2026 · Versión 0.36.0: portero (VTO) y monitor (VTH)

- **`intercom.py` (nuevo).** Usan DHIP (puerto 5000), como la central, pero con las tablas de una cámara. `getDeviceClass` los distingue. Una entrada cargada por error como central se corrige sola.
- **Llamada:** `BackKeyLight` con `State` 1 y 2 = sonando, 5 = terminada, 0 = libre; `VideoTalkLog` trae si se atendió. El video se pide con `#backchannel=0`; si no, mirarlo deja el portero en llamada.
- **Puerta:** `accessControl.openDoor`, una sola orden por toque. **Cortar:** `console.runCmd hc` y, si no la admite, `VideoTalkPhone.endCall`.
- Probado con un DHI-VTO2211G-WP (relé y corte de llamada) y un VTH5221D-S2.

## 24/12/2026 · Versión 0.35.1: cámaras que cortaban cada 60 segundos

- El firmware 2.800 no toma `global.keepAlive` como señal de vida y corta la sesión a los 60 s. `local/dvrip.py` manda además el paquete propio del protocolo (`0xA1`, 32 bytes, sin datos) cada 20 s. El 2.860 (H3A, IL) acepta las dos.
- Si se corta una conexión estable (más de 30 s), se vuelve a entrar en 0,3 s y la cámara solo figura fuera de línea si ese reintento falla. La cantidad de conexiones está en el diagnóstico.

## 24/12/2026 · Versión 0.35.0: área de cada equipo y luz LED del firmware 2.800

- **Área (`config_flow.py`, paso `areas`).** Al terminar un alta, Home Assistant solo pregunta el área del último equipo. En el alta de varios se pide antes, para todos. La elección espera en memoria (`DATA_AREAS`) y `async_setup_entry` la aplica una sola vez, si el equipo todavía no tiene área.
- **Luz blanca en firmware 2.800** (IPC-xxx1239-LED): declara el modo manual como `AdjustBrightness`; en `Lighting_V2` se escribe `Manual`. Trae tres filas `WhiteLight` por perfil: se escriben todas. No tiene `CoaxialControlIO`, `SmartMotionDetect` ni reglas (contesta error).

## 24/12/2026 · Versión 0.34.0: cámaras cableadas y alta de varios equipos

- **Alta múltiple (`config_flow.py`).** El paso `scan` admite varias selecciones; `several` pide usuario y clave una vez, hace **un solo intento por equipo** (varios fallidos bloquean el usuario) y crea las entradas con flujos `import` ya comprobados. Si alguno falla, los demás se agregan y la lista queda con los que faltan. `_async_login` es común al alta de uno y de varios.
- **Luces, día/noche e imagen (`ipc_control.py`: `CHOICES`, `NUMBERS`, `offered`; `light.py` nuevo).** Se ofrecen por lo que la cámara **declara** en `magicBox.getProductDefinition` (`LightingControl.ModeListComplex`) y `devVideoInput.getCapsEx` (`LightingMixSolution`, `VideoInDayNight`, `VideoInColor`), no porque exista la tabla: la DH-H3A trae `Lighting_V2` completa y no declara luces.
- **Luz blanca con luz dual:** en `AIMode` la cámara acepta la orden y no prende; se pasa a `WhiteMode` y al apagar se restaura lo anterior, que se guarda por si HA se reinicia.
- **Sirena:** por `CoaxialControlIO.getCaps` (`SupportControlSpeaker`); `getStatus`, solo de respaldo. Sin parlante tampoco se ofrecen "sirena al detectar" ni "alarma sonora".
- **Video:** se convierte a H.264 solo si la cámara no lo manda ya así.
- **Avisos nuevos:** cruce de línea, intrusión y cámara tapada (si están activados en la cámara), y eventos de disco y video. Un cruce con `ObjectType` Human o Vehicle prende también persona o vehículo.
- **Robustez:** la sesión vencida (287637504/505) reconecta; tras un cambio se verifica solo el campo tocado; el diagnóstico guarda el último evento de cada tipo; el error del equipo puede venir como objeto, número o texto; 268632080 fuera del ingreso es "función no disponible".

## 24/12/2026 · Versión 0.33.0: nombre de cada puerto editable

- El dispositivo se llama "Puerto N". El nombre de lo conectado pasa a una entidad de texto (`text.py`) que lee y escribe la descripción del puerto en el switch: `port_set_description.cgi`, `params=<puerto>/0/<nombre>`; hasta 16 caracteres `A-Z a-z 0-9 _` y espacio.

## 24/12/2026 · Versión 0.32.0: descubrimiento de equipos

- **`discovery.py` (nuevo).** Home Assistant avisa por MAC (31 prefijos de Dahua en `manifest.json`, clave `dhcp`; también toma lo que ve la integración del router). La MAC no dice qué equipo es: se pregunta con `DHDiscover.search` por UDP 37810 (misma cabecera DHIP de 32 bytes), sin clave. Devuelve `DeviceType`, `DeviceClass`, `SerialNo` y `MachineName`, y funciona entre VLAN preguntando directo a la IP.
- Los que no contestan se reconocen por la página de ingreso (switch) o por los puertos que atienden (central: 5000 sin 37777 ni 554).
- Opción "Buscar en la red" en el alta: pregunta a las direcciones conocidas y a toda la red local (239.255.255.251).
- Comprobado en una red real: 4 cámaras IPC, un NVR y un portero contestaron con modelo y clase. Falta ver el aviso automático con un equipo nuevo.

## 24/12/2026 · Versión 0.31.1: switch probado con el equipo real

- Con un DH-CS4010-8ET-110: ingreso, lecturas, PoE por puerto, vigilancia, "Reiniciar PoE" y quitar el espejado. Una cámara vuelve a transmitir normal unos 75 s después de pedir el reinicio. Sin probar: reiniciar el switch.
- Al cambiar algo, el estado se relee en el momento (antes podía tardar hasta 10 s en verse).

## 24/12/2026 · Versión 0.31.0: switch administrable

- **Tipo de entrada nuevo** (`switch_local`): `netswitch.py` (cliente y lectura) y `netswitch_entities.py`. Un dispositivo por puerto, colgado del switch.
- **Protocolo:** consultas `.cgi` de la página del equipo, puerto 80. Ingreso: `get_challenge.cgi` devuelve `realm/nonce/extendido[/algoritmo]`; `login.cgi` recibe `admin/H(nonce:H(admin:clave:realm))` y, si extendido no es 0, `/H(nonce:H(admin:realm:clave))`. Sin algoritmo, H es **MD5 en mayúsculas** (también el resumen interno). SHA-256 está sin probar. La sesión va en `Cookie` y en `X-Cookie`; vencida, contesta 400.
- **Lecturas:** cada 15 s, con `keepalive.cgi`, que es el ritmo de su página. Consumo en décimas de W; uso de cada puerto en centésimas de por ciento del enlace.
- **PoE:** `set_power_port.cgi` recibe todos los ajustes del puerto juntos: se leen antes de escribir y se releen después. "Reiniciar PoE" lo vuelve a dar aunque se cancele el pedido o se descargue la entrada.
- **Sesiones:** una sola, cerrada al descargar la entrada y al apagar HA. Un ingreso rechazado se repite una vez (el desafío es único y lo pisa quien abra la página), nunca con menos de 3 intentos por delante.
- **Pruebas:** con un switch simulado a partir del código de su página. Con el equipo real, ver 0.31.1.

## 24/12/2026 · Versión 0.30.0: nombre nuevo e intervalo de DoLynk configurable

- **Nombre visible:** "Dahua All-in-One" (antes "Dahua Alarm (DoLynk)"), porque maneja centrales y cámaras, por red local y por DoLynk. El identificador interno sigue siendo `dahua_alarm`: no cambian entidades, eventos ni servicios. `iot_class` pasa a `local_push`.
- **Intervalo de DoLynk:** una sola consulta de estado, cada 60 s de fábrica, como recomienda Dahua. Se cambia en las opciones de la entrada, de 1 a 3600 s. Se quitó el ciclo aparte que leía los accesorios cada 1 s (`async_poll_accessories`) y la relectura de la entrada cableada del Plus cada 3 s, que ahora va con la misma consulta.
- **Sin cambios:** los mensajes de la central se leen cada 2 s, y los que cambian el estado piden una lectura inmediata. La conexión local no se tocó.
- **Migración:** las entradas con el valor viejo de fábrica (30 s) pasan a 60 s; otro valor elegido por el usuario se respeta.

## 24/12/2026 · Versión 0.29.0: fotos de la cámara con PIR por la red local

- **Pedir la foto:** `LowRateWPAN.setAccessoryParam` con `{"Condition":{"SN":"<serie>"},"Info":{"SnapshotTest":1}}`. `SnapshotTestEnable` (el nombre de DoLynk) contesta OK y no hace nada.
- **Avisos:** `ManualTest` (con `FilePath`, `FileType` 1 = foto, 2 = video, y `DelayUploadSeq`) y unos 5 s después `SpecialFileDelayUpload` (`UploadSeq` igual, `Files[0].FilePath` y `Length`). Si el segundo no llega en 20 s, se prueba con la ruta del primero.
- **`local/files.py` (nuevo):** descarga con `FileManager.downloadFile` (`fileName`, más `"magic":"0x1234"` en el mensaje), en una conexión aparte que se cierra al terminar. La respuesta mezcla JSON y datos.
- **`local/photos.py` (nuevo):** entidades "Última foto" y "Sacar foto" (una cada 30 s). También guarda las fotos pedidas desde DMSS o DoLynk. Solo con transporte DHIP.
- **Verificado en la ARC3800H:** 1280x960 en 6,8 s; la foto es idéntica a la de DoLynk (la nube agrega dos bytes al final).
- **Sin probar:** foto con el área armada, video (`FileType` 2) y ARC3000H.
- **Validación:** 78 pruebas automáticas.

## 23/12/2026 · Documentación a la 0.28.0 (sin cambios de código)

- **README, `MANUAL-ES.md` e `INSTALACION.md`:** la conexión local pasa a ser la principal; comparación de las dos conexiones, equipos que no están en la lista, cámara Wi-Fi, valores admitidos, y qué está sin probar.
- **`MANUAL-EN.md` (nuevo):** el mismo manual en inglés, sección por sección. Al cambiar uno, cambiar el otro.
- **`tools/instalar_en_ha.sh`:** el mensaje final nombra las dos conexiones.

## 23/12/2026 · Versiones 0.27.0 y 0.28.0: tabla única de equipos

- **`catalog.py` (nuevo):** un solo lugar que dice qué es cada equipo. Los ajustes ya no se deciden por listas de tipos sino por **rasgos** (zona de detección, puerta, cámara, sirena, teclado, pánico...). Los rasgos salen del tipo, si está relevado, y de lo que declara el propio equipo.
- **0.27.0, conexión local:** un tipo desconocido recibe los ajustes de los rasgos que declara. Para esos equipos se pide además `LowRateWPAN.getAccessoryInfo`; si no contesta, se conservan los rasgos conocidos y no se borra ninguna entidad. No alcanza con que un campo exista: la ARC3000H rellena todas las filas con volumen, SOS y duración, así que solo se miran campos que ese relleno no trae.
- **Ajustes nuevos en local:** entrada cableada como llave (`KeyswitchInfo`) y por pulsos (`PulseInfo`).
- **Diagnóstico descargable por equipo en local:** tipo, rasgos y datos crudos, con claves y series tapadas.
- **0.28.0, DoLynk:** las interfaces de escritura y sus ajustes pasan a `catalog.py`. Se suman, por documentación y **sin probar con equipos**, doble tecnología, rotura de vidrio, agua, módulos de entrada, pánico doble y sirena interior; se eligen por tipo o, si no se conoce, por modelo.
- **"Puerta" falsa:** `doorState` lo informan todos los equipos; un tipo nuevo solo tiene puerta si trae timbre y entrada cableada.
- **Sin cubrir:** relés, interruptores, enchufes, repetidores y cámara con PIR exterior.
- **Para sumar un equipo:** en local, nada si declara sus rasgos; si no, una línea en `KINDS`. Por DoLynk, su interfaz en `SET_ACCESSORY_PATHS` y, si hace falta, el modelo en `MODEL_FAMILIES`.
- **Validación:** 72 pruebas automáticas, incluida la comparación de la lista completa de entidades contra la 0.26.1 (idéntica en las dos centrales y por DoLynk).

## 23/12/2026 · Versión 0.26.1: correcciones chicas después de la auditoría

- **`emergency.py`, `__init__.py`:** el temporizador de "Disparada con la alarma desarmada" se cancela al desarmar y al descargar la entrada; una segunda pulsación reinicia los 180 s sin dejar otro corriendo.
- **`texts.py` y los avisos de conexión (`local/coordinator.py`, `coordinator.py`, `ipc.py`, `ipc_lan.py`, `local/query.py`):** los errores de conexión e ingreso salen en el idioma de Home Assistant.
- **Documentación:** equipos probados, comportamiento con la alarma armada y ejemplo de aviso por teclado bloqueado (`KeypadLock`).

## 23/12/2026 · Versión 0.26.0: auditoría completa y "Disparada" con la alarma desarmada

- **`emergency.py` (nuevo):** botón de pánico, SOS y zonas de 24 horas dejan el panel en **Disparada** aunque el área esté desarmada, en local y por DoLynk. Vuelve al desarmar, al cambiar el modo o a los 180 s. Abrir una puerta desarmada no cuenta.
- **`dynamic.py` (nuevo):** los sensores de equipos, central y cámara se crean cuando aparece el dato, sin recargar.
- **`local/coordinator.py`:** ciclo de lectura propio (`DataUpdateCoordinator` redondea al segundo entero y con 0,2 s leía en ráfagas); una sola conexión a la vez; espera creciente si la central no contesta; la entrada se recarga si un ajuste empieza o deja de aplicar; si falla `SmartDevList` no se duplican los equipos.
- **`local/dhip.py`, `local/dvrip.py`, `ipc_local.py`:** "bloqueado", "en uso" y "sin lugar" ya no se tratan como clave incorrecta (`LocalBusyError`, reintento a los 5 min); tope de tamaño por paquete.
- **`config_flow.py`:** reingreso de la clave rechazada sin borrar la entrada; conexión local primera y recomendada.
- **`local/settings.py`:** avisa si la central no aplicó o no contestó; compara listas sin importar el orden; un tipo de equipo desconocido entra con lo básico; ajustes de la entrada auxiliar del magnético Plus.
- **`alarm_control_panel.py`, `coordinator.py`, `events.py`, `api.py`, `entity.py`, `cache.py`:** el armado por DoLynk se confirma hasta 8 s; una lectura vieja no pisa una nueva; una lectura fallida no borra ajustes del registro; mensajes con formato inesperado; motivo de rechazo en cámara con PIR y sirena con intercomunicador.
- **`local/query.py`:** `local_query` solo para administradores. **`diagnostics.py`:** tapa series, IP y datos de la SIM.
- **Versión mínima de Home Assistant: 2026.8** (`via_device_id` en el registro de dispositivos).
- **Validación:** 27 pruebas automáticas.

## 23/12/2026 · Versión 0.25.1: "Disparada" en el panel local

- **`local/coordinator.py`, `local/panel.py`:** un evento de disparo (`AlarmLocal`, `SOSAlert`, `RCEmergencyCall`, `TiltAlarm`, `ShockAlarm`, `DevShiftAlarm`, `OverTemperatureAlarm`) con el área armada deja el panel en **Disparada** hasta desarmar, igual que por DoLynk. El área sale de `AreaName` o de las áreas del equipo. `AlarmInputSourceSignal` no cuenta: en local avisa cada puerta que se abre.
- **0.25.0 verificada en equipos reales:** 24 de 24 ajustes del magnético Plus y del teclado, ida y vuelta (ARC3800H).
- **Validación:** 35 pruebas automáticas. Falta verlo con un disparo real.

## 23/12/2026 · Versión 0.25.0: magnético Plus y teclado completos por la conexión local

- **Magnético Plus (`local/settings.py`):** `DoorSensor.Enable`, `ShockSensor` (`Enable`, `IgnoreSimpleImpact`, `Sensitivity`, `SirenLinkage`), `TiltSensor` (`Enable`, `TiltAlarmDelay`, `TiltAngle`, `SirenLinkage`) y entrada auxiliar en `ExternalSensor[0].Enable` (no `ExtAlarmEnable`).
- **Teclado:** `ArmingWithoutPassword`, `BeepIndication`, `CardReader.Enable`, `LockInfo` (`LockLoginEnable`, `LockLoginTimes`, `LoginFailLockTime` en segundos), `LedBrightnessLevel`, `Volume`, los tres `Button[]` con su sirena (`SirenLinkage` `[-1]` todas, `[-2]` ninguna) y permisos de control.
- **Modo de prueba de detección:** `setAccessoryParam` con `Info: {"SensitivityTest": 1}` prende 3 minutos el modo de prueba (`TestMode`). Probado en la cámara con PIR: el equipo detecta y prende su LED, pero la central no manda evento ni cambia `AlarmState`. No sirve para tener movimiento con la alarma desarmada.
- **Validación:** 34 pruebas automáticas.

## 23/12/2026 · Versiones 0.23.0 a 0.24.1: parlante de la central, botón de pánico y textos iguales en las dos conexiones

- **0.23.0 (`local/coordinator.py`, `local/settings.py`, textos):** tabla `Sound` de la ARC3800H (la ARC3000H no la tiene): `AlarmSoundEnable` (sonido de alarma), `SoundTipsPlayEnable` (avisos hablados) y `AlarmSoundVolume` (0–100). `DisableBeepLinkage` no calla la voz: solo los pitidos.
- **0.24.0, botón de pánico en local (`local/entities.py`, `local/settings.py`):** la central manda el evento (`AlarmLocal`) pero no cambia `AlarmState`; el sensor Alarma se prende 10 s con el evento, como por DoLynk (también en sirena con SOS, llavero y teclado). Ajustes nuevos: `OperationMode`, `AlarmType`, `LedBrightnessLevel` y `AntiMispress`.
- **0.24.0, textos (`local/entities.py`, traducciones):** los nombres de los sensores locales estaban escritos en el código y los estados caían en los genéricos de HA (el tamper decía "manipulación"). Ahora todas las entidades locales usan **la misma clave de traducción que DoLynk**. Regla: ninguna entidad con nombre fijo; una prueba automática lo controla.
- **0.24.1, eventos (`event.py`):** `FreshEventEntity`. HA guarda el último evento y lo volvía a mostrar al reiniciar o recargar (por ejemplo, al emparejar un equipo). Ahora la entidad queda sin evento hasta que llega uno nuevo. Se ignora `DGSErrorReport`, un aviso interno que la ARC3800H repite cada 10 s.
- **0.24.1, idiomas (`texts.py` nuevo, traducciones, `strings.json`):** español e inglés revisados par por par; el nombre de la central local y los errores que se arman en el código salen en el idioma de HA; el motivo "Open" se muestra "abierta" en español.
- **0.24.1, números:** los sensores y ajustes de DoLynk se muestran sin decimales de más (100, no 100,0) y la señal Wi-Fi de la central lleva dBm, igual que en local.
- **Validación:** 33 pruebas automáticas.

## 23/12/2026 · Versión 0.22.0: ajustes de los equipos por la conexión local

- **Lectura:** `LowRateWPAN.getAccessoryInfo` con `{"Condition": {"SN": ["<serie>"]}}` (lista) devuelve todos los campos del equipo en `Info[0]`.
- **Escritura:** `LowRateWPAN.setAccessoryParam` con `{"Condition": {"SN": "<serie>"}, "Info": {campo: valor}}` (texto suelto; con una lista contesta 268959743). A diferencia de guardar la tabla `SmartDevList`, el cambio también se ve en DoLynk.
- **Nombres distintos al escribir:** `RSSI` → `PowerRegulation`, `Sensitivity` → `Sensentivity`, `Duration` → `AlarmDuring`, `SubSystems` → `ControlAreaNum`.
- **La central contesta que sí aunque ignore el campo:** siempre se relee la tabla; si el cambio no quedó, HA muestra el error.
- **Límite:** en `OverTemperatureAlarm` solo acepta `Enable`; los límites de temperatura los rechaza (289406978).
- **Archivos:** `local/coordinator.py` (`async_write_device`, `DEVICE_FIELDS`) y `local/settings.py`.
- **Relevado campo por campo en una ARC3800H** (sirena con intercomunicador y cámara con PIR). Falta probarlo en la ARC3000H y con entrada auxiliar, llavero y magnético.

## 23/12/2026 · Versiones 0.21.0 a 0.21.4: armar y desarmar por la conexión local

- **`local/panel.py` (nuevo):** `LocalAreaPanel` hereda el panel de DoLynk, así que tiene lo mismo: código de HA, "¿Activar igual?", armado forzado, avisos y servicios `arm_with_confirmation`, `confirm_arm` y `cancel_arm`.
- **Orden `AlarmRegion.setArmMode`:** `pwd` (clave del usuario de la central en base64), `mode` (`D`, `p1`, `T`), `areas` (desde 1) y `detail.armOptions` (`profile` `Auto` o `Force`, `triggerMode` `Remote`, `id` 0, `name` de quien arma, máx. 31 bytes, `clientAddress` vacío). Sin `pwd` la central contesta -267976701; `detail` es opcional.
- **Respuesta:** `armResult` 0 = aceptada; si no, los motivos salen de `detail[].ZoneAbnormal`, `AlarmSource` y `DeviceFault`. La orden se manda una sola vez; si se pierde la respuesta se mira en qué modo quedó el área.
- **Opciones de la entrada local (`config_flow.py`):** código de HA, forzar con zonas abiertas y forzar desde automatizaciones. Sin código, los paneles locales son de solo lectura.
- **`alarm_control_panel.py`:** el envío de la orden y la relectura pasaron a métodos propios para poder heredarlos; por DoLynk funciona igual.
- **Probado en una ARC3800H real:** ausente, en casa, forzado y desarmar, todos con `armResult` 0. El área cambia entre 0,1 y 0,25 s después de la orden y llega `AreaArmModeChange` con el nombre de quien arma. Un área inexistente da 268959743. En una ARC3000H real, ausente y desarmar en cuatro áreas: entre 0,1 y 0,6 s (la nube lo mostró entre 1 y 10 s después). Falta probar un rechazo real (algo abierto).
- **0.21.1 y 0.21.3:** funciones temporales para esas pruebas; se quitaron en **0.21.2 y 0.21.4**.
- **Validación:** 24 pruebas automáticas con central y nube simuladas.

## 23/12/2026 · Versiones 0.19.2 a 0.20.1: identificadores por serie, correcciones y arranque

- **0.19.2 (`local/migrate.py` nuevo, `local/coordinator.py`, `local/entities.py`, `local/settings.py`, `local/events.py`, `__init__.py`):** los equipos locales se identifican por número de serie (`SmartDevList.SN`) y no por número de zona; la entrada cableada usa `<SN>_ext`. Al cargar, `async_migrate_zone_ids` pasa los identificadores viejos conservando `entity_id`, nombre, área e historial. El estado ya no se cruza por nombre si hay número de serie.
- **0.19.3 (`api.py`):** una orden no se manda dos veces. Solo se repite si el error es de token o firma, o en lecturas con un token de más de 60 s.
- **0.19.4 (`number.py`):** los números de la central ya no se borran y recrean en cada carga.
- **0.19.5 (`coordinator.py`):** un equipo sin modos de área ni áreas (por ejemplo, un DVR) no se carga como central.
- **0.19.6 (`local/coordinator.py`):** la versión de datos de la central sube solo si algo cambió; antes se recalculaban todas las entidades cada 5 s.
- **0.19.7 (`local/`):** mismas excepciones por tipo que en DoLynk (Plus con "Puerta", botón de pánico sin tamper ni temperatura) y modelo real del equipo.
- **0.19.8:** `via_device_id` en lugar de `via_device`, que HA marca como obsoleto.
- **0.20.0 (`api.py`, `coordinator.py`, `ipc.py`):** lecturas a DoLynk en paralelo (`gather_limited`, hasta 4 a la vez), con un solo pedido de token.
- **0.20.1 (`cache.py` nuevo, `coordinator.py`, `__init__.py`):** la lista de equipos y sus ajustes se guardan en el almacenamiento privado de HA. El arranque usa esos datos, lee el estado en vivo y actualiza el resto en segundo plano. Si DoLynk falla, se conserva lo conocido. El archivo se borra al eliminar la entrada.
- **Medido:** carga de la integración en el arranque 58 s → 9 s; recarga de una central por DoLynk 20 s → 2 s; cámara por DoLynk 16 s → 5 s.
- **Validación:** 17 pruebas automáticas con una central y una nube simuladas; en HA, mismas entidades antes y después de cada versión.

## 23/12/2026 · Versiones 0.19.0 y 0.19.1: sirena con intercomunicador ARA14-W2 (solo ARC3800H)

- **0.19.0 (`const.py`, `accessory.py`, `api.py`, `coordinator.py`, `button.py`, `hub_settings.py`, `local/coordinator.py`, `local/entities.py`, `local/settings.py`, traducciones):** DoLynk la informa como `IntercomSiren`; interfaz `api-aiot/alarm/intercomSiren/setAccessoryInfo` (`accessoryId` aparte y `accessoryInfos` como objeto, igual que la cámara con PIR; `state` va por la genérica). Ajustes: LED, timbre, potencia, temperatura, volumen de sirena y de pitidos, sonido de armado y demoras, LED de armado y de alarma, energía externa, duración (5-180 s), intercomunicador y botón de pánico (activo, sirena, grabar). Botones: prueba de sirena (5 s) y prueba RF-HD. Sin "Puerta". La API acepta también sensibilidad, demoras y zona 24 h: no se crean porque no aplican a una sirena.
- **Servicio de intercomunicador de la central:** `getTalkbackInfo` / `setTalkbackInfo` (activo y límite de tiempo). En local es la tabla `_TalkbackInfo_`. Solo se crea si la central tiene un equipo con `supportTalkback`.
- **Local:** mismos ajustes desde `SmartDevList` (solo lectura) y, además, el sonido de armado y el de demoras por separado (`SetArmModeIndication`, `EntryExitDelayIndication`).
- **0.19.1 (`local/settings.py`):** `Button[0].SirenLinkage` usa `[-1]` = todas y `[-2]` = ninguna (no una lista vacía).
- **Audio:** `setTalkbackMode` solo cambia entre escuchar y hablar con una comunicación ya abierta. SIP figura en la lectura pero la documentación lo da por no soportado todavía.

## 23/12/2026 · Versiones 0.18.5 a 0.18.8: cámara con PIR en la ARC3800H

- **0.18.5 (`local/coordinator.py`, `local/entities.py`):** la ARC3800H recorta a 16 bytes el nombre en `LowRateWPAN.getAccessoryStatus`, así que el estado se cruza con la zona por número de serie (`SmartDevList.SN` → `ShortAddr` → `Level1`); el nombre queda como respaldo. Equipo nuevo en el estado sin zona → se releen las tablas enseguida; si cambian equipos o áreas, la entrada local se recarga sola. La alarma de los detectores de movimiento se llama "Movimiento", como en DoLynk.
- **0.18.6 (`accessory.py`, `const.py`, `local/settings.py`, traducciones):** en local, los ajustes de la PIRCam (tabla `SmartDevList`: `ImageInfo`, `TriggerAlarmInterval`, `ManualSnapshotNumber`), solo lectura como los demás ajustes de equipo. En las dos conexiones, dos ajustes nuevos: vía de transmisión de las fotos (`Wifi` / `Sub-1G`) y modo Airfly (`ClassA` consumo ultra bajo / `ClassB` normal). Aparecen con el firmware V1.000.0000010; con el V1.000.0000004 la cámara no los soportaba. `transmissionPath` se lee suelto en `getAccessoryInfo` pero se manda dentro de `imageInfo`.
- **0.18.7 (`image.py`):** la última foto se guarda por número de serie de central y cámara. Antes iba solo por el nombre, y una cámara con el mismo nombre en otra central mostraba una foto vieja.
- **0.18.8 (`coordinator.py`, `accessory.py`):** si la central acepta un pedido pero no lo aplica en dos intentos, HA muestra el error y vuelve al valor real (antes lo mostraba como hecho hasta 150 s). Al pasar a `Sub-1G` con una resolución mayor a 640x480 se manda también `resolutionName` 640x480: sin eso la cámara ignora el cambio. Probado ida y vuelta, confirmado en la tabla `SmartDevList`.
- **Foto por la conexión local:** al sacar una foto llega el evento `ManualTest` con `FilePath` y `AlarmId`. `CloudUpload.getSnapFileUrl` acepta `{Channel, FilePath}` pero devuelve la URL vacía: la foto sigue dependiendo de DoLynk.

## 23/12/2026 · Versiones 0.18.2 a 0.18.4: sesión local estable y central ARC3800H

- **0.18.2 (`local/dhip.py`):** la central cierra la sesión a los 4 minutos (4 × `keepAliveInterval`) si no recibe `global.keepAlive`, aunque haya otros pedidos. `LocalClient` lo manda cada 25 s.
- **0.18.3 (`entity.py`, `sensor.py`, `local/entities.py`, traducciones):** red en uso (`Net.IntoNetwork` / `net.intoNetwork`: LAN o network = Ethernet, Wifi o wirelessNetwork = Wi-Fi), nivel de señal Wi-Fi en las dos conexiones, señal 4G en barras también en DoLynk y piso de ruido RF-HD (solo local, ARC3800H). La batería y los demás sensores locales de la central usan las mismas claves de traducción que DoLynk.
- **0.18.4 (`api.py`, `const.py`, `coordinator.py`, `hub_settings.py`, traducciones):** "Envío SIA (receptora 1)" en DoLynk, solo lectura (`alarm/getArcConfig`, solo se toma `enable`).
- **ARC3800H, diferencias:** no tiene las tablas `Heartbeat` ni `SIAAlarmCenter` (SIA va por `SIA.getCenterInfo`, formato sin documentar) ni la condición `HubOnApMode`. `alarm/getHeartbeat` devuelve una fila por accesorio: lista vacía sin accesorios emparejados.

## 20–22/12/2026 · Versiones 0.10.0 a 0.14.5: conexión local

Código local escrito desde cero (carpeta `custom_components/dahua_alarm/local/`).

- **Protocolo (DHIP, TCP 5000):** cabecera de 32 bytes (`<8I>`, marca "DHIP") + JSON-RPC. Ingreso en dos pasos con MD5. `local/dhip.py`: cliente con lector propio; las respuestas se cruzan por número de pedido (`_pending`), los paquetes partidos se rearman y los mensajes con `method` y sin `result` son avisos de la central (`on_notify`). Detecta el corte (`alive`, `LocalClosedError`) y reconecta. `local/rpc_http.py`: transporte HTTP alternativo (`/RPC2_Login`, `/RPC2`).
- **Entrada local (0.10.1):** menú "Por DoLynk / Directo en la red local"; pide IP, puerto, usuario y clave de la central; `data.connection = local`. Clave rechazada → reautenticación sin reintentos (para no bloquear el usuario).
- **Lectura (0.11.0–0.13.1, `local/coordinator.py`, `local/entities.py`):** estado por equipo con `LowRateWPAN.getAccessoryStatus` (cruce por nombre con la zona) y modos con `AlarmRegion.getArmMode` (`D`/`p1`/`p2`/`T`). Datos fijos cada 300 s: tablas `Alarm` (zonas; `Level1` = dirección de radio, `Level2` = 1 es la entrada cableada del equipo con el mismo `Level1`), `AlarmSubSystem` (áreas), `SmartDevList` (configuración por equipo, cruce `ShortAddr` = `Level1`) y tablas de la central. Estado de la central cada 5 s: `UnifiedInfoCollect.getDevStatus` (lo mismo que la nube + `WirelessNoiseFloor`), `getHostBattery`, `getHostCellulSignal`. "Impide armar" desde `AreaArmMode.SystemStatusCheck.PreventionOfArming`.
- **Regla de equivalencia:** se comparó local contra la nube entidad por entidad y se **sumó** lo que faltaba en cada lado, sin quitar entidades.
- **Eventos (0.14.0–0.14.2, `local/events.py`):** `eventManager.attach {codes:["All"]}` → `client.notifyEventStream`; `LowRateWPAN.attachAccessoryInfo` → `client.notifyAccessoryInfo` (`AlarmStatus`, `SN`, `Name`, `Model`). Entidad Eventos en la central (todos) y por equipo; el evento se asigna por SN/nombre y, solo si trae datos de equipo (`SenseMethod`, `DevType`, `DefenceAreaType`), por número de zona (los de la central, como `WlanWorkMode`, también traen `Index` 0). Tipos nuevos se agregan solos.
- **Escritura:** central por tabla completa (`async_write_table`), zonas por fila (`Alarm[i]`, si no tabla completa); siempre se relee para confirmar. Probado: LED general, tamper, heartbeat, envío SIA (`SIAAlarmCenter[0].Enable`, 0.14.5) y DMSS lo ve. **`SmartDevList` (equipos) bloqueado (0.14.1):** la tabla cambia pero el equipo no lo recibe y la central cortó la conexión; por la nube el mismo cambio deja la tabla idéntica pero sí llega al equipo.
- **Velocidad (0.14.3):** medido `getAccessoryStatus` ~45 ms y `getArmMode` ~6 ms; lectura cada 0,2 s, relectura inmediata con cada aviso (sin la espera de 10 s del debouncer de HA) y `always_update=False` (`hub_version` cambia cuando se releen datos de la central).
- **Sin resolver:** `AlarmRegion.setArmMode`, `getAreasStatus`, `getAreaInfo`, `getUserArmModeAuth`, `LowRateWPAN.setAccessoryParam` y `getAccessoryInfo` dan **-267976701** con todas las formas probadas (también armando de verdad y en la ARC3800H). Consultado a Dahua.
- **`dahua_alarm.local_query` (0.11.1):** solo lectura (`get…`, `list…`, `query…`); con `allow_write` permite `setAccessoryParam` y `setArmMode` para relevar formatos. Claves y usuarios tapados.

## 20/12/2026 · Versiones 0.9.22 y 0.9.23

- **0.9.23 · Bloqueo del teclado como en DMSS:** intentos de 3 a 10; el tiempo de bloqueo pasa de número a lista con los valores de DMSS en minutos (3, 5, 10, 20, 30, 60, 90, 180), guardados en segundos (`lockInfo.lockTime`). La API acepta otros valores (120, 150, 200 s), pero DMSS no los ofrece. Probado: 10 min → 600 s y vuelta a 5 min.

- **0.9.22 · Cambios de configuración de a uno y confirmados:** probando el teclado, dos cambios seguidos (a ~6–12 s) hicieron que la central descartara el segundo sin error (`accessoryInfoSetFails` vacío): pasó con el tiempo de bloqueo y con la sirena del botón de emergencia; repetidos solos, se aplicaron. `coordinator.async_set_accessory_info` ahora usa un `asyncio.Lock` por central: manda el cambio, relee `getAccessoryInfo` cada 3 s hasta que el valor aparece (`change_applied`, que ignora campos de más en la lectura y compara listas elemento por elemento) o pasan `CONFIG_CONFIRM_TIMEOUT` (45 s), y si no aparece lo reenvía una vez. `_apply_pending` usa la misma comparación (antes, `buttons` del teclado nunca coincidía porque la escritura manda menos campos).
- **Teclado, escritura probada (20/12):** volumen, potencia, pitidos, armar sin código, lector de tarjetas, intentos, tiempo de bloqueo (120, 150, 180, 200 s aceptados), botones de incendio y emergencia, sirenas y alarma por temperatura. Todo devuelto a los valores originales.

## 19/12/2026 · Versiones 0.9.13 a 0.9.21

- **0.9.21 · Fotos de la cámara con PIR guardadas:** `image.py` guarda cada foto bajada en la carpeta de medios de HA (`hass.config.media_dirs["local"]`, si no `<config>/media`), en `dahua_alarm/<nombre de la cámara>/`: `ultima.jpg` (se escribe con archivo temporal y `replace`) y una copia `AAAA-MM-DD_HH-MM-SS.jpg`; se conservan las últimas 50. Al arrancar, si DoLynk todavía no dio una foto, la imagen carga `ultima.jpg` y toma su hora de modificación. Escritura y lectura en el executor. Probado: foto con el botón, archivos visibles en Medios y foto visible después de reiniciar HA.
- **0.9.20 · Teclado LCD (ARK30C-RW2):** DoLynk lo informa como `type` `LCDKeypad`. Interfaz "Configuring Accessory Information (Wireless Keypad)" = `alarm/wirelessKeyboard/setAccessoryInfo`. Acepta `controlAreaIds`, `cardReader` (enable, softEncryptionEnable), `ledBrightnessLevel` (0–3), `lockInfo` (enable, times, lockTime en s), `powerRegulation`, `buttons[]` (type Fire/Emergency/Medical, enable, sirenLinkage), `overTemperatureAlarm`, `armingWithoutCodeEnable`, `beepIndicationEnable`, `volume` (0–3). No acepta LED, SOS, sirena general, timbre ni duración aunque `getAccessoryInfo` los traiga: la lista `ACCESSORY_SETTING_KEYS["LCDKeypad"]` evita crearlos. `buttons` se manda completo, solo con `type`, `enable` y `sirenLinkage`. Sin "Puerta" (`NO_DOOR_TYPES`). Rangos de intentos (1–10) y tiempo de bloqueo (10–3600 s) supuestos: Dahua no los documenta.
- **0.9.17 a 0.9.19 · Magnético Plus (ARD324-W2):** DoLynk lo informa como `type` `ShockSensor`, no `DoorDetectorPlus`. `accessory.config_family` decide la familia por campos (`doorSensor`, `shockSensor`, `tiltSensor`) o por modelo. Interfaz `alarm/wirelessDoorDetectorPlus/setAccessoryInfo`: lo del magnético común (sin `externalAlarmEnable`) más contacto magnético, golpes (ignorar golpes simples, sirena, sensibilidad) e inclinación (sirena, retardo, ángulo; rangos supuestos 0–60 s y 1–90°). La entrada auxiliar se activa con `externalSensors[0].enable`. Puerta para todo equipo que informe `doorState`, salvo PIR, cámara con PIR, llavero, sirena y teclado. Diagnóstico descargable por dispositivo (`diagnostics.py`). 0.9.18–0.9.19: el cambio se muestra al instante y se sostiene hasta que DoLynk lo devuelve (`PENDING_CHANGE_TIMEOUT`), porque la central tarda unos 6 s y DoLynk hasta unos 30 s.
- **0.9.14 a 0.9.16 · Cámara con PIR (ARD1731-W2, `PIRCam`):** interfaz `api-aiot/alarm/pirCamera/setAccessoryInfo` (accessoryId aparte, `accessoryInfos` como objeto, `sensentivity` escrito así; el estado del accesorio va por la genérica). Foto con `getPirCamSnapUrl` (anda con la ARC3000H aunque la documentación diga 3800H); DoLynk la sube con demora, así que la imagen reintenta unos 30 s. Botón *Sacar foto*, foto automática al dispararse (como mucho una cada 30 s), pruebas de captura y RF-HD. Intervalo entre disparos solo 10/30/60/120 s (otro valor se ignora sin error). Con la alarma desarmada la cámara no informa movimiento.
- **0.9.13 · Una entrada por central:** con la cuenta ya cargada, "Agregar" no pide claves y ofrece las centrales sin entrada propia; la entrada nueva se lleva dispositivos y entidades de la anterior sin cambiar `entity_id`.
- **Modelos probados (nuevos):** ARD324-W2, ARD1731-W2, ARK30C-RW2, con la central DHI-ARC3000H-GW2.

## 17/12/2026 · Versión 0.9.12

- **0.9.12 · "¿Activar igual?" inmediato:** al armar "Toda la casa", las cuatro áreas se arman en paralelo y cada una esperaba una lectura completa de DoLynk (`_async_update_data`) antes de decidir si la central rechazó; con varias a la vez, el aviso del área rechazada tardaba mucho. Ahora, si `setAreaArmMode` devuelve motivos y el armado no es forzado, `alarm_control_panel.py` consulta solo `getAreaArmMode` (una llamada), actualiza el modo de las áreas y decide en el momento. Si no hay motivos, sigue la lectura completa como antes. Si la consulta rápida falla, hace la completa. Probado en HA con una puerta abierta: el aviso sale enseguida.

## 13/12/2026 · Versión 0.9.11

- **0.9.11 · Aviso de central no compartida:** cuando una central que estaba compartida deja de aparecer en `getDeviceList`, `coordinator.py` crea un aviso de Reparaciones (`hub_not_shared_<id>`, advertencia, no reparable) con `translation_key` `hub_not_shared`. El aviso se borra solo cuando la central vuelve a aparecer. Las centrales que solo dejan de responder se conservan como antes, sin aviso. Textos en `strings.json`, `es.json` y `en.json` (sección `issues`). Probado en HA: la entrada carga sin errores; el aviso no se probó quitando la central de DoLynk.

## 13/12/2026 · Versión 0.9.10

- **0.9.10 · Configuración de la central traducida:** las entidades de `hub_settings.py` (funciones on/off, tamper de la central, heartbeat, demora por corte de 220 V y "Impide armar: …" del chequeo del sistema) usan `translation_key` en vez de nombres fijos en español; nombres nuevos en `es.json` y `en.json`. `unique_id` y `entity_id` sin cambios. El error al cambiar la central usa `config_failed` traducido. "Todas las áreas"/"Ninguna" del llavero se eligen según el idioma de HA (las opciones incluyen nombres de áreas). En `en.json` se agregaron claves que faltaban: `sos`, `operation_mode`, `control_areas`.

## 12/12/2026 · Versiones 0.9.3 a 0.9.9

- **0.9.9 · Armar sin código desde automatizaciones:** `arm_with_confirmation` llamado sin usuario (automatización, script) no pide el código de HA si viene vacío; sigue exigiendo la clave de la central en las opciones. Con usuario, o si se manda un código, se valida como siempre. Desarmar no está en ese servicio y siempre pide código. Probado con una automatización temporal: `armed: True`.

- **0.9.8 · Desarmar sin "¿Activar igual?":** cada pedido de cambio de modo lleva un número. Si llega otro pedido (por ejemplo, desarmar) mientras la central todavía responde un armado, el resultado anterior se ignora: no avisa ni deja un "Activar igual" pendiente. Desarmar borra cualquier pendiente. Antes, el rechazo de un armado con puertas abiertas podía llegar después del desarme y volver a mostrar el popup.
- **0.9.7 · Nombres de accesorios:** Alarma (antes "Seguridad"; PIR, humo, agua, etc. usan el nombre de su clase), Tamper, En línea, Señal (barras), Señal (dBm), Modo de omisión y nombres más cortos en la configuración. Solo traducciones: los `entity_id` no cambian.
- **0.9.6 · Nombres de la central traducidos** (antes fijos en inglés): Ethernet, Wi-Fi conectado, Red móvil conectada, Alimentación externa, Tarjeta SIM, Tamper, Batería, Señal Wi-Fi, Señal de red móvil.
- **0.9.5 · Borrar dispositivos:** `async_remove_config_entry_device`. HA permite borrar una central que ya no está compartida o un accesorio que ya no figura en la central. Un accesorio desconectado o sin señal no se puede borrar (queda no disponible). No es automático, para no borrar todo si DoLynk falla un momento.
- **0.9.4 · Velocidad:** el estado de accesorios pasa a un ciclo propio cada **1 s** (centrales en paralelo); los mensajes cada **2 s**. Con error, espera progresiva hasta 60 s. Medición previa con estado cada 3 s (video en cámara lenta + reloj, puerta con la alarma desarmada): 1,1–3,6 s, promedio ~2,9 s. DoLynk recomienda ≥60 s para `getAccessoryStatus`; se fuerza porque la puerta desarmada no genera mensaje y sin esto no sirve para automatizar.
- **0.9.3 · Sirena exterior (AlarmBell, ARA13-W2):** `alarm/outdoorAlarmBell/setAccessoryInfo`. LED de alarma, verificar energía externa, volumen (0–3), duración de la alarma (rango supuesto 1–3600 s, sin confirmar).
- **Modelos probados:** centrales DHI-ARC3000H-FW2 y DHI-ARC3000H-GW2; detector de puerta ARD323-W2, PIR ARD1233-W2, llavero ARA24-W2, sirena exterior ARA13-W2.

## 07/12/2026 · Versiones 0.8.1 a 0.9.2 (resumen)

- **0.9.2:** el panel pasa a Desarmado apenas llega el evento; cambios de configuración con un área armada se rechazan con un mensaje claro; el usuario que arma se guarda al inicio (HA perdía el contexto y el popup no aparecía).
- **0.9.1:** estado de accesorios cada 3 s junto con los mensajes. Con un disparo, el sensor de alarma del accesorio se prende 10 s y el panel pasa a Disparada hasta desarmar.
- **0.9.0:** `getMessage` cada 3 s → evento `dahua_alarm_event` (`device_id`, `accessory_id`, `type`, `action`, `area_id`, `mode`, `alarm_type`, `time`) y entidades "Eventos"; estado al instante en armados, disparos, tamper, corte, etc.
- **0.8.7:** tamper de la central (alarma, sirena, sirena desarmada; se mandan siempre los tres), demora por corte en segundos, chequeo del sistema ("Impide armar: …") de solo lectura.
- **0.8.4–0.8.6:** heartbeat (60 s / 15 pérdidas); SOS y permisos solo en llaveros y teclados.
- **0.8.3:** funciones on/off de la central; llavero (SOS, modo de operación, permisos de control).
- **0.8.2:** PIR con su endpoint y sensibilidad. LED y sonido del PIR no son configurables por la API.
- **0.8.1:** el binario "Puerta" solo se crea en accesorios con contacto de puerta.
- **Limitaciones confirmadas por Dahua (09/12):** no hay push sin URL pública; la puerta desarmada no genera mensaje; los mensajes `AreaArmModeChange` no traen `areaId`; el PIR no informa movimiento desarmado (quizás en una próxima versión); `setMainPowerFaultDelayTime` máximo 300 min.

## 06/12/2026 (noche) · Versión 0.8.0: cualquier accesorio con su tipo

- Las entidades de estado ya eran genéricas: se crean según los campos que informa cada accesorio (batería, en línea, señal, tamper, alarma, temperatura, puerta, entrada cableada, voltaje), sin importar el tipo.
- Nuevo: la clase del sensor "alarma" (`alarmState`) depende del `type` del accesorio: movimiento (PassiveInfrared, ActiveInfrared, Infrared, CurtainSensor, DoubleMethod, ThreeMethod, MobileSensor), humo (SmokingSensor, FireAlarm), gas (GasSensor, GasConcentration), humedad (WaterSensor, LiquidLevel), vibración (ShockSensor), calor (TempSensor, Temp1500, TempDS18B20). El resto sigue como "seguridad". El nombre lo pone HA según la clase.
- Solo probado con DoorMagnetism (sin cambios). Los demás tipos, sin probar.
- La configuración por tipo (PIR, control remoto, etc.) queda para cuando haya equipos; ver el relevamiento de la API en el proyecto.

## 06/12/2026 (noche) · Versión 0.7.3: escritura de la entrada cableada

### Problema
- Cualquier cambio en la entrada cableada del detector de puerta (tipo de cableado, tipo de alarma), incluso con el mismo valor, fallaba con `BIZ002: Operation failed`. Las opciones del propio detector sí se cambiaban.
- La integración agregaba al error "la central no permite cambios con un área armada", que era una suposición: no había áreas armadas.

### Causa (probado en DoLynk → API Debug)
- `wirelessDoorDetector/setAccessoryInfo` rechaza `externalSensors[].inputType = "Sensor"` (`PRM001: externalSensors.inputType does not support this value`). La documentación de ese endpoint solo lista `Tamper` y `Keyswitch`, aunque `getAccessoryInfo` informe `Sensor`.
- Sin `inputType`, el endpoint acepta `enable`, `type`, `alarmType`, `status`, `pulseInfo` y `keyswitchInfo`, y la entrada sigue como Sensor.
- El motivo real viene en `data.accessoryInfoSetFails[].failMsg` y la integración lo descartaba.

### Cambios
- `accessory.py`: al escribir la entrada cableada se omite `inputType` cuando vale `Sensor`, y se conserva `status` (igual que el ejemplo de la documentación).
- `api.py`: los errores de DoLynk incluyen el `failMsg` de `accessoryInfoSetFails`.
- Textos de error (`strings.json`, `es.json`, `en.json`): se quitó la frase del área armada; se muestra el motivo real.
- Manifest 0.7.3.

### Validación
- Cambio de NC a NO desde Home Assistant: aplicado en la central (~20–30 s) y reflejado en HA.

### Pendiente
- Volver de Tamper o Keyswitch a Sensor: el endpoint no acepta `Sensor`; hay que probar cómo se hace (quizás solo desde DMSS).
- La relectura inmediata después de escribir a veces trae el valor anterior; HA se actualiza en el ciclo siguiente.

## 06/12/2026 (noche) · Versión 0.7.2: reconexión automática y icono

### Qué cambió
- Reconexión automática de la central: después de 3 consultas fallidas seguidas, la integración marca la central para releer sus accesorios y áreas. Cuando vuelve a responder, se relee (con pausa mínima de 60 s) y, si cambió algo, la integración se recarga sola.
- Una central ya conocida se conserva durante una caída, así no se borran sus entidades por una búsqueda que falló.
- La automatización de recuperación de Home Assistant queda como respaldo, pero ya no hace falta para el caso normal.
- Icono de la integración: `custom_components/dahua_alarm/brand/icon.png` (256 × 256) e `icon@2x.png` (512 × 512). Desde el 26/12/2026 es un ícono propio: escudo con cámara, sirena, portero y switch alrededor de una lente. Home Assistant lo toma como icono local de la integración; cambiarlo no necesita reiniciar, solo recargar la página.
- Manifest 0.7.2.

### Validación
- Simulación local con HA y DoLynk falsos: reconexión, conservación de hubs durante la caída y recarga única cuando cambian los accesorios mientras la central estuvo offline.
- Prueba real: la central se apagó, se desconectó y se volvió a encender; la integración la retomó sola, sin recargar a mano.

### Pendientes
- Pruebas de NC/NO y de las opciones de pulso y llave según el modo en DMSS.
- Temperatura máxima y mínima del detector: revisar el endpoint.
- Probar el popup "¿Activar igual?" en celular y en otra pantalla.
- Revisar nombres de entidades y documentar el flujo de configuración en el manual.

## 06/12/2026 · Versión 0.7.0 en el repo y recuperación de la central

### Qué cambió
- Sincronizado el repositorio con la versión 0.7.0 que corre en Home Assistant (manifest 0.7.0). Archivos nuevos: `accessory.py`, `number.py`, `select.py`, `switch.py`.
- Entrada cableada de los detectores: dispositivo hijo "<accesorio> entrada auxiliar" con sensor binario y configuración (tipo de cableado, tipo de entrada, tipo de alarma, llave, pulsos).
- Configuración de accesorios desde HA (switches, selects y numbers); hoy solo para el tipo DoorMagnetism.

### Versión 0.7.1 · opciones que no aplican
- Las opciones que no corresponden al modo actual de la entrada cableada ya no se crean: pulsos (solo con cableado Pulse), modo y acción de la llave (solo con entrada Keyswitch) y temperatura máxima/mínima (solo con alarma por temperatura activa). Antes aparecían como "no disponible".
- Si cambia el cableado, el modo de la llave o la alarma por temperatura en DMSS, la integración se recarga sola (la huella del accesorio incluye qué opciones aplican).
- Al cargar se quitan del registro de entidades las opciones que ya no aplican.

### Central sin datos tras apagarla
- Al apagar y desconectar la central, HA la dejó con sus sensores en "no disponible" aunque el servicio en la nube la volviera a listar. Refrescar la página no alcanzó: hizo falta recargar la integración.
- Solución operativa: automatización en Home Assistant que recarga la integración cuando la central lleva 3 minutos sin datos, y reintenta cada 10 minutos mientras siga sin datos.
- Pendiente de código: que el coordinador detecte la caída y se re-descubra solo, sin depender de la automatización.

### Pendientes
- Pruebas de 0.7.0 con la central de prueba: NC/NO en DMSS, tamper del detector, desactivar la entrada auxiliar, cambio con área armada (debe dar error claro).
- Temperatura máxima y mínima del detector: siguen "no disponible" en HA; revisar el endpoint.
- Probar el popup "¿Activar igual?" en celular y en otra pantalla.
- Revisar nombres de entidades y documentar el flujo de configuración en el manual.

## 03/12/2026 · Cuenta, firma y primera instalación en HA

### Cuenta y producto
- Producto Open IoT creado en DoLynk Developer. Paquetes suscriptos: Open Application, Alarm Hub, Universal.
- Solicitud de Open Application enviada y aprobada.
- Credenciales: usar el AccessKey y SecretAccessKey **del producto** (Product Management → Product Overview → AK/SK Info → Verify). La "Primary AccessKey" de Overview es de la cuenta y no sirve para la API.

### Firma de peticiones
- Se usa el modo simple: `Sign-Type: simple` en **todas** las llamadas, incluido `getAppAccessToken`.
- Token: `HMAC-SHA512(AccessKey + Timestamp + Nonce, SecretAccessKey)` en mayúsculas.
- Llamadas de negocio: `HMAC-SHA512(AccessKey + AppAccessToken + Timestamp + Nonce, SecretAccessKey)`.
- Timestamp en milisegundos (13 dígitos). Nonce: UUID.
- Fuente: documentación de DoLynk, "Quick Start Guide → Calling API".
- Región usada en pruebas: Frankfurt (`open-api-fk.dolynkcloud.com`).

### Decisiones de diseño
- **Polling** y no webhook: Home Assistant solo es accesible por VPN.
- **Credenciales en Home Assistant**, cargadas en el config flow. Nunca en el código ni en el repositorio.
- **Universal:** toda dato propio se pide al instalar. Los IDs del equipo de desarrollo no aparecen en el código.
- **Prueba desde el propio HA**, para que el código sea el mismo que queda instalado.

### Estructura de la integración
- `custom_components/dahua_alarm/__init__.py`: crea el cliente con los datos de la entrada.
- `api.py`: firma, token y llamadas a la API.
- `config_flow.py`: formulario de credenciales y validación del token.
- `const.py`: regiones, rutas y constantes.
- `manifest.json`, `strings.json`: metadatos y textos.
- Sensores y panel de alarma: pendientes para la siguiente versión.

### Instalación en HA (prueba inicial)
- HA OS con el add-on File editor (HASS Configurator). Se creó la carpeta `custom_components/dahua_alarm/` y se cargaron los archivos.
- Lección: el File editor no permite subir carpetas completas, así que cada archivo se crea y se pega. El script `tools/instalar_en_ha.sh` evita ese paso.
- Lección: al pegar código por JavaScript, los backticks dentro de la plantilla rompen la cadena. Usar comillas simples en docstrings.

### Corrección: `invalid_auth` por error de firma (PRM0016)
- Síntoma: el config flow devolvía siempre `invalid_auth`, aun con claves correctas y un Secret recién regenerado.
- Diagnóstico: se agregó un log con la respuesta real de DoLynk. Resultado: `PRM0016: Sign error`.
- Causa: el pedido de token salía sin `Sign-Type: simple`. Sin ese encabezado DoLynk valida en modo estándar (agrega `POST` y el hash del cuerpo a la firma), que no coincide con la firma simple.
- Solución: `api.py` envía `Sign-Type: simple` en todas las llamadas. Validado: la entrada queda cargada en HA.
- Mejoras extra: `config_flow.py` limpia espacios de los campos y registra el código de error de DoLynk en el log de HA.
- Lección: ante un error de autenticación, registrar primero la respuesta real de la API antes de cambiar claves.
- Lección: reiniciar HA por el Supervisor y confirmar que la conexión se corte.

## 03/12/2026 · Versión 0.2.0: sensores y panel por área (solo lectura)

### Endpoints usados (documentación de DoLynk, Open Application → API List)
- `getDeviceList` (pageNum, pageSize): equipos compartidos con el producto. La respuesta trae los equipos anidados; se buscan los objetos con `deviceId` a cualquier profundidad.
- `alarm/getAreaArmMode` (deviceId): modo por área (`T` total, `p1` parcial, `D` desarmado). También se usa para saber si un equipo es central de alarma.
- `alarm/getAccessoryInfo` (deviceId): nombre, tipo y área de cada accesorio.
- `alarm/getAreaInfos` (deviceId): nombre y habilitación de cada área.
- `alarm/getAccessoryStatus` (deviceId): online (1/2), percent, volt, intensity (0-5), signal, tamper (on/off), doorState (on/off), alarmState (0/1), ambientTemperature, externalAlarm.

### Diseño
- `coordinator.py`: descubre centrales (cada 10 min, o 2 min si no hay ninguna) y en cada ciclo lee estado de accesorios y modo de áreas. Si cambia la lista de centrales, recarga la integración.
- El token se guarda en memoria y se renueva antes de vencer; si una llamada falla, se reintenta una vez con token nuevo.
- Entidades: se crean solo si el accesorio informa el campo correspondiente.
- Opciones: intervalo de consulta y lista manual de números de serie.
- Traducciones en `translations/es.json` y `translations/en.json` (`strings.json` es la base en inglés).

### Validación
- Prueba local con datos simulados: entidades y estados correctos.
- En HA: la entrada carga sin errores; `getDeviceList` responde OK (confirma la firma de las llamadas de negocio). Sin centrales compartidas todavía, no se crean entidades.

### A confirmar con equipos reales
- Si `tamper: "on"` significa tamper activado.
- Si `doorState: "on"` significa abierta.
- Valores de `type` de accesorios, para elegir mejor el tipo de sensor (por ejemplo, agua o humo).

### Pendientes
- Confirmar con la central real los campos de `getAccessoryStatus` y `getDeviceList`.
- Armar/desarmar (0.3.0): `setAreaArmMode` con `devCode` = Base64(AES-256(clave de la central)), clave AES = MAYÚS(MD5(MAYÚS(SK))), IV `86E2DB6D77B5E9CD`. La clave de la central se pedirá en las opciones.
- Publicar el repositorio y habilitar HACS.
