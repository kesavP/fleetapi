package server

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/sojoner/kro-lab/platform-mvp/telemetry-ingest/incident"
	"github.com/sojoner/kro-lab/platform-mvp/telemetry-ingest/store"
)

const usExport = "us-export-key-000001"

type exportKeys map[string]string

func (k exportKeys) ExportProject(key string) (string, bool) { p, ok := k[key]; return p, ok }

type fakeExportStore struct {
	mu      sync.Mutex
	rows    uint64
	body    string
	err     error
	last    store.ExportQuery
	format  string
	block   chan struct{} // when set, Stream waits on it
	started chan struct{}
}

func (f *fakeExportStore) Count(_ context.Context, q store.ExportQuery) (uint64, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.last = q
	return f.rows, f.err
}

func (f *fakeExportStore) Stream(_ context.Context, q store.ExportQuery, format string, w io.Writer) (int64, error) {
	f.mu.Lock()
	f.last, f.format = q, format
	block, started := f.block, f.started
	f.mu.Unlock()
	if started != nil {
		started <- struct{}{}
	}
	if block != nil {
		<-block
	}
	n, err := io.WriteString(w, f.body)
	return int64(n), err
}

type fakeIncidents struct{ from, to time.Time }

func (f *fakeIncidents) Between(_ context.Context, _ string, from, to time.Time) ([]incident.Incident, error) {
	f.from, f.to = from, to
	return []incident.Incident{{ID: "inc-1", App: "/k8s/shop/checkout", Severity: "critical", StartedAt: from.Add(time.Minute)}}, nil
}

func exportServer(t *testing.T, st *fakeExportStore) (string, *fakeIncidents) {
	t.Helper()
	inc := &fakeIncidents{}
	mux := http.NewServeMux()
	(&Export{Projects: exportKeys{usExport: "us"}, Store: st, Incidents: inc, Log: quiet, MaxRange: 24 * time.Hour, MaxRows: 1000,
		Concurrency: 1}).Register(mux)
	srv := httptest.NewServer(mux)
	t.Cleanup(srv.Close)
	return srv.URL + "/api/v1/projects/", inc
}

func getResp(t *testing.T, url, key string) *http.Response {
	t.Helper()
	req, _ := http.NewRequest(http.MethodGet, url, nil)
	if key != "" {
		req.Header.Set("X-API-Key", key)
	}
	res, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	return res
}

func TestExportNeedsAnExportKeyForItsProject(t *testing.T) {
	base, _ := exportServer(t, &fakeExportStore{rows: 1, body: "x"})
	for _, c := range []struct {
		path, key string
		code      int
	}{
		{"us/export/logs?from=2026-11-24T00:00:00Z&to=2026-11-24T01:00:00Z", "", 401},
		{"us/export/logs?from=2026-11-24T00:00:00Z&to=2026-11-24T01:00:00Z", usRead, 403},
		{"eu/export/logs?from=2026-11-24T00:00:00Z&to=2026-11-24T01:00:00Z", usExport, 403},
		{"us/export", usRead, 403},
		{"us/export/logs?from=2026-11-24T00:00:00Z&to=2026-11-24T01:00:00Z", usExport, 200},
	} {
		res := getResp(t, base+c.path, c.key)
		res.Body.Close()
		if res.StatusCode != c.code {
			t.Errorf("%s with %q: %d, want %d", c.path, c.key, res.StatusCode, c.code)
		}
	}
}

