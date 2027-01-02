//go:build smoke

package main

// Prueba completa en un Windows real (la corre GitHub): instalar, conectar, avisar y quitar,
// contra un Home Assistant de mentira. Necesita PORTERO_HA_EXE y Chrome.

import (
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"strings"
	"testing"
	"time"

	"golang.org/x/sys/windows/registry"
)

func TestSmoke(t *testing.T) {
	exe := os.Getenv("PORTERO_HA_EXE")
	lines := make(chan string, 10)
	events := make(chan string, 50)
	mux := http.NewServeMux()
	mux.HandleFunc("POST /api/dahua_alarm/door_pair", func(w http.ResponseWriter, r *http.Request) { fmt.Fprint(w, `{"key":"clave"}`) })
	mux.HandleFunc("GET /api/dahua_alarm/door_watch", func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("X-Door-Key") != "clave" {
			w.WriteHeader(http.StatusGone)
			return
		}
		fmt.Fprintln(w)
		w.(http.Flusher).Flush()
		events <- "escucha"
		for {
			select {
			case line := <-lines:
				fmt.Fprintln(w, line)
				w.(http.Flusher).Flush()
			case <-r.Context().Done():
				return
			}
		}
	})
	mux.HandleFunc("DELETE /api/dahua_alarm/door_watch", func(w http.ResponseWriter, r *http.Request) { events <- "quitado" })
	mux.HandleFunc("GET /dahua_alarm/door.html", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "text/html; charset=utf-8")
		fmt.Fprint(w, "<title>"+pageTitle+"</title>")
		events <- "ventana"
	})
	server := httptest.NewServer(mux)
	defer server.Close()
	call := func(path string, args ...string) {
		t.Helper()
		command := exec.Command(path, args...)
		command.Env = append(os.Environ(), "PORTERO_HA_PRUEBA=1")
		command.Stderr = os.Stderr
		if err := command.Run(); err != nil {
			t.Fatal(args, err)
		}
	}
	wait := func(want string) {
		t.Helper()
		for limit := time.After(40 * time.Second); ; {
			select {
			case got := <-events:
				if got == want {
					return
				}
			case <-limit:
				t.Fatal("no llegó: ", want)
			}
		}
	}
	value := func(path, name string) string {
		key, err := registry.OpenKey(registry.CURRENT_USER, path, registry.QUERY_VALUE)
		if err != nil {
			return ""
		}
		defer key.Close()
		text, _, _ := key.GetStringValue(name)
		return text
	}

	call(exe)
	if !strings.Contains(value(runKey, entry), "--escuchar") || !strings.Contains(value(classKey+`\shell\open\command`, ""), `"%1"`) {
		t.Fatal("registro incompleto")
	}
	call(installed(), scheme+"://pair?url="+server.URL+"&code=x&browser=chrome")
	wait("escucha")
	if data, _ := os.ReadFile(configFile()); len(data) == 0 || strings.Contains(string(data), "clave") {
		t.Fatal("la clave no quedó cifrada: ", string(data))
	}
	lines <- `{"page":"/dahua_alarm/door.html?v=1","sound":true,"calls":[{"id":"1","name":"Portero"}]}`
	wait("ventana")
	top := false
	for i := 0; i < 60 && !top; i++ {
		time.Sleep(250 * time.Millisecond)
		if window := findWindow(); window != 0 {
			style, _, _ := user32.NewProc("GetWindowLongPtrW").Call(uintptr(window), ^uintptr(19)) // GWL_EXSTYLE
			top = style&0x8 != 0                                                                   // WS_EX_TOPMOST
		}
	}
	if !top {
		t.Fatal("la ventana no quedó por encima")
	}
	lines <- `{"calls":[]}`
	call(exe) // actualizar: cierra el anterior y vuelve a escuchar sin conectar de nuevo
	wait("escucha")
	call(installed(), "--quitar")
	wait("quitado")
	if _, err := os.Stat(installed()); err == nil || value(runKey, entry) != "" || value(classKey, "URL Protocol") != "" || value(removeKey, "DisplayName") != "" || alreadyRunning() {
		t.Fatal("quedaron restos")
	}
}
