#!/bin/sh
# Instala la integración Dahua All-in-One en Home Assistant OS.
# Ejecutar desde el add-on "Terminal & SSH" (o cualquier shell con acceso a /config):
#   curl -fsSL https://raw.githubusercontent.com/Guillermo011276/dahua-alarm-ha/main/tools/instalar_en_ha.sh | sh
#
# No pide ni guarda credenciales. Las credenciales se cargan después, desde la
# interfaz de Home Assistant (Ajustes → Dispositivos y servicios).

set -e

REPO_TARBALL="https://github.com/Guillermo011276/dahua-alarm-ha/archive/refs/heads/main.tar.gz"
CONFIG_DIR="${CONFIG_DIR:-/config}"
DEST="$CONFIG_DIR/custom_components/dahua_alarm"
TMP_DIR="$(mktemp -d)"

echo "Descargando la integración..."
wget -qO "$TMP_DIR/repo.tar.gz" "$REPO_TARBALL"
tar -xzf "$TMP_DIR/repo.tar.gz" -C "$TMP_DIR"

SRC="$(find "$TMP_DIR" -type d -path '*/custom_components/dahua_alarm' | head -n 1)"
if [ -z "$SRC" ]; then
  echo "No se encontró custom_components/dahua_alarm en el repositorio." >&2
  exit 1
fi

echo "Copiando a $DEST ..."
mkdir -p "$CONFIG_DIR/custom_components"
rm -rf "$DEST"
cp -r "$SRC" "$DEST"
rm -rf "$TMP_DIR"

echo ""
echo "Listo. Próximos pasos:"
echo "  1. Reiniciá Home Assistant (Ajustes → Sistema → Reiniciar)."
echo "  2. Ajustes → Dispositivos y servicios → Agregar integración → Dahua All-in-One."
echo "  3. Elegí 'Buscar en la red' (recomendado) o 'Por dirección IP', con el usuario"
echo "     y la clave del equipo. Para la nube, 'Por DoLynk' (AccessKey, SecretAccessKey,"
echo "     Product ID y región)."
