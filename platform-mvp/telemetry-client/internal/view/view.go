// Package view turns the generated models into the compact rows fleetctl's JSON output and the MCP server's tools answer with, so the two
// read the same: the same field names, times as RFC 3339 UTC, durations in milliseconds, and a trace as a tree.
package view

import (
	"fmt"
	"math"
	"sort"
	"strings"
	"time"

	"github.com/go-openapi/strfmt"

	"github.com/sojoner/kro-lab/platform-mvp/telemetry-client/models"
)

// MaxBody is how much of a log body the default fields keep, in characters.
const MaxBody = 300

var (
	DefaultLogFields  = []string{"time", "service", "severity", "body"}
	AllLogFields      = []string{"time", "service", "severity", "body", "trace_id", "span_id", "attributes", "resource"}
	DefaultSpanFields = []string{"time", "trace_id", "span_id", "name", "service", "duration_ms", "status"}
	AllSpanFields     = []string{"time", "trace_id", "span_id", "parent_span_id", "name", "kind", "service", "duration_ms", "status", "status_message", "attributes", "resource"}
	// DefaultTraceFields is the span fields of a whole trace: the default ones and the parent, to read the tree.
	DefaultTraceFields = append([]string{"parent_span_id"}, DefaultSpanFields...)
)

// Fields reads a field selection: none for the default, "all" for every field, or names among all.
func Fields(names []string, def, all []string) ([]string, error) {
	if len(names) == 0 {
		return def, nil
	}
	if len(names) == 1 && strings.TrimSpace(names[0]) == "all" {
		return all, nil
	}
	known := map[string]bool{}
	for _, f := range all {
		known[f] = true
	}
	out := make([]string, 0, len(names))
	for _, f := range names {
		f = strings.TrimSpace(f)
		if !known[f] {
			return nil, fmt.Errorf("unknown field %q (one of %s)", f, strings.Join(all, ", "))
		}
		out = append(out, f)
	}
	return out, nil
}

// Stamp is a time as RFC 3339 UTC with milliseconds; empty for the zero time.
func Stamp(t strfmt.DateTime) string {
	tt := time.Time(t)
	if tt.IsZero() {
		return ""
	}
	return tt.UTC().Format("2006-01-02T15:04:05.000Z")
}

// Clip folds whitespace and shortens s to n characters.
func Clip(s string, n int) string {
	s = strings.Join(strings.Fields(s), " ")
	if r := []rune(s); len(r) > n {
		return string(r[:n-1]) + "…"
	}
	return s
}

// DurationMs is a duration in nanoseconds as milliseconds, with 2 decimals.
func DurationMs(ns uint64) float64 { return math.Round(float64(ns)/1e4) / 100 }

// LogRow is a log record with the fields asked for; bodyMax > 0 shortens the body.
func LogRow(r *models.LogRecord, fields []string, bodyMax int) map[string]any {
	m := map[string]any{}
	for _, f := range fields {
		switch f {
		case "time":
			m[f] = Stamp(r.Time)
		case "service":
			m[f] = r.Service
		case "severity":
			m[f] = r.Severity
		case "body":
			if bodyMax > 0 {
				m[f] = Clip(r.Body, bodyMax)
			} else {
				m[f] = r.Body
			}
		case "trace_id":
			m[f] = r.TraceID
		case "span_id":
			m[f] = r.SpanID
		case "attributes":
			m[f] = r.LogAttributes
		case "resource":
			m[f] = r.ResourceAttributes
		}
	}
	return m
}

// LogRows is LogRow of every record.
func LogRows(recs []*models.LogRecord, fields []string, bodyMax int) []map[string]any {
	rows := make([]map[string]any, 0, len(recs))
	for _, r := range recs {
		if r != nil {
			rows = append(rows, LogRow(r, fields, bodyMax))
		}
	}
	return rows
}

// SpanRow is a span with the fields asked for.
func SpanRow(s *models.Span, fields []string) map[string]any {
	m := map[string]any{}
	for _, f := range fields {
		switch f {
		case "time":
			m[f] = Stamp(s.Time)
		case "trace_id":
			m[f] = s.TraceID
		case "span_id":
			m[f] = s.SpanID
		case "parent_span_id":
			m[f] = s.ParentSpanID
		case "name":
			m[f] = s.Name
		case "kind":
			m[f] = s.Kind
		case "service":
			m[f] = s.Service
		case "duration_ms":
			m[f] = DurationMs(s.DurationNs)
		case "status":
			m[f] = s.StatusCode
		case "status_message":
			m[f] = s.StatusMessage
		case "attributes":
			m[f] = s.SpanAttributes
		case "resource":
			m[f] = s.ResourceAttributes
		}
	}
	return m
}

