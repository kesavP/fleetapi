//go:build integration

package integration

import (
	"bufio"
	"bytes"
	"context"
	"encoding/json"
	"os"
	"sort"
	"strings"
	"testing"
	"time"

	"github.com/sojoner/kro-lab/platform-mvp/telemetry-ingest/model"
	"github.com/sojoner/kro-lab/platform-mvp/telemetry-ingest/store"
)

// The export SQL on a real ClickHouse, through its HTTP interface (CLICKHOUSE_HTTP_URL): what each dataset returns, that the range is
// half-open, that filters and label matchers are parameters (a value with quotes and backslashes is matched, not run), that one project
// never sees another's rows, and that the three formats come out.
func TestExportInClickHouse(t *testing.T) {
	httpURL := os.Getenv("CLICKHOUSE_HTTP_URL")
	if httpURL == "" {
		t.Skip("CLICKHOUSE_HTTP_URL is not set")
	}
	r := newRig(t)
	ctx := context.Background()
	ex := &store.Exporter{URL: httpURL, Database: r.db, User: env(t, "CLICKHOUSE_USER"), Password: os.Getenv("CLICKHOUSE_PASSWORD"), MaxExecution: time.Minute}
	t0 := time.Now().UTC().Truncate(time.Hour).Add(-3 * time.Hour)
	tricky := `it's a \ backslash' OR 1=1 --`

	lg := func(project string, at time.Time, service, sev, body string) model.LogRecord {
		return model.LogRecord{Project: project, Time: at, SeverityText: sev, SeverityNumber: 9, Service: service, Body: body,
			ResourceAttrs: map[string]string{"k8s.pod": "p1"}, LogAttrs: map[string]string{"log.source": "stdout"}}
	}
	if err := r.st.WriteLogs(ctx, []model.LogRecord{
		lg("us", t0, "/k8s/shop/checkout", "ERROR", "payment failed"),
		lg("us", t0.Add(time.Minute), "/k8s/shop/checkout", "INFO", tricky),
		lg("us", t0.Add(2*time.Minute), "/k8s/shop/checkout", "ERROR", "at the end: not in [t0, t0+2m)"),
		lg("us", t0.Add(30*time.Second), "/k8s/shop/cart", "INFO", "cart"),
		lg("eu", t0.Add(10*time.Second), "/k8s/shop/checkout", "ERROR", "eu's own"),
	}); err != nil {
		t.Fatal(err)
	}
	if err := r.st.WriteSpans(ctx, []model.Span{
		{Project: "us", Time: t0, TraceID: "t1", SpanID: "s1", Name: "POST /checkout", Kind: "SPAN_KIND_SERVER", Service: "/k8s/shop/checkout", DurationNs: 1_250_000_000, StatusCode: "ERROR"},
		{Project: "us", Time: t0.Add(time.Millisecond), TraceID: "t1", SpanID: "s2", ParentSpanID: "s1", Name: "POST /pay", Kind: "SPAN_KIND_CLIENT", Service: "/k8s/shop/checkout", DurationNs: 1_200_000_000, StatusCode: "ERROR"},
		{Project: "us", Time: t0.Add(time.Second), TraceID: "t2", SpanID: "s3", Name: "GET /cart", Kind: "SPAN_KIND_SERVER", Service: "/k8s/shop/cart", DurationNs: 5_000_000, StatusCode: "OK"},
	}); err != nil {
		t.Fatal(err)
	}
	series := []model.Series{
		{Project: "us", Name: "http_requests_total", Hash: 1, Labels: map[string]string{"job": "a", "ns": "shop"}, Seen: t0},
		{Project: "us", Name: "http_requests_total", Hash: 2, Labels: map[string]string{"job": "b", "path": tricky}, Seen: t0},
		{Project: "us", Name: "cpu", Hash: 3, Labels: map[string]string{"job": "a"}, Seen: t0},
		{Project: "eu", Name: "http_requests_total", Hash: 1, Labels: map[string]string{"job": "eu"}, Seen: t0},
	}
	if err := r.st.WriteSeries(ctx, series); err != nil {
		t.Fatal(err)
	}
	var samples []model.Sample
	for i := 0; i < 8; i++ { // every 15s for 2m: two steps of 60s with 4 samples each
		at := t0.Add(time.Duration(i) * 15 * time.Second)
		samples = append(samples,
			model.Sample{Project: "us", Name: "http_requests_total", Hash: 1, Time: at, Value: float64(i)},
			model.Sample{Project: "us", Name: "http_requests_total", Hash: 2, Time: at, Value: float64(10 * i)},
			model.Sample{Project: "us", Name: "cpu", Hash: 3, Time: at, Value: 0.5},
			model.Sample{Project: "eu", Name: "http_requests_total", Hash: 1, Time: at, Value: 99})
	}
	if err := r.st.WriteSamples(ctx, samples); err != nil {
		t.Fatal(err)
	}

	count := func(q store.ExportQuery) uint64 {
		t.Helper()
		n, err := ex.Count(ctx, q)
		if err != nil {
			t.Fatalf("count %+v: %v", q, err)
		}
		return n
	}
	ndjson := func(q store.ExportQuery) []map[string]any {
		t.Helper()
		var buf bytes.Buffer
		if _, err := ex.Stream(ctx, q, "ndjson", &buf); err != nil {
			t.Fatalf("stream %+v: %v", q, err)
		}
		var rows []map[string]any
		sc := bufio.NewScanner(&buf)
		sc.Buffer(make([]byte, 1<<20), 1<<20)
		for sc.Scan() {
			var m map[string]any
			if err := json.Unmarshal(sc.Bytes(), &m); err != nil {
				t.Fatalf("%v: %s", err, sc.Text())
			}
			rows = append(rows, m)
		}
		return rows
	}
	keysOf := func(m map[string]any) string {
		var ks []string
		for k := range m {
			ks = append(ks, k)
		}
		sort.Strings(ks)
		return strings.Join(ks, ",")
	}
	colsOf := func(dataset string) string {
		var ks []string
		for _, c := range store.ExportDatasets[dataset] {
			ks = append(ks, c.Name)
		}
		sort.Strings(ks)
		return strings.Join(ks, ",")
	}

	// logs
	logs := store.ExportQuery{Project: "us", Dataset: "logs", From: t0, To: t0.Add(2 * time.Minute)}
	if n := count(logs); n != 3 {
		t.Fatalf("logs in [t0, t0+2m): %d, want 3 (the one at t0+2m belongs to the next range)", n)
	}
	rows := ndjson(logs)
	if len(rows) != 3 || keysOf(rows[0]) != colsOf("logs") || rows[0]["body"] != "payment failed" || rows[0]["severity"] != "ERROR" {
		t.Fatalf("%v", rows)
	}
	if res, ok := rows[0]["resource"].(map[string]any); !ok || res["k8s.pod"] != "p1" {
		t.Fatalf("maps come out as objects: %v", rows[0])
	}
	if !strings.HasPrefix(rows[0]["time"].(string), t0.Format("2006-01-02T15:04:05")) {
		t.Fatalf("time as ISO 8601: %v", rows[0]["time"])
	}
	next := logs
	next.From, next.To = t0.Add(2*time.Minute), t0.Add(4*time.Minute)
	if n := count(next); n != 1 {
		t.Fatalf("the next range: %d", n)
	}
	logs.Service, logs.Severity = "/k8s/shop/checkout", "error"
	if n := count(logs); n != 1 {
		t.Fatalf("service and severity filters: %d", n)
	}
	logs.Severity, logs.Service = "", tricky
	if n := count(logs); n != 0 {
		t.Fatalf("a service with quotes is a value, not SQL: %d", n)
	}
	eu := store.ExportQuery{Project: "eu", Dataset: "logs", From: t0, To: t0.Add(time.Hour)}
	if rows := ndjson(eu); len(rows) != 1 || rows[0]["body"] != "eu's own" {
		t.Fatalf("eu sees only its own: %v", rows)
	}

	// spans
	spans := store.ExportQuery{Project: "us", Dataset: "spans", From: t0, To: t0.Add(time.Hour)}
	rows = ndjson(spans)
	if len(rows) != 3 || keysOf(rows[0]) != colsOf("spans") || rows[0]["duration_ns"] != 1.25e9 || rows[1]["parent_span_id"] != "s1" {
		t.Fatalf("%v", rows)
	}
	spans.Status, spans.RootOnly = "ERROR", true
	if n := count(spans); n != 1 {
		t.Fatalf("root error spans: %d", n)
	}

	// metrics
	m := store.ExportQuery{Project: "us", Dataset: "metrics", From: t0, To: t0.Add(2 * time.Minute), Metrics: []string{"http_requests_total"}}
	if n := count(m); n != 16 {
		t.Fatalf("raw samples of two series: %d", n)
	}
	rows = ndjson(m)
	if keysOf(rows[0]) != colsOf("metrics") || rows[0]["labels"].(map[string]any)["job"] != "a" || rows[0]["value"] != 0.0 {
		t.Fatalf("%v", rows[0])
	}
	m.Match = map[string]string{"path": tricky}
	if rows := ndjson(m); len(rows) != 8 || rows[7]["value"] != 70.0 {
		t.Fatalf("a matcher with quotes and a backslash matches the value: %d rows", len(rows))
	}
	m.Match, m.StepSec, m.Agg = map[string]string{"job": "a"}, 60, "avg"
	rows = ndjson(m)
	if len(rows) != 2 || rows[0]["value"] != 1.5 || rows[1]["value"] != 5.5 {
		t.Fatalf("avg per 60s step: %v", rows)
	}
	if rows[0]["time"] != t0.Format("2006-01-02T15:04:05.000Z") {
		t.Fatalf("a step's time is a DateTime64(3), like a raw sample's (Arrow: timestamp[ms]): %v", rows[0]["time"])
	}
	m.Agg = "last"
	if rows := ndjson(m); len(rows) != 2 || rows[0]["value"] != 3.0 || rows[1]["value"] != 7.0 {
		t.Fatalf("last per step: %v", rows)
	}
	m.Metrics, m.Match, m.StepSec, m.Agg = []string{"http_requests_total", "cpu"}, nil, 0, ""
	if n := count(m); n != 24 {
		t.Fatalf("two metrics: %d", n)
	}
	if n := count(store.ExportQuery{Project: "eu", Dataset: "metrics", From: t0, To: t0.Add(time.Hour), Metrics: []string{"http_requests_total"}}); n != 8 {
		t.Fatalf("eu's samples only: %d", n)
	}
	if _, err := ex.Count(ctx, store.ExportQuery{Project: "us", Dataset: "metrics", From: t0, To: t0.Add(time.Hour), Metrics: []string{"a'); DROP TABLE x; --"}}); err == nil {
		t.Fatal("a metric name that is not one is refused")
	}

	// formats
	for format, magic := range map[string][]byte{"arrow": {0xff, 0xff, 0xff, 0xff}, "parquet": []byte("PAR1")} {
		var buf bytes.Buffer
		if _, err := ex.Stream(ctx, store.ExportQuery{Project: "us", Dataset: "logs", From: t0, To: t0.Add(time.Hour)}, format, &buf); err != nil {
			t.Fatalf("%s: %v", format, err)
		}
		if !bytes.HasPrefix(buf.Bytes(), magic) {
			t.Fatalf("%s starts with %x", format, buf.Bytes()[:min(8, buf.Len())])
		}
	}
}
