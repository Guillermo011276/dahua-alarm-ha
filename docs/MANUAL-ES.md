<p align="center"><img src="../custom_components/dahua_alarm/brand/icon@2x.png" width="140" alt="Ícono de Dahua All-in-One"></p>

# Manual · Dahua All-in-One para Home Assistant

Integración no oficial para equipos Dahua: centrales de alarma AirShield, cámaras, porteros, monitores, grabadores y switches administrables. Se conecta **directo por la red local** (recomendado) o a través de la nube de DoLynk. No es un producto de Dahua ni tiene su soporte. Versión 0.60.0b1 (beta pública): no dependas solo de ella para manejar tu alarma y, después de armar o desarmar, revisá que hayan cambiado todas las áreas.

## 1. Qué conexión elegir

| | Red local (recomendada) | DoLynk (nube) |
|---|---|---|
| Qué necesita | IP, usuario y clave de la central | Cuenta de DoLynk Developer con un producto aprobado |
| Funciona sin internet | Sí | No |
| Estado de los equipos | Unas 4 lecturas por segundo | Cada 60 segundos de fábrica (se puede cambiar) |
| Eventos de la central | Los manda la central al instante | Se consultan cada 2 segundos |
| Armar, desarmar y cambiar ajustes | Sí | Sí |
| Fotos de la cámara con PIR | Sí | Sí |
| Botones de prueba de sirena, captura y RF-HD | No | Sí |

Cada conexión es una entrada separada y pueden convivir.

## 2. Equipos probados

| Equipo | Modelo | Estado |
|---|---|---|
| Central de alarma (AirShield) | DHI-ARC3000H-FW2 | ✅ Probada (local y DoLynk) |
| Central de alarma (AirShield) | DHI-ARC3000H-GW2 | ✅ Probada (DoLynk; por la red local, solo lectura) |
| Central de alarma (AirShield) | DHI-ARC3800H-FW2 | ✅ Probada (local y DoLynk) |
| Detector de puerta (con entrada cableada) | ARD323-W2 | ✅ Probado |
| Magnético Plus (golpes e inclinación) | ARD324-W2 | ✅ Probado |
| Detector de movimiento PIR | ARD1233-W2 | ✅ Probado |
| Cámara con PIR | ARD1731-W2 | ✅ Probada |
| Llavero | ARA24-W2 | ✅ Probado |
| Teclado LCD | ARK30C-RW2 | ✅ Probado |
| Botón de pánico | ARD821-W2 | ✅ Probado |
| Sirena exterior | ARA13-W2 | ✅ Probada |
| Sirena con intercomunicador (solo ARC3800H) | ARA14-W2 | ✅ Probada, salvo el audio del intercomunicador, que no se puede usar desde Home Assistant |

**Cualquier otra central o accesorio está sin probar.** Si probás otro modelo o algo no anda bien, contanos: en la sección 11 está qué mandar.

### 2.1 Equipos que no están en la lista
- **Por la red local:** la integración lee lo que el equipo declara (zona de detección, contacto de puerta, termómetro, sirena, teclado…) y crea los sensores y ajustes que le corresponden, aunque no conozca el tipo. Hasta ahora se comprobó solo con equipos simulados.
- **Por DoLynk:** los sensores aparecen igual, pero cada tipo tiene su propia interfaz para cambiar los ajustes. Las del detector de doble tecnología (ARD2231), rotura de vidrio (ARD512), agua (ARD912), módulos de entrada (ARM310 y ARM320), botón de pánico doble (ARD822) y sirena interior (ARA12) se cargaron según la documentación, **sin probarlas con equipos reales**.
- **Todavía sin soporte:** relés, interruptores, enchufes, repetidores y la cámara con PIR exterior. Pueden mostrar datos básicos, pero no se manejan.

### 2.2 Cámaras
También se puede agregar una cámara Dahua, como entrada separada (red local o DoLynk). Se probaron la **DH-H3A** (foto, movimiento, posiciones guardadas, detecciones y ajustes) y, por la red local, las cableadas **DH-IPC-HDW1439VP-A-IL**, **DH-IPC-HDW1239T1P-LED-S5** y **DH-IPC-HFW1239S1P-A-LED-S5** (detecciones, ajustes, imagen, día/noche e iluminación blanca, infrarroja o inteligente), además de la **DH-P3F-PV** por Wi-Fi y, solo lectura, la **DH-P3D-3F-PV** (dos lentes: cada uno con su video y su foto). Solo aparece lo que la propia cámara informa: si no tiene sirena o luces, no se muestran. El video en vivo necesita la conexión local.

**Luz blanca:** al prenderla, la cámara pasa a iluminación blanca; al apagarla, vuelve a la iluminación que tenía antes.

**Sonido (red local):** volumen del micrófono, filtro de ruido del micrófono y, si la cámara tiene parlante, su volumen. Las cámaras que declaran no tener micrófono no muestran estos controles.

