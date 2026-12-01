"""The client: one hub, one project, one key."""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any, Sequence

import httpx

from ._http import Transport, as_utc, iso, join, resolve_key, time_range
from .errors import ConfigError
from .export import Export, ProgressFn
from .models import Incident, LogRecord, MetricResult, Span

_PROJECT = re.compile(r"^[a-z0-9]([-a-z0-9]{0,61}[a-z0-9])?$")
_TRACE_ID = re.compile(r"^[0-9a-fA-F]{32}$")

# Every operation of the API description (api/openapi.json) and the method that calls it; a test checks the two match.
OPERATIONS = {
    "searchLogs": "logs.search", "listLogServices": "logs.services",
    "searchSpans": "traces.search", "listTraceServices": "traces.services", "getTrace": "traces.get",
    "listMetrics": "metrics.names", "listSeries": "metrics.series", "queryRange": "metrics.query",
    "describeExport": "export.describe", "exportLogs": "export.logs", "exportSpans": "export.spans", "exportMetrics": "export.metrics",
    "countLogs": "export.logs(...).count", "countSpans": "export.spans(...).count", "countMetrics": "export.metrics(...).count",
    "exportIncidents": "export.incidents",
}


class Client:
    """A project's telemetry on a hub.

        from fleet_telemetry import Client
        c = Client("https://hub.example.com", "shop")              # the key from FLEET_API_KEY_FILE
        c.logs.search(service="/k8s/shop/checkout", severity="error", since=timedelta(hours=1))
        table = c.export.metrics(["container_resources_cpu_usage_seconds_total"], start, end, step=60).to_arrow()

    The search calls take a read key; export takes an export key (which reads as well). The key is sent in the X-API-Key header and kept
    nowhere else; it is never in a repr or an error.
    """

    def __init__(self, hub: str, project: str, key: str | None = None, *, timeout: float = 120.0, retries: int = 3,
                 http_client: httpx.Client | None = None):
        if not _PROJECT.match(project or ""):
            raise ConfigError(f"the project must be a DNS label such as shop, not {project!r}")
        self.project = project
        self._t = Transport(hub, resolve_key(key), timeout=timeout, retries=retries, http_client=http_client)
        self.logs = Logs(self)
        self.traces = Traces(self)
        self.metrics = Metrics(self)
        self.export = ExportAPI(self)

    def __repr__(self) -> str:
        return f"Client({self._t.base!r}, project={self.project!r})"

    def __enter__(self) -> Client:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        self._t.close()

    def _p(self, rest: str) -> str:
        return f"/projects/{self.project}/{rest}"


class Logs:
    def __init__(self, c: Client):
        self._c = c

    def search(self, *, service: str | None = None, severity: str | None = None, text: str | None = None, trace_id: str | None = None,
               since: timedelta | None = None, start: datetime | str | None = None, end: datetime | str | None = None,
               limit: int = 100) -> list[LogRecord]:
        """Log records, newest first (at most 1000)."""
        s, e = time_range(since, start, end)
        data = self._c._t.get_json(self._c._p("logs"), {"service": service, "severity": severity, "q": text, "trace_id": trace_id,
                                                         "from": iso(s), "to": iso(e), "limit": limit})
        return [LogRecord.from_json(d) for d in data or []]

    def services(self, *, since: timedelta | None = None, start: datetime | str | None = None, end: datetime | str | None = None) -> list[str]:
        """The application ids that sent logs in the range."""
        s, e = time_range(since, start, end)
        return list(self._c._t.get_json(self._c._p("logs/services"), {"from": iso(s), "to": iso(e)}) or [])


class Traces:
    def __init__(self, c: Client):
        self._c = c

    def search(self, *, service: str | None = None, name: str | None = None, status: str | None = None, min_duration: timedelta | None = None,
               root_only: bool = False, since: timedelta | None = None, start: datetime | str | None = None, end: datetime | str | None = None,
               limit: int = 100) -> list[Span]:
        """Spans, newest first (at most 1000). status: ok, error or unset."""
        s, e = time_range(since, start, end)
        data = self._c._t.get_json(self._c._p("traces"), {
            "service": service, "name": name, "status": status.lower() if status else None,
            "min_duration_ms": int(min_duration.total_seconds() * 1000) if min_duration else None, "root": root_only,
            "from": iso(s), "to": iso(e), "limit": limit})
        return [Span.from_json(d) for d in data or []]

    def get(self, trace_id: str) -> list[Span]:
        """One trace's spans."""
        if not _TRACE_ID.match(trace_id or ""):
            raise ValueError("a trace id is 32 hex characters")
        return [Span.from_json(d) for d in self._c._t.get_json(self._c._p("traces/" + trace_id.lower())) or []]

    def services(self, *, since: timedelta | None = None, start: datetime | str | None = None, end: datetime | str | None = None) -> list[str]:
        s, e = time_range(since, start, end)
        return list(self._c._t.get_json(self._c._p("traces/services"), {"from": iso(s), "to": iso(e)}) or [])


