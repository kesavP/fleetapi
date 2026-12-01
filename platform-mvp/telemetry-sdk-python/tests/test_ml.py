from datetime import timedelta

import numpy as np
import pyarrow as pa
import pytest

from fleet_telemetry import Incident, ml

from .conftest import T0


def table(rows):
    return pa.table({
        "metric": [r[0] for r in rows],
        "labels": pa.array([list(r[1].items()) for r in rows], pa.map_(pa.string(), pa.string())),
        "time": pa.array([r[2] for r in rows], pa.timestamp("ms", tz="UTC")),
        "value": [float(r[3]) for r in rows],
    })


def at(minutes):
    return T0 + timedelta(minutes=minutes)


def inc(start, end=None, app="/k8s/shop/checkout", resolution="fixed"):
    return Incident(id="i", title="", app=app, severity="critical", state="resolved", source="detected", started_at=start, created_at=start,
                    resolution=resolution, resolved_at=end)


def test_to_matrix_lines_series_up_on_one_grid():
    t = table([("cpu", {"c": "a"}, at(0), 1), ("cpu", {"c": "a"}, at(2), 3), ("cpu", {"c": "b"}, at(1), 5), ("mem", {}, at(1), 7),
               ("cpu", {"c": "a"}, at(9), 99)])  # outside the range: dropped
    m = ml.to_matrix(t, 60, at(0), at(3))
    assert m.features == ['cpu{c="a"}', 'cpu{c="b"}', "mem"]
    assert list(m.times) == [np.datetime64(T0.replace(tzinfo=None) + timedelta(minutes=i), "ms") for i in range(3)]
    np.testing.assert_array_equal(m.values, [[1, np.nan, np.nan], [np.nan, 5, 7], [3, np.nan, np.nan]])
    f = m.fill()
    np.testing.assert_array_equal(f.values, [[1, 0, 0], [1, 5, 7], [3, 5, 7]])
    merged = ml.to_matrix(t, 60, at(0), at(3), keep_labels=[])
    assert merged.features == ["cpu", "mem"] and merged.values[1, 0] == 5


def test_counters_become_rates_and_a_reset_is_not_negative():
    t = table([("req_total", {}, at(i), v) for i, v in enumerate([100, 160, 220, 10, 70])] + [("cpu", {}, at(i), 0.5) for i in range(5)])
    m = ml.to_matrix(t, 60, at(0), at(5)).rate()
    np.testing.assert_allclose(m.values[1:, 1], [1, 1, 10 / 60, 1])
    assert np.isnan(m.values[0, 1]) and (m.values[:, 0] == 0.5).all(), "gauges are left alone"


def test_windows_and_their_times():
    m = ml.Matrix(np.array([np.datetime64("2026-11-23T10:00") + np.timedelta64(i, "m") for i in range(10)]).astype("datetime64[ms]"),
                  ["a"], np.arange(10, dtype=float)[:, None])
    X, starts, ends = ml.windows(m, size=4, stride=3)
    assert X.shape == (3, 4, 1) and X[1, :, 0].tolist() == [3, 4, 5, 6]
    assert str(starts[1]) == "2026-11-23T10:03:00.000" and str(ends[1]) == "2026-11-23T10:07:00.000"
    assert ml.windows(m, size=20)[0].shape == (0, 20, 1)


def test_labels_overlap_horizon_app_and_noise():
    base = np.datetime64(T0.replace(tzinfo=None), "ms")
    starts = base + np.arange(0, 60, 10).astype("timedelta64[m]")
    ends = starts + np.timedelta64(10, "m")
    incidents = [inc(at(22), at(28)),                                       # in window 20-30
                 inc(at(45), at(46), app="/k8s/shop/cart"),                 # another app
                 inc(at(52), at(55), resolution="false_positive")]          # noise
    y = ml.label_windows(starts, ends, incidents, app="/k8s/shop/checkout")
    assert y.tolist() == [0, 0, 1, 0, 0, 0]
    y = ml.label_windows(starts, ends, incidents, app="/k8s/shop/checkout", horizon=timedelta(minutes=10))
    assert y.tolist() == [0, 1, 1, 0, 0, 0], "a window ending less than 10m before the start (20 -> 22) is an early warning; 10 -> 22 is not"
    y = ml.label_windows(starts, ends, incidents, app="/k8s/shop/checkout", horizon=timedelta(minutes=15))
    assert y.tolist() == [1, 1, 1, 0, 0, 0]
    assert ml.label_windows(starts, ends, incidents).tolist() == [0, 0, 1, 0, 1, 0], "no app: every real incident"
    open_one = [inc(at(41), None)]
    assert ml.label_windows(starts, ends, open_one, now=at(60)).tolist() == [0, 0, 0, 0, 1, 1], "unresolved lasts until now"


