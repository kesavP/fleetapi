// Package mcpserver serves a project's logs, traces and metrics as MCP tools, over the generated client (package fleet). Every tool reads;
// none changes anything, and every one is marked read only.
//
// Where the read key comes from depends on how the server is reached:
//   - Over stdio (Claude Code and other local clients) the server runs as the user, with the key it was configured with (Config.Key).
//   - Over HTTP (Azure AI Foundry, or any remote MCP client) every request brings its own key, in X-API-Key or as
//     "Authorization: Bearer <key>", and the server passes it to the hub for that request only. It holds no key, so it can read nothing
//     on its own, and the hub decides what each key may read. A request may name its project in X-Fleet-Project.
//
// The hub is fixed by the configuration: a caller cannot point the server at another host.
package mcpserver

import (
	"context"
	"errors"
	"fmt"
	"log/slog"
	"net/http"
	"regexp"
	"strings"
	"time"

	"github.com/modelcontextprotocol/go-sdk/mcp"

	"github.com/sojoner/kro-lab/platform-mvp/telemetry-client/client/logs"
	"github.com/sojoner/kro-lab/platform-mvp/telemetry-client/client/metrics"
	"github.com/sojoner/kro-lab/platform-mvp/telemetry-client/client/traces"
	"github.com/sojoner/kro-lab/platform-mvp/telemetry-client/fleet"
	"github.com/sojoner/kro-lab/platform-mvp/telemetry-client/internal/view"
)

// Version is the server's version, reported to clients.
var Version = "dev"

// The headers an HTTP caller sends.
const (
	HeaderKey     = "X-API-Key"
	HeaderProject = "X-Fleet-Project"
)

const (
	defaultLimit = 50
	maxLimit     = 1000
	defaultSince = time.Hour
	maxSince     = 31 * 24 * time.Hour
)

// Config is the hub to read and, for stdio, the project and key.
type Config struct {
	Hub     string // the hub's URL; fixed, callers cannot change it
	Project string // the project when a request does not name one
	Key     string // the read key for stdio; empty over HTTP, where each request brings its own
	// HTTPClient calls the hub (its timeout, TLS settings, proxy); nil for the default.
	HTTPClient *http.Client
	Log        *slog.Logger // one line per tool call, never with a key; nil for none
}

const instructions = `These tools read one project's logs, traces and metrics from the fleet platform's hub. They only read.

Application ids look like /k8s/<namespace>/<workload> (e.g. /k8s/shop/checkout); when the user names one loosely, call list_services and
pick the match. Narrow before widening: a service, a severity or status, since "1h" and a small limit; widen only when nothing comes back.
Errors: search_logs with severity "error", then search_spans with status "error", then get_trace on one trace_id. Slow requests:
search_spans with min_duration_ms and root_only, then get_trace on the slowest. Metrics: list_metrics, list_series, then query_metric with
step_seconds (and rate for counters, names ending in _total). Answer with absolute UTC times, counts and the services involved; say what was
not looked at, and if nothing is found, say so rather than guess a cause.`

// New is the MCP server with the telemetry tools.
func New(cfg Config) (*mcp.Server, error) {
	if strings.TrimSpace(cfg.Hub) == "" {
		return nil, errors.New("a hub URL is needed")
	}
	if _, err := fleet.New(cfg.Hub, "check", "check"); err != nil { // the URL's shape only
		return nil, err
	}
	if cfg.HTTPClient == nil {
		cfg.HTTPClient = &http.Client{Timeout: fleet.DefaultTimeout}
	}
	if cfg.Log == nil {
		cfg.Log = slog.New(slog.DiscardHandler)
	}
	s := mcp.NewServer(&mcp.Implementation{Name: "fleet-telemetry", Title: "Fleet telemetry", Version: Version},
		&mcp.ServerOptions{Instructions: instructions})
	t := &tools{cfg: cfg}
	add(s, t, "whoami", "Check the connection: the hub, the project, and whether the key can read it.", t.whoami)
	add(s, t, "list_services", "The application ids that sent logs (or spans) in the time range.", t.listServices)
	add(s, t, "search_logs", "Search a project's logs, newest first.", t.searchLogs)
	add(s, t, "search_spans", "Search a project's spans (one request's work in one service), newest first.", t.searchSpans)
	add(s, t, "get_trace", "One whole trace: its spans in tree order, parent before child, each with its depth.", t.getTrace)
	add(s, t, "list_metrics", "The names of the project's metrics.", t.listMetrics)
	add(s, t, "list_series", "A metric's series: their label sets.", t.listSeries)
	add(s, t, "query_metric", "A metric's values over the time range: per series a summary (min, max, avg, last) and the points.", t.queryMetric)
	return s, nil
}