**Video, audio, hora y reinicio (red local, cámara agregada directa):** son ajustes que antes había que cambiar con ConfigTool o en la página de la cámara. Los de una cámara vista por un grabador se cambian agregándola directa.
- **Resolución** del video principal y del de baja resolución, entre las que declara la cámara. Al cambiarla, la cámara puede ajustar sola el bitrate y no reponerlo al volver: conviene revisarlo.
- **Cuadros por segundo** y **bitrate** del video principal y del de baja resolución, con el **control de bitrate**: constante (CBR) o variable (VBR, donde el bitrate es el máximo). Más bitrate da mejor imagen y ocupa más disco y más red. Si la cámara no admite el valor pedido y deja otro, avisa cuál dejó. Los límites dependen de la cámara y de su resolución: a 15 cuadros por segundo, la DH-H3A admite de 1536 a 4096 kbit/s en 2304x1296, y la DH-P3F-PV hasta 3584 en 1280x720. Al subir los cuadros por segundo, algunas suben también el bitrate y no lo bajan al volver. Al cambiarlos, el video puede cortarse un momento.
- **Formato del audio:** AAC, G.711A, G.711Mu o PCM, según lo que declare la cámara. Vale para los dos videos y ajusta también la frecuencia de muestreo.
- **Hora automática (NTP):** la cámara toma la hora de internet o del **Servidor de hora** que pongas (tiene que poder llegar a él). Al prenderla, toma la zona horaria de Home Assistant; después se puede cambiar en **Zona horaria**. Si en tu país hay horario de verano, se configura en la cámara.
- **Reinicio programado:** nunca, todos los días o un día de la semana, con hora y minuto. Mientras reinicia, no hay video ni detecciones.


Usá un usuario que pueda cambiar la configuración (por ejemplo, el admin de la cámara): con uno de solo visualización se ven el video y las detecciones, pero rechaza los ajustes.

**Portero** (probado con el **DHI-VTO2211G-WP**): video en vivo, timbre, estado de la llamada (sonando, atendida, perdida), **Abrir puerta**, **Cortar llamada**, volumen del parlante y del micrófono, sonido al llamar, imagen y día/noche. **Abrir puerta** acciona el relé del portero. También los ajustes de la puerta: sensor de puerta, alarma de puerta que quedó abierta (y a los cuántos segundos), puerta forzada, apertura bajo amenaza, y cuántos segundos abre.

**Monitor interior** (probado con el **VTH5221D-S2**): no molestar, volumen del timbre, de la llamada y de la alarma, y brillo, apagado y encendido permanente de la pantalla.

- **Domos con zoom óptico** (probado con el **DH-SD49225DB-HNY**, 25x): zoom con un número y con botones, enfoque, movimiento en diagonal (deshabilitado de fábrica), velocidad, iniciar y parar barridos, patrones y recorridos, hacia dónde apunta, y si vuelve a su tarea en reposo. La acción `dahua_alarm.ptz_goto` la lleva a un ángulo y un zoom exactos, para automatizar. Moverla corta su recorrido: si **Volver a su tarea en reposo** está prendido, lo retoma sola después del tiempo configurado en la cámara. No está disponible a través de un grabador: hay que agregar la cámara directa.

**Grabador** (probado con el **DHI-NVR2108HS-I2** y, solo lectura, con el **DHI-NVR4232-4KS2/L** con 28 cámaras, el **DH-XVR5108HS-I3** con cámaras analógicas y de red, el **DH-XVR1B04H-I** sin cámaras y, entre los viejos, el **DVR5104HE**): estado, tamaño y ocupación del disco, procesador y memoria, cuántas cámaras están conectadas y grabando, y desde cuándo hay grabaciones. Se pueden prender y apagar sus avisos (sin disco, falla de disco, poco espacio, red desconectada, IP repetida, ingresos fallidos), cada uno con su zumbador, y cambiar los días que se guardan y si pisa lo viejo. También el **reinicio programado** (nunca, todos los días o un día de la semana, y a qué hora; mientras reinicia, no graba) y si pasa sus cámaras a H.265 (en H.265 ocupan menos disco, pero no todos los navegadores las reproducen). En un XVR, los botones para mover las cámaras analógicas vienen deshabilitados: el grabador los ofrece para todas, aunque no se muevan.
- **Grabadores grandes:** los canales, el video y el estado aparecen en unos segundos. Los ajustes de cada cámara se leen después, de a poco, para no cargar al grabador: la primera vez, con 28 cámaras, tardó unos 5 minutos. Después quedan guardados. Un ajuste cambiado fuera de Home Assistant puede tardar en verse: cuanto más lento el grabador, más demora (más de 20 minutos con ese).
- **Cada canal es un dispositivo** ("Canal 5 · Garage"): conectada, grabando, modo de grabación (automática, siempre, apagada), video en vivo y los ajustes que el grabador da para esa cámara. Si la misma cámara ya está agregada directa, solo quedan activos los tres primeros; los demás se pueden habilitar en Home Assistant.
- **Reglas inteligentes** (cruce de línea, intrusión…) dibujadas en el grabador: cada una tiene su interruptor y su propio sensor, con el nombre de la regla, para automatizar cada cruce por separado. Se dibujan en la página web o en la pantalla del grabador. Si cambiás el nombre de una regla en el grabador, Home Assistant lo toma solo. La regla de fábrica "Pantalla completa" viene deshabilitada mientras esté apagada en el grabador.
- **Nombre del canal:** se cambia desde Home Assistant y queda guardado en el grabador. Los canales aparecen debajo del grabador.
- **Grabaciones:** **Medios → Dahua → cámara → día → video**, con el motivo (movimiento, persona…) cuando el grabador lo informa. Las grabaciones en H.265 solo se ven en navegadores que admiten ese formato. El reproductor de Home Assistant puede saltear los primeros segundos: para ver un momento exacto, usá la tarjeta de las grabaciones (9.0.1).

