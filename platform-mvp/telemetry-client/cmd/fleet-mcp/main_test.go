package main

import (
	"bytes"
	"context"
	"io"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/modelcontextprotocol/go-sdk/mcp"

	"github.com/sojoner/kro-lab/platform-mvp/telemetry-client/internal/fakehub"
	"github.com/sojoner/kro-lab/platform-mvp/telemetry-client/internal/mcpserver"
)

// withHeaders adds headers to every request, as Foundry's MCP tool does with the headers it is given.
type withHeaders struct {
	h    map[string]string
	next http.RoundTripper
}

func (w withHeaders) RoundTrip(r *http.Request) (*http.Response, error) {
	r = r.Clone(r.Context())
	for k, v := range w.h {
		r.Header.Set(k, v)
	}
	return w.next.RoundTrip(r)
}

type httpRig struct {
	hub  *fakehub.Hub
	url  string
	logs *bytes.Buffer
}

func newHTTPRig(t *testing.T) *httpRig {
	t.Helper()
	hub := fakehub.New(t, "../..")
	var logs bytes.Buffer
	log := slog.New(slog.NewJSONHandler(&logs, nil))
	h, err := Handler(mcpserver.Config{Hub: hub.URL, Project: "us", Key: "must-be-dropped", Log: log}, log)
	if err != nil {
		t.Fatal(err)
	}
	srv := httptest.NewServer(h)
	t.Cleanup(srv.Close)
	return &httpRig{hub: hub, url: srv.URL, logs: &logs}
}

func (r *httpRig) session(t *testing.T, headers map[string]string) (*mcp.ClientSession, error) {
	t.Helper()
	tr := &mcp.StreamableClientTransport{Endpoint: r.url + "/mcp", MaxRetries: -1,
		HTTPClient: &http.Client{Transport: withHeaders{headers, http.DefaultTransport}}}
	cs, err := mcp.NewClient(&mcp.Implementation{Name: "foundry-like", Version: "0"}, nil).Connect(context.Background(), tr, nil)
	if err == nil {
		t.Cleanup(func() { cs.Close() })
	}
	return cs, err
}

func callText(t *testing.T, cs *mcp.ClientSession, name string, args map[string]any) (string, bool) {
	t.Helper()
	res, err := cs.CallTool(context.Background(), &mcp.CallToolParams{Name: name, Arguments: args})
	if err != nil {
		t.Fatalf("%s: %v", name, err)
	}
	var b strings.Builder
	for _, c := range res.Content {
		if tc, ok := c.(*mcp.TextContent); ok {
			b.WriteString(tc.Text)
		}
	}
	return b.String(), res.IsError
}

func TestHTTPPassesEachRequestsKeyToTheHub(t *testing.T) {
	r := newHTTPRig(t)
	cs, err := r.session(t, map[string]string{"X-API-Key": fakehub.Key})
	if err != nil {
		t.Fatal(err)
	}
	if text, isErr := callText(t, cs, "whoami", nil); isErr || !strings.Contains(text, `"read_key":"ok"`) {
		t.Fatalf("%v %s", isErr, text)
	}
	if got := r.hub.Keys[len(r.hub.Keys)-1]; got != fakehub.Key {
		t.Fatal("the hub must get the caller's key")
	}
	for _, k := range r.hub.Keys {
		if k == "must-be-dropped" {
			t.Fatal("over HTTP the configured key must never be used")
		}
	}

	bearer, err := r.session(t, map[string]string{"Authorization": "Bearer " + fakehub.Key})
	if err != nil {
		t.Fatal(err)
	}
	if text, isErr := callText(t, bearer, "search_logs", map[string]any{"since": "15m"}); isErr || !strings.Contains(text, "payment failed") {
		t.Fatalf("%v %s", isErr, text)
	}

	other, err := r.session(t, map[string]string{"X-API-Key": fakehub.Key, "X-Fleet-Project": "them"})
	if err != nil {
		t.Fatal(err)
	}
	if text, isErr := callText(t, other, "search_logs", nil); !isErr || text != "the hub answered 403: this key cannot read that project" {
		t.Fatalf("X-Fleet-Project picks the project, and the hub decides: %v %q", isErr, text)
	}
	if !strings.Contains(r.hub.Last().Path, "/projects/them/") {
		t.Fatal(r.hub.Last())
	}

	wrong, err := r.session(t, map[string]string{"X-API-Key": "guess"})
	if err != nil {
		t.Fatal(err)
	}
	if _, isErr := callText(t, wrong, "whoami", nil); !isErr {
		t.Fatal("a wrong key reads nothing")
	}

	if strings.Contains(r.logs.String(), fakehub.Key) || strings.Contains(r.logs.String(), "guess") {
		t.Fatalf("a key must never be logged:\n%s", r.logs)
	}
	if !strings.Contains(r.logs.String(), `"name":"whoami"`) {
		t.Fatalf("tool calls are logged:\n%s", r.logs)
	}
}