type tools struct{ cfg Config }

// add registers a read-only tool, logging each call.
func add[In, Out any](s *mcp.Server, t *tools, name, desc string, h func(context.Context, *fleet.Client, In) (Out, error)) {
	tool := &mcp.Tool{Name: name, Description: desc, Annotations: &mcp.ToolAnnotations{ReadOnlyHint: true, IdempotentHint: true}}
	mcp.AddTool(s, tool, func(ctx context.Context, req *mcp.CallToolRequest, in In) (*mcp.CallToolResult, Out, error) {
		start := time.Now()
		var zero Out
		cl, err := t.client(req)
		if err == nil {
			var cancel context.CancelFunc
			ctx, cancel = context.WithTimeout(ctx, fleet.DefaultTimeout)
			defer cancel()
			var out Out
			out, err = h(ctx, cl, in)
			if err == nil {
				t.cfg.Log.Info("tool", "name", name, "project", cl.Project, "ms", time.Since(start).Milliseconds())
				return nil, out, nil
			}
			err = fleet.Explain(err)
			t.cfg.Log.Info("tool", "name", name, "project", cl.Project, "ms", time.Since(start).Milliseconds(), "error", err.Error())
		} else {
			t.cfg.Log.Info("tool", "name", name, "error", err.Error())
		}
		return nil, zero, err
	})
}

// credentials are the project and the key of a call: from the request's headers over HTTP, from the configuration over stdio.
func (t *tools) credentials(req *mcp.CallToolRequest) (project, key string, err error) {
	project, key = t.cfg.Project, t.cfg.Key
	if req != nil && req.Extra != nil && req.Extra.Header != nil {
		h := req.Extra.Header
		key = KeyOf(h)
		if p := strings.TrimSpace(h.Get(HeaderProject)); p != "" {
			project = p
		}
	}
	if project == "" {
		return "", "", fmt.Errorf("no project: send the %s header, or start the server with a default project", HeaderProject)
	}
	if key == "" {
		return "", "", fmt.Errorf("no read key: send it in the %s header (or Authorization: Bearer)", HeaderKey)
	}
	return project, key, nil
}

// KeyOf is the read key an HTTP request brings: X-API-Key, or a bearer token.
func KeyOf(h http.Header) string {
	if k := strings.TrimSpace(h.Get(HeaderKey)); k != "" {
		return k
	}
	if a := strings.TrimSpace(h.Get("Authorization")); len(a) > 7 && strings.EqualFold(a[:7], "bearer ") {
		return strings.TrimSpace(a[7:])
	}
	return ""
}

func (t *tools) client(req *mcp.CallToolRequest) (*fleet.Client, error) {
	project, key, err := t.credentials(req)
	if err != nil {
		return nil, err
	}
	return fleet.New(t.cfg.Hub, project, key, fleet.WithHTTPClient(t.cfg.HTTPClient))
}

// Range is the time range most tools take.
type Range struct {
	Since string `json:"since,omitempty" jsonschema:"how far back from now, e.g. 15m, 1h, 24h (default 1h, at most 744h); ignored when from is given"`
	From  string `json:"from,omitempty" jsonschema:"start, RFC 3339 (e.g. 2026-11-24T10:00:00Z)"`
	To    string `json:"to,omitempty" jsonschema:"end, RFC 3339 (default now)"`
}

func (r Range) params() (from, to *string, err error) {
	parse := func(name, v string) (time.Time, error) {
		t, err := time.Parse(time.RFC3339Nano, strings.TrimSpace(v))
		if err != nil {
			return time.Time{}, fmt.Errorf("%s must be an RFC 3339 time such as 2026-11-24T10:00:00Z, not %q", name, v)
		}
		return t, nil
	}
	end := time.Now()
	if r.To != "" {
		if end, err = parse("to", r.To); err != nil {
			return nil, nil, err
		}
	}
	if r.From != "" {
		start, err := parse("from", r.From)
		if err != nil {
			return nil, nil, err
		}
		if !start.Before(end) {
			return nil, nil, errors.New("from must be before to")
		}
		return fleet.Time(start), fleet.Time(end), nil
	}
	since := defaultSince
	if s := strings.TrimSpace(r.Since); s != "" {
		if since, err = time.ParseDuration(s); err != nil || since <= 0 || since > maxSince {
			return nil, nil, fmt.Errorf("since must be a duration such as 15m, 1h or 24h, at most 744h, not %q", r.Since)
		}
	}
	return fleet.Time(end.Add(-since)), fleet.Time(end), nil
}

