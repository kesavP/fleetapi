"""A fake hub: the search, describe, count and incident routes answer with the fixtures telemetry-ingest's tests write from its real handlers
(../telemetry-client/testdata), and the export routes stream rows made up for the requested range, as Arrow or Parquet, with the
X-Fleet-Rows count. Behaviours a test needs (too large, busy, broken off) are switches on the hub."""

from __future__ import annotations

import io
import json
import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

FIXTURES = Path(__file__).resolve().parents[2] / "telemetry-client" / "testdata"
KEY = "us-export-key-000001"
PROJECT = "us"
T0 = datetime(2026, 11, 23, 10, 0, tzinfo=timezone.utc)

FIXTURE_ROUTES = {
    "logs": "searchLogs", "logs/services": "listLogServices", "traces": "searchSpans", "traces/services": "listTraceServices",
    "metrics": "listMetrics", "metrics/series": "listSeries", "metrics/query_range": "queryRange", "export": "describeExport",
    "export/incidents": "exportIncidents", "export/logs/count": "countLogs", "export/spans/count": "countSpans",
    "export/metrics/count": "countMetrics",
}


def parse_t(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def log_rows(start: datetime, end: datetime) -> pa.Table:
    """One log a minute, on the minute, in [start, end)."""
    t = start.replace(second=0, microsecond=0)
    if t < start:
        t += timedelta(minutes=1)
    times = []
    while t < end:
        times.append(t)
        t += timedelta(minutes=1)
    n = len(times)
    return pa.table({
        "time": pa.array(times, pa.timestamp("ns", tz="UTC")),
        "service": ["/k8s/shop/checkout"] * n,
        "severity": ["ERROR"] * n,
        "severity_number": pa.array([17] * n, pa.uint8()),
        "body": [f"line {x:%H:%M}" for x in times],
        "trace_id": [""] * n, "span_id": [""] * n,
        "resource": pa.array([[("k8s.pod", "p1")]] * n, pa.map_(pa.string(), pa.string())),
        "attributes": pa.array([[("log.source", "stdout")]] * n, pa.map_(pa.string(), pa.string())),
    })


def metric_rows(start: datetime, end: datetime, names: list[str], step: int) -> pa.Table:
    """Per step: cpu (a gauge, 0.5 on series a, 1.5 on b) and req_total (a counter growing 60 a minute)."""
    step = step or 15
    t, rows = start, []
    while t < end:
        minutes = (t - T0).total_seconds() / 60
        for name in names:
            if name == "cpu":
                rows.append((name, [("container_id", "a"), ("job", "x")], t, 0.5))
                rows.append((name, [("container_id", "b"), ("job", "x")], t, 1.5))
            elif name == "req_total":
                rows.append((name, [("container_id", "a"), ("job", "x")], t, 1000 + 60 * minutes))
        t += timedelta(seconds=step)
    return pa.table({
        "metric": [r[0] for r in rows],
        "labels": pa.array([r[1] for r in rows], pa.map_(pa.string(), pa.string())),
        "time": pa.array([r[2] for r in rows], pa.timestamp("ms", tz="UTC")),
        "value": pa.array([r[3] for r in rows], pa.float64()),
    })


@dataclass
class Hub:
    url: str = ""
    asks: list = field(default_factory=list)
    max_rows: int = 1_000_000
    busy: int = 0           # answer 429 this many times
    short: int = 0          # send this many streams that end early
    max_range: int = 86400

    def exports(self) -> list:
        return [a for a in self.asks if "/export/" in a[0] and not a[0].endswith(("/count", "/incidents"))]


class Handler(BaseHTTPRequestHandler):
    hub: Hub

    def log_message(self, *a):  # quiet
        pass

    def _json(self, code: int, body: object, headers: dict | None = None):
        b = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):  # noqa: N802
        u = urlparse(self.path)
        q = parse_qs(u.query)
        self.hub.asks.append((u.path, q, self.headers.get("X-API-Key")))
        prefix = f"/api/v1/projects/{PROJECT}/"
        if self.headers.get("X-API-Key") != KEY or not u.path.startswith(prefix):
            return self._json(403, {"error": "this key cannot read that project"})
        rest = u.path[len(prefix):]
        if rest in FIXTURE_ROUTES:
            body = json.loads((FIXTURES / f"{FIXTURE_ROUTES[rest]}.json").read_text())
            if rest == "export":
                body["data"]["max_range_seconds"] = self.hub.max_range
            return self._json(200, body)
        if rest.startswith("traces/"):
            return self._json(200, json.loads((FIXTURES / "getTrace.json").read_text()))
        if rest in ("export/logs", "export/metrics"):
            if self.hub.busy:
                self.hub.busy -= 1
                return self._json(429, {"error": "busy"}, {"Retry-After": "0"})
            start, end = parse_t(q["from"][0]), parse_t(q["to"][0])
            if rest == "export/logs":
                table = log_rows(start, end)
            else:
                table = metric_rows(start, end, q.get("metric", []), int(q.get("step", ["0"])[0]))
            if table.num_rows > self.hub.max_rows:
                return self._json(413, {"error": f"{table.num_rows} rows: split the range", "rows": table.num_rows})
            buf = io.BytesIO()
            fmt = q.get("format", ["arrow"])[0]
            if fmt == "parquet":
                pq.write_table(table, buf)
                ctype = "application/vnd.apache.parquet"
            else:
                with pa.ipc.new_stream(buf, table.schema) as w:
                    w.write_table(table)
                ctype = "application/vnd.apache.arrow.stream"
            data = buf.getvalue()
            rows = table.num_rows
            if self.hub.short:
                self.hub.short -= 1
                rows += 1  # the stream will hold one row fewer than announced
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("X-Fleet-Rows", str(rows))
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        return self._json(404, {"error": "not found"})


@pytest.fixture
def hub():
    h = Hub()
    handler = type("H", (Handler,), {"hub": h})
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    h.url = f"http://127.0.0.1:{srv.server_address[1]}"
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    yield h
    srv.shutdown()
    srv.server_close()


@pytest.fixture
def client(hub):
    from fleet_telemetry import Client

    with Client(hub.url, PROJECT, KEY, retries=2) as c:
        yield c
