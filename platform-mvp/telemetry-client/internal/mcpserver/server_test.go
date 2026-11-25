package mcpserver

import (
	"context"
	"encoding/json"
	"strings"
	"testing"

	"github.com/modelcontextprotocol/go-sdk/mcp"

	"github.com/sojoner/kro-lab/platform-mvp/telemetry-client/internal/fakehub"
)

type rig struct {
	hub *fakehub.Hub
	cs  *mcp.ClientSession
}

func newRig(t *testing.T, key string) *rig {
	t.Helper()
	hub := fakehub.New(t, "../..")
	s, err := New(Config{Hub: hub.URL, Project: "us", Key: key})
	if err != nil {
		t.Fatal(err)
	}
	st, ct := mcp.NewInMemoryTransports()
	ctx := context.Background()
	ss, err := s.Connect(ctx, st, nil)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { ss.Close() })
	cs, err := mcp.NewClient(&mcp.Implementation{Name: "test", Version: "0"}, nil).Connect(ctx, ct, nil)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { cs.Close() })
	return &rig{hub: hub, cs: cs}
}

// call returns the tool's structured answer, or its error text.
func (r *rig) call(t *testing.T, name string, args map[string]any) (out map[string]any, errText string) {
	t.Helper()
	res, err := r.cs.CallTool(context.Background(), &mcp.CallToolParams{Name: name, Arguments: args})
	if err != nil {
		t.Fatalf("%s: protocol error %v", name, err)
	}
	text := ""
	for _, c := range res.Content {
		if tc, ok := c.(*mcp.TextContent); ok {
			text += tc.Text
		}
	}
	if res.IsError {
		return nil, text
	}
	b, _ := json.Marshal(res.StructuredContent)
	if err := json.Unmarshal(b, &out); err != nil {
		t.Fatalf("%s: %v: %s", name, err, b)
	}
	return out, ""
}

func TestTheToolsAreTheReadAPIAndAllReadOnly(t *testing.T) {
	r := newRig(t, fakehub.Key)
	res, err := r.cs.ListTools(context.Background(), nil)
	if err != nil {
		t.Fatal(err)
	}
	var names []string
	for _, tool := range res.Tools {
		names = append(names, tool.Name)
		if tool.Annotations == nil || !tool.Annotations.ReadOnlyHint {
			t.Errorf("%s is not marked read only", tool.Name)
		}
		if tool.Description == "" || tool.InputSchema == nil {
			t.Errorf("%s has no description or input schema", tool.Name)
		}
	}
	want := "get_trace list_metrics list_series list_services query_metric search_logs search_spans whoami"
	if strings.Join(names, " ") != want {
		t.Fatalf("tools %v, want %s", names, want)
	}
	init := r.cs.InitializeResult()
	if init == nil || !strings.Contains(init.Instructions, "Narrow before widening") {
		t.Fatal("the server gives the client its instructions")
	}
}

func TestWhoamiAndAWrongKey(t *testing.T) {
	r := newRig(t, fakehub.Key)
	out, errText := r.call(t, "whoami", nil)
	if errText != "" || out["read_key"] != "ok" || out["project"] != "us" || out["services_logging_last_minute"] != 2.0 {
		t.Fatalf("%v %q", out, errText)
	}
	b, _ := json.Marshal(out)
	if strings.Contains(string(b), fakehub.Key) {
		t.Fatal("the key must never be in an answer")
	}

	bad := newRig(t, "not-the-key")
	if _, errText := bad.call(t, "search_logs", nil); errText != "the hub answered 403: this key cannot read that project" {
		t.Fatalf("%q", errText)
	}
}

func TestSearchLogs(t *testing.T) {
	r := newRig(t, fakehub.Key)
	out, errText := r.call(t, "search_logs", map[string]any{"service": "/k8s/shop/checkout", "severity": "error", "text": "timeout", "since": "2h"})
	if errText != "" {
		t.Fatal(errText)
	}
	q := r.hub.Last().Query()
	if q.Get("service") != "/k8s/shop/checkout" || q.Get("severity") != "error" || q.Get("q") != "timeout" || q.Get("limit") != "50" {
		t.Fatalf("asked %v", q)
	}
	rows := out["rows"].([]any)
	row := rows[0].(map[string]any)
	if out["count"] != 1.0 || len(row) != 4 || row["severity"] != "ERROR" || row["time"] != "2026-11-23T10:00:00.000Z" {
		t.Fatalf("%v", out)
	}
	out, _ = r.call(t, "search_logs", map[string]any{"fields": []string{"body", "trace_id"}, "limit": 5})
	row = out["rows"].([]any)[0].(map[string]any)
	if row["trace_id"] != "4bf92f3577b34da6a3ce929d0e0e4736" || row["severity"] != nil || r.hub.Last().Query().Get("limit") != "5" {
		t.Fatalf("%v", row)
	}
	for args, want := range map[string]map[string]any{
		`unknown field "password"`:                {"fields": []string{"password"}},
		"limit must be from 1 to 1000":            {"limit": 5000},
		"since must be a duration":                {"since": "yesterday"},
		"from must be an RFC 3339 time":           {"from": "10am"},
		"from must be before to":                  {"from": "2026-11-24T10:00:00Z", "to": "2026-11-24T09:00:00Z"},
		"since must be a duration such as 15m, 1": {"since": "-5m"},
	} {
		if _, errText := r.call(t, "search_logs", want); !strings.Contains(errText, args) {
			t.Errorf("%v: %q, want %q", want, errText, args)
		}
	}
}

