package store

import (
	"context"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"time"
)

// Bulk export: a project's logs, spans or metric samples for a time range, written by ClickHouse itself as Arrow, Parquet or NDJSON and
// streamed to the caller as it comes. It goes through ClickHouse's HTTP interface, where the output format is ClickHouse's to produce, so
// no row passes through Go. Every value the caller chose is a query parameter ({name:Type}); only fixed text is ever put in the SQL.

// ExportDatasets are the datasets ExportQuery takes, with the columns each export has, in order.
var ExportDatasets = map[string][]ExportColumn{
	"logs": {
		{"time", "timestamp (ns, UTC)"}, {"service", "string"}, {"severity", "string"}, {"severity_number", "uint8"}, {"body", "string"},
		{"trace_id", "string"}, {"span_id", "string"}, {"resource", "map<string,string>"}, {"attributes", "map<string,string>"},
	},
	"spans": {
		{"time", "timestamp (ns, UTC)"}, {"trace_id", "string"}, {"span_id", "string"}, {"parent_span_id", "string"}, {"name", "string"},
		{"kind", "string"}, {"service", "string"}, {"duration_ns", "uint64"}, {"status", "string"}, {"status_message", "string"},
		{"resource", "map<string,string>"}, {"attributes", "map<string,string>"},
	},
	"metrics": {
		{"metric", "string"}, {"labels", "map<string,string>"}, {"time", "timestamp (ms, UTC)"}, {"value", "float64"},
	},
}

type ExportColumn struct {
	Name string `json:"name"`
	Type string `json:"type"`
}

// ExportFormats maps a format's name to ClickHouse's.
var ExportFormats = map[string]string{"arrow": "ArrowStream", "parquet": "Parquet", "ndjson": "JSONEachRow"}

// ExportAggs are how a step folds a metric's samples: the mean, the lowest, the highest, or the last (for a counter, whose rate the caller
// then works out).
var ExportAggs = map[string]string{"avg": "avg(Value)", "min": "min(Value)", "max": "max(Value)", "last": "argMax(Value, Timestamp)"}

var metricNameRE = regexp.MustCompile(`^[a-zA-Z_:][a-zA-Z0-9_:]*$`)

// ExportQuery is one export. The range is half-open, [From, To), so consecutive ranges never share a row.
type ExportQuery struct {
	Project  string
	Dataset  string // logs, spans or metrics
	From, To time.Time
	Service  string            // logs, spans
	Severity string            // logs
	Name     string            // spans: the span name
	Status   string            // spans: OK, ERROR or UNSET
	RootOnly bool              // spans
	Metrics  []string          // metrics: the names (required)
	Match    map[string]string // metrics: label = value
	StepSec  int               // metrics: 0 for the raw samples, else one row per series and step
	Agg      string            // metrics with a step: avg (default), min, max or last
}

