package view

import (
	"strings"
	"testing"

	"github.com/sojoner/kro-lab/platform-mvp/telemetry-client/models"
)

func TestTreeHandlesOrphansAndCycles(t *testing.T) {
	sp := func(id, parent string) *models.Span { return &models.Span{SpanID: id, ParentSpanID: parent} }
	tree := Tree([]*models.Span{sp("c", "b"), sp("a", ""), sp("b", "a"), sp("o", "missing"), sp("x", "y"), sp("y", "x"), nil})
	var got []string
	for _, n := range tree {
		got = append(got, strings.Repeat(">", n.Depth)+n.Span.SpanID)
	}
	if strings.Join(got, " ") != "a >b >>c o x >y" && strings.Join(got, " ") != "a >b >>c o y >x" {
		t.Fatalf("%v", got)
	}
}

func TestFields(t *testing.T) {
	if f, _ := Fields(nil, DefaultLogFields, AllLogFields); len(f) != 4 {
		t.Fatal(f)
	}
	if f, _ := Fields([]string{"all"}, DefaultLogFields, AllLogFields); len(f) != len(AllLogFields) {
		t.Fatal(f)
	}
	if f, err := Fields([]string{" body", "trace_id"}, DefaultLogFields, AllLogFields); err != nil || strings.Join(f, ",") != "body,trace_id" {
		t.Fatal(f, err)
	}
	if _, err := Fields([]string{"password"}, DefaultLogFields, AllLogFields); err == nil || !strings.Contains(err.Error(), `unknown field "password"`) {
		t.Fatal(err)
	}
}

func TestMetricOfSummarizesEachSeries(t *testing.T) {
	r := &models.MetricResult{Truncated: true, Series: []*models.MetricSeries{
		{Labels: map[string]string{"a": "1"}, Points: []*models.Point{{T: 120_000, V: 4}, {T: 60_000, V: 1}, nil, {T: 180_000, V: 1}}},
		{Labels: map[string]string{"a": "2"}},
		nil,
	}}
	m := MetricOf(r, false)
	if !m.Truncated || len(m.Series) != 2 {
		t.Fatalf("%+v", m)
	}
	s := m.Series[0]
	if s.Count != 3 || s.Min != 1 || s.Max != 4 || s.Avg != 2 || s.Last != 1 || s.LastAt != "1970-01-01T00:03:00Z" || s.Points != nil {
		t.Fatalf("%+v", s)
	}
	if m.Series[1].Count != 0 || m.Series[1].LastAt != "" {
		t.Fatalf("an empty series has no summary: %+v", m.Series[1])
	}
	if p := MetricOf(r, true).Series[0].Points; len(p) != 3 || p[0][0] != 60_000 {
		t.Fatalf("points, oldest first: %v", p)
	}
	if m := MetricOf(nil, true); m.Series == nil || len(m.Series) != 0 {
		t.Fatal("no result is no series, not null")
	}
}
