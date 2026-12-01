package server

import (
	"context"
	"errors"
	"fmt"
	"io"
	"log/slog"
	"net/http"
	"strconv"
	"strings"
	"sync"
	"time"

	"github.com/sojoner/kro-lab/platform-mvp/telemetry-ingest/incident"
	"github.com/sojoner/kro-lab/platform-mvp/telemetry-ingest/store"
)

// Export serves bulk export, for training models on a project's data (the Python SDK reads it):
//
//	GET /api/v1/projects/{project}/export                 what can be exported: the datasets, their columns, the formats and the limits
//	GET /api/v1/projects/{project}/export/{dataset}       logs, spans or metrics for [from, to), streamed as arrow (default), parquet or ndjson
//	GET /api/v1/projects/{project}/export/{dataset}/count how many rows that export has (whatever the size), to plan the ranges
//	GET /api/v1/projects/{project}/export/incidents       the incidents that overlap [from, to), with their timings: the labels
//
// It takes an EXPORT key (exportKeys in the projects file): a read key gets 403, since an export reads a project's history in a few calls.
// Each export is counted first; one over MaxRows is refused (413, with the count) so the caller splits the range, and the count is sent as
// X-Fleet-Rows so the caller can tell a stream that broke off from one that ended. A project runs at most Concurrency exports at a time
// (429 beyond). Every export is logged with its project, dataset, rows and bytes: the usage record.
type Export struct {
	Projects    ExportResolver
	Store       ExportStore
	Incidents   IncidentLister // nil: no incidents dataset
	Log         *slog.Logger
	MaxRange    time.Duration // longest range one call may ask for
	MaxRows     uint64        // most rows one call may return
	Concurrency int           // exports in progress per project

	mu      sync.Mutex
	running map[string]int
}

type ExportResolver interface {
	ExportProject(key string) (string, bool)
}

type ExportStore interface {
	Count(ctx context.Context, q store.ExportQuery) (uint64, error)
	Stream(ctx context.Context, q store.ExportQuery, format string, w io.Writer) (int64, error)
}

type IncidentLister interface {
	Between(ctx context.Context, project string, from, to time.Time) ([]incident.Incident, error)
}

var exportContentTypes = map[string]string{
	"arrow":   "application/vnd.apache.arrow.stream",
	"parquet": "application/vnd.apache.parquet",
	"ndjson":  "application/x-ndjson",
}

const (
	maxExportMetrics = 50
	countTimeout     = 60 * time.Second
)

func (e *Export) Register(mux *http.ServeMux) {
	const base = "GET /api/v1/projects/{project}/export"
	mux.HandleFunc(base, e.auth(e.describe))
	mux.HandleFunc(base+"/{dataset}", e.auth(e.export))
	mux.HandleFunc(base+"/{dataset}/count", e.auth(e.count))
}

func (e *Export) auth(fn func(w http.ResponseWriter, r *http.Request, project string)) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Cache-Control", "no-store")
		key := apiKey(r)
		if key == "" {
			writeJSON(w, http.StatusUnauthorized, map[string]string{"error": "missing API key"})
			return
		}
		project, ok := e.Projects.ExportProject(key)
		if !ok || project != r.PathValue("project") {
			writeJSON(w, http.StatusForbidden, map[string]string{"error": "this key cannot export that project (export needs an export key)"})
			return
		}
		fn(w, r, project)
	}
}

func (e *Export) describe(w http.ResponseWriter, _ *http.Request, _ string) {
	datasets := map[string]any{}
	for name, cols := range store.ExportDatasets {
		datasets[name] = map[string]any{"columns": cols}
	}
	if e.Incidents != nil {
		datasets["incidents"] = map[string]any{"columns": []store.ExportColumn{}, "formats": []string{"json"}}
	}
	writeJSON(w, http.StatusOK, map[string]any{"data": map[string]any{
		"datasets":          datasets,
		"formats":           []string{"arrow", "parquet", "ndjson"},
		"max_range_seconds": int64(e.MaxRange / time.Second),
		"max_rows":          e.MaxRows,
		"concurrency":       e.Concurrency,
		"range":             "half-open: from is included, to is not",
	}})
}