**Grabadores viejos** (probado con un DVR5104HE, firmware 3.200 de 2014): se agregan igual, por la búsqueda o por IP. Antes, en el menú del propio grabador:

- Creá un usuario para Home Assistant y marcalo como **"Reutilizable"** (compartido). Sin eso admite una sola conexión y rechaza el video en vivo. Los usuarios que solo sirven en el equipo, como 888888, no entran por red.
- Usá una clave que no uses en otro lado: al pedir el video, estos equipos solo la aceptan sin cifrar.
- Poné bien la fecha: las grabaciones se buscan por día. Si la pierde con los cortes de luz, prendé **"Mantener en hora con Home Assistant"** en el dispositivo del grabador. La corrige en el momento, cada hora y al volver de un corte. Viene apagado, y no hace falta si el grabador ya toma la hora de internet (NTP).

No informan el disco, el procesador ni qué canales tienen cámara. El movimiento avisa cuando empieza y no cuando termina: el sensor se apaga a los 15 segundos.

**Audio en los dos sentidos** (probado con la **DH-H3A** y la **DH-P3F-PV**, agregadas directo por la red local): abrí el video en vivo de la cámara y tocá **Comenzar a hablar**. Tarda poco más de un segundo en escucharse. Hace falta:
- Home Assistant 2026.11 o posterior, con la opción de audio en los dos sentidos prendida en *Ajustes → Sistema → Laboratorio*, y su propio servidor de video (go2rtc).
- La página abierta por HTTPS (o en el mismo equipo, como `localhost`): si no, el navegador no da acceso al micrófono.
- El **Formato del video principal** de la cámara en **H.264**. Se cambia desde Home Assistant. En H.265 el botón no aparece. Si la cámara vuelve sola a H.265, es el grabador: hay que apagar en él **Pasar las cámaras a H.265** (en algunos equipos figura como cambio automático a H.265). Si el grabador está en Home Assistant, avisa al elegir H.264.

Solo una aplicación por vez puede hablar por la cámara. No está disponible en canales de un grabador ni en la sirena con intercomunicador de la central.

**Hablar por el portero:** usa su propia cámara, llamada **Hablar**, con los mismos requisitos. Está aparte para que mirar la cámara común no lo ocupe: el canal de voz se abre solo mientras la cámara *Hablar* está abierta. No abre la puerta ni atiende una llamada. Si se cambia el formato del video del portero, recargá la integración.

**La ventana del portero:** cuando tocan, sale en pantalla por encima de lo que estés viendo, con la imagen y los botones **Atender**, **Cortar** y **Abrir puerta**. Se instala sola y viene apagada en todos lados. Se configura en **Portero**, en la barra lateral, que solo ven los administradores:
- **Usuarios:** quién recibe el aviso y quién puede abrir la puerta. Al principio, solo los administradores. ⚠️ El permiso para abrir vale en todo Home Assistant, también para el botón *Abrir puerta*, los paneles y los scripts: si otra persona ya lo usaba, hay que habilitarla. Hablar por la cámara *Hablar* y el botón *Cortar llamada* piden **Recibe el aviso**. Las automatizaciones pueden abrir y cortar igual.
- **Dispositivos:** cada navegador o app aparece solo en la lista al abrir Home Assistant. Ponele un nombre y marcá **Muestra el aviso** donde quieras. En el celular donde ya usás DMSS conviene dejarlo apagado. Si se borran los datos del navegador, figura como uno nuevo.
- **Probar en este dispositivo:** muestra la ventana sin tocar el portero.
- **Registro de llamadas:** quién atendió, cortó o abrió desde Home Assistant, y en qué dispositivo. Lo atendido con DMSS o con el monitor figura como "fuera de Home Assistant".

*Atender* prende el micrófono, cierra el aviso en los demás dispositivos y hace callar al monitor y a los celulares. *Cortar* corta en todos lados. La ✕ cierra el aviso solo en ese dispositivo. Para hablar hace falta lo mismo que para la cámara *Hablar* y entrar a Home Assistant por https (o desde la misma máquina); si no, se ve y se escucha.

**Con Home Assistant minimizado** sale un aviso del sistema: hay que aceptar el permiso que pide el navegador la primera vez, y también necesita https. Con el navegador cerrado no avisa. Si Chrome tiene prendido el ahorro de memoria, agregá la dirección de Home Assistant a los sitios siempre activos.

### 2.3 Switches administrables
**Añadir integración → Dahua All-in-One → Por dirección IP** (o **Buscar en la red**), con la clave de su página web (usuario `admin`). Probado con el **DH-CS4010-8ET-110**; otros modelos pueden andar, pero no se probaron.
- **Cada puerto es un dispositivo** ("Puerto 6") con el campo **Equipo conectado**, que se edita desde Home Assistant y queda guardado en el switch (hasta 16 letras, números, espacios o `_`; los acentos se quitan solos). También muestra: conectado, velocidad, tráfico desde y hacia el equipo, bloqueado por bucle y, si tiene PoE, consumo.
- **PoE por puerto:** encender o apagar, **Reiniciar PoE** (lo corta 8 segundos, para reiniciar una cámara colgada) y la vigilancia propia del switch. Los puertos sin PoE no tienen ningún control que los pueda cortar.
- **Del switch:** consumo PoE y cuánto queda, último reinicio, botón para reiniciarlo, y si hay un espejado de puertos activo, con un botón para quitarlo.
- El switch admite pocas sesiones a la vez y bloquea su usuario tras varias claves incorrectas. Si avisa que no hay sesiones libres, cerrá su página web.
- Si Home Assistant llega a la red por un equipo alimentado desde el switch, no apagues ese puerto: no podría volver a encenderlo.

