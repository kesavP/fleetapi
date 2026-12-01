"""The hand-written API: Client (sync) and AsyncClient (async), one hub, one project, one key.

Each call is one operation of the generated layer (fleet_telemetry.lowlevel, generated from the API description), run with retries, its
errors raised as the SDK's exceptions, and its answer turned into the SDK's records. An operation is described once (the _op_* functions:
which generated module, its arguments, how to read its answer) and run by Client or awaited by AsyncClient.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from types import ModuleType
from typing import Any, Callable, Sequence

from ._generated.api.export import describe_export, export_incidents
from ._generated.api.logs import list_log_services, search_logs
from ._generated.api.metrics import list_metrics, list_series, query_range
from ._generated.api.traces import get_trace, list_trace_services, search_spans
from ._generated.models.search_spans_status import SearchSpansStatus
from ._http import RawClient, Transport, as_utc, iso, raw_client, resolve_key, time_range
from .errors import ConfigError
from .export import AsyncExport, Export, ProgressFn
from .models import Incident, LogRecord, MetricResult, Span

_PROJECT = re.compile(r"^[a-z0-9]([-a-z0-9]{0,61}[a-z0-9])?$")
_TRACE_ID = re.compile(r"^[0-9a-fA-F]{32}$")

# Every operation of the API description and the method that calls it, on Client and AsyncClient alike; a test checks the two match.
OPERATIONS = {
    "searchLogs": "logs.search", "listLogServices": "logs.services",
    "searchSpans": "traces.search", "listTraceServices": "traces.services", "getTrace": "traces.get",
    "listMetrics": "metrics.names", "listSeries": "metrics.series", "queryRange": "metrics.query",
    "describeExport": "export.describe", "exportLogs": "export.logs", "exportSpans": "export.spans", "exportMetrics": "export.metrics",
    "countLogs": "export.logs(...).count", "countSpans": "export.spans(...).count", "countMetrics": "export.metrics(...).count",
    "exportIncidents": "export.incidents",
}


@dataclass(frozen=True)
class _Op:
    module: ModuleType
    args: tuple
    kwargs: dict[str, Any]
    read: Callable[[Any], Any]


def _data(parsed: Any) -> Any:
    """The data of an answer ({"data": ...}), as plain JSON values."""
    d = parsed.to_dict().get("data")
    return d if d is not None else []


def _matchers(match: dict[str, str] | None) -> list[str] | None:
    if not match:
        return None
    for k in match:
        if not k or "=" in k:
            raise ValueError(f"a label name, not {k!r}")
    return [f"{k}={v}" for k, v in match.items()]


def _op_search_logs(project: str, service: str | None, severity: str | None, text: str | None, trace_id: str | None,
                    since: timedelta | None, start: datetime | str | None, end: datetime | str | None, limit: int) -> _Op:
    s, e = time_range(since, start, end)
    return _Op(search_logs, (project,), dict(service=service, severity=severity, q=text, trace_id=trace_id, from_=iso(s), to=iso(e),
                                             limit=limit), lambda p: [LogRecord.from_json(d) for d in _data(p)])


def _op_services(module: ModuleType, project: str, since: timedelta | None, start: datetime | str | None,
                 end: datetime | str | None) -> _Op:
    s, e = time_range(since, start, end)
    return _Op(module, (project,), dict(from_=iso(s), to=iso(e)), lambda p: list(_data(p)))


def _op_search_spans(project: str, service: str | None, name: str | None, status: str | None, min_duration: timedelta | None,
                     root_only: bool, since: timedelta | None, start: datetime | str | None, end: datetime | str | None, limit: int) -> _Op:
    s, e = time_range(since, start, end)
    return _Op(search_spans, (project,), dict(
        service=service, name=name, status=SearchSpansStatus(status.lower()) if status else None,
        min_duration_ms=int(min_duration.total_seconds() * 1000) if min_duration else None, root=True if root_only else None,
        from_=iso(s), to=iso(e), limit=limit), lambda p: [Span.from_json(d) for d in _data(p)])


def _op_get_trace(project: str, trace_id: str) -> _Op:
    if not _TRACE_ID.match(trace_id or ""):
        raise ValueError("a trace id is 32 hex characters")
    return _Op(get_trace, (project, trace_id.lower()), {}, lambda p: [Span.from_json(d) for d in _data(p)])


def _op_series(project: str, name: str, match: dict[str, str] | None, limit: int) -> _Op:
    return _Op(list_series, (project,), dict(name=name, match=_matchers(match), limit=limit),
               lambda p: [d.get("labels") or {} for d in _data(p)])


def _op_query(project: str, name: str, match: dict[str, str] | None, step: int, rate: bool, from_zero: bool,
              since: timedelta | None, start: datetime | str | None, end: datetime | str | None) -> _Op:
    if rate and not step:
        raise ValueError("rate needs a step")
    s, e = time_range(since, start, end)
    return _Op(query_range, (project,), dict(name=name, match=_matchers(match), step=step, rate=True if rate else None,
                                             from_zero=True if from_zero else None, from_=iso(s), to=iso(e)),
               lambda p: MetricResult.from_json(p.to_dict().get("data")))


def _op_incidents(project: str, start: datetime | str | None, end: datetime | str | None, include_noise: bool) -> _Op:
    def read(p: Any) -> list[Incident]:
        out = [Incident.from_json(d) for d in _data(p)]
        return out if include_noise else [i for i in out if not i.is_noise]
    return _Op(export_incidents, (project,), dict(from_=iso(as_utc(start)) if start else None, to=iso(as_utc(end)) if end else None), read)


def _export_params(dataset: str, **p: Any) -> dict[str, Any]:
    if dataset == "spans" and p.get("status"):
        p["status"] = p["status"].lower()
    if dataset == "spans":
        p["root"] = True if p.get("root") else None
    return p


def _metric_params(metrics: Sequence[str] | str, match: dict[str, str] | None, step: int, agg: str | None) -> dict[str, Any]:
    names = [metrics] if isinstance(metrics, str) else list(metrics)
    if not 1 <= len(names) <= 50:
        raise ValueError("1 to 50 metric names")
    if agg and not step:
        raise ValueError("agg needs a step")
    return {"metric": names, "match": _matchers(match), "step": step or None, "agg": agg}


class _ClientBase:
    def __init__(self, hub: str, project: str, key: str | None, timeout: float, retries: int, httpx_args: dict[str, Any] | None,
                 verify_ssl: Any):
        if not _PROJECT.match(project or ""):
            raise ConfigError(f"the project must be a DNS label such as shop, not {project!r}")
        self.project = project
        self._t = Transport(raw_client(hub, resolve_key(key), timeout=timeout, httpx_args=httpx_args, verify_ssl=verify_ssl), retries)

    @property
    def raw(self) -> RawClient:
        """The generated layer's AuthenticatedClient, with this hub and key: for fleet_telemetry.lowlevel operations."""
        return self._t.raw

    def __repr__(self) -> str:
        return f"{type(self).__name__}({self._t.raw._base_url!r}, project={self.project!r})"


