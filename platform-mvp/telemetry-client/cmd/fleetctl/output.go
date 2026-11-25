package main

import (
	"encoding/json"
	"fmt"
	"io"
	"math"
	"sort"
	"strings"
	"text/tabwriter"
	"time"

	"github.com/sojoner/kro-lab/platform-mvp/telemetry-client/internal/view"
	"github.com/sojoner/kro-lab/platform-mvp/telemetry-client/models"
)

const maxBody = view.MaxBody

// fieldsOf reads --fields: empty for the default, "all" for every field, or a comma separated list of known ones.
func fieldsOf(spec string, def, all []string) ([]string, error) {
	var names []string
	if s := strings.TrimSpace(spec); s != "" {
		names = strings.Split(s, ",")
	}
	f, err := view.Fields(names, def, all)
	if err != nil {
		return nil, usageError{err.Error()}
	}
	return f, nil
}

func writeJSON(w io.Writer, v any) error {
	b, err := json.Marshal(v)
	if err != nil {
		return err
	}
	_, err = fmt.Fprintf(w, "%s\n", b)
	return err
}

func writeStrings(w io.Writer, output string, xs []string) error {
	if xs == nil {
		xs = []string{}
	}
	sort.Strings(xs)
	if output == "json" {
		return writeJSON(w, xs)
	}
	if len(xs) == 0 {
		_, err := fmt.Fprintln(w, "(none)")
		return err
	}
	_, err := fmt.Fprintln(w, strings.Join(xs, "\n"))
	return err
}

func writeLogs(w io.Writer, output, fieldSpec string, recs []*models.LogRecord) error {
	if output == "json" {
		fields, err := fieldsOf(fieldSpec, view.DefaultLogFields, view.AllLogFields)
		if err != nil {
			return err
		}
		bodyMax := maxBody
		if fieldSpec != "" {
			bodyMax = 0 // asked for explicitly: whole
		}
		return writeJSON(w, view.LogRows(recs, fields, bodyMax))
	}
	if len(recs) == 0 {
		_, err := fmt.Fprintln(w, "(no logs)")
		return err
	}
	tw := tabwriter.NewWriter(w, 0, 2, 2, ' ', 0)
	fmt.Fprintln(tw, "TIME\tSEVERITY\tSERVICE\tBODY")
	for _, r := range recs {
		if r != nil {
			fmt.Fprintf(tw, "%s\t%s\t%s\t%s\n", view.Stamp(r.Time), r.Severity, r.Service, view.Clip(r.Body, maxBody))
		}
	}
	return tw.Flush()
}

func writeSpans(w io.Writer, output, fieldSpec string, spans []*models.Span) error {
	if output == "json" {
		fields, err := fieldsOf(fieldSpec, view.DefaultSpanFields, view.AllSpanFields)
		if err != nil {
			return err
		}
		return writeJSON(w, view.SpanRows(spans, fields))
	}
	if len(spans) == 0 {
		_, err := fmt.Fprintln(w, "(no spans)")
		return err
	}
	tw := tabwriter.NewWriter(w, 0, 2, 2, ' ', 0)
	fmt.Fprintln(tw, "TIME\tTRACE\tSERVICE\tNAME\tDURATION\tSTATUS")
	for _, s := range spans {
		if s != nil {
			fmt.Fprintf(tw, "%s\t%s\t%s\t%s\t%s\t%s\n", view.Stamp(s.Time), s.TraceID, s.Service, s.Name, fmtMs(view.DurationMs(s.DurationNs)), s.StatusCode)
		}
	}
	return tw.Flush()
}

func fmtMs(ms float64) string {
	if ms >= 1000 {
		return fmt.Sprintf("%.2fs", ms/1000)
	}
	return fmt.Sprintf("%.2fms", ms)
}