### 2.4 Encontrar equipos solo
- **Automático:** cada vez que arranca Home Assistant, la integración busca equipos Dahua nuevos en la red y los ofrece en **Ajustes → Dispositivos y servicios → Descubierto**. Si conectás uno después, lo ofrece cuando Home Assistant lo ve en la red. Solo ofrece lo que puede manejar: centrales, cámaras, porteros, monitores, grabadores y switches. No ofrece equipos que ya estén en otra integración.
- **A pedido:** **Añadir integración → Dahua All-in-One → Buscar en la red** muestra todos los que encuentra. Primero pregunta en qué red buscar: vacío es la red donde está Home Assistant; si los equipos están en otra (VLAN), escribí cualquier IP de esa red, de a una red por vez. Podés tildar varios y agregarlos juntos si tienen el mismo usuario y clave (los switches figuran aparte, porque solo piden clave); después, en una sola pantalla, les ponés nombre y área. Si uno falla, los demás se agregan igual. Al final, Home Assistant muestra su propia pantalla solo con el último equipo: ya viene completa, tocá **Finalizar**.
- **Si la búsqueda no lo encuentra, probá con su dirección IP:** **Añadir integración → Dahua All-in-One → Por dirección IP**. La integración le pregunta qué equipo es. Algunos no contestan la búsqueda.
- Si un equipo ya agregado cambia de IP, se actualiza solo, salvo que en la dirección anterior siga contestando alguien.

## 3. Instalar la integración
Necesitás Home Assistant 2026.8 o más nuevo.

- **Marketplace / HACS:** tocá **Añadir desde enlace** (en HACS, *Repositorios personalizados*, categoría **Integración**), pegá `https://github.com/Guillermo011276/dahua-alarm-ha`, instalá **Dahua All-in-One** y reiniciá Home Assistant.
- **Manual:** copiá `custom_components/dahua_alarm/` completa dentro de `custom_components/` y reiniciá. Ver `docs/INSTALACION.md`.

## 4. Conectar por la red local
1. **Ajustes → Dispositivos y servicios → Añadir integración → Dahua All-in-One → Buscar en la red**, o **Por dirección IP** si no aparece.
2. Cargá el **usuario y la clave de la central** (el admin de la central, no la cuenta de DMSS ni la de DoLynk).
3. En la entrada nueva, abrí **Configurar** y poné un **código de Home Assistant**. Sin código, el panel es de solo lectura.

La entrada se llama "Dahua Alarm (Local) · <modelo> <número de serie>" y sus entidades llevan "(Local)" en el nombre. Conviene que la central tenga una IP fija.

| Problema | Qué revisar |
|---|---|
| El equipo rechazó el usuario o la clave | Que sean los de la central. Después de varios intentos fallidos la central bloquea el usuario unos minutos. |
| No se pudo conectar | La IP, el puerto y que Home Assistant llegue a la red de la central (firewall, VLAN). |

## 5. Conectar por DoLynk