class Client(_ClientBase):
    """A project's telemetry on a hub.

        from fleet_telemetry import Client
        with Client("https://hub.example.com", "shop") as c:              # the key from FLEET_API_KEY_FILE
            c.logs.search(service="/k8s/shop/checkout", severity="error", since=timedelta(hours=1))
            table = c.export.metrics(["container_resources_cpu_usage_seconds_total"], start, end, step=60).to_arrow()

    The search calls take a read key; export takes an export key (which reads as well). The key is sent in the X-API-Key header and kept
    nowhere else; it is never in a repr or an error. httpx_args go to the httpx client (a proxy, a transport, certificates).
    """

    def __init__(self, hub: str, project: str, key: str | None = None, *, timeout: float = 120.0, retries: int = 3,
                 httpx_args: dict[str, Any] | None = None, verify_ssl: Any = True):
        super().__init__(hub, project, key, timeout, retries, httpx_args, verify_ssl)
        self.logs = Logs(self)
        self.traces = Traces(self)
        self.metrics = Metrics(self)
        self.export = ExportAPI(self)

    def _run(self, op: _Op) -> Any:
        return op.read(self._t.call(op.module, *op.args, **op.kwargs))

    def __enter__(self) -> Client:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        if self._t.raw._client is not None:
            self._t.raw._client.close()


class AsyncClient(_ClientBase):
    """Client for asyncio: the same calls, awaited.

        async with AsyncClient("https://hub.example.com", "shop") as c:
            errors = await c.logs.search(service="/k8s/shop/checkout", severity="error")
            table = await c.export.logs(start, end).to_arrow()
            async for chunk, t in c.export.spans(start, end).tables(): ...
    """

    def __init__(self, hub: str, project: str, key: str | None = None, *, timeout: float = 120.0, retries: int = 3,
                 httpx_args: dict[str, Any] | None = None, verify_ssl: Any = True):
        super().__init__(hub, project, key, timeout, retries, httpx_args, verify_ssl)
        self.logs = AsyncLogs(self)
        self.traces = AsyncTraces(self)
        self.metrics = AsyncMetrics(self)
        self.export = AsyncExportAPI(self)

    async def _run(self, op: _Op) -> Any:
        return op.read(await self._t.acall(op.module, *op.args, **op.kwargs))

    async def __aenter__(self) -> AsyncClient:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        if self._t.raw._async_client is not None:
            await self._t.raw._async_client.aclose()


