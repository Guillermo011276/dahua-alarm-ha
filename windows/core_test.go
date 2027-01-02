package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"
)

func TestPairing(t *testing.T) {
	p, err := parsePairing("portero-ha://pair?url=https%3A%2F%2Fha.test%3A8123%2Fx&code=abc&browser=msedge")
	if err != nil || p != (pairing{"https://ha.test:8123", "abc", "msedge"}) {
		t.Fatal(p, err)
	}
	if p, err = parsePairing("portero-ha://pair/?url=http://192.0.2.1:8123&code=a&browser=calc.exe"); err != nil || p.Browser != "" {
		t.Fatal(p, err)
	}
	for _, bad := range []string{"", "http://pair?url=http://a&code=b", "portero-ha://pair?url=file:///c:/x&code=b",
		"portero-ha://pair?url=http://a", "portero-ha://otro?url=http://a&code=b", "portero-ha://pair?url=http://u:p@a&code=b",
		"portero-ha://pair?url=javascript:alert(1)&code=b"} {
		if _, err := parsePairing(bad); err == nil {
			t.Error("aceptó", bad)
		}
	}
}

func TestDecider(t *testing.T) {
	d := decider{}
	on := func(covered, sound bool, ids ...string) (string, bool) {
		s := state{Page: "/dahua_alarm/door.html?v=1", Sound: sound}
		for _, id := range ids {
			s.Calls = append(s.Calls, call{ID: id, Covered: covered})
		}
		return d.next("http://a", s)
	}
	check := func(open string, ring bool, wantOpen, wantRing bool) {
		t.Helper()
		if (open != "") != wantOpen || ring != wantRing {
			t.Fatal(open, ring)
		}
	}
	o, r := on(false, true, "1")
	check(o, r, true, true)
	if o != "http://a/dahua_alarm/door.html?v=1" {
		t.Fatal(o)
	}
	o, r = on(false, true, "1") // la misma llamada no abre otra ventana
	check(o, r, false, true)
	o, r = on(false, true)
	check(o, r, false, false)
	o, r = on(true, true, "2") // ya se ve en el navegador
	check(o, r, false, false)
	o, r = on(false, false, "2") // la minimizó mientras suena; sin sonido
	check(o, r, true, false)
	if open, _ := d.next("http://a", state{Page: "//otro.test/x", Calls: []call{{ID: "3"}}}); open != "" {
		t.Fatal("abrió otra dirección", open)
	}
}

func TestListen(t *testing.T) {
	tries := 0
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method == http.MethodPost {
			var in map[string]string
			_ = json.NewDecoder(r.Body).Decode(&in)
			if in["code"] != "bien" {
				w.WriteHeader(http.StatusGone)
				return
			}
			fmt.Fprint(w, `{"key":"k"}`)
			return
		}
		tries++
		if r.Header.Get("X-Door-Key") != "k" || tries == 3 {
			w.WriteHeader(http.StatusGone)
			return
		}
		fmt.Fprint(w, "\n{\"page\":\"/dahua_alarm/door.html\",\"sound\":true,\"calls\":[{\"id\":\"1\",\"name\":\"x\"}]}\n\n")
	}))
	defer server.Close()
	if _, err := pair(server.URL, "mal", "PC"); !errors.Is(err, errRevoked) {
		t.Fatal(err)
	}
	key, err := pair(server.URL, "bien", "PC")
	if err != nil || key != "k" {
		t.Fatal(key, err)
	}
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	var seen []int
	var links []bool
	err = listen(ctx, server.URL, key, func(ok bool) { links = append(links, ok) }, func(s state) { seen = append(seen, len(s.Calls)) })
	if !errors.Is(err, errRevoked) || fmt.Sprint(seen) != "[1 0 1 0 0]" || fmt.Sprint(links) != "[true false true false]" {
		t.Fatal(err, seen, links)
	}
}