func post(t *testing.T, url string, headers map[string]string) (int, string) {
	t.Helper()
	req, _ := http.NewRequest("POST", url, strings.NewReader(`{"jsonrpc":"2.0","id":1,"method":"tools/list"}`))
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("Accept", "application/json, text/event-stream")
	for k, v := range headers {
		req.Header.Set(k, v)
	}
	res, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer res.Body.Close()
	b, _ := io.ReadAll(res.Body)
	return res.StatusCode, string(b)
}

func TestHTTPRefusesWithoutAKeyAndFromABrowser(t *testing.T) {
	r := newHTTPRig(t)
	if code, body := post(t, r.url+"/mcp", nil); code != 401 || !strings.Contains(body, "X-API-Key") {
		t.Fatalf("%d %s", code, body)
	}
	if _, err := r.session(t, nil); err == nil {
		t.Fatal("a client without a key cannot even list the tools")
	}
	if len(r.hub.Asks) != 0 {
		t.Fatal("nothing reaches the hub without a key")
	}
	if code, body := post(t, r.url+"/mcp", map[string]string{"X-API-Key": fakehub.Key}); code != 200 || !strings.Contains(body, "search_logs") {
		t.Fatalf("%d %s", code, body)
	}
	code, _ := post(t, r.url+"/mcp", map[string]string{"X-API-Key": fakehub.Key, "Origin": "https://evil.example", "Sec-Fetch-Site": "cross-site"})
	if code != 403 {
		t.Fatalf("a cross-site browser request is refused: %d", code)
	}
	res, err := http.Get(r.url + "/healthz")
	if err != nil || res.StatusCode != 200 {
		t.Fatal(err, res)
	}
}

func TestStdioConfiguration(t *testing.T) {
	env := map[string]string{}
	getenv := func(k string) string { return env[k] }
	log := slog.New(slog.DiscardHandler)
	if err := run(context.Background(), []string{"stdio"}, getenv, log, io.Discard); err == nil || !strings.Contains(err.Error(), "FLEET_HUB") {
		t.Fatal(err)
	}
	env["FLEET_HUB"], env["FLEET_PROJECT"] = "http://127.0.0.1:1", "us"
	if err := run(context.Background(), []string{"stdio"}, getenv, log, io.Discard); err == nil || !strings.Contains(err.Error(), "no read key") {
		t.Fatal(err)
	}
	env["FLEET_READ_KEY_FILE"] = filepath.Join(t.TempDir(), "missing")
	if err := run(context.Background(), []string{"stdio"}, getenv, log, io.Discard); err == nil || !strings.Contains(err.Error(), "cannot read the key file") {
		t.Fatal(err)
	}
	empty := filepath.Join(t.TempDir(), "empty")
	os.WriteFile(empty, []byte("\n"), 0o600)
	env["FLEET_READ_KEY_FILE"] = empty
	if err := run(context.Background(), []string{"stdio"}, getenv, log, io.Discard); err == nil || !strings.Contains(err.Error(), "is empty") {
		t.Fatal(err)
	}
	if err := run(context.Background(), []string{"sse"}, getenv, log, io.Discard); err == nil {
		t.Fatal("unknown mode")
	}
	var out bytes.Buffer
	if err := run(context.Background(), nil, getenv, log, &out); err != nil || !strings.Contains(out.String(), "fleet-mcp http") {
		t.Fatal(err)
	}
}