# ---- logs, traces, metrics

class Logs:
    def __init__(self, c: Client):
        self._c = c

    def search(self, *, service: str | None = None, severity: str | None = None, text: str | None = None, trace_id: str | None = None,
               since: timedelta | None = None, start: datetime | str | None = None, end: datetime | str | None = None,
               limit: int = 100) -> list[LogRecord]:
        """Log records, newest first (at most 1000)."""
        return self._c._run(_op_search_logs(self._c.project, service, severity, text, trace_id, since, start, end, limit))

    def services(self, *, since: timedelta | None = None, start: datetime | str | None = None, end: datetime | str | None = None) -> list[str]:
        """The application ids that sent logs in the range."""
        return self._c._run(_op_services(list_log_services, self._c.project, since, start, end))


class AsyncLogs:
    def __init__(self, c: AsyncClient):
        self._c = c

    async def search(self, *, service: str | None = None, severity: str | None = None, text: str | None = None,
                     trace_id: str | None = None, since: timedelta | None = None, start: datetime | str | None = None,
                     end: datetime | str | None = None, limit: int = 100) -> list[LogRecord]:
        return await self._c._run(_op_search_logs(self._c.project, service, severity, text, trace_id, since, start, end, limit))

    async def services(self, *, since: timedelta | None = None, start: datetime | str | None = None,
                       end: datetime | str | None = None) -> list[str]:
        return await self._c._run(_op_services(list_log_services, self._c.project, since, start, end))


class Traces:
    def __init__(self, c: Client):
        self._c = c

    def search(self, *, service: str | None = None, name: str | None = None, status: str | None = None, min_duration: timedelta | None = None,
               root_only: bool = False, since: timedelta | None = None, start: datetime | str | None = None, end: datetime | str | None = None,
               limit: int = 100) -> list[Span]:
        """Spans, newest first (at most 1000). status: ok, error or unset."""
        return self._c._run(_op_search_spans(self._c.project, service, name, status, min_duration, root_only, since, start, end, limit))

    def get(self, trace_id: str) -> list[Span]:
        """One trace's spans."""
        return self._c._run(_op_get_trace(self._c.project, trace_id))

    def services(self, *, since: timedelta | None = None, start: datetime | str | None = None, end: datetime | str | None = None) -> list[str]:
        return self._c._run(_op_services(list_trace_services, self._c.project, since, start, end))


class AsyncTraces:
    def __init__(self, c: AsyncClient):
        self._c = c

    async def search(self, *, service: str | None = None, name: str | None = None, status: str | None = None,
                     min_duration: timedelta | None = None, root_only: bool = False, since: timedelta | None = None,
                     start: datetime | str | None = None, end: datetime | str | None = None, limit: int = 100) -> list[Span]:
        return await self._c._run(_op_search_spans(self._c.project, service, name, status, min_duration, root_only, since, start, end,
                                                   limit))

    async def get(self, trace_id: str) -> list[Span]:
        return await self._c._run(_op_get_trace(self._c.project, trace_id))

    async def services(self, *, since: timedelta | None = None, start: datetime | str | None = None,
                       end: datetime | str | None = None) -> list[str]:
        return await self._c._run(_op_services(list_trace_services, self._c.project, since, start, end))


class Metrics:
    def __init__(self, c: Client):
        self._c = c

    def names(self) -> list[str]:
        return self._c._run(_Op(list_metrics, (self._c.project,), {}, lambda p: list(_data(p))))

    def series(self, name: str, *, match: dict[str, str] | None = None, limit: int = 100) -> list[dict[str, str]]:
        """A metric's label sets."""
        return self._c._run(_op_series(self._c.project, name, match, limit))

    def query(self, name: str, *, match: dict[str, str] | None = None, step: int = 0, rate: bool = False, from_zero: bool = False,
              since: timedelta | None = None, start: datetime | str | None = None, end: datetime | str | None = None) -> MetricResult:
        """A metric's values over the range (for long ranges and training data, use export.metrics)."""
        return self._c._run(_op_query(self._c.project, name, match, step, rate, from_zero, since, start, end))


class AsyncMetrics:
    def __init__(self, c: AsyncClient):
        self._c = c

    async def names(self) -> list[str]:
        return await self._c._run(_Op(list_metrics, (self._c.project,), {}, lambda p: list(_data(p))))

    async def series(self, name: str, *, match: dict[str, str] | None = None, limit: int = 100) -> list[dict[str, str]]:
        return await self._c._run(_op_series(self._c.project, name, match, limit))

    async def query(self, name: str, *, match: dict[str, str] | None = None, step: int = 0, rate: bool = False, from_zero: bool = False,
                    since: timedelta | None = None, start: datetime | str | None = None, end: datetime | str | None = None) -> MetricResult:
        return await self._c._run(_op_query(self._c.project, name, match, step, rate, from_zero, since, start, end))