// sql is the query without ORDER BY or FORMAT, and its parameters.
func (q ExportQuery) sql() (string, map[string]string, error) {
	p := map[string]string{"project": q.Project, "from": strconv.FormatInt(q.From.UnixNano(), 10), "to": strconv.FormatInt(q.To.UnixNano(), 10)}
	if q.Project == "" || !q.From.Before(q.To) {
		return "", nil, errors.New("export: a project and a range with from before to are needed")
	}
	switch q.Dataset {
	case "logs":
		where := "Project = {project:String} AND Timestamp >= fromUnixTimestamp64Nano({from:Int64}) AND Timestamp < fromUnixTimestamp64Nano({to:Int64})"
		if q.Service != "" {
			where += " AND ServiceName = {service:String}"
			p["service"] = q.Service
		}
		if q.Severity != "" {
			where += " AND SeverityText = {severity:String}"
			p["severity"] = strings.ToUpper(q.Severity)
		}
		return `SELECT Timestamp AS time, ServiceName AS service, SeverityText AS severity, SeverityNumber AS severity_number, Body AS body,
TraceId AS trace_id, SpanId AS span_id, ResourceAttributes AS resource, LogAttributes AS attributes
FROM logs_records WHERE ` + where, p, nil
	case "spans":
		where := "Project = {project:String} AND Timestamp >= fromUnixTimestamp64Nano({from:Int64}) AND Timestamp < fromUnixTimestamp64Nano({to:Int64})"
		if q.Service != "" {
			where += " AND ServiceName = {service:String}"
			p["service"] = q.Service
		}
		if q.Name != "" {
			where += " AND SpanName = {name:String}"
			p["name"] = q.Name
		}
		if q.Status != "" {
			where += " AND StatusCode = {status:String}"
			p["status"] = q.Status
		}
		if q.RootOnly {
			where += " AND ParentSpanId = ''"
		}
		return `SELECT Timestamp AS time, TraceId AS trace_id, SpanId AS span_id, ParentSpanId AS parent_span_id, SpanName AS name,
SpanKind AS kind, ServiceName AS service, DurationNs AS duration_ns, StatusCode AS status, StatusMessage AS status_message,
ResourceAttributes AS resource, SpanAttributes AS attributes
FROM traces_spans WHERE ` + where, p, nil
	case "metrics":
		if len(q.Metrics) == 0 {
			return "", nil, errors.New("export: metrics needs at least one metric name")
		}
		for _, m := range q.Metrics {
			if !metricNameRE.MatchString(m) {
				return "", nil, fmt.Errorf("export: %q is not a metric name", m)
			}
		}
		// Names are checked above, so the array literal needs no escaping.
		p["metrics"] = "['" + strings.Join(q.Metrics, "','") + "']"
		p["from"], p["to"] = strconv.FormatInt(q.From.UnixMilli(), 10), strconv.FormatInt(q.To.UnixMilli(), 10)
		labels := "Project = {project:String} AND MetricName IN {metrics:Array(String)}"
		keys := make([]string, 0, len(q.Match))
		for k := range q.Match {
			keys = append(keys, k)
		}
		sort.Strings(keys)
		for i, k := range keys {
			labels += fmt.Sprintf(" AND Labels[{mk%d:String}] = {mv%d:String}", i, i)
			p[fmt.Sprintf("mk%d", i)], p[fmt.Sprintf("mv%d", i)] = k, q.Match[k]
		}
		samples := "Project = {project:String} AND MetricName IN {metrics:Array(String)} AND Timestamp >= fromUnixTimestamp64Milli({from:Int64}) AND Timestamp < fromUnixTimestamp64Milli({to:Int64})"
		inner := "SELECT MetricName AS metric, SeriesHash, Timestamp AS time, Value AS value FROM metrics_samples WHERE " + samples
		if q.StepSec > 0 {
			agg, ok := ExportAggs[q.Agg]
			if q.Agg == "" {
				agg, ok = ExportAggs["avg"], true
			}
			if !ok {
				return "", nil, fmt.Errorf("export: agg %q is not avg, min, max or last", q.Agg)
			}
			p["step"] = strconv.Itoa(q.StepSec)
			inner = "SELECT MetricName AS metric, SeriesHash, toDateTime64(toStartOfInterval(Timestamp, toIntervalSecond({step:UInt32})), 3, 'UTC') AS time, " + agg +
				" AS value FROM metrics_samples WHERE " + samples + " GROUP BY metric, SeriesHash, time"
		}
		return `SELECT d.metric AS metric, l.SeriesLabels AS labels, d.time AS time, d.value AS value FROM (` + inner + `) AS d
INNER JOIN (SELECT MetricName, SeriesHash, any(Labels) AS SeriesLabels FROM metrics_series WHERE ` + labels + ` GROUP BY MetricName, SeriesHash) AS l
ON d.metric = l.MetricName AND d.SeriesHash = l.SeriesHash`, p, nil
	}
	return "", nil, fmt.Errorf("export: no dataset %q", q.Dataset)
}

