package main

import "golang.org/x/sys/windows"

type texts struct {
	name, install, installed, updated, remove, removed, connect, connected string
	badLink, expired, failed, notPaired, connecting, listening, noLink     string
	try, menuRemove, quit                                                  string
}

var t = pick()

func pick() texts {
	if language, _, _ := windows.NewLazySystemDLL("kernel32.dll").NewProc("GetUserDefaultUILanguage").Call(); language&0x3ff == 0x0a {
		return texts{
			name:       "Portero para Home Assistant",
			install:    "Este programa avisa cuando tocan el portero, aunque el navegador esté cerrado.\n\nSe instala solo para tu usuario, arranca con Windows y queda junto al reloj.\n\n¿Instalarlo?",
			installed:  "Listo, quedó instalado.\n\nAhora volvé a Home Assistant en esta PC y tocá Conectar.",
			updated:    "Listo, quedó actualizado y en escucha.",
			remove:     "¿Quitar el programa del portero de esta PC?",
			removed:    "Listo, se quitó. Esta PC ya no avisa con el navegador cerrado.",
			connect:    "¿Conectar esta PC con este Home Assistant?\n\n{url}\n\nAceptá solo si es el tuyo.",
			connected:  "Listo. Esta PC avisa cuando tocan el portero, aunque el navegador esté cerrado.\n\nPara probarlo: botón derecho en el ícono junto al reloj, Probar.",
			badLink:    "El enlace para conectar no es válido. Volvé a Home Assistant y tocá Conectar.",
			expired:    "El enlace para conectar ya venció. Volvé a Home Assistant y tocá Conectar otra vez.",
			failed:     "No se pudo completar.",
			notPaired:  "Sin conectar: en Home Assistant, tocá Conectar",
			connecting: "Conectando…",
			listening:  "En escucha",
			noLink:     "Sin conexión con Home Assistant, reintentando",
			try:        "Probar",
			menuRemove: "Quitar de esta PC",
			quit:       "Salir (vuelve con Windows)",
		}
	}
	return texts{
		name:       "Door phone for Home Assistant",
		install:    "This program alerts you when someone rings the door phone, even with the browser closed.\n\nIt installs for your user only, starts with Windows and stays next to the clock.\n\nInstall it?",
		installed:  "Done, it is installed.\n\nNow go back to Home Assistant on this PC and press Connect.",
		updated:    "Done, it is updated and listening.",
		remove:     "Remove the door phone program from this PC?",
		removed:    "Done, it was removed. This PC no longer alerts with the browser closed.",
		connect:    "Connect this PC to this Home Assistant?\n\n{url}\n\nAccept only if it is yours.",
		connected:  "Done. This PC alerts you when someone rings, even with the browser closed.\n\nTo test it: right-click the icon next to the clock, Test.",
		badLink:    "The connection link is not valid. Go back to Home Assistant and press Connect.",
		expired:    "The connection link has expired. Go back to Home Assistant and press Connect again.",
		failed:     "It could not be completed.",
		notPaired:  "Not connected: press Connect in Home Assistant",
		connecting: "Connecting…",
		listening:  "Listening",
		noLink:     "No connection to Home Assistant, retrying",
		try:        "Test",
		menuRemove: "Remove from this PC",
		quit:       "Exit (comes back with Windows)",
	}
}