func limitOf(n int64) (*int64, error) {
	switch {
	case n == 0:
		return fleet.Int64(defaultLimit), nil
	case n < 0 || n > maxLimit:
		return nil, fmt.Errorf("limit must be from 1 to %d", maxLimit)
	}
	return fleet.Int64(n), nil
}

func opt(s string) *string {
	if strings.TrimSpace(s) == "" {
		return nil
	}
	return fleet.String(strings.TrimSpace(s))
}

// ---- whoami

type WhoamiIn struct{}

type WhoamiOut struct {
	Hub                       string `json:"hub"`
	Project                   string `json:"project"`
	ReadKey                   string `json:"read_key" jsonschema:"ok when the key can read the project"`
	ServicesLoggingLastMinute int    `json:"services_logging_last_minute"`
}

func (t *tools) whoami(ctx context.Context, cl *fleet.Client, _ WhoamiIn) (WhoamiOut, error) {
	from, to := fleet.Since(time.Minute)
	res, err := cl.Logs.ListLogServices(logs.NewListLogServicesParams().WithContext(ctx).WithProject(cl.Project).WithFrom(from).WithTo(to), nil)
	if err != nil {
		return WhoamiOut{}, err
	}
	return WhoamiOut{Hub: t.cfg.Hub, Project: cl.Project, ReadKey: "ok", ServicesLoggingLastMinute: len(res.Payload.Data)}, nil
}

// ---- list_services

type ServicesIn struct {
	Signal string `json:"signal,omitempty" jsonschema:"logs (the default) or traces: which data the services sent"`
	Range
}

type ServicesOut struct {
	Services []string `json:"services" jsonschema:"application ids, e.g. /k8s/shop/checkout"`
}

func (t *tools) listServices(ctx context.Context, cl *fleet.Client, in ServicesIn) (ServicesOut, error) {
	from, to, err := in.params()
	if err != nil {
		return ServicesOut{}, err
	}
	var data []string
	switch strings.ToLower(strings.TrimSpace(in.Signal)) {
	case "", "logs":
		res, err := cl.Logs.ListLogServices(logs.NewListLogServicesParams().WithContext(ctx).WithProject(cl.Project).WithFrom(from).WithTo(to), nil)
		if err != nil {
			return ServicesOut{}, err
		}
		data = res.Payload.Data
	case "traces":
		res, err := cl.Traces.ListTraceServices(traces.NewListTraceServicesParams().WithContext(ctx).WithProject(cl.Project).WithFrom(from).WithTo(to), nil)
		if err != nil {
			return ServicesOut{}, err
		}
		data = res.Payload.Data
	default:
		return ServicesOut{}, fmt.Errorf("signal must be logs or traces, not %q", in.Signal)
	}
	if data == nil {
		data = []string{}
	}
	return ServicesOut{Services: data}, nil
}

// ---- search_logs

type LogsIn struct {
	Service  string   `json:"service,omitempty" jsonschema:"application id, e.g. /k8s/shop/checkout"`
	Severity string   `json:"severity,omitempty" jsonschema:"e.g. error, warn, info"`
	Text     string   `json:"text,omitempty" jsonschema:"text the log contains (case does not matter)"`
	TraceID  string   `json:"trace_id,omitempty" jsonschema:"only the logs of this trace"`
	Limit    int64    `json:"limit,omitempty" jsonschema:"how many, 1 to 1000 (default 50)"`
	Fields   []string `json:"fields,omitempty" jsonschema:"the fields of each record: time, service, severity, body, trace_id, span_id, attributes, resource; or [\"all\"]. Default: time, service, severity and the body shortened to 300 characters"`
	Range
}

type RowsOut struct {
	Rows  []map[string]any `json:"rows"`
	Count int              `json:"count"`
}

func (t *tools) searchLogs(ctx context.Context, cl *fleet.Client, in LogsIn) (RowsOut, error) {
	fields, err := view.Fields(in.Fields, view.DefaultLogFields, view.AllLogFields)
	if err != nil {
		return RowsOut{}, err
	}
	from, to, err := in.params()
	if err != nil {
		return RowsOut{}, err
	}
	limit, err := limitOf(in.Limit)
	if err != nil {
		return RowsOut{}, err
	}
	p := logs.NewSearchLogsParams().WithContext(ctx).WithProject(cl.Project).WithFrom(from).WithTo(to).WithLimit(limit)
	p.Service, p.Severity, p.Q, p.TraceID = opt(in.Service), opt(in.Severity), opt(in.Text), opt(strings.ToLower(in.TraceID))
	res, err := cl.Logs.SearchLogs(p, nil)
	if err != nil {
		return RowsOut{}, err
	}
	bodyMax := view.MaxBody
	if len(in.Fields) > 0 {
		bodyMax = 0 // asked for explicitly: whole
	}
	rows := view.LogRows(res.Payload.Data, fields, bodyMax)
	return RowsOut{Rows: rows, Count: len(rows)}, nil
}