func (q ExportQuery) order() string {
	if q.Dataset == "metrics" {
		return " ORDER BY metric, d.SeriesHash, time"
	}
	return " ORDER BY time"
}

// Exporter runs exports through ClickHouse's HTTP interface.
type Exporter struct {
	URL      string // e.g. http://telemetry-clickhouse:8123
	Database string
	User     string
	Password string
	Client   *http.Client // nil: no overall timeout (an export may be long); MaxExecution bounds the query instead
	// MaxExecution is the longest an export query may run on the server.
	MaxExecution time.Duration
}

// escapeParam writes a value the way ClickHouse reads a String query parameter (the escaped format, where a backslash starts an escape).
func escapeParam(v string) string {
	return strings.NewReplacer(`\`, `\\`, "\t", `\t`, "\n", `\n`, "\r", `\r`).Replace(v)
}

func (e *Exporter) post(ctx context.Context, query string, params map[string]string, settings map[string]string) (*http.Response, error) {
	u, err := url.Parse(strings.TrimRight(e.URL, "/") + "/")
	if err != nil {
		return nil, err
	}
	v := url.Values{}
	v.Set("database", e.Database)
	for k, s := range settings {
		v.Set(k, s)
	}
	if e.MaxExecution > 0 {
		v.Set("max_execution_time", strconv.Itoa(int(e.MaxExecution/time.Second)))
	}
	for k, s := range params {
		if k == "metrics" { // an Array literal, already in ClickHouse's syntax
			v.Set("param_"+k, s)
			continue
		}
		v.Set("param_"+k, escapeParam(s))
	}
	u.RawQuery = v.Encode()
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, u.String(), strings.NewReader(query))
	if err != nil {
		return nil, err
	}
	req.Header.Set("X-ClickHouse-User", e.User)
	if e.Password != "" {
		req.Header.Set("X-ClickHouse-Key", e.Password)
	}
	c := e.Client
	if c == nil {
		c = &http.Client{}
	}
	res, err := c.Do(req)
	if err != nil {
		return nil, err
	}
	if res.StatusCode != http.StatusOK {
		b, _ := io.ReadAll(io.LimitReader(res.Body, 2048))
		res.Body.Close()
		return nil, fmt.Errorf("clickhouse answered %d: %s", res.StatusCode, strings.TrimSpace(string(b)))
	}
	return res, nil
}

// Count is how many rows the export has.
func (e *Exporter) Count(ctx context.Context, q ExportQuery) (uint64, error) {
	query, params, err := q.sql()
	if err != nil {
		return 0, err
	}
	res, err := e.post(ctx, "SELECT count() FROM ("+query+") FORMAT TabSeparated", params, nil)
	if err != nil {
		return 0, err
	}
	defer res.Body.Close()
	b, err := io.ReadAll(io.LimitReader(res.Body, 64))
	if err != nil {
		return 0, err
	}
	return strconv.ParseUint(strings.TrimSpace(string(b)), 10, 64)
}

// Stream writes the export to w in the format (arrow, parquet or ndjson) and returns how many bytes it wrote.
func (e *Exporter) Stream(ctx context.Context, q ExportQuery, format string, w io.Writer) (int64, error) {
	chFormat, ok := ExportFormats[format]
	if !ok {
		return 0, fmt.Errorf("export: no format %q", format)
	}
	query, params, err := q.sql()
	if err != nil {
		return 0, err
	}
	settings := map[string]string{
		// strings as strings (not binary), timestamps in ISO 8601 for NDJSON, numbers as numbers
		"output_format_arrow_string_as_string":    "1",
		"output_format_parquet_string_as_string":  "1",
		"date_time_output_format":                 "iso",
		"output_format_json_quote_64bit_integers": "0",
	}
	res, err := e.post(ctx, query+q.order()+" FORMAT "+chFormat, params, settings)
	if err != nil {
		return 0, err
	}
	defer res.Body.Close()
	return io.Copy(w, res.Body)
}