def test_time_split_leaves_no_step_in_two_splits():
    base = np.datetime64("2026-11-23T10:00", "ms")
    starts = base + np.arange(100).astype("timedelta64[m]")
    ends = starts + np.timedelta64(10, "m")  # windows of 10 steps, stride 1: neighbours overlap
    s = ml.time_split(starts, ends, train=0.6, val=0.2)
    assert ends[s.train].max() <= starts[s.val].min() and ends[s.val].max() <= starts[s.test].min()
    assert len(s.train) == 60 and len(s.val) == 20 - 9 and len(s.test) == 20 - 9
    with pytest.raises(ValueError):
        ml.time_split(starts, ends, train=0.9, val=0.2)


def test_build_dataset_end_to_end_on_the_fake_hub(client, hub, monkeypatch):
    def incidents(start=None, end=None, include_noise=False):
        return [inc(at(40), at(50))]
    monkeypatch.setattr(client.export, "incidents", incidents)
    ds = ml.build_dataset(client, ["cpu", "req_total"], T0, at(60), step=60, window=10, stride=5, app="/k8s/shop/checkout",
                          keep_labels=["container_id"])
    gauge_q = next(q for p, q, _ in hub.exports() if q["metric"] == ["cpu"])
    counter_q = next(q for p, q, _ in hub.exports() if q["metric"] == ["req_total"])
    assert gauge_q["agg"] == ["avg"] and counter_q["agg"] == ["last"], "counters are folded by their last value"
    assert ds.features == ['cpu{container_id="a"}', 'cpu{container_id="b"}', 'req_total{container_id="a"}']
    assert ds.X.shape == (11, 10, 3) and ds.X.dtype == np.float32
    np.testing.assert_allclose(ds.X[0, 1:, 2], 1.0)  # 60 a minute = 1/s
    # windows [5i, 5i+10) minutes; the incident is [40, 50): windows 7, 8 and 9 (window 10 starts as it is resolved)
    assert ds.y.tolist() == [0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 0]
    train, val, test = ds.split()
    assert len(train) and len(set(train) & set(test)) == 0


def test_one_applications_pods_averaged_into_one_feature():
    t = table([("cpu", {"container_id": "/k8s/shop/checkout-7d9f8-x2bq4/app"}, at(0), 1),
               ("cpu", {"container_id": "/k8s/shop/checkout-7d9f8-k8m2n/app"}, at(0), 3),
               ("cpu", {"container_id": "/k8s/shop/checkout-worker-1/app"}, at(0), 50),  # another workload sharing the prefix
               ("cpu", {"container_id": "/k8s/shop/cart-5c6b7-k8m2n/app"}, at(0), 100)])
    m = ml.to_matrix(t, 60, at(0), at(1), keep_labels=[], series_filter=ml.app_series("/k8s/shop/checkout"))
    assert m.features == ["cpu"]
    assert m.values[0, 0] == 2.0, "checkout's two pods, not checkout-worker's, not cart's"
    keep = ml.app_series("/k8s/shop/db")
    assert keep("x", {"container_id": "/k8s/shop/db-0/postgres"}) and keep("x", {"container_id": "/k8s/shop/db-x7k2p/agent"})
    assert not keep("x", {"container_id": "/k8s/shop/db-migrate-0/app"}) and not keep("x", {"container_id": "/k8s/shop/db"[:-1] + "x-0/a"})
    assert ml.to_matrix(t, 60, at(0), at(1), series_filter=lambda m, l: False).features == []


def test_the_example_trains_and_reports_on_a_synthetic_dataset():
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location("train_anomaly", Path(__file__).resolve().parents[1] / "examples" / "train_anomaly.py")
    ex = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ex)
    rng = np.random.default_rng(0)
    n, w = 400, 30
    y = (np.arange(n) % 10 == 0).astype(np.int64)
    X = rng.normal(size=(n, w, 2)).astype(np.float32)
    X[y == 1, -5:, 0] += 4  # incidents show up in the last steps of feature 0
    starts = np.datetime64("2026-11-01T00:00", "ms") + (np.arange(n) * 5).astype("timedelta64[m]")
    ds = ml.Dataset(X=X, y=y, starts=starts, ends=starts + np.timedelta64(w, "m"), features=["a", "b"])
    r = ex.train(ds)
    assert r["test"]["recall"] > 0.8 and r["test"]["precision"] > 0.8
