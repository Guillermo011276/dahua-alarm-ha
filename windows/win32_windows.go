package main

import (
	"os"
	"path/filepath"
	"strings"
	"time"
	"unsafe"

	"golang.org/x/sys/windows"
)

const (
	mutexName = `Local\PorteroHA`
	quitName  = `Local\PorteroHA-salir`
	pageTitle = "Portero · Home Assistant" // el <title> de door.html
)

var (
	user32        = windows.NewLazySystemDLL("user32.dll")
	winmm         = windows.NewLazySystemDLL("winmm.dll")
	setWindowPos  = user32.NewProc("SetWindowPos")
	getWindowText = user32.NewProc("GetWindowTextW")
	playSound     = winmm.NewProc("PlaySoundW")
	ask           = true
)

func text(s string) *uint16 { p, _ := windows.UTF16PtrFromString(s); return p }

func box(message string, kind uint32) int32 {
	answer, _ := windows.MessageBox(0, text(message), text(t.name), kind|windows.MB_SETFOREGROUND|windows.MB_TOPMOST)
	return answer
}

func question(message string) bool {
	return !ask || box(message, windows.MB_YESNO|windows.MB_ICONQUESTION) == 6
}

func inform(message string) {
	if ask {
		box(message, windows.MB_OK|windows.MB_ICONINFORMATION)
	}
}

func warn(message string) {
	if ask {
		box(message, windows.MB_OK|windows.MB_ICONWARNING)
	} else {
		os.Stderr.WriteString(message + "\n")
		os.Exit(1)
	}
}

func fail(err error) { warn(t.failed + "\n\n" + err.Error()) }

func alreadyRunning() bool {
	handle, err := windows.OpenMutex(windows.SYNCHRONIZE, false, text(mutexName))
	if err == nil {
		_ = windows.CloseHandle(handle)
	}
	return err == nil
}

// waitQuit espera que otra copia pida cerrar esta (al actualizar o quitar).
func waitQuit() {
	event, err := windows.CreateEvent(nil, 1, 0, text(quitName))
	if event == 0 {
		_ = err
		select {}
	}
	_, _ = windows.WaitForSingleObject(event, windows.INFINITE)
}

func quitRunning() {
	event, err := windows.OpenEvent(windows.EVENT_MODIFY_STATE, false, text(quitName))
	if err != nil {
		return
	}
	_ = windows.SetEvent(event)
	_ = windows.CloseHandle(event)
	for i := 0; i < 40 && alreadyRunning(); i++ {
		time.Sleep(100 * time.Millisecond)
	}
}

// La clave queda cifrada con la cuenta de Windows: copiado a otra PC, el archivo no sirve.
func protect(data []byte) ([]byte, error) { return crypt(data, true) }

func unprotect(data []byte) ([]byte, error) { return crypt(data, false) }

func crypt(data []byte, hide bool) ([]byte, error) {
	if len(data) == 0 {
		return nil, windows.ERROR_INVALID_DATA
	}
	in := windows.DataBlob{Size: uint32(len(data)), Data: &data[0]}
	var out windows.DataBlob
	var err error
	if hide {
		err = windows.CryptProtectData(&in, nil, nil, 0, nil, windows.CRYPTPROTECT_UI_FORBIDDEN, &out)
	} else {
		err = windows.CryptUnprotectData(&in, nil, nil, 0, nil, windows.CRYPTPROTECT_UI_FORBIDDEN, &out)
	}
	if err != nil {
		return nil, err
	}
	defer func() { _, _ = windows.LocalFree(windows.Handle(unsafe.Pointer(out.Data))) }()
	return append([]byte(nil), unsafe.Slice(out.Data, out.Size)...), nil
}

var ringing bool

// ring hace sonar el timbre de Windows, sin parar, o lo calla.
func ring(on bool) {
	if on == ringing {
		return
	}
	ringing = on
	if !on {
		_, _, _ = playSound.Call(0, 0, 0)
		return
	}
	const async, loop, file, alias = 0x1, 0x8, 0x20000, 0x10000
	path := filepath.Join(os.Getenv("SystemRoot"), "Media", "Ring01.wav")
	if _, err := os.Stat(path); err == nil {
		_, _, _ = playSound.Call(uintptr(unsafe.Pointer(text(path))), 0, async|loop|file)
	} else {
		_, _, _ = playSound.Call(uintptr(unsafe.Pointer(text("SystemExclamation"))), 0, async|loop|alias)
	}
}

func openDefault(page string) {
	_ = windows.ShellExecute(0, text("open"), text(page), nil, nil, windows.SW_SHOWNORMAL)
}

// raise deja la ventana del portero por encima de las demás. Sin robar el teclado: un Enter de
// más, en lo que la persona estaba escribiendo, no atiende ni corta.
func raise() {
	for i := 0; i < 60; i++ {
		if window := findWindow(); window != 0 {
			const top, noSize, noMove, noActivate, show = ^uintptr(0), 0x1, 0x2, 0x10, 0x40
			_, _, _ = setWindowPos.Call(uintptr(window), top, 0, 0, 0, 0, noSize|noMove|noActivate|show)
			return
		}
		time.Sleep(250 * time.Millisecond)
	}
}

var found windows.HWND

var onWindow = windows.NewCallback(func(window windows.HWND, _ uintptr) uintptr {
	buffer := make([]uint16, 256)
	_, _, _ = getWindowText.Call(uintptr(window), uintptr(unsafe.Pointer(&buffer[0])), uintptr(len(buffer)))
	if windows.IsWindowVisible(window) && strings.HasPrefix(windows.UTF16ToString(buffer), pageTitle) {
		found = window
		return 0
	}
	return 1
})

func findWindow() windows.HWND {
	found = 0
	_ = windows.EnumWindows(onWindow, nil)
	return found
}