### 5.1 Preparar DoLynk
1. Registrate en **[DoLynk Developer](https://open.dolynkcloud.com)** y completá la verificación de la cuenta (**Verify Now**).
2. **Overview → Create Now**, pestaña **Open IoT** (no Open ARC). Poné nombre y descripción.
3. **Select Service Package** → suscribí **Open Application**, **Alarm Hub** y **Universal**.
4. En la ficha del producto, sección **Open Application** → **Apply for Operational Services**. El nombre tiene como máximo 16 caracteres. Subí un logo y 1 a 3 capturas **sin datos de clientes** (direcciones, cámaras). Esperá la aprobación (hasta 24 h).
5. **Product Overview → AK/SK Info → Verify** (pide la contraseña de DoLynk). Copiá el **Access Key** y el **Secret Access Key del producto** y anotá el **Product ID**.
   - ⚠️ El "Primary AccessKey" de la cuenta **no sirve**.
   - **Refresh** genera un Secret nuevo e invalida el anterior: usalo solo si el Secret quedó expuesto.
6. Guardá las claves en tu gestor de contraseñas. Nunca las pegues en chats, documentos ni capturas.

### 5.2 Compartir la central con el producto
1. En **Product Overview → Open Application**, abrí el **link** (o el QR) para compartir.
2. Iniciá sesión con la **cuenta de DMSS dueña de la central**, elegí la central y aceptá.
3. Si dice "el usuario no existe", estás usando otra cuenta de DMSS (cuidado con el autocompletado del navegador).
4. Para **dejar de compartir** una central, se usa la misma pantalla.

### 5.3 Agregarla en Home Assistant
**Añadir integración → Dahua All-in-One → Por DoLynk (nube)** y cargá Access Key, Secret Access Key, Product ID y región (Frankfurt, Oregon o Singapur: la de "Sub Domain Name Called By API"). Para sumar otra central de la misma cuenta, agregá la integración de nuevo: no vuelve a pedir las claves.

En **Configurar** se cargan la **clave de la central** y el **código de Home Assistant**, los dos necesarios para armar y desarmar.

| Problema | Qué revisar |
|---|---|
| Credenciales rechazadas | Que sean las claves **del producto** (no las Primary), completas y sin espacios. |
| "Esto ya se está configurando" | Reiniciá Home Assistant y volvé a intentar. |
| No aparece la central | Que esté compartida (5.2). Puede tardar hasta 2 minutos. |

## 6. Opciones
Tarjeta de la integración → **Configurar**:
- **En las dos conexiones:** código de Home Assistant, forzar el armado con zonas abiertas, y forzarlo cuando arma una automatización (activado por defecto).
- **Local:** IP, puerto, usuario y clave nueva (vacía conserva la actual).
- **Buscar firmware nuevo (todos los equipos):** está en cada entrada local, pero es un solo ajuste para toda la integración (sección 10.1).
- **DoLynk:** clave de la central, **intervalo de consulta** (60 segundos sugeridos, de 1 a 3600) y, opcional, los números de serie de las centrales a usar.

Si una clave guardada deja de servir, Home Assistant pide la nueva y conserva entidades y ajustes.

## 7. Qué aparece en Home Assistant
- **Central:** un panel de alarma por cada área; batería, alimentación externa, Ethernet, Wi-Fi, red móvil y sus señales, tarjeta SIM, tamper y los avisos de "Impide armar". Ajustes: LED, heartbeat, demora por corte de luz, tamper y otras funciones. Por local hay más avisos y funciones, y en la ARC3800H también el sonido, los avisos hablados y el volumen del parlante.
- **Accesorios:** puerta, alarma (o movimiento, humo, agua… según el tipo), batería, temperatura, tamper (Cerrado/Abierto), en línea, señal (en barras), modo de omisión y **Eventos**.
- **Llavero (red local):** el evento **Tecla** dice cuál se apretó (armar total, armar parcial, desarmar, SOS), para usarlo en automatizaciones. También avisa si la central rechazó el armado. La central no avisa si apretás desarmar cuando ya está desarmada.
- **Entrada cableada del detector:** dispositivo propio "<detector> entrada auxiliar". La central no informa el nombre de DMSS: renombralo en Home Assistant. Los ajustes de llave y de pulsos por la red local todavía no se probaron con cable.
- **Ajustes de los accesorios:** los mismos de DMSS para los equipos probados. Solo aparecen los que el equipo informa.
- Nombres en español o inglés, según el idioma de Home Assistant.

### 7.1 Al cambiar un ajuste
- Con un área armada, la central no acepta cambios.
- Cada cambio se confirma releyendo el equipo. En las pruebas tardó menos de 1 segundo por local y unos 9 por DoLynk; en DMSS puede tardar unos 30 segundos en verse.
- Por la red local, el cambio de ajustes de accesorios se probó en la ARC3800H; en la ARC3000H todavía no. Los límites de temperatura se ven como sensores: solo se cambian desde DMSS.
- **Inclinación del Plus:** ángulos de 5, 10, 15, 20 o 25° y retardos de 1 a 60 segundos.
- **Cámara con PIR:** el intervalo entre disparos puede ser de 10, 30, 60 o 120 segundos.

### 7.2 Fotos de la cámara con PIR
Con **Fotos a pedido** en más de 1, la cámara manda un video corto en vez de una foto: por la red local, Home Assistant guarda el video junto a las fotos (Medios → dahua_alarm) y muestra su último cuadro como **Última foto** (probado en la ARC3800H con 3 fotos).

El botón **Sacar foto** actualiza la imagen **Última foto**, como mucho una vez cada 30 segundos. Por la red local la foto se baja directo de la central, sin internet, y tarda unos 7 segundos (probado en la ARC3800H); también llegan las que se piden desde DMSS o DoLynk. Por DoLynk, además, se saca una foto cuando la cámara se dispara; por la red local, la foto con la alarma armada todavía no se probó. Las fotos quedan en **Medios → dahua_alarm**: la última y otras 50 con fecha y hora. Cada foto gasta batería.

## 8. Velocidad
- **Local:** unas 4 lecturas por segundo, y cada aviso de la central relee al instante.
- **DoLynk:** el estado se consulta cada 60 segundos, como recomienda Dahua. Se cambia en **Configurar → Intervalo de consulta a DoLynk**: un valor menor actualiza más rápido, pero DoLynk puede rechazar o limitar las consultas. Los mensajes de la central (alarmas, armado, SOS, tamper) van aparte, cada 2 segundos. Abrir una puerta con la alarma desarmada no deja mensaje: se ve en la consulta siguiente. Para automatizaciones con puertas conviene la red local.

En las pruebas, una puerta cambió por local unos 6 segundos antes que por la nube.

### 8.1 Qué detecta cada equipo con la alarma desarmada
Algunos detectores solo informan una detección con la alarma **armada**: desarmados no le mandan nada a la central, así que Home Assistant tampoco lo puede ver. Es lo que pasó **con el firmware que tenían los equipos al probarlos** (diciembre de 2026); con otra versión puede cambiar.

| Equipo | Modelo | Firmware probado | Desarmada | Armada |
|---|---|---|---|---|
| Detector de movimiento PIR | ARD1233-W2 | V1.000.0000002.0.R.20230203 | ❌ No informa movimiento | ✅ Informa movimiento |
| Cámara con PIR | ARD1731-W2 | V1.000.0000004.0.R.20240817 (ARC3000H) | ❌ Ni movimiento ni foto automática | ✅ Disparada + evento `AlarmLocal` + foto automática a los 3 s |
| Cámara con PIR | ARD1731-W2 | V1.000.0000010.0.R.261010 (ARC3800H) | ❌ No informa movimiento | Sin probar |
| Magnético Plus · golpes (vibración) | ARD324-W2 | V1.000.0000000.1.R.20230517 | ❌ No informa nada | ✅ Alarma + evento `ShockAlarm` |
| Magnético Plus · inclinación | ARD324-W2 | V1.000.0000000.1.R.20230517 | ❌ No informa nada | ✅ Alarma + evento `TiltAlarm` |
| Contacto de puerta (abierta/cerrada) | ARD323-W2, ARD324-W2 | ver arriba | ✅ Se informa | ✅ Se informa |
| Botón de pánico | ARD821-W2 | V1.000.0000000.0.R.20211230 | ✅ Alarma + evento | ✅ Disparada + alarma + evento |

El evento del botón de pánico es `RCEmergencyCall` por DoLynk y `AlarmLocal` por la red local.

*Inclinación:* el detector tiene que quedar inclinado más que el ángulo configurado y durante más tiempo que el retardo. En la prueba, con 1 segundo de retardo disparó sin problemas. Al probarla, mantené el imán pegado para no mezclarla con la apertura de la puerta.

## 9. Armar y desarmar
- Cada área pide el **código de Home Assistant** con un teclado, para armar y para desarmar.
- **Personalizado** (el escudo) = armado total forzado.
- **Toda la casa:** se puede crear un panel que arme o desarme todas las áreas juntas con teclado (ver `dashboard/gisystem_dashboard.yaml`).
- **¿Activar igual?:** si la central rechaza un armado hecho por una persona (por ejemplo, una puerta abierta), aparece un cartel con los motivos y los botones **Sí, activar** y **No**. **Viene instalado con la integración** (ver 9.1). "Sí" arma forzado sin volver a pedir el código.
- **Disparada con la alarma desarmada:** un botón de pánico, un SOS o una zona de 24 horas dejan el panel del área en *Disparada* aunque esté desarmada. Vuelve al desarmar o a los 3 minutos.
- **Si Home Assistant se reinicia con la alarma disparada (red local):** al terminar de arrancar, el panel vuelve a *Disparada* si el área sigue armada en el mismo modo. Si la desarmaron mientras tanto, no. Las automatizaciones ven el cambio otra vez, así que un aviso puede llegar dos veces. Vale solo para disparos que Home Assistant llegó a ver: no para los que empiezan mientras está apagado ni para un pánico con el área desarmada. Probado con un disparo real en una ARC3800H.
- **Teclado bloqueado:** si alguien pone varias veces un código equivocado, el teclado se bloquea y llega el evento `KeypadLock` (acción `Start`; al desbloquearse, `Stop`). Sirve para avisar al celular: el ejemplo está en `docs/examples/automations.yaml`. Se desbloquea solo al pasar el "Tiempo de bloqueo" (3 a 180 minutos); mientras tanto se puede armar y desarmar desde Home Assistant o DMSS.
- **Automatizaciones:** si arma una automatización, un script o un asistente de voz, se fuerza solo (si la opción está activa). El servicio `dahua_alarm.arm_with_confirmation` devuelve si armó y los motivos; para usarlo en una automatización hay que agregar `response_variable`. **Desde una automatización no hace falta poner el código** para armar. **Desarmar siempre pide el código.**

### 9.0 La tarjeta de la alarma, con teclado propio
Viene con la integración. En un panel: **Editar → Agregar tarjeta → Alarma Dahua**, o a mano con `type: custom:dahua-alarm-card`. Si no aparece, recargá la página.
- **Qué muestra:** toda la casa y cada área. **Verde**, armada. **Gris**, desarmada y lista. **Naranja**, algo para mirar: qué está abierto, qué área falta armar o sin conexión. **Rojo**, disparada.
- **Lo que está abierto se ve antes de armar.** Solo por conexión local; por DoLynk el área dice "Desarmada".
- **Opciones:** `title` (nombre), `entities` (áreas; vacío = todas) y `show_areas: false` para ver solo el total.
- **Teclado:** se puede usar el de la computadora, también el numérico con Bloq Num apagado. Cada dígito se ve un segundo.

**Si se equivocan de código:** a los 3 errores se bloquea 1 minuto; después 5, 10, 30 y 60 minutos, y después del todo. Vale para cualquier pantalla, también para el teclado de Home Assistant, y se cuenta por usuario. El código correcto, sin bloqueo, vuelve la cuenta a cero.
- **Bloqueado no se puede desarmar desde Home Assistant**, ni con el código correcto. **Armar sí**, sin código; no se puede pasar de Ausente a En casa.
- **Para desarmar ya:** DMSS, el llavero o el teclado físico. Eso también libera el bloqueo.
- **Si está todo desarmado y con bloqueo completo:** armá desde Home Assistant y desarmá desde DMSS, el llavero o el teclado físico.
- **Reiniciar Home Assistant no lo borra.** Las automatizaciones no suman errores ni se bloquean.

### 9.0.1 La tarjeta de las grabaciones, con la línea de tiempo
Muestra un día entero de una cámara del grabador en una barra, como en el propio grabador: **verde** lo grabado, **amarillo** el movimiento y **azul** la inteligencia artificial (persona, vehículo, mascota, cruce de línea, intrusión). En un panel: **Editar → Agregar tarjeta → Grabaciones Dahua**, o a mano con `type: custom:dahua-timeline-card`. Opciones: `title` y `camera` (el nombre de la cámara con la que abre).

- **Tocá una marca** y se ve desde unos segundos antes, de corrido. Tocando otro lugar de la barra, desde esa hora. Cada salto tarda unos segundos en abrir.
- **Acercar:** 24 h, 6 h, 1 h o 10 min, la rueda del mouse o dos dedos. Con la barra acercada, arrastrá para moverte.
- **⏮ y ⏭** van de un evento al otro. Tocando un tipo de aviso abajo, se oculta y se saltea: así podés recorrer solo las personas.
- **De dónde salen las marcas:** del grabador y del historial de Home Assistant, también el de la misma cámara agregada directa. Hay grabadores que marcan solo "movimiento" aunque la cámara haya visto personas: esas marcas llegan hasta donde guarda el historial (10 días de fábrica).
- La hora del grabador y la de Home Assistant tienen que coincidir.
- En pausa más de 15 segundos, el video se cierra y queda el botón **Seguir**.
- Cada usuario ve solo las cámaras que tiene permitidas.

### 9.1 El cartel "¿Activar igual?" se instala solo
Al instalar la integración, el cartel queda funcionando. **No hay que crear ninguna automatización ni instalar otro componente**, y por eso no figura en la lista de automatizaciones.
- **Cuándo aparece:** solo si la central rechaza un armado hecho por una persona. Si arma una automatización no pregunta: se fuerza, si esa opción está activa.
- **Dónde:** en todas las pantallas de Home Assistant abiertas con el usuario que armó. A los demás no les aparece. Al contestar en una, se cierra en todas.
- **Cuánto dura:** 2 minutos, con la cuenta a la vista. **Si nadie contesta, la alarma se activa igual**, porque quien la armó pudo haberse ido creyendo que quedó activada. En la campanita queda un aviso con lo que estaba abierto. El conteo lo lleva Home Assistant: funciona aunque cierres la app. Cerrar el cartel con el botón Atrás no es contestar; para no activarla, tocá **No**.
- **Qué lo cancela:** tocar **No**, desarmar desde Home Assistant, o que alguien desarme cualquier área de esa central con el llavero, el teclado o DMSS. Si no había ninguna área armada, la central no avisa ese desarmado: usá **No**. También se cancela si Home Assistant se reinicia en esos 2 minutos.
- **Para que no se active sola:** en **Configurar**, apagá *Activar igual si nadie contesta el cartel en 2 minutos*.
- **Varias áreas juntas:** si rechaza más de una, van todas en el mismo cartel y la respuesta vale para todas.
- **Si la pantalla estaba cerrada,** no hay cartel, pero queda la notificación en la campanita con los motivos. Se puede armar igual con **Personalizado**.
- **Después de instalar o actualizar,** recargá la página (o cerrá y abrí la app) una vez en cada pantalla.
- **Si ya tenías la automatización del ejemplo anterior** (con browser_mod), borrala: si no, vas a ver dos carteles.

**Para usarlo en tus automatizaciones:** cada rechazo dispara el evento `dahua_alarm_arm_rejected` (área, modo, motivos y usuario). El dato `arms_unanswered` dice si se va a activar sola. Durante esos 2 minutos, `dahua_alarm.confirm_arm` arma igual y `dahua_alarm.cancel_arm` lo descarta.

El cartel, la ventana del portero y las tarjetas (9.0 y 9.0.1) es lo único que la integración agrega a las pantallas. **No crea automatizaciones:** las de `docs/examples/automations.yaml` son opcionales.

## 10. Quitar equipos y cortes
- **Orden:** el equipo principal (central, grabador o switch) aparece siempre primero, y debajo lo que cuelga de él. El modelo, el número de serie y la versión de cada accesorio están en su sensor **Modelo**.
- **Quitar un accesorio (conexión local):** dalo de baja en DMSS y desaparece solo de Home Assistant, con sus entidades, en menos de un minuto. Uno sin señal o sin pila no se borra: sigue en la central y figura sin conexión. Si la central no contesta, no se borra nada. Si quitás el último que quedaba, usá el botón **Eliminar**.
- **Quitar por DoLynk:** si dejás de compartir una central, o quitás un accesorio, usá el botón **Eliminar** de ese dispositivo. Un accesorio que sigue en la central no se puede eliminar, aunque esté sin señal: primero hay que quitarlo de la central. Cuando una central deja de estar compartida, además aparece un aviso en Reparaciones.
- **Si la central se apaga o pierde la red:** al volver, Home Assistant la retoma sola. Como respaldo opcional hay una automatización de ejemplo que recarga la integración.

### 10.1 Aviso de firmware nuevo
Para los equipos conectados por la red local: centrales y sus accesorios, cámaras, porteros, monitores, grabadores y switches. No cubre las entradas de DoLynk ni las cámaras que se ven solo a través del grabador.
- **Dónde busca:** en el centro de descargas público de Dahua, por modelo. Home Assistant necesita internet; los equipos, no. DMSS puede decir que un equipo está al día aunque ya haya una versión más nueva publicada.
- **Cada cuánto:** cada 3 meses de fábrica. En **Configurar**, desde cualquier entrada local, se elige 3, 6 o 12 meses, o nunca; al cambiarlo en una, cambia para todos los equipos.
- **Buscar ahora:** **Herramientas para desarrolladores → Acciones → Buscar firmware nuevo** (`dahua_alarm.check_firmware`, solo administradores). Puede tardar un minuto o más y devuelve el resultado de cada equipo.
- **El aviso:** uno solo en **Ajustes → Reparaciones**, más una notificación. Muestra la versión instalada, la publicada y el enlace al archivo oficial. Vienen todos los equipos tildados: dejá tildados los que quieras ignorar y tocá **Ignorar los elegidos**. Vuelven a aparecer al cumplirse el plazo, o antes si sale otra versión. Cuando un equipo se actualiza, su aviso se borra solo.
- **Si el equipo no figura en la página,** el resultado es `unknown` (desconocido), nunca "al día". Si no se puede confirmar cuál es el archivo exacto para tu equipo, el aviso lo aclara.
- **No instala nada.** La actualización se hace desde DMSS o, en un switch, desde su página web.

> **La actualización corre por cuenta y riesgo del usuario.** Un corte de energía, una falla o un archivo equivocado pueden dejar el equipo inutilizado. Ni esta integración ni su autor se hacen responsables por los daños que pueda causar.

## 11. Si un equipo no funciona como debería
Si un equipo no se puede agregar, no muestra algo que debería, o un ajuste no responde, abrí un *issue* en <https://github.com/Guillermo011276/dahua-alarm-ha/issues> con:
- **Modelo**, como figura en la etiqueta, y **versión de firmware**.
- **Conexión:** red local o DoLynk, y las versiones de la integración y de Home Assistant.
- **Qué pasa** y qué esperabas. Si en DMSS también pasa, o ahí funciona, contalo.
- **Archivo de diagnóstico.** En la página del dispositivo en Home Assistant, menú ⋮ → **Descargar diagnóstico**. En una central puede tardar hasta dos minutos.
- Si el equipo ni siquiera se pudo agregar, no hay archivo de diagnóstico: copiá el **mensaje de error**.

**No publiques números de serie, claves, códigos QR ni IP públicas.** El número de serie no hace falta: lo que identifica al equipo es el modelo y el firmware, y con la serie alguien podría intentar llegar al tuyo. El archivo de diagnóstico tapa claves, números de serie e IP, pero puede incluir los nombres que les pusiste a tus equipos: revisalo antes de publicarlo.

Con esos datos podemos investigar el equipo y sumarlo o corregirlo. Algunos casos dependen de información que solo tiene Dahua, así que no podemos prometer una fecha ni que todos los modelos funcionen.

**Dos casos comunes que no son una falla del equipo:**
- **La integración no aparece en Dispositivos y servicios.** Home Assistant no muestra una integración sin equipos, ni una con todos deshabilitados. Se agrega con **Añadir integración → Dahua All-in-One**; las deshabilitadas se ven con el filtro de esa página.
- **Por VPN, el equipo se encuentra pero no termina de cargar** ("no llegan las respuestas largas"). La VPN está perdiendo los paquetes grandes: bajá su **MTU a 1280** en la computadora o el router que la abre. Nos pasó con un XVR y se resolvió con eso.

**Avanzado:** el servicio `dahua_alarm.local_query` (solo administradores) llama a una función de lectura de un equipo local (central, cámara, portero, grabador o switch) y devuelve la respuesta. Se usa desde **Herramientas para desarrolladores → Acciones**, donde cada campo tiene su explicación.

## 12. Seguridad
- Las claves quedan solo en Home Assistant.
- El protocolo local no cifra la clave de la central al armar. Conviene tener centrales y cámaras en una red separada y no repetir esa clave en otro lado.
- No compartas capturas con claves, códigos ni datos de clientes.
- Si una clave de DoLynk se expone, regenerala (**Refresh**) y volvé a cargarla en la integración.

## 13. Reinicios
Cualquier cambio del código de la integración necesita reiniciar Home Assistant; recargar la integración no alcanza. Los cambios de ajustes desde las entidades no necesitan reinicio.

## 14. Apoyar el proyecto
La integración es gratuita y se desarrolla de forma independiente. Si te sirve, podés ayudar a que siga:
- **Donar** por [GitHub Sponsors](https://github.com/sponsors/Guillermo011276), una vez o todos los meses, el monto que quieras. Ayuda a cubrir el tiempo de desarrollo, correcciones y soporte.
- **Darle una estrella** al [repositorio](https://github.com/Guillermo011276/dahua-alarm-ha): es gratis y ayuda a que otros la encuentren.
- **Contar cómo anda con tu equipo**, sobre todo si no está en la lista de probados (sección 11).

Donar es opcional: todas las funciones están disponibles para todos. ¡Gracias!