// acquire takes one of the project's export slots; release gives it back.
func (e *Export) acquire(project string) bool {
	e.mu.Lock()
	defer e.mu.Unlock()
	if e.running == nil {
		e.running = map[string]int{}
	}
	if e.running[project] >= e.Concurrency {
		return false
	}
	e.running[project]++
	return true
}

func (e *Export) release(project string) {
	e.mu.Lock()
	defer e.mu.Unlock()
	if e.running[project]--; e.running[project] <= 0 {
		delete(e.running, project)
	}
}

// query reads an export's parameters.
func (e *Export) query(r *http.Request, project, dataset string) (store.ExportQuery, error) {
	v := r.URL.Query()
	q := store.ExportQuery{Project: project, Dataset: dataset}
	fromS := v.Get("from")
	if fromS == "" {
		return q, paramError("from is required (RFC 3339 or unix seconds)")
	}
	var err error
	if q.From, err = parseTime(fromS); err != nil {
		return q, paramError("from: " + err.Error())
	}
	q.To = time.Now().UTC()
	if s := v.Get("to"); s != "" {
		if q.To, err = parseTime(s); err != nil {
			return q, paramError("to: " + err.Error())
		}
	}
	if !q.From.Before(q.To) {
		return q, paramError("from must be before to")
	}
	if q.To.Sub(q.From) > e.MaxRange {
		return q, paramError(fmt.Sprintf("the range is longer than %s: split it", e.MaxRange))
	}
	q.Service = strings.TrimSpace(v.Get("service"))
	switch dataset {
	case "logs":
		q.Severity = strings.TrimSpace(v.Get("severity"))
	case "spans":
		q.Name = strings.TrimSpace(v.Get("name"))
		if s := strings.ToLower(strings.TrimSpace(v.Get("status"))); s != "" {
			if s != "ok" && s != "error" && s != "unset" {
				return q, paramError("status must be ok, error or unset")
			}
			q.Status = strings.ToUpper(s)
		}
		q.RootOnly = v.Get("root") == "true"
	case "metrics":
		for _, m := range v["metric"] {
			for _, name := range strings.Split(m, ",") {
				if name = strings.TrimSpace(name); name != "" {
					q.Metrics = append(q.Metrics, name)
				}
			}
		}
		if len(q.Metrics) == 0 || len(q.Metrics) > maxExportMetrics {
			return q, paramError(fmt.Sprintf("metric is required: 1 to %d metric names (repeat it, or separate with commas)", maxExportMetrics))
		}
		if q.Match, err = matchers(r); err != nil {
			return q, err
		}
		if q.StepSec, err = intParam(r, "step", 0, 0, maxStepSec); err != nil {
			return q, err
		}
		q.Agg = v.Get("agg")
		if _, ok := store.ExportAggs[q.Agg]; q.Agg != "" && !ok {
			return q, paramError("agg must be avg, min, max or last")
		}
		if q.Agg != "" && q.StepSec == 0 {
			return q, paramError("agg needs step")
		}
	}
	return q, nil
}

func (e *Export) count(w http.ResponseWriter, r *http.Request, project string) {
	dataset := r.PathValue("dataset")
	if _, ok := store.ExportDatasets[dataset]; !ok {
		writeJSON(w, http.StatusNotFound, map[string]string{"error": "no such dataset: logs, spans or metrics"})
		return
	}
	q, err := e.query(r, project, dataset)
	if err != nil {
		writeJSON(w, http.StatusBadRequest, map[string]string{"error": err.Error()})
		return
	}
	ctx, cancel := context.WithTimeout(r.Context(), countTimeout)
	defer cancel()
	rows, err := e.Store.Count(ctx, q)
	if err != nil {
		e.Log.Error("export count failed", "project", project, "dataset", dataset, "error", err)
		writeJSON(w, http.StatusBadGateway, map[string]string{"error": "the store could not count the export"})
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"data": map[string]any{"rows": rows, "max_rows": e.MaxRows}})
}