# ---- export

def _describe_op(project: str) -> _Op:
    return _Op(describe_export, (project,), {}, lambda p: p.to_dict().get("data") or {})


def _seconds(d: dict[str, Any]) -> timedelta:
    return timedelta(seconds=int(d.get("max_range_seconds") or 3600))


class ExportAPI:
    """Bulk export (needs an export key)."""

    def __init__(self, c: Client):
        self._c = c
        self._described: dict[str, Any] | None = None

    def describe(self) -> dict[str, Any]:
        """The datasets and their columns, the formats and the limits (max_range_seconds, max_rows, concurrency)."""
        if self._described is None:
            self._described = self._c._run(_describe_op(self._c.project))
        return self._described  # type: ignore[return-value]

    def max_range(self) -> timedelta:
        return _seconds(self.describe())

    def logs(self, start: datetime | str, end: datetime | str | None = None, *, service: str | None = None, severity: str | None = None,
             chunk: timedelta | None = None, progress: ProgressFn | None = None) -> Export:
        s, e = time_range(None, start, end)
        return Export(self._c, "logs", s, e, _export_params("logs", service=service, severity=severity), chunk, progress)

    def spans(self, start: datetime | str, end: datetime | str | None = None, *, service: str | None = None, name: str | None = None,
              status: str | None = None, root_only: bool = False, chunk: timedelta | None = None, progress: ProgressFn | None = None) -> Export:
        s, e = time_range(None, start, end)
        return Export(self._c, "spans", s, e, _export_params("spans", service=service, name=name, status=status, root=root_only), chunk,
                      progress)

    def metrics(self, metrics: Sequence[str] | str, start: datetime | str, end: datetime | str | None = None, *,
                match: dict[str, str] | None = None, step: int = 0, agg: str | None = None, chunk: timedelta | None = None,
                progress: ProgressFn | None = None) -> Export:
        """Metric samples with their labels: columns metric, labels, time, value. With step (seconds), one row per series and step,
        folded by agg: avg (default), min, max, or last (for a counter; work its rate out from consecutive values)."""
        s, e = time_range(None, start, end)
        return Export(self._c, "metrics", s, e, _metric_params(metrics, match, step, agg), chunk, progress)

    def incidents(self, start: datetime | str | None = None, end: datetime | str | None = None, *,
                  include_noise: bool = False) -> list[Incident]:
        """The incidents that overlap the range, oldest first, with their timings: the labels. False positives and duplicates are left out
        unless include_noise."""
        return self._c._run(_op_incidents(self._c.project, start, end, include_noise))


class AsyncExportAPI:
    def __init__(self, c: AsyncClient):
        self._c = c
        self._described: dict[str, Any] | None = None

    async def describe(self) -> dict[str, Any]:
        if self._described is None:
            self._described = await self._c._run(_describe_op(self._c.project))
        return self._described  # type: ignore[return-value]

    async def max_range(self) -> timedelta:
        return _seconds(await self.describe())

    def logs(self, start: datetime | str, end: datetime | str | None = None, *, service: str | None = None, severity: str | None = None,
             chunk: timedelta | None = None, progress: ProgressFn | None = None) -> AsyncExport:
        s, e = time_range(None, start, end)
        return AsyncExport(self._c, "logs", s, e, _export_params("logs", service=service, severity=severity), chunk, progress)

    def spans(self, start: datetime | str, end: datetime | str | None = None, *, service: str | None = None, name: str | None = None,
              status: str | None = None, root_only: bool = False, chunk: timedelta | None = None,
              progress: ProgressFn | None = None) -> AsyncExport:
        s, e = time_range(None, start, end)
        return AsyncExport(self._c, "spans", s, e, _export_params("spans", service=service, name=name, status=status, root=root_only),
                           chunk, progress)

    def metrics(self, metrics: Sequence[str] | str, start: datetime | str, end: datetime | str | None = None, *,
                match: dict[str, str] | None = None, step: int = 0, agg: str | None = None, chunk: timedelta | None = None,
                progress: ProgressFn | None = None) -> AsyncExport:
        s, e = time_range(None, start, end)
        return AsyncExport(self._c, "metrics", s, e, _metric_params(metrics, match, step, agg), chunk, progress)

    async def incidents(self, start: datetime | str | None = None, end: datetime | str | None = None, *,
                        include_noise: bool = False) -> list[Incident]:
        return await self._c._run(_op_incidents(self._c.project, start, end, include_noise))
