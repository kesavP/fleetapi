"""What the search calls return, as typed records read from the hub's JSON."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


def _time(s: str | None) -> datetime | None:
    if not s:
        return None
    # The hub writes RFC 3339 with up to nanoseconds; Python keeps microseconds.
    s = s.replace("Z", "+00:00")
    if "." in s:
        head, rest = s.split(".", 1)
        frac, tz = rest, ""
        for sep in ("+", "-"):
            if sep in rest:
                frac, tz = rest.split(sep, 1)
                tz = sep + tz
                break
        s = f"{head}.{frac[:6].ljust(6, '0')}{tz}"
    t = datetime.fromisoformat(s)
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


@dataclass(frozen=True, slots=True)
class LogRecord:
    time: datetime
    service: str
    severity: str
    severity_number: int
    body: str
    trace_id: str = ""
    span_id: str = ""
    resource: dict[str, str] = field(default_factory=dict)
    attributes: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_json(cls, d: dict[str, Any]) -> LogRecord:
        return cls(time=_time(d["time"]), service=d.get("service", ""), severity=d.get("severity", ""),  # type: ignore[arg-type]
                   severity_number=int(d.get("severity_number", 0)), body=d.get("body", ""), trace_id=d.get("trace_id", ""),
                   span_id=d.get("span_id", ""), resource=d.get("resource_attributes") or {}, attributes=d.get("log_attributes") or {})


@dataclass(frozen=True, slots=True)
class Span:
    time: datetime
    trace_id: str
    span_id: str
    name: str
    service: str
    duration_ns: int
    status: str
    parent_span_id: str = ""
    kind: str = ""
    status_message: str = ""
    resource: dict[str, str] = field(default_factory=dict)
    attributes: dict[str, str] = field(default_factory=dict)

    @property
    def duration_ms(self) -> float:
        return self.duration_ns / 1e6

    @classmethod
    def from_json(cls, d: dict[str, Any]) -> Span:
        return cls(time=_time(d["time"]), trace_id=d.get("trace_id", ""), span_id=d.get("span_id", ""), name=d.get("name", ""),  # type: ignore[arg-type]
                   service=d.get("service", ""), duration_ns=int(d.get("duration_ns", 0)), status=d.get("status_code", ""),
                   parent_span_id=d.get("parent_span_id", ""), kind=d.get("kind", ""), status_message=d.get("status_message", ""),
                   resource=d.get("resource_attributes") or {}, attributes=d.get("span_attributes") or {})


@dataclass(frozen=True, slots=True)
class MetricSeries:
    labels: dict[str, str]
    points: list[tuple[datetime, float]]


@dataclass(frozen=True, slots=True)
class MetricResult:
    series: list[MetricSeries]
    truncated: bool

    @classmethod
    def from_json(cls, d: dict[str, Any] | None) -> MetricResult:
        d = d or {}
        series = [MetricSeries(labels=s.get("labels") or {},
                               points=[(datetime.fromtimestamp(p["t"] / 1000, tz=timezone.utc), float(p["v"])) for p in s.get("points") or []])
                  for s in d.get("series") or []]
        return cls(series=series, truncated=bool(d.get("truncated")))

    def to_pandas(self):  # pragma: no cover - thin
        import pandas as pd

        rows = [{"time": t, "value": v, **s.labels} for s in self.series for t, v in s.points]
        return pd.DataFrame(rows)


# Resolutions that say the incident was not a real one: left out of labels by default.
NOISE = frozenset({"false_positive", "duplicate"})


@dataclass(frozen=True, slots=True)
class Incident:
    id: str
    title: str
    app: str
    severity: str
    state: str
    source: str
    started_at: datetime
    created_at: datetime
    resolution: str = ""
    acknowledged_at: datetime | None = None
    mitigated_at: datetime | None = None
    resolved_at: datetime | None = None
    closed_at: datetime | None = None
    reopened: int = 0
    detect_seconds: int | None = None
    acknowledge_seconds: int | None = None
    mitigate_seconds: int | None = None
    resolve_seconds: int | None = None

    @property
    def is_noise(self) -> bool:
        """A false positive or a duplicate: not a real incident to learn from."""
        return self.resolution in NOISE

    @property
    def start(self) -> datetime:
        return self.started_at or self.created_at

    @classmethod
    def from_json(cls, d: dict[str, Any]) -> Incident:
        t = d.get("timing") or {}
        return cls(id=d["id"], title=d.get("title", ""), app=d.get("app", ""), severity=d.get("severity", ""), state=d.get("state", ""),
                   source=d.get("source", ""), started_at=_time(d.get("started_at")), created_at=_time(d.get("created_at")),  # type: ignore[arg-type]
                   resolution=d.get("resolution", ""), acknowledged_at=_time(d.get("acknowledged_at")),
                   mitigated_at=_time(d.get("mitigated_at")), resolved_at=_time(d.get("resolved_at")), closed_at=_time(d.get("closed_at")),
                   reopened=int(d.get("reopened", 0)), detect_seconds=t.get("detect_seconds"), acknowledge_seconds=t.get("acknowledge_seconds"),
                   mitigate_seconds=t.get("mitigate_seconds"), resolve_seconds=t.get("resolve_seconds"))