func (e *Export) export(w http.ResponseWriter, r *http.Request, project string) {
	dataset := r.PathValue("dataset")
	if dataset == "incidents" && e.Incidents != nil {
		e.incidents(w, r, project)
		return
	}
	if _, ok := store.ExportDatasets[dataset]; !ok {
		writeJSON(w, http.StatusNotFound, map[string]string{"error": "no such dataset: logs, spans, metrics or incidents"})
		return
	}
	format := r.URL.Query().Get("format")
	if format == "" {
		format = "arrow"
	}
	if _, ok := exportContentTypes[format]; !ok {
		writeJSON(w, http.StatusBadRequest, map[string]string{"error": "format must be arrow, parquet or ndjson"})
		return
	}
	q, err := e.query(r, project, dataset)
	if err != nil {
		writeJSON(w, http.StatusBadRequest, map[string]string{"error": err.Error()})
		return
	}
	if !e.acquire(project) {
		w.Header().Set("Retry-After", "5")
		writeJSON(w, http.StatusTooManyRequests, map[string]string{"error": fmt.Sprintf("this project already runs %d exports; retry when one ends", e.Concurrency)})
		return
	}
	defer e.release(project)

	start := time.Now()
	cctx, cancel := context.WithTimeout(r.Context(), countTimeout)
	rows, err := e.Store.Count(cctx, q)
	cancel()
	if err != nil {
		e.Log.Error("export count failed", "project", project, "dataset", dataset, "error", err)
		writeJSON(w, http.StatusBadGateway, map[string]string{"error": "the store could not count the export"})
		return
	}
	if rows > e.MaxRows {
		writeJSON(w, http.StatusRequestEntityTooLarge, map[string]any{
			"error": fmt.Sprintf("%d rows, more than the %d one export may return: split the range", rows, e.MaxRows), "rows": rows})
		return
	}
	w.Header().Set("Content-Type", exportContentTypes[format])
	w.Header().Set("X-Fleet-Rows", strconv.FormatUint(rows, 10))
	w.Header().Set("X-Fleet-Range", q.From.Format(time.RFC3339Nano)+"/"+q.To.Format(time.RFC3339Nano))
	w.Header().Set("Content-Disposition", fmt.Sprintf(`attachment; filename="%s-%s-%s.%s"`, project, dataset, q.From.Format("20060102T150405Z"), ext(format)))
	w.WriteHeader(http.StatusOK)
	n, err := e.Store.Stream(r.Context(), q, format, flushWriter{w})
	attrs := []any{"project", project, "dataset", dataset, "format", format, "rows", rows, "bytes", n, "ms", time.Since(start).Milliseconds()}
	if err != nil {
		// The status is sent: the stream ends short, and the caller sees fewer rows than X-Fleet-Rows.
		e.Log.Error("export broke off", append(attrs, "error", err)...)
		return
	}
	e.Log.Info("export", attrs...)
}

func ext(format string) string {
	if format == "arrow" {
		return "arrows"
	}
	return format
}

func (e *Export) incidents(w http.ResponseWriter, r *http.Request, project string) {
	v := r.URL.Query()
	from, to := time.Time{}, time.Now().UTC()
	var err error
	if s := v.Get("from"); s != "" {
		if from, err = parseTime(s); err != nil {
			writeJSON(w, http.StatusBadRequest, map[string]string{"error": "from: " + err.Error()})
			return
		}
	}
	if s := v.Get("to"); s != "" {
		if to, err = parseTime(s); err != nil {
			writeJSON(w, http.StatusBadRequest, map[string]string{"error": "to: " + err.Error()})
			return
		}
	}
	if !from.Before(to) {
		writeJSON(w, http.StatusBadRequest, map[string]string{"error": "from must be before to"})
		return
	}
	ctx, cancel := context.WithTimeout(r.Context(), queryTimeout)
	defer cancel()
	list, err := e.Incidents.Between(ctx, project, from, to)
	if err != nil {
		e.Log.Error("incident export failed", "project", project, "error", err)
		writeJSON(w, http.StatusInternalServerError, map[string]string{"error": "the incidents could not be read"})
		return
	}
	if list == nil {
		list = []incident.Incident{}
	}
	e.Log.Info("export", "project", project, "dataset", "incidents", "format", "json", "rows", len(list))
	writeJSON(w, http.StatusOK, map[string]any{"data": list})
}

// flushWriter sends each piece as it comes, so a long export reaches the caller while it runs.
type flushWriter struct{ w http.ResponseWriter }

func (f flushWriter) Write(p []byte) (int, error) {
	n, err := f.w.Write(p)
	if err == nil {
		err = http.NewResponseController(f.w).Flush()
		if errors.Is(err, http.ErrNotSupported) {
			err = nil
		}
	}
	return n, err
}
