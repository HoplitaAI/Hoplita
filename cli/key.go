package main

import (
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"strings"
)

type keyed struct {
	next http.RoundTripper
	base string
	file string
}

func sameServer(u *url.URL, base string) bool {
	b, err := url.Parse(base)
	if err != nil || u.Port() != b.Port() {
		return false
	}
	loop := func(h string) bool { return h == "127.0.0.1" || h == "localhost" || h == "::1" }
	return u.Hostname() == b.Hostname() || (loop(u.Hostname()) && loop(b.Hostname()))
}

func (k keyed) RoundTrip(r *http.Request) (*http.Response, error) {
	if sameServer(r.URL, k.base) {
		if raw, err := os.ReadFile(k.file); err == nil {
			r = r.Clone(r.Context())
			r.Header.Set("X-Hoplita-Key", strings.TrimSpace(string(raw)))
		}
	}
	return k.next.RoundTrip(r)
}

func useKey(cfg Config) {
	dir := os.Getenv("HOPLITA_HOME")
	if dir == "" {
		dir = filepath.Dir(configPath())
	}
	http.DefaultTransport = keyed{http.DefaultTransport, cfg.MCPURL, filepath.Join(dir, "server.key")}
}