// ---- search_spans

type SpansIn struct {
	Service       string   `json:"service,omitempty" jsonschema:"application id"`
	Name          string   `json:"name,omitempty" jsonschema:"span name, e.g. POST /checkout"`
	Status        string   `json:"status,omitempty" jsonschema:"ok, error or unset"`
	MinDurationMs int64    `json:"min_duration_ms,omitempty" jsonschema:"only spans at least this long, in milliseconds"`
	RootOnly      bool     `json:"root_only,omitempty" jsonschema:"only root spans: one per request"`
	Limit         int64    `json:"limit,omitempty" jsonschema:"how many, 1 to 1000 (default 50)"`
	Fields        []string `json:"fields,omitempty" jsonschema:"the fields of each span: time, trace_id, span_id, parent_span_id, name, kind, service, duration_ms, status, status_message, attributes, resource; or [\"all\"]"`
	Range
}

func (t *tools) searchSpans(ctx context.Context, cl *fleet.Client, in SpansIn) (RowsOut, error) {
	fields, err := view.Fields(in.Fields, view.DefaultSpanFields, view.AllSpanFields)
	if err != nil {
		return RowsOut{}, err
	}
	from, to, err := in.params()
	if err != nil {
		return RowsOut{}, err
	}
	limit, err := limitOf(in.Limit)
	if err != nil {
		return RowsOut{}, err
	}
	status := strings.ToLower(strings.TrimSpace(in.Status))
	if status != "" && status != "ok" && status != "error" && status != "unset" {
		return RowsOut{}, fmt.Errorf("status must be ok, error or unset, not %q", in.Status)
	}
	if in.MinDurationMs < 0 {
		return RowsOut{}, errors.New("min_duration_ms must not be negative")
	}
	p := traces.NewSearchSpansParams().WithContext(ctx).WithProject(cl.Project).WithFrom(from).WithTo(to).WithLimit(limit)
	p.Service, p.Name, p.Status = opt(in.Service), opt(in.Name), opt(status)
	if in.MinDurationMs > 0 {
		p.MinDurationMs = fleet.Int64(in.MinDurationMs)
	}
	if in.RootOnly {
		p.Root = fleet.Bool(true)
	}
	res, err := cl.Traces.SearchSpans(p, nil)
	if err != nil {
		return RowsOut{}, err
	}
	rows := view.SpanRows(res.Payload.Data, fields)
	return RowsOut{Rows: rows, Count: len(rows)}, nil
}

// ---- get_trace

var traceID = regexp.MustCompile(`^[0-9a-fA-F]{32}$`)

type TraceIn struct {
	TraceID string   `json:"trace_id" jsonschema:"the trace id: 32 hex characters"`
	Fields  []string `json:"fields,omitempty" jsonschema:"the fields of each span, as for search_spans (default: parent_span_id and search_spans' default)"`
}

func (t *tools) getTrace(ctx context.Context, cl *fleet.Client, in TraceIn) (RowsOut, error) {
	id := strings.TrimSpace(in.TraceID)
	if !traceID.MatchString(id) {
		return RowsOut{}, fmt.Errorf("trace_id must be 32 hex characters, not %q", in.TraceID)
	}
	fields, err := view.Fields(in.Fields, view.DefaultTraceFields, view.AllSpanFields)
	if err != nil {
		return RowsOut{}, err
	}
	res, err := cl.Traces.GetTrace(traces.NewGetTraceParams().WithContext(ctx).WithProject(cl.Project).WithTraceID(strings.ToLower(id)), nil)
	if err != nil {
		return RowsOut{}, err
	}
	rows := view.TraceRows(res.Payload.Data, fields)
	return RowsOut{Rows: rows, Count: len(rows)}, nil
}

// ---- list_metrics

type MetricsIn struct {
	Contains string `json:"contains,omitempty" jsonschema:"only the names containing this text, e.g. cpu, memory, tcp"`
}

type MetricsOut struct {
	Metrics []string `json:"metrics"`
}