func TestSpansAndATrace(t *testing.T) {
	r := newRig(t, fakehub.Key)
	out, errText := r.call(t, "search_spans", map[string]any{"status": "ERROR", "min_duration_ms": 500, "root_only": true})
	if errText != "" {
		t.Fatal(errText)
	}
	q := r.hub.Last().Query()
	if q.Get("status") != "error" || q.Get("min_duration_ms") != "500" || q.Get("root") != "true" {
		t.Fatalf("asked %v", q)
	}
	if row := out["rows"].([]any)[0].(map[string]any); row["duration_ms"] != 1250.0 || row["status"] != "ERROR" {
		t.Fatalf("%v", row)
	}
	if _, errText := r.call(t, "search_spans", map[string]any{"status": "failed"}); !strings.Contains(errText, "status must be ok, error or unset") {
		t.Fatal(errText)
	}

	out, errText = r.call(t, "get_trace", map[string]any{"trace_id": "4BF92F3577B34DA6A3CE929D0E0E4736"})
	if errText != "" || !strings.HasSuffix(r.hub.Last().Path, "/traces/4bf92f3577b34da6a3ce929d0e0e4736") {
		t.Fatalf("%q %v", errText, r.hub.Last())
	}
	rows := out["rows"].([]any)
	child := rows[1].(map[string]any)
	if len(rows) != 2 || child["depth"] != 1.0 || child["parent_span_id"] != "00f067aa0ba902b7" {
		t.Fatalf("the trace is a tree: %v", rows)
	}
	for _, id := range []string{"", "xyz", "../../logs", strings.Repeat("a", 33)} {
		if _, errText := r.call(t, "get_trace", map[string]any{"trace_id": id}); !strings.Contains(errText, "32 hex characters") {
			t.Errorf("%q: %q", id, errText)
		}
	}
}

func TestMetrics(t *testing.T) {
	r := newRig(t, fakehub.Key)
	out, _ := r.call(t, "list_metrics", map[string]any{"contains": "CPU"})
	if m := out["metrics"].([]any); len(m) != 1 || m[0] != "container_resources_cpu_usage_seconds_total" {
		t.Fatalf("%v", out)
	}
	out, _ = r.call(t, "list_series", map[string]any{"metric": "x"})
	if out["count"] != 1.0 {
		t.Fatalf("%v", out)
	}
	out, errText := r.call(t, "query_metric", map[string]any{"metric": "container_resources_cpu_usage_seconds_total",
		"match": map[string]string{"container_id": "/k8s/shop/x", "job": "a"}, "step_seconds": 60, "rate": true, "since": "3h"})
	if errText != "" {
		t.Fatal(errText)
	}
	q := r.hub.Last().Query()
	if q.Get("name") != "container_resources_cpu_usage_seconds_total" || len(q["match"]) != 2 || q.Get("step") != "60" || q.Get("rate") != "true" {
		t.Fatalf("asked %v", q)
	}
	s := out["series"].([]any)[0].(map[string]any)
	if s["count"] != 2.0 || s["max"] != 0.5 || s["avg"] != 0.375 || s["last_at"] != "2026-11-23T10:01:00Z" || len(s["points"].([]any)) != 2 {
		t.Fatalf("%v", s)
	}
	out, _ = r.call(t, "query_metric", map[string]any{"metric": "x", "summary_only": true})
	if s := out["series"].([]any)[0].(map[string]any); s["points"] != nil {
		t.Fatalf("summary_only leaves the points out: %v", s)
	}
	for want, args := range map[string]map[string]any{
		"rate needs step_seconds":     {"metric": "x", "rate": true},
		"metric is needed":            {"metric": " "},
		"step_seconds must be from 0": {"metric": "x", "step_seconds": 90000},
		"a label name":                {"metric": "x", "match": map[string]string{"a=b": "c"}},
	} {
		if _, errText := r.call(t, "query_metric", args); !strings.Contains(errText, want) {
			t.Errorf("%v: %q, want %q", args, errText, want)
		}
	}
}

func TestNewChecksTheHub(t *testing.T) {
	for _, hub := range []string{"", "hub.example.com", "ftp://hub", "https://hub/?x=1"} {
		if _, err := New(Config{Hub: hub}); err == nil {
			t.Errorf("%q accepted", hub)
		}
	}
}