func writeTrace(w io.Writer, output, fieldSpec string, spans []*models.Span) error {
	if output == "json" {
		fields, err := fieldsOf(fieldSpec, view.DefaultTraceFields, view.AllSpanFields)
		if err != nil {
			return err
		}
		return writeJSON(w, view.TraceRows(spans, fields))
	}
	tree := view.Tree(spans)
	if len(tree) == 0 {
		_, err := fmt.Fprintln(w, "(no spans: the trace is unknown or has expired)")
		return err
	}
	start := time.Time(tree[0].Span.Time)
	for _, n := range tree {
		if t := time.Time(n.Span.Time); t.Before(start) {
			start = t
		}
	}
	tw := tabwriter.NewWriter(w, 0, 2, 2, ' ', 0)
	fmt.Fprintln(tw, "SPAN\tSERVICE\tSTART\tDURATION\tSTATUS")
	for _, n := range tree {
		s := n.Span
		offset := time.Time(s.Time).Sub(start)
		fmt.Fprintf(tw, "%s%s\t%s\t+%s\t%s\t%s\n", strings.Repeat("  ", n.Depth), s.Name, s.Service, fmtMs(float64(offset.Microseconds())/1000),
			fmtMs(view.DurationMs(s.DurationNs)), s.StatusCode)
	}
	return tw.Flush()
}

func labelString(l map[string]string) string {
	keys := make([]string, 0, len(l))
	for k := range l {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	parts := make([]string, len(keys))
	for i, k := range keys {
		parts[i] = fmt.Sprintf("%s=%q", k, l[k])
	}
	return "{" + strings.Join(parts, ", ") + "}"
}

func writeSeries(w io.Writer, output string, series []*models.SeriesInfo) error {
	if output == "json" {
		return writeJSON(w, view.SeriesLabels(series))
	}
	if len(series) == 0 {
		_, err := fmt.Fprintln(w, "(no series)")
		return err
	}
	for _, s := range series {
		if s != nil {
			fmt.Fprintln(w, labelString(s.Labels))
		}
	}
	return nil
}

func writeMetric(w io.Writer, output string, r *models.MetricResult) error {
	if r == nil {
		r = &models.MetricResult{}
	}
	if output == "json" {
		type series struct {
			Labels map[string]string `json:"labels"`
			Points [][2]float64      `json:"points"` // [unix ms, value]
		}
		out := struct {
			Series    []series `json:"series"`
			Truncated bool     `json:"truncated"`
		}{Series: []series{}, Truncated: r.Truncated}
		for _, s := range r.Series {
			if s == nil {
				continue
			}
			ps := make([][2]float64, 0, len(s.Points))
			for _, p := range s.Points {
				if p != nil {
					ps = append(ps, [2]float64{float64(p.T), p.V})
				}
			}
			out.Series = append(out.Series, series{Labels: s.Labels, Points: ps})
		}
		return writeJSON(w, out)
	}
	if len(r.Series) == 0 {
		_, err := fmt.Fprintln(w, "(no data)")
		return err
	}
	tw := tabwriter.NewWriter(w, 0, 2, 2, ' ', 0)
	fmt.Fprintln(tw, "SERIES\tPOINTS\tMIN\tMAX\tLAST\tLAST AT")
	for _, s := range r.Series {
		if s == nil || len(s.Points) == 0 {
			continue
		}
		lo, hi := math.Inf(1), math.Inf(-1)
		var last *models.Point
		for _, p := range s.Points {
			if p == nil {
				continue
			}
			lo, hi = math.Min(lo, p.V), math.Max(hi, p.V)
			if last == nil || p.T > last.T {
				last = p
			}
		}
		if last == nil {
			continue
		}
		fmt.Fprintf(tw, "%s\t%d\t%g\t%g\t%g\t%s\n", labelString(s.Labels), len(s.Points), lo, hi, last.V,
			time.UnixMilli(last.T).UTC().Format("2006-01-02T15:04:05Z"))
	}
	if err := tw.Flush(); err != nil {
		return err
	}
	if r.Truncated {
		_, err := fmt.Fprintln(w, "(truncated: narrow with --match or a shorter range)")
		return err
	}
	return nil
}