func TestExportStreamsWithItsRowCountAndRange(t *testing.T) {
	st := &fakeExportStore{rows: 3, body: "ARROWBYTES"}
	base, _ := exportServer(t, st)
	res := getResp(t, base+"us/export/spans?from=2026-11-24T00:00:00Z&to=2026-11-24T06:00:00Z&service=/k8s/shop/checkout&status=ERROR&root=true", usExport)
	b, _ := io.ReadAll(res.Body)
	res.Body.Close()
	if res.StatusCode != 200 || string(b) != "ARROWBYTES" {
		t.Fatalf("%d %s", res.StatusCode, b)
	}
	if res.Header.Get("Content-Type") != "application/vnd.apache.arrow.stream" || res.Header.Get("X-Fleet-Rows") != "3" ||
		res.Header.Get("X-Fleet-Range") != "2026-11-24T00:00:00Z/2026-11-24T06:00:00Z" {
		t.Fatalf("headers %v", res.Header)
	}
	q := st.last
	if q.Project != "us" || q.Dataset != "spans" || q.Service != "/k8s/shop/checkout" || q.Status != "ERROR" || !q.RootOnly || st.format != "arrow" {
		t.Fatalf("%+v %s", q, st.format)
	}
	res = getResp(t, base+"us/export/logs?from=1700000000&to=1700003600&format=parquet&severity=error", usExport)
	res.Body.Close()
	if res.Header.Get("Content-Type") != "application/vnd.apache.parquet" || st.last.Severity != "error" || !strings.Contains(res.Header.Get("Content-Disposition"), "us-logs-20231114T221320Z.parquet") {
		t.Fatalf("%v %+v", res.Header, st.last)
	}
}

func TestExportRefusesWhatIsTooBigOrWrong(t *testing.T) {
	st := &fakeExportStore{rows: 5000}
	base, _ := exportServer(t, st)
	res := getResp(t, base+"us/export/logs?from=2026-11-24T00:00:00Z&to=2026-11-24T01:00:00Z", usExport)
	var body map[string]any
	json.NewDecoder(res.Body).Decode(&body)
	res.Body.Close()
	if res.StatusCode != 413 || body["rows"] != 5000.0 || !strings.Contains(body["error"].(string), "split the range") {
		t.Fatalf("%d %v", res.StatusCode, body)
	}
	res = getResp(t, base+"us/export/logs?from=2026-11-24T00:00:00Z&to=2026-11-24T01:00:00Z&count_only=true", usExport)
	json.NewDecoder(res.Body).Decode(&body)
	res.Body.Close()
	if res.StatusCode != 200 || body["data"].(map[string]any)["rows"] != 5000.0 {
		t.Fatalf("count_only answers whatever the size: %d %v", res.StatusCode, body)
	}
	for path, want := range map[string]string{
		"us/export/logs": "from is required",
		"us/export/logs?from=2026-11-24T00:00:00Z&to=2026-11-26T00:00:00Z":                                "longer than 24h0m0s",
		"us/export/logs?from=2026-11-24T02:00:00Z&to=2026-11-24T01:00:00Z":                                "from must be before to",
		"us/export/logs?from=2026-11-24T00:00:00Z&to=2026-11-24T01:00:00Z&format=csv":                     "format must be arrow, parquet or ndjson",
		"us/export/spans?from=2026-11-24T00:00:00Z&to=2026-11-24T01:00:00Z&status=failed":                 "status must be ok, error or unset",
		"us/export/metrics?from=2026-11-24T00:00:00Z&to=2026-11-24T01:00:00Z":                             "metric is required",
		"us/export/metrics?from=2026-11-24T00:00:00Z&to=2026-11-24T01:00:00Z&metric=a&agg=max":            "agg needs step",
		"us/export/metrics?from=2026-11-24T00:00:00Z&to=2026-11-24T01:00:00Z&metric=a&step=60&agg=median": "agg must be avg, min, max or last",
		"us/export/metrics?from=2026-11-24T00:00:00Z&to=2026-11-24T01:00:00Z&metric=a&match=nolabel":      "label=value",
		"us/export/metrics?from=2026-11-24T00:00:00Z&to=2026-11-24T01:00:00Z&metric=a&step=999999":        "step must be",
	} {
		res := getResp(t, base+path, usExport)
		b, _ := io.ReadAll(res.Body)
		res.Body.Close()
		if res.StatusCode != 400 || !strings.Contains(string(b), want) {
			t.Errorf("%s: %d %s, want 400 %q", path, res.StatusCode, b, want)
		}
	}
	res = getResp(t, base+"us/export/profiles?from=2026-11-24T00:00:00Z&to=2026-11-24T01:00:00Z", usExport)
	res.Body.Close()
	if res.StatusCode != 404 {
		t.Fatal(res.StatusCode)
	}
	st.err = errors.New("clickhouse answered 500: secret details")
	res = getResp(t, base+"us/export/logs?from=2026-11-24T00:00:00Z&to=2026-11-24T01:00:00Z", usExport)
	b, _ := io.ReadAll(res.Body)
	res.Body.Close()
	if res.StatusCode != 502 || strings.Contains(string(b), "secret") {
		t.Fatalf("the store's error is not shown: %d %s", res.StatusCode, b)
	}
}

