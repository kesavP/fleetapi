"""AsyncClient: the same behaviour as Client, awaited."""

import asyncio
from datetime import timedelta

import pyarrow.parquet as pq
import pytest

from fleet_telemetry import APIError, AsyncClient, ExportIncomplete, LogRecord, RateLimited, ml

from .conftest import KEY, PROJECT, T0


def run(coro_fn, hub, **kw):
    async def main():
        async with AsyncClient(hub.url, PROJECT, KEY, retries=2, **kw) as c:
            return await coro_fn(c)
    return asyncio.run(main())


def test_search_describe_and_incidents(hub):
    async def go(c):
        logs = await c.logs.search(service="/k8s/shop/checkout", severity="error", since=timedelta(hours=2))
        spans = await c.traces.search(status="error", root_only=True)
        trace = await c.traces.get("4bf92f3577b34da6a3ce929d0e0e4736")
        series = await c.metrics.series("x", match={"job": "a"})
        r = await c.metrics.query("cpu", step=60, rate=True)
        d = await c.export.describe()
        incidents = await c.export.incidents("2026-11-01T00:00:00Z")
        return logs, spans, trace, series, r, d, incidents
    logs, spans, trace, series, r, d, incidents = run(go, hub)
    assert isinstance(logs[0], LogRecord) and logs[0].severity == "ERROR"
    assert spans[0].duration_ms == 1250 and trace[1].parent_span_id == "00f067aa0ba902b7"
    assert series == [{"container_id": "/k8s/shop/checkout-7d9f8-x2bq4/app"}] and r.series[0].points[1][1] == 0.5
    assert "metrics" in d["datasets"] and incidents[0].resolve_seconds == 2400


def test_errors(hub):
    async def go():
        async with AsyncClient(hub.url, PROJECT, "not-the-key-00000001", retries=0) as c:
            await c.logs.search()
    with pytest.raises(APIError) as e:
        asyncio.run(go())
    assert e.value.status == 403 and "not-the-key" not in str(e.value)


def test_export_chunks_split_busy_and_short(hub):
    seen = []

    async def go(c):
        ex = c.export.logs(T0, T0 + timedelta(hours=3), chunk=timedelta(hours=1), progress=lambda ch, n: seen.append(n))
        assert len(await ex.chunks()) == 3
        assert await ex.count() == 2 * 3  # the fixture counts 2 per chunk
        t = await ex.to_arrow()
        chunks = [ch async for ch, _ in c.export.logs(T0, T0 + timedelta(minutes=30)).tables()]
        return t, chunks
    t, chunks = run(go, hub)
    assert t.num_rows == 180 and seen == [60, 60, 60] and len(set(t.column("time").to_pylist())) == 180
    assert len(chunks) == 1

    hub.max_rows = 25
    assert run(lambda c: c.export.logs(T0, T0 + timedelta(hours=1)).to_arrow(), hub).num_rows == 60
    hub.max_rows = 1_000_000

    hub.busy = 2
    assert run(lambda c: c.export.logs(T0, T0 + timedelta(minutes=10)).to_arrow(), hub).num_rows == 10
    hub.busy = 10
    with pytest.raises(RateLimited):
        run(lambda c: c.export.logs(T0, T0 + timedelta(minutes=10)).to_arrow(), hub)
    hub.busy = 0

    hub.short = 1
    assert run(lambda c: c.export.logs(T0, T0 + timedelta(minutes=10)).to_arrow(), hub).num_rows == 10
    hub.short = 10
    with pytest.raises(ExportIncomplete):
        run(lambda c: c.export.logs(T0, T0 + timedelta(minutes=10)).to_arrow(), hub)


def test_export_parquet_resumes(hub, tmp_path):
    paths = run(lambda c: c.export.logs(T0, T0 + timedelta(hours=2), chunk=timedelta(hours=1)).to_parquet(tmp_path), hub)
    assert len(paths) == 2 and pq.read_table(tmp_path).num_rows == 120
    n = len(hub.exports())
    paths[0].unlink()
    run(lambda c: c.export.logs(T0, T0 + timedelta(hours=2), chunk=timedelta(hours=1)).to_parquet(tmp_path), hub)
    assert len(hub.exports()) == n + 1


def test_build_dataset_async(hub, monkeypatch):
    from .test_ml import at, inc

    async def go(c):
        async def incidents(start=None, end=None, include_noise=False):
            return [inc(at(40), at(50))]
        monkeypatch.setattr(c.export, "incidents", incidents)
        return await ml.build_dataset_async(c, ["cpu", "req_total"], T0, at(60), step=60, window=10, stride=5, app="/k8s/shop/checkout",
                                            keep_labels=["container_id"])
    ds = run(go, hub)
    assert ds.X.shape == (11, 10, 3) and ds.y.tolist() == [0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 0]
