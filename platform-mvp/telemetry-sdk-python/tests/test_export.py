from datetime import timedelta

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from fleet_telemetry import ExportIncomplete, RateLimited

from .conftest import T0


def test_a_range_is_exported_in_chunks_that_share_no_row(client, hub):
    seen = []
    ex = client.export.logs(T0, T0 + timedelta(hours=3), service="/k8s/shop/checkout", chunk=timedelta(hours=1),
                            progress=lambda c, n: seen.append(n))
    assert len(ex.chunks()) == 3
    t = ex.to_arrow()
    assert t.num_rows == 180 and seen == [60, 60, 60]
    times = t.column("time").to_pylist()
    assert len(set(times)) == 180 and times == sorted(times)
    assert len(hub.exports()) == 3
    path, q, _ = hub.exports()[0]
    assert q["service"] == ["/k8s/shop/checkout"] and q["format"] == ["arrow"] and q["from"] == ["2026-11-23T10:00:00Z"]
    assert q["to"] == ["2026-11-23T11:00:00Z"]
    df = ex.to_pandas()
    assert df["resource"][0] == {"k8s.pod": "p1"} and str(df["time"].dt.tz) == "UTC"


def test_a_chunk_is_never_longer_than_the_hub_allows(client, hub):
    hub.max_range = 1800
    client.export._described = None
    assert len(client.export.logs(T0, T0 + timedelta(hours=2), chunk=timedelta(hours=1)).chunks()) == 4


def test_a_chunk_that_is_too_large_is_split_until_it_fits(client, hub):
    hub.max_rows = 25
    t = client.export.logs(T0, T0 + timedelta(hours=1)).to_arrow()
    assert t.num_rows == 60
    ok = [q for _, q, _ in hub.exports()]
    assert len(ok) > 3  # 60 rows -> 30 -> 15: the 1h chunk, its halves, and their halves


def test_busy_is_waited_for_and_then_raised(client, hub):
    hub.busy = 2
    assert client.export.logs(T0, T0 + timedelta(minutes=10)).to_arrow().num_rows == 10
    hub.busy = 10
    with pytest.raises(RateLimited):
        client.export.logs(T0, T0 + timedelta(minutes=10)).to_arrow()


def test_a_stream_that_ends_short_is_retried_and_never_returned_short(client, hub):
    hub.short = 1
    assert client.export.logs(T0, T0 + timedelta(minutes=10)).to_arrow().num_rows == 10
    hub.short = 10
    with pytest.raises(ExportIncomplete) as e:
        client.export.logs(T0, T0 + timedelta(minutes=10)).to_arrow()
    assert e.value.expected == 11 and e.value.got == 10


def test_parquet_files_per_chunk_and_an_interrupted_export_resumes(client, hub, tmp_path):
    ex = client.export.logs(T0, T0 + timedelta(hours=2), chunk=timedelta(hours=1))
    paths = ex.to_parquet(tmp_path / "logs")
    assert [p.name for p in paths] == ["logs-20261123T100000000000Z-20261123T110000000000Z.parquet",
                                       "logs-20261123T110000000000Z-20261123T120000000000Z.parquet"]
    assert pq.read_table(tmp_path / "logs").num_rows == 120
    assert not list((tmp_path / "logs").glob("*.part"))
    n = len(hub.exports())
    paths[1].unlink()
    ex.to_parquet(tmp_path / "logs")
    assert len(hub.exports()) == n + 1, "only the missing chunk is fetched again"
    hub.short = 10
    paths[1].unlink()
    with pytest.raises(ExportIncomplete):
        ex.to_parquet(tmp_path / "logs")
    assert not paths[1].exists() and not list((tmp_path / "logs").glob("*.part")), "a short file is not kept"


def test_metrics_export_parameters(client, hub):
    t = client.export.metrics(["cpu", "req_total"], T0, T0 + timedelta(minutes=5), match={"job": "x"}, step=60, agg="last").to_arrow()
    _, q, _ = hub.exports()[-1]
    assert q["metric"] == ["cpu", "req_total"] and q["match"] == ["job=x"] and q["step"] == ["60"] and q["agg"] == ["last"]
    assert t.column_names == ["metric", "labels", "time", "value"] and t.num_rows == 15
    with pytest.raises(ValueError):
        client.export.metrics([], T0, T0 + timedelta(minutes=5))
    with pytest.raises(ValueError):
        client.export.metrics(["cpu"], T0, T0 + timedelta(minutes=5), agg="max")


def test_an_empty_export_is_an_empty_table(client):
    t = client.export.logs(T0 + timedelta(seconds=1), T0 + timedelta(seconds=30)).to_arrow()
    assert isinstance(t, pa.Table) and t.num_rows == 0
