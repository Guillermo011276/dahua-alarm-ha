# Instalación · Dahua All-in-One para Home Assistant

Guía para cualquier usuario de Home Assistant. Hay dos formas de conectarse:
- **Directo en la red local (recomendada):** sirve para centrales, cámaras, porteros, monitores, grabadores y switches. Solo hacen falta el usuario y la clave de cada equipo. Podés pasar directo a "Instalar".
- **Por DoLynk (nube):** solo para centrales y cámaras. Necesita una cuenta de desarrollador y una aprobación que puede tardar hasta 24 horas.

## Antes de empezar (solo para DoLynk)
1. Central Dahua AirShield vinculada a la app DMSS.
2. Cuenta de desarrollador en [DoLynk Developer](https://open.dolynkcloud.com).
3. En la consola: crear un producto **Open IoT** y suscribir los paquetes **Open Application**, **Alarm Hub** y **Universal**.
4. Solicitar **Open Application** en la ficha del producto y esperar la aprobación (hasta 24 h).
5. Con la cuenta aprobada, en la ficha del producto:
   - Product Management → tu producto → **Product Overview** → **AK/SK Info** → **Verify**, y copiá el **Access Key** y el **Secret Access Key del producto**. Ojo: el "Primary AccessKey" de la cuenta no sirve.
   - Anotá el **Product ID**.
6. Compartí la central: en Product Overview → Open Application está el **link** (o QR) para compartir. Abrilo e iniciá sesión con la **cuenta de DMSS dueña de la central**, elegí la central y aceptá.

Guardá AccessKey y SecretAccessKey en tu gestor de contraseñas. No los pegues en chats ni en documentos compartidos.

## Instalar

### Opción A · Con script
Requiere el add-on **Terminal & SSH** en Home Assistant.

1. Abrí el Terminal & SSH.
2. Ejecutá:
   ```sh
   curl -fsSL https://raw.githubusercontent.com/Guillermo011276/dahua-alarm-ha/main/tools/instalar_en_ha.sh | sh
   ```
3. El script copia la integración a `/config/custom_components/dahua_alarm/`. No pide credenciales.

### Opción B · Manual
1. Descargá el repositorio desde GitHub (Code → Download ZIP).
2. Copiá la carpeta `custom_components/dahua_alarm/` a la carpeta `custom_components/` de tu Home Assistant. Podés usar el File editor (Subir archivo, creando primero las carpetas) o el add-on Samba share. Tiene que quedar completa, con sus subcarpetas `local/`, `translations/` y `brand/`.

### Opción C · Marketplace / HACS (recomendada: avisa cuando hay una versión nueva)
1. Abrí el **Marketplace** y tocá **Añadir desde enlace**.
2. Pegá `https://github.com/Guillermo011276/dahua-alarm-ha` y agregalo. La primera vez, Home Assistant pide conectar una cuenta de GitHub: muestra un código para cargar en GitHub.
3. Buscá "Dahua All-in-One" e instalala.

Con HACS, en versiones anteriores: HACS → ⋮ → Repositorios personalizados → agregá la misma dirección, categoría **Integración**, e instalá "Dahua All-in-One".

## Después de copiar
1. Reiniciá Home Assistant (Ajustes → Sistema → Reiniciar).
2. Ajustes → Dispositivos y servicios → **Agregar integración** → buscá **Dahua All-in-One**.
3. Elegí cómo agregarlo:
   - **Buscar en la red (recomendado):** muestra los equipos Dahua que encuentra. Primero pregunta en qué red buscar: vacío es la red donde está Home Assistant; si los equipos están en otra (VLAN), escribí cualquier IP de esa red, de a una red por vez. Tildá uno o varios que usen el mismo usuario y clave.
   - **Por dirección IP:** si la búsqueda no lo encuentra. La integración le pregunta qué equipo es.
   - **Por DoLynk (nube):** AccessKey y SecretAccessKey del producto, Product ID y región (Frankfurt, Oregon o Singapur: la de tu producto).
4. En la red local, el usuario y la clave son los **del equipo** (no los de DMSS ni los de DoLynk). Después les ponés nombre y área.
5. En una central, para armar y desarmar desde Home Assistant, abrí **Configurar** en la entrada y cargá un código. Por DoLynk hace falta también la clave de la central. Sin código, el panel es de solo lectura.
6. Recargá la página (o cerrá y abrí la app) una vez en cada pantalla. Con la integración se instala el cartel **"¿Activar igual?"**, que aparece si la central rechaza un armado. No hay que crear ninguna automatización: ver el punto 9.1 del manual.

Qué hace cada equipo y cada conexión: ver `docs/MANUAL-ES.md`. In English: `docs/INSTALLATION.md`.

## Errores comunes
| Mensaje | Qué revisar |
|---|---|
| "DoLynk rechazó las credenciales" | AccessKey y SecretAccessKey copiados completos, sin espacios. Que el producto esté aprobado y tenga Open Application. |
| El equipo rechazó el usuario o la clave (red local) | Que sean los del equipo, no los de DMSS. Después de varios intentos fallidos el equipo bloquea el usuario unos minutos. |
| No se pudo conectar con el equipo (red local) | La IP y que Home Assistant llegue a la red del equipo. Las centrales, los porteros y los monitores usan el puerto 5000 (el 80 en centrales como la ARC3000H); las cámaras y los grabadores, el 37777 (el 80 en los grabadores viejos). El video usa el 554 y los switches, el 80. |
| "No se pudo conectar con DoLynk" | Internet de Home Assistant y la región elegida. |
| La integración no aparece en la lista | Que la carpeta esté en `custom_components/dahua_alarm/` y que se haya reiniciado HA. |

## Seguridad
- Las credenciales quedan en el almacenamiento local de Home Assistant.
- No compartas capturas con las claves visibles.
- Si una clave se expone, regenerala en la consola de DoLynk y volvé a cargarla en la integración.