// SpanRows is SpanRow of every span.
func SpanRows(spans []*models.Span, fields []string) []map[string]any {
	rows := make([]map[string]any, 0, len(spans))
	for _, s := range spans {
		if s != nil {
			rows = append(rows, SpanRow(s, fields))
		}
	}
	return rows
}

// Node is a span in a trace tree.
type Node struct {
	Span     *models.Span
	Depth    int
	children []*Node
}

// Tree orders a trace's spans parent before child, children by start time. A span whose parent is not in the trace (cut off, or sent by a
// service that does not report) is a root.
func Tree(spans []*models.Span) []*Node {
	byID := map[string]*Node{}
	var all []*Node
	for _, s := range spans {
		if s == nil {
			continue
		}
		n := &Node{Span: s}
		all = append(all, n)
		if s.SpanID != "" {
			byID[s.SpanID] = n
		}
	}
	var roots []*Node
	for _, n := range all {
		if p, ok := byID[n.Span.ParentSpanID]; ok && n.Span.ParentSpanID != "" && p != n {
			p.children = append(p.children, n)
		} else {
			roots = append(roots, n)
		}
	}
	byTime := func(ns []*Node) {
		sort.SliceStable(ns, func(i, j int) bool { return time.Time(ns[i].Span.Time).Before(time.Time(ns[j].Span.Time)) })
	}
	var out []*Node
	seen := map[*Node]bool{}
	var walk func(n *Node, depth int)
	walk = func(n *Node, depth int) {
		if seen[n] { // a cycle in bad data
			return
		}
		seen[n] = true
		n.Depth = depth
		out = append(out, n)
		byTime(n.children)
		for _, c := range n.children {
			walk(c, depth+1)
		}
	}
	byTime(roots)
	for _, r := range roots {
		walk(r, 0)
	}
	for _, n := range all { // spans only reachable through a cycle
		if !seen[n] {
			walk(n, 0)
		}
	}
	return out
}

// TraceRows is a trace as rows in tree order, each with its depth.
func TraceRows(spans []*models.Span, fields []string) []map[string]any {
	tree := Tree(spans)
	rows := make([]map[string]any, 0, len(tree))
	for _, n := range tree {
		row := SpanRow(n.Span, fields)
		row["depth"] = n.Depth
		rows = append(rows, row)
	}
	return rows
}

// SeriesLabels is the label sets of a metric's series.
func SeriesLabels(series []*models.SeriesInfo) []map[string]string {
	rows := make([]map[string]string, 0, len(series))
	for _, s := range series {
		if s != nil {
			rows = append(rows, s.Labels)
		}
	}
	return rows
}

// Series is one series of a metric query: its labels, its points as [unix ms, value], and a summary of them.
type Series struct {
	Labels map[string]string `json:"labels"`
	Points [][2]float64      `json:"points,omitempty" jsonschema:"[unix milliseconds, value] pairs, oldest first"`
	Count  int               `json:"count" jsonschema:"how many points"`
	Min    float64           `json:"min"`
	Max    float64           `json:"max"`
	Avg    float64           `json:"avg"`
	Last   float64           `json:"last"`
	LastAt string            `json:"last_at,omitempty" jsonschema:"the time of the last point, RFC 3339 UTC"`
}

// Metric is a metric query's answer.
type Metric struct {
	Series    []Series `json:"series"`
	Truncated bool     `json:"truncated" jsonschema:"true when the hub cut the answer: narrow it with matchers or a shorter range"`
}

// MetricOf summarizes a query's answer; withPoints keeps the points too.
func MetricOf(r *models.MetricResult, withPoints bool) Metric {
	out := Metric{Series: []Series{}}
	if r == nil {
		return out
	}
	out.Truncated = r.Truncated
	for _, s := range r.Series {
		if s == nil {
			continue
		}
		pts := make([][2]float64, 0, len(s.Points))
		for _, p := range s.Points {
			if p != nil {
				pts = append(pts, [2]float64{float64(p.T), p.V})
			}
		}
		sort.SliceStable(pts, func(i, j int) bool { return pts[i][0] < pts[j][0] })
		row := Series{Labels: s.Labels, Count: len(pts)}
		if len(pts) > 0 {
			lo, hi, sum := math.Inf(1), math.Inf(-1), 0.0
			for _, p := range pts {
				lo, hi, sum = math.Min(lo, p[1]), math.Max(hi, p[1]), sum+p[1]
			}
			last := pts[len(pts)-1]
			row.Min, row.Max, row.Avg, row.Last = lo, hi, sum/float64(len(pts)), last[1]
			row.LastAt = time.UnixMilli(int64(last[0])).UTC().Format(time.RFC3339)
		}
		if withPoints {
			row.Points = pts
		}
		out.Series = append(out.Series, row)
	}
	return out
}