def _matchers(match: dict[str, str] | None) -> list[str] | None:
    if not match:
        return None
    for k in match:
        if not k or "=" in k:
            raise ValueError(f"a label name, not {k!r}")
    return [f"{k}={v}" for k, v in match.items()]


class Metrics:
    def __init__(self, c: Client):
        self._c = c

    def names(self) -> list[str]:
        return list(self._c._t.get_json(self._c._p("metrics")) or [])

    def series(self, name: str, *, match: dict[str, str] | None = None, limit: int = 100) -> list[dict[str, str]]:
        """A metric's label sets."""
        data = self._c._t.get_json(self._c._p("metrics/series"), {"name": name, "match": _matchers(match), "limit": limit})
        return [d.get("labels") or {} for d in data or []]

    def query(self, name: str, *, match: dict[str, str] | None = None, step: int = 0, rate: bool = False, from_zero: bool = False,
              since: timedelta | None = None, start: datetime | str | None = None, end: datetime | str | None = None) -> MetricResult:
        """A metric's values over the range (for long ranges and training data, use export.metrics)."""
        if rate and not step:
            raise ValueError("rate needs a step")
        s, e = time_range(since, start, end)
        return MetricResult.from_json(self._c._t.get_json(self._c._p("metrics/query_range"), {
            "name": name, "match": _matchers(match), "step": step, "rate": rate, "from_zero": from_zero, "from": iso(s), "to": iso(e)}))


class ExportAPI:
    """Bulk export (needs an export key)."""

    def __init__(self, c: Client):
        self._c = c
        self._described: dict[str, Any] | None = None

    def describe(self) -> dict[str, Any]:
        """The datasets and their columns, the formats and the limits (max_range_seconds, max_rows, concurrency)."""
        if self._described is None:
            self._described = self._c._t.get_json(self._c._p("export"))
        return self._described  # type: ignore[return-value]

    def max_range(self) -> timedelta:
        return timedelta(seconds=int(self.describe().get("max_range_seconds") or 3600))

    def _range(self, start: datetime | str, end: datetime | str | None) -> tuple[datetime, datetime]:
        return time_range(None, start, end)

    def logs(self, start: datetime | str, end: datetime | str | None = None, *, service: str | None = None, severity: str | None = None,
             chunk: timedelta | None = None, progress: ProgressFn | None = None) -> Export:
        s, e = self._range(start, end)
        return Export(self._c, "logs", s, e, {"service": service, "severity": severity}, chunk, progress)

    def spans(self, start: datetime | str, end: datetime | str | None = None, *, service: str | None = None, name: str | None = None,
              status: str | None = None, root_only: bool = False, chunk: timedelta | None = None, progress: ProgressFn | None = None) -> Export:
        s, e = self._range(start, end)
        return Export(self._c, "spans", s, e, {"service": service, "name": name, "status": status.lower() if status else None,
                                               "root": root_only}, chunk, progress)

    def metrics(self, metrics: Sequence[str] | str, start: datetime | str, end: datetime | str | None = None, *,
                match: dict[str, str] | None = None, step: int = 0, agg: str | None = None, chunk: timedelta | None = None,
                progress: ProgressFn | None = None) -> Export:
        """Metric samples with their labels: columns metric, labels, time, value. With step (seconds), one row per series and step,
        folded by agg: avg (default), min, max, or last (for a counter; work its rate out from consecutive values)."""
        names = join(metrics) or []
        if not 1 <= len(names) <= 50:
            raise ValueError("1 to 50 metric names")
        if agg and not step:
            raise ValueError("agg needs a step")
        s, e = self._range(start, end)
        return Export(self._c, "metrics", s, e, {"metric": names, "match": _matchers(match), "step": step or None, "agg": agg}, chunk,
                      progress)

    def incidents(self, start: datetime | str | None = None, end: datetime | str | None = None, *,
                  include_noise: bool = False) -> list[Incident]:
        """The incidents that overlap the range, oldest first, with their timings: the labels. False positives and duplicates are left out
        unless include_noise."""
        data = self._c._t.get_json(self._c._p("export/incidents"), {"from": iso(as_utc(start)) if start else None,
                                                                    "to": iso(as_utc(end)) if end else None})
        out = [Incident.from_json(d) for d in data or []]
        return out if include_noise else [i for i in out if not i.is_noise]

