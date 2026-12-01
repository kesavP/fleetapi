"""Against a real hub with export on and the data hack/platform-mvp/test-telemetry-sdk-e2e.sh writes (three hours from FLEET_E2E_BASE):
checkout logs one a minute (every tenth an error), cart every 6 minutes; a root and a child span a minute; cpu on two containers and a
request counter every 15 s; a checkout incident from base+90m, resolved, and a cart false positive. The hub allows 2h per call and 500
rows per export, so chunking and splitting both happen."""

import os
import time
from datetime import datetime, timedelta, timezone

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

import asyncio

from fleet_telemetry import APIError, AsyncClient, Client, ml

pytestmark = pytest.mark.e2e

HUB = os.environ.get("FLEET_E2E_HUB")


@pytest.fixture(scope="module")
def c():
    if not HUB:
        pytest.skip("FLEET_E2E_HUB is not set (run hack/platform-mvp/test-telemetry-sdk-e2e.sh)")
    client = Client(HUB, os.environ.get("FLEET_E2E_PROJECT", "shop"))
    for _ in range(60):  # the hub may still be starting
        try:
            client.export.describe()
            break
        except APIError:
            time.sleep(1)
    yield client
    client.close()


@pytest.fixture(scope="module")
def base():
    return datetime.fromisoformat(os.environ["FLEET_E2E_BASE"].replace("Z", "+00:00"))


def test_logs_as_arrow_from_clickhouse(c, base):
    assert len(c.export.logs(base, base + timedelta(hours=3)).chunks()) == 3, "an hour a chunk by default"
    ex = c.export.logs(base, base + timedelta(hours=3), chunk=timedelta(hours=3))
    assert len(ex.chunks()) == 2, "never more than the hub allows: 2h a call"
    assert ex.count() == 210
    t = ex.to_arrow()
    assert t.num_rows == 210, "180 checkout and 30 cart, nothing of the other project; the 500-row limit is not hit"
    assert t.column_names == ["time", "service", "severity", "severity_number", "body", "trace_id", "span_id", "resource", "attributes"]
    assert pa.types.is_timestamp(t.schema.field("time").type) and pa.types.is_map(t.schema.field("resource").type)
    times = t.column("time").to_pylist()
    assert times == sorted(times) and len(set(zip(times, t.column("body").to_pylist()))) == 210, "chunks share no row"
    errors = c.export.logs(base, base + timedelta(hours=3), service="/k8s/shop/checkout", severity="error").to_arrow()
    assert errors.num_rows == 18
    df = c.export.logs(base, base + timedelta(minutes=10), service="/k8s/shop/checkout").to_pandas()
    assert len(df) == 10 and df["resource"][0] == {"k8s.pod": "checkout-1"} and df["time"][0] == base


def test_spans_are_split_when_a_range_has_too_many_rows(c, base):
    ex = c.export.spans(base, base + timedelta(hours=3))
    t = ex.to_arrow()  # 360 spans per 3h; a 2h chunk has 240: fits. root+child...
    assert t.num_rows == 360
    roots = c.export.spans(base, base + timedelta(hours=3), root_only=True, status="error").to_arrow()
    assert roots.num_rows == 18 and set(roots.column("name").to_pylist()) == {"POST /checkout"}
    assert roots.column("duration_ns").type == pa.uint64()


def test_metrics_raw_and_per_step_with_their_labels(c, base):
    raw = c.export.metrics(["container_resources_cpu_usage_ratio"], base, base + timedelta(hours=1)).to_arrow()
    assert raw.num_rows == 480 and raw.column_names == ["metric", "labels", "time", "value"]
    # raw cpu over 3h is 1440 rows: over the 500-row limit per call, so the SDK must split the 2h chunks
    assert c.export.metrics(["container_resources_cpu_usage_ratio"], base, base + timedelta(hours=3)).to_arrow().num_rows == 1440
    stepped = c.export.metrics(["container_resources_cpu_usage_ratio", "http_requests_total"], base, base + timedelta(hours=1),
                               step=60, agg="last", match={"job": "node-agent"}).to_arrow()
    assert stepped.num_rows == 180
    assert stepped.schema.field("time").type == raw.schema.field("time").type == pa.timestamp("ms", tz="UTC"), "the same time type, step or not"
    one = c.export.metrics(["container_resources_cpu_usage_ratio"], base, base + timedelta(hours=1), step=300,
                           match={"container_id": "/k8s/shop/checkout/b"}).to_arrow()
    assert one.num_rows == 12 and set(one.column("value").to_pylist()) == {0.75}


def test_parquet_files_resume(c, base, tmp_path):
    ex = c.export.logs(base, base + timedelta(hours=3), chunk=timedelta(hours=1))
    paths = ex.to_parquet(tmp_path)
    assert len(paths) == 3 and pq.read_table(tmp_path).num_rows == 210
    first = paths[0].stat().st_mtime_ns
    ex.to_parquet(tmp_path)
    assert paths[0].stat().st_mtime_ns == first, "a complete file is not fetched again"


def test_incidents_are_the_labels(c, base):
    real = c.export.incidents(base, datetime.now(timezone.utc) + timedelta(minutes=1))
    assert [i.app for i in real] == ["/k8s/shop/checkout"], "the false positive is left out"
    assert real[0].started_at == base + timedelta(minutes=90) and real[0].resolved_at is not None and real[0].resolve_seconds > 0
    both = c.export.incidents(base, include_noise=True)
    assert {i.resolution for i in both} == {"fixed", "false_positive"}


def test_a_training_dataset(c, base):
    ds = ml.build_dataset(c, ["container_resources_cpu_usage_ratio", "http_requests_total"], base, base + timedelta(hours=3), step=60,
                          window=15, stride=15, app="/k8s/shop/checkout", keep_labels=["container_id"])
    assert ds.features == ['container_resources_cpu_usage_ratio{container_id="/k8s/shop/checkout/a"}',
                           'container_resources_cpu_usage_ratio{container_id="/k8s/shop/checkout/b"}',
                           'http_requests_total{container_id="/k8s/shop/checkout/a"}']
    assert ds.X.shape == (12, 15, 3)
    np.testing.assert_allclose(ds.X[:, 1:, 2], 1.0)  # the counter grows 15 every 15 s: 1/s
    # the incident starts at base+90m and is resolved now: windows 6..11 (each 15 min) are in it
    assert ds.y.tolist() == [0] * 6 + [1] * 6
    train, val, test = ds.split(train=0.5, val=0.25)
    assert set(train).isdisjoint(test) and ds.ends[train].max() <= ds.starts[test].min()


def test_a_read_key_cannot_export(c):
    with pytest.raises(APIError) as e:
        Client(HUB, "shop", "0123456789abcdef0123456789abcdef", retries=0).export.describe()
    assert e.value.status == 403


def test_the_async_client_reads_the_same(c, base):
    async def go():
        async with AsyncClient(HUB, os.environ.get("FLEET_E2E_PROJECT", "shop")) as a:
            ex = a.export.logs(base, base + timedelta(hours=3))
            return await ex.count(), await ex.to_arrow(), await a.export.incidents(base)
    n, t, incidents = asyncio.run(go())
    assert n == 210 and t.equals(c.export.logs(base, base + timedelta(hours=3)).to_arrow())
    assert [i.app for i in incidents] == ["/k8s/shop/checkout"]
