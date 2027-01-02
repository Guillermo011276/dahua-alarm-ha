// Portero para Home Assistant: queda en escucha en una PC con Windows y abre la ventana del
// portero cuando tocan, aunque el navegador esté cerrado.
//
// Copyright Guillermo Scarantino. Licencia Apache 2.0.
//
// Este archivo no depende de Windows: conexión, conexión inicial y qué hacer con cada aviso.
// El programa no tiene usuario ni contraseña de Home Assistant. Con su clave solo se entera de
// que están tocando; para ver, hablar o abrir se usa la sesión del navegador.
package main

import (
	"bufio"
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/url"
	"strings"
	"time"
)

const (
	scheme   = "portero-ha"
	pagePath = "/dahua_alarm/"
	silence  = 45 * time.Second // Home Assistant da señales cada 15 s: más que esto es que se cortó
)

// errRevoked: Home Assistant ya no reconoce esta PC (la quitaron del panel).
var errRevoked = errors.New("revoked")

type config struct {
	URL     string `json:"url"`
	Key     string `json:"key"` // cifrada con la cuenta de Windows
	Browser string `json:"browser"`
}

type call struct {
	ID      string `json:"id"`
	Name    string `json:"name"`
	Covered bool   `json:"covered"` // ya se ve en una página abierta
}

type state struct {
	Page  string `json:"page"`
	Sound bool   `json:"sound"`
	Calls []call `json:"calls"`
}

type pairing struct{ URL, Code, Browser string }

// parsePairing lee el enlace del botón Conectar. Puede venir de cualquier página: se controla todo
// y después la persona confirma la dirección.
func parsePairing(link string) (pairing, error) {
	bad := errors.New("invalid link")
	u, err := url.Parse(link)
	if err != nil || u.Scheme != scheme || u.Host != "pair" {
		return pairing{}, bad
	}
	q := u.Query()
	base, err := url.Parse(q.Get("url"))
	if err != nil || (base.Scheme != "http" && base.Scheme != "https") || base.Host == "" || base.User != nil {
		return pairing{}, bad
	}
	p := pairing{URL: base.Scheme + "://" + base.Host, Code: q.Get("code"), Browser: q.Get("browser")}
	if p.Code == "" || len(p.Code) > 200 {
		return pairing{}, bad
	}
	if p.Browser != "chrome" && p.Browser != "msedge" && p.Browser != "firefox" {
		p.Browser = ""
	}
	return p, nil
}

// client no sigue redirecciones: la clave no se manda a otro lado.
func client(timeout time.Duration) *http.Client {
	return &http.Client{
		Timeout:       timeout,
		CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
		Transport: &http.Transport{
			Proxy:                 http.ProxyFromEnvironment,
			DialContext:           (&net.Dialer{Timeout: 10 * time.Second, KeepAlive: 15 * time.Second}).DialContext,
			TLSHandshakeTimeout:   10 * time.Second,
			ResponseHeaderTimeout: 20 * time.Second,
		},
	}
}

// pair cambia el código de un solo uso por la clave de esta PC.
func pair(base, code, pc string) (string, error) {
	body, _ := json.Marshal(map[string]string{"code": code, "pc": pc})
	reply, err := client(20*time.Second).Post(base+"/api/dahua_alarm/door_pair", "application/json", bytes.NewReader(body))
	if err != nil {
		return "", err
	}
	defer reply.Body.Close()
	if reply.StatusCode == http.StatusGone {
		return "", errRevoked
	}
	var out struct{ Key string }
	if reply.StatusCode != http.StatusOK {
		return "", fmt.Errorf("HTTP %d", reply.StatusCode)
	}
	if err := json.NewDecoder(io.LimitReader(reply.Body, 4096)).Decode(&out); err != nil || out.Key == "" {
		return "", errors.New("unexpected reply")
	}
	return out.Key, nil
}

// unpair avisa que el programa se quitó de esta PC.
func unpair(base, key string) {
	request, err := http.NewRequest(http.MethodDelete, base+"/api/dahua_alarm/door_watch", nil)
	if err != nil {
		return
	}
	request.Header.Set("X-Door-Key", key)
	if reply, err := client(8 * time.Second).Do(request); err == nil {
		reply.Body.Close()
	}
}

// watch queda en escucha hasta que se corta la conexión.
func watch(ctx context.Context, base, key string, connected func(), got func(state)) error {
	ctx, cancel := context.WithCancel(ctx)
	defer cancel()
	request, err := http.NewRequestWithContext(ctx, http.MethodGet, base+"/api/dahua_alarm/door_watch", nil)
	if err != nil {
		return err
	}
	request.Header.Set("X-Door-Key", key)
	reply, err := client(0).Do(request)
	if err != nil {
		return err
	}
	defer reply.Body.Close()
	if reply.StatusCode == http.StatusGone {
		return errRevoked
	}
	if reply.StatusCode != http.StatusOK {
		return fmt.Errorf("HTTP %d", reply.StatusCode)
	}
	alarm := time.AfterFunc(silence, cancel)
	defer alarm.Stop()
	connected()
	lines := bufio.NewScanner(reply.Body)
	lines.Buffer(make([]byte, 4096), 1<<20)
	for lines.Scan() {
		alarm.Reset(silence)
		if len(bytes.TrimSpace(lines.Bytes())) == 0 {
			continue
		}
		var now state
		if err := json.Unmarshal(lines.Bytes(), &now); err != nil {
			return err
		}
		got(now)
	}
	if err := lines.Err(); err != nil {
		return err
	}
	return io.EOF
}

// listen mantiene la escucha: si se corta, insiste cada vez más espaciado, hasta 30 segundos.
func listen(ctx context.Context, base, key string, status func(connected bool), got func(state)) error {
	wait := time.Second
	for {
		err := watch(ctx, base, key, func() { wait = time.Second; status(true) }, got)
		if ctx.Err() != nil {
			return ctx.Err()
		}
		got(state{}) // sin conexión no se sabe si siguen tocando: se calla
		if errors.Is(err, errRevoked) {
			return err
		}
		status(false)
		select {
		case <-ctx.Done():
			return ctx.Err()
		case <-time.After(wait):
		}
		wait = min(wait*2, 30*time.Second)
	}
}

// decider recuerda para qué llamadas ya se abrió la ventana.
type decider struct{ opened map[string]bool }

// next dice qué página abrir (vacía: ninguna) y si tiene que sonar.
func (d *decider) next(base string, now state) (open string, ring bool) {
	still := map[string]bool{}
	for _, c := range now.Calls {
		still[c.ID] = d.opened[c.ID]
		if c.Covered {
			continue
		}
		ring = ring || now.Sound
		if !still[c.ID] && strings.HasPrefix(now.Page, pagePath) {
			still[c.ID] = true
			open = base + now.Page
		}
	}
	d.opened = still
	return open, ring
}