func (t *tools) listMetrics(ctx context.Context, cl *fleet.Client, in MetricsIn) (MetricsOut, error) {
	res, err := cl.Metrics.ListMetrics(metrics.NewListMetricsParams().WithContext(ctx).WithProject(cl.Project), nil)
	if err != nil {
		return MetricsOut{}, err
	}
	out := []string{}
	want := strings.ToLower(strings.TrimSpace(in.Contains))
	for _, m := range res.Payload.Data {
		if want == "" || strings.Contains(strings.ToLower(m), want) {
			out = append(out, m)
		}
	}
	return MetricsOut{Metrics: out}, nil
}

// ---- list_series

type SeriesIn struct {
	Metric string            `json:"metric" jsonschema:"the metric name"`
	Match  map[string]string `json:"match,omitempty" jsonschema:"label matchers, label to value, e.g. {\"container_id\": \"/k8s/shop/checkout-7d9f8-x2bq4/app\"}"`
	Limit  int64             `json:"limit,omitempty" jsonschema:"how many series, 1 to 1000 (default 50)"`
}

type SeriesOut struct {
	Series []map[string]string `json:"series" jsonschema:"the label set of each series"`
	Count  int                 `json:"count"`
}

func matchers(m map[string]string) ([]string, error) {
	out := make([]string, 0, len(m))
	for k, v := range m {
		if strings.TrimSpace(k) == "" || strings.Contains(k, "=") {
			return nil, fmt.Errorf("a matcher's label must be a label name, not %q", k)
		}
		out = append(out, fleet.Match(k, v))
	}
	return out, nil
}

func (t *tools) listSeries(ctx context.Context, cl *fleet.Client, in SeriesIn) (SeriesOut, error) {
	if strings.TrimSpace(in.Metric) == "" {
		return SeriesOut{}, errors.New("metric is needed (list_metrics lists them)")
	}
	match, err := matchers(in.Match)
	if err != nil {
		return SeriesOut{}, err
	}
	limit, err := limitOf(in.Limit)
	if err != nil {
		return SeriesOut{}, err
	}
	res, err := cl.Metrics.ListSeries(metrics.NewListSeriesParams().WithContext(ctx).WithProject(cl.Project).WithName(strings.TrimSpace(in.Metric)).
		WithMatch(match).WithLimit(limit), nil)
	if err != nil {
		return SeriesOut{}, err
	}
	rows := view.SeriesLabels(res.Payload.Data)
	return SeriesOut{Series: rows, Count: len(rows)}, nil
}

// ---- query_metric

type QueryIn struct {
	Metric      string            `json:"metric" jsonschema:"the metric name"`
	Match       map[string]string `json:"match,omitempty" jsonschema:"label matchers, label to value"`
	StepSeconds int64             `json:"step_seconds,omitempty" jsonschema:"seconds between points, 1 to 86400; 0 for the raw samples"`
	Rate        bool              `json:"rate,omitempty" jsonschema:"per-second rate of a counter (names ending in _total); needs step_seconds"`
	FromZero    bool              `json:"from_zero,omitempty" jsonschema:"with rate: count a series that starts in the range from zero"`
	SummaryOnly bool              `json:"summary_only,omitempty" jsonschema:"only each series' summary (min, max, avg, last), without the points"`
	Range
}

func (t *tools) queryMetric(ctx context.Context, cl *fleet.Client, in QueryIn) (view.Metric, error) {
	if strings.TrimSpace(in.Metric) == "" {
		return view.Metric{}, errors.New("metric is needed (list_metrics lists them)")
	}
	match, err := matchers(in.Match)
	if err != nil {
		return view.Metric{}, err
	}
	if in.StepSeconds < 0 || in.StepSeconds > 86400 {
		return view.Metric{}, errors.New("step_seconds must be from 0 to 86400")
	}
	if (in.Rate || in.FromZero) && in.StepSeconds == 0 {
		return view.Metric{}, errors.New("rate needs step_seconds")
	}
	from, to, err := in.params()
	if err != nil {
		return view.Metric{}, err
	}
	p := metrics.NewQueryRangeParams().WithContext(ctx).WithProject(cl.Project).WithName(strings.TrimSpace(in.Metric)).WithMatch(match).
		WithFrom(from).WithTo(to).WithStep(fleet.Int64(in.StepSeconds))
	if in.Rate {
		p.Rate = fleet.Bool(true)
	}
	if in.FromZero {
		p.FromZero = fleet.Bool(true)
	}
	res, err := cl.Metrics.QueryRange(p, nil)
	if err != nil {
		return view.Metric{}, err
	}
	return view.MetricOf(res.Payload.Data, !in.SummaryOnly), nil
}