func TestExportMetricsParameters(t *testing.T) {
	st := &fakeExportStore{rows: 1}
	base, _ := exportServer(t, st)
	res := getResp(t, base+"us/export/metrics?from=2026-11-24T00:00:00Z&to=2026-11-24T01:00:00Z&metric=a_total,b&metric=c&match=job=x&match.ns=shop&step=60&agg=last&format=ndjson", usExport)
	res.Body.Close()
	q := st.last
	if res.StatusCode != 200 || strings.Join(q.Metrics, ",") != "a_total,b,c" || q.Match["job"] != "x" || q.Match["ns"] != "shop" || q.StepSec != 60 || q.Agg != "last" {
		t.Fatalf("%d %+v", res.StatusCode, q)
	}
}

func TestExportOneProjectRunsAtMostConcurrencyExports(t *testing.T) {
	st := &fakeExportStore{rows: 1, body: "x", block: make(chan struct{}), started: make(chan struct{}, 1)}
	base, _ := exportServer(t, st)
	done := make(chan int)
	go func() {
		res := getResp(t, base+"us/export/logs?from=2026-11-24T00:00:00Z&to=2026-11-24T01:00:00Z", usExport)
		io.Copy(io.Discard, res.Body)
		res.Body.Close()
		done <- res.StatusCode
	}()
	<-st.started
	res := getResp(t, base+"us/export/logs?from=2026-11-24T00:00:00Z&to=2026-11-24T01:00:00Z", usExport)
	res.Body.Close()
	if res.StatusCode != 429 || res.Header.Get("Retry-After") == "" {
		t.Fatalf("a second export while one runs: %d", res.StatusCode)
	}
	close(st.block)
	if code := <-done; code != 200 {
		t.Fatal(code)
	}
	st.mu.Lock()
	st.block, st.started = nil, nil
	st.mu.Unlock()
	res = getResp(t, base+"us/export/logs?from=2026-11-24T00:00:00Z&to=2026-11-24T01:00:00Z", usExport)
	res.Body.Close()
	if res.StatusCode != 200 {
		t.Fatalf("the slot is given back: %d", res.StatusCode)
	}
}

func TestExportDescribeAndIncidents(t *testing.T) {
	base, inc := exportServer(t, &fakeExportStore{})
	res := getResp(t, base+"us/export", usExport)
	var d struct {
		Data struct {
			Datasets map[string]struct {
				Columns []store.ExportColumn `json:"columns"`
			} `json:"datasets"`
			MaxRows  uint64 `json:"max_rows"`
			MaxRange int64  `json:"max_range_seconds"`
		} `json:"data"`
	}
	json.NewDecoder(res.Body).Decode(&d)
	res.Body.Close()
	if len(d.Data.Datasets) != 4 || d.Data.Datasets["logs"].Columns[0].Name != "time" || d.Data.MaxRows != 1000 || d.Data.MaxRange != 86400 {
		t.Fatalf("%+v", d)
	}
	res = getResp(t, base+"us/export/incidents?from=2026-11-01T00:00:00Z&to=2026-11-24T00:00:00Z", usExport)
	b, _ := io.ReadAll(res.Body)
	res.Body.Close()
	if res.StatusCode != 200 || !strings.Contains(string(b), `"app":"/k8s/shop/checkout"`) || !inc.from.Equal(time.Date(2026, 11, 1, 0, 0, 0, 0, time.UTC)) {
		t.Fatalf("%d %s", res.StatusCode, b)
	}
}
