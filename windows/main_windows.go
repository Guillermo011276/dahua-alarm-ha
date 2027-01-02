package main

import (
	"context"
	_ "embed"
	"encoding/base64"
	"encoding/json"
	"errors"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"sync"
	"time"

	"fyne.io/systray"
	"golang.org/x/sys/windows"
	"golang.org/x/sys/windows/registry"
)

//go:embed winres/icon.ico
var icon []byte

const (
	exeName   = "PorteroHA.exe"
	runKey    = `Software\Microsoft\Windows\CurrentVersion\Run`
	classKey  = `Software\Classes\` + scheme
	removeKey = `Software\Microsoft\Windows\CurrentVersion\Uninstall\PorteroHA`
	entry     = "PorteroHA"
)

// version la pone la compilación (-ldflags "-X main.version=...").
var version = "0"

func folder() string     { return filepath.Join(os.Getenv("LOCALAPPDATA"), entry) }
func installed() string  { return filepath.Join(folder(), exeName) }
func configFile() string { return filepath.Join(folder(), "config.json") }

func main() {
	// Solo por variable de entorno: un enlace de una página no puede saltearse las preguntas.
	ask = os.Getenv("PORTERO_HA_PRUEBA") == ""
	first := ""
	if len(os.Args) > 1 {
		first = os.Args[1]
	}
	self, _ := os.Executable()
	switch {
	case strings.HasPrefix(first, scheme+":"):
		connect(first)
	case first == "--quitar":
		remove()
	case first == "--escuchar" || strings.EqualFold(self, installed()):
		run()
	default:
		install(self)
	}
}

// install copia el programa a la carpeta del usuario. No pide permisos de administrador.
func install(self string) {
	if !question(t.install) {
		return
	}
	quitRunning()
	if err := os.MkdirAll(folder(), 0o700); err != nil {
		fail(err)
		return
	}
	data, err := os.ReadFile(self)
	for i := 0; err == nil && i < 20; i++ { // el anterior puede tardar en cerrarse
		if err = os.WriteFile(installed(), data, 0o700); err == nil {
			break
		}
		if i < 19 {
			err = nil
		}
		time.Sleep(250 * time.Millisecond)
	}
	if err == nil {
		err = register()
	}
	if err != nil {
		fail(err)
		return
	}
	if err := exec.Command(installed(), "--escuchar").Start(); err != nil {
		fail(err)
		return
	}
	if _, _, err := load(); err != nil {
		inform(t.installed)
	} else {
		inform(t.updated)
	}
}

func register() error {
	exe := `"` + installed() + `"`
	for _, item := range []struct{ key, name, value string }{
		{runKey, entry, exe + " --escuchar"},
		{classKey, "", "URL:" + t.name},
		{classKey, "URL Protocol", ""},
		{classKey + `\DefaultIcon`, "", exe},
		{classKey + `\shell\open\command`, "", exe + ` "%1"`},
		{removeKey, "DisplayName", t.name},
		{removeKey, "DisplayVersion", version},
		{removeKey, "DisplayIcon", installed()},
		{removeKey, "Publisher", "Guillermo Scarantino"},
		{removeKey, "URLInfoAbout", "https://github.com/Guillermo011276/dahua-alarm-ha"},
		{removeKey, "UninstallString", exe + " --quitar"},
	} {
		key, _, err := registry.CreateKey(registry.CURRENT_USER, item.key, registry.SET_VALUE)
		if err != nil {
			return err
		}
		err = key.SetStringValue(item.name, item.value)
		key.Close()
		if err != nil {
			return err
		}
	}
	return nil
}

func remove() {
	if !question(t.remove) {
		return
	}
	quitRunning()
	if saved, key, err := load(); err == nil {
		unpair(saved.URL, key)
	}
	if key, err := registry.OpenKey(registry.CURRENT_USER, runKey, registry.SET_VALUE); err == nil {
		_ = key.DeleteValue(entry)
		key.Close()
	}
	for _, key := range []string{classKey + `\shell\open\command`, classKey + `\shell\open`, classKey + `\shell`,
		classKey + `\DefaultIcon`, classKey, removeKey} {
		_ = registry.DeleteKey(registry.CURRENT_USER, key)
	}
	_ = os.Remove(configFile())
	// Windows no deja borrar un programa en uso, pero sí moverlo: queda en los temporales.
	if os.Remove(installed()) != nil {
		_ = os.Rename(installed(), filepath.Join(os.TempDir(), entry+"-"+time.Now().Format("20060102150405")+".old"))
	}
	_ = os.Remove(folder())
	inform(t.removed)
}

// connect atiende el botón Conectar de Home Assistant.
func connect(link string) {
	p, err := parsePairing(link)
	if err != nil {
		warn(t.badLink)
		return
	}
	if !question(strings.ReplaceAll(t.connect, "{url}", p.URL)) {
		return
	}
	pc, _ := os.Hostname()
	key, err := pair(p.URL, p.Code, pc)
	if errors.Is(err, errRevoked) {
		warn(t.expired)
		return
	}
	if err == nil {
		if old, oldKey, e := load(); e == nil && old.URL != p.URL {
			unpair(old.URL, oldKey)
		}
		err = save(config{URL: p.URL, Browser: p.Browser}, key)
	}
	if err != nil {
		fail(err)
		return
	}
	if !alreadyRunning() {
		_ = exec.Command(installed(), "--escuchar").Start()
	}
	inform(t.connected)
}

func save(c config, key string) error {
	hidden, err := protect([]byte(key))
	if err != nil {
		return err
	}
	c.Key = base64.StdEncoding.EncodeToString(hidden)
	data, err := json.Marshal(c)
	if err != nil {
		return err
	}
	if err := os.MkdirAll(folder(), 0o700); err != nil {
		return err
	}
	temporary := configFile() + ".new"
	if err := os.WriteFile(temporary, data, 0o600); err != nil {
		return err
	}
	return os.Rename(temporary, configFile())
}

func load() (config, string, error) {
	var c config
	data, err := os.ReadFile(configFile())
	if err != nil {
		return c, "", err
	}
	if err := json.Unmarshal(data, &c); err != nil {
		return c, "", err
	}
	hidden, err := base64.StdEncoding.DecodeString(c.Key)
	if err != nil {
		return c, "", err
	}
	key, err := unprotect(hidden)
	return c, string(key), err
}

// run queda en la bandeja del sistema, en escucha.
func run() {
	name, _ := windows.UTF16PtrFromString(mutexName)
	if _, err := windows.CreateMutex(nil, false, name); errors.Is(err, windows.ERROR_ALREADY_EXISTS) {
		return
	}
	ctx, cancel := context.WithCancel(context.Background())
	go func() {
		waitQuit()
		systray.Quit()
	}()
	systray.Run(func() { tray(ctx) }, func() {
		cancel()
		ring(false)
	})
}

func tray(ctx context.Context) {
	systray.SetIcon(icon)
	status := systray.AddMenuItem("", "")
	status.Disable()
	systray.AddSeparator()
	try := systray.AddMenuItem(t.try, "")
	drop := systray.AddMenuItem(t.menuRemove, "")
	quit := systray.AddMenuItem(t.quit, "")
	show := func(text string) {
		status.SetTitle(text)
		systray.SetTooltip(t.name + "\n" + text)
	}
	go func() {
		for {
			select {
			case <-try.ClickedCh:
				go test()
			case <-drop.ClickedCh:
				_ = exec.Command(installed(), "--quitar").Start()
			case <-quit.ClickedCh:
				systray.Quit()
			}
		}
	}()
	go follow(ctx, show)
}

// follow escucha con lo guardado y vuelve a empezar cuando cambia (al conectar otra vez).
func follow(ctx context.Context, show func(string)) {
	for ctx.Err() == nil {
		before := stamp()
		saved, key, err := load()
		if err != nil {
			show(t.notPaired)
			for ctx.Err() == nil && stamp() == before {
				time.Sleep(time.Second)
			}
			continue
		}
		turn, stop := context.WithCancel(ctx)
		go func() {
			for turn.Err() == nil && stamp() == before {
				time.Sleep(time.Second)
			}
			stop()
		}()
		show(t.connecting)
		d := decider{}
		err = listen(turn, saved.URL, key, func(ok bool) {
			if ok {
				show(t.listening)
			} else {
				show(t.noLink)
			}
		}, func(now state) {
			page, sound := d.next(saved.URL, now)
			ring(sound)
			if page != "" {
				open(saved.Browser, page)
			}
		})
		stop()
		ring(false)
		if errors.Is(err, errRevoked) {
			_ = os.Remove(configFile())
		}
	}
}

func stamp() string {
	info, err := os.Stat(configFile())
	if err != nil {
		return ""
	}
	return info.ModTime().String()
}

var trying sync.Mutex

func test() {
	saved, _, err := load()
	if err != nil {
		warn(t.notPaired)
		return
	}
	if !trying.TryLock() {
		return
	}
	defer trying.Unlock()
	open(saved.Browser, saved.URL+pagePath+"door.html?test=1&v="+version)
	ring(true)
	time.Sleep(4 * time.Second)
	ring(false)
}

// open abre la página en una ventana propia del navegador donde está la sesión de la persona.
func open(browser, page string) {
	defer func() { go raise() }()
	for _, name := range []string{browser, "chrome", "msedge"} {
		if name == "" || name == "firefox" {
			continue
		}
		if path := findBrowser(name); path != "" && (browser == name || browser == "") {
			if exec.Command(path, "--app="+page, "--window-size=520,640").Start() == nil {
				return
			}
		}
	}
	openDefault(page)
}

func findBrowser(name string) string {
	for _, root := range []registry.Key{registry.CURRENT_USER, registry.LOCAL_MACHINE} {
		key, err := registry.OpenKey(root, `Software\Microsoft\Windows\CurrentVersion\App Paths\`+name+".exe", registry.QUERY_VALUE)
		if err != nil {
			continue
		}
		path, _, err := key.GetStringValue("")
		key.Close()
		path = strings.Trim(path, `"`)
		if _, e := os.Stat(path); err == nil && e == nil {
			return path
		}
	}
	return ""
}
