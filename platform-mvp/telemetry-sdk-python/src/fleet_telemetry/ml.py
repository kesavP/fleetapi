"""Training data from an export: metrics as aligned windows, incidents as labels, and time-based splits that do not leak.

    from fleet_telemetry import Client, ml
    c = Client(hub, "shop")
    ds = ml.build_dataset(c, ["container_resources_cpu_usage_seconds_total", "container_net_tcp_failed_connects_total"],
                          start, end, step=60, window=30, app="/k8s/shop/checkout", horizon=timedelta(minutes=15))
    train, val, test = ds.split()
    torch_ds = ds.torch(train)          # a torch Dataset of (x [window, features], y)

Labels: a window is 1 when an incident of the application is going on in it, or (with horizon) starts within horizon after it: the
early-warning target. False positives and duplicates are not incidents.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Callable, Sequence

import numpy as np
import pyarrow as pa

from .models import Incident

if TYPE_CHECKING:
    from .client import AsyncClient, Client


def series_key(metric: str, labels: dict[str, str] | Sequence[tuple[str, str]] | None, keep: Sequence[str] | None = None) -> str:
    """A feature's name: metric{label="value",...}, with the labels sorted (only those in keep, when given)."""
    items = dict(labels or {})
    if keep is not None:
        items = {k: v for k, v in items.items() if k in keep}
    if not items:
        return metric
    return metric + "{" + ",".join(f'{k}="{items[k]}"' for k in sorted(items)) + "}"


def _ms(t: datetime) -> int:
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    return int(t.timestamp() * 1000)


@dataclass
class Matrix:
    """Metrics on a regular time grid: values[time, feature]; NaN where a series had no sample in a step."""

    times: np.ndarray  # datetime64[ms], the start of each step
    features: list[str]
    values: np.ndarray  # float64 [len(times), len(features)]

    def fill(self, method: str = "ffill", value: float = 0.0) -> Matrix:
        """Fills the gaps: carry the last value forward (then value before a series' first sample), or a constant."""
        v = self.values.copy()
        if method == "ffill":
            for j in range(v.shape[1]):
                col = v[:, j]
                ok = ~np.isnan(col)
                idx = np.where(ok, np.arange(len(col)), 0)
                np.maximum.accumulate(idx, out=idx)
                filled = col[idx]
                filled[~ok & (np.cumsum(ok) == 0)] = value
                v[:, j] = filled
        elif method == "constant":
            v[np.isnan(v)] = value
        else:
            raise ValueError("method is ffill or constant")
        return Matrix(self.times, self.features, v)

    def rate(self, features: Sequence[str] | None = None, step_seconds: float | None = None) -> Matrix:
        """Turns counters into per-second rates: the increase from the step before (a drop is a counter reset: the new value is the
        increase). Applies to the features named, or to every feature whose metric ends in _total."""
        v = self.values.copy()
        step = step_seconds or (float((self.times[1] - self.times[0]) / np.timedelta64(1, "s")) if len(self.times) > 1 else 1.0)
        for j, f in enumerate(self.features):
            if (features is None and f.split("{", 1)[0].endswith("_total")) or (features is not None and f in features):
                col = self.values[:, j]
                d = np.diff(col, prepend=np.nan)
                d = np.where(d < 0, col, d)
                v[:, j] = d / step
        return Matrix(self.times, self.features, v)


SeriesFilter = Callable[[str, dict], bool]


def app_series(app: str) -> SeriesFilter:
    """A series_filter for one application's containers, whatever their pod. container_id is /k8s/<namespace>/<pod>/<container>, and a
    pod belongs to the application /k8s/<namespace>/<workload> when its name is the workload's and a Deployment, DaemonSet or StatefulSet
    pod suffix (the node agent names applications the same way), so a workload named checkout-worker is not taken for checkout's pods."""
    prefix = re.escape(app.rstrip("/"))
    pod = re.compile(prefix + r"(-[0-9a-f]{1,10}-[bcdfghjklmnpqrstvwxz2456789]{5}|-[bcdfghjklmnpqrstvwxz2456789]{5}|-\d+)?/[^/]+$")

    def keep(_metric: str, labels: dict) -> bool:
        cid = labels.get("container_id", "")
        return cid == app.rstrip("/") or bool(pod.fullmatch(cid))
    return keep


def to_matrix(table: pa.Table, step: int, start: datetime, end: datetime, keep_labels: Sequence[str] | None = None,
              series_filter: SeriesFilter | None = None) -> Matrix:
    """An export of metrics (columns metric, labels, time, value; exported with this step) as a Matrix over [start, end). Only the series
    series_filter(metric, labels) keeps are used; series whose key is the same once only keep_labels are kept are averaged into one
    feature (keep_labels=[] averages each metric over its series, e.g. over an application's pods)."""
    if step <= 0:
        raise ValueError("step must be positive (export the metrics with the same step)")
    t0, t1 = _ms(start) // (step * 1000) * step * 1000, _ms(end)
    grid = np.arange(t0, t1, step * 1000, dtype=np.int64)
    if table.num_rows == 0:
        return Matrix(grid.astype("datetime64[ms]"), [], np.empty((len(grid), 0)))
    metrics = table.column("metric").to_pylist()
    labels = [dict(l or []) for l in table.column("labels").to_pylist()]
    times = table.column("time").cast(pa.timestamp("ms", tz="UTC")).cast(pa.int64()).to_numpy()
    vals = table.column("value").to_numpy(zero_copy_only=False).astype(np.float64)
    if series_filter is not None:
        keep = np.array([series_filter(m, l) for m, l in zip(metrics, labels)], dtype=bool)
        metrics = [m for m, k in zip(metrics, keep) if k]
        labels = [l for l, k in zip(labels, keep) if k]
        times, vals = times[keep], vals[keep]
        if not metrics:
            return Matrix(grid.astype("datetime64[ms]"), [], np.empty((len(grid), 0)))
    keys = [series_key(m, l, keep_labels) for m, l in zip(metrics, labels)]
    features = sorted(set(keys))
    col = {f: j for j, f in enumerate(features)}
    sums = np.zeros((len(grid), len(features)))
    counts = np.zeros((len(grid), len(features)))
    rows = (times - t0) // (step * 1000)
    for r, k, v in zip(rows, keys, vals):
        if 0 <= r < len(grid) and not np.isnan(v):
            sums[r, col[k]] += v
            counts[r, col[k]] += 1
    with np.errstate(invalid="ignore", divide="ignore"):
        values = np.where(counts > 0, sums / np.maximum(counts, 1), np.nan)
    return Matrix(grid.astype("datetime64[ms]"), features, values)


def windows(m: Matrix, size: int, stride: int = 1) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Sliding windows of size steps: X [n, size, features], and each window's start and end (end not included) as datetime64[ms]."""
    if size < 1 or stride < 1:
        raise ValueError("size and stride must be at least 1")
    n = (len(m.times) - size) // stride + 1
    if n <= 0:
        return np.empty((0, size, len(m.features))), np.empty(0, "datetime64[ms]"), np.empty(0, "datetime64[ms]")
    idx = np.arange(n)[:, None] * stride + np.arange(size)[None, :]
    step = m.times[1] - m.times[0] if len(m.times) > 1 else np.timedelta64(0, "ms")
    starts = m.times[idx[:, 0]]
    ends = m.times[idx[:, -1]] + step
    return m.values[idx], starts, ends


def label_windows(starts: np.ndarray, ends: np.ndarray, incidents: Sequence[Incident], *, app: str | None = None,
                  horizon: timedelta = timedelta(0), now: datetime | None = None) -> np.ndarray:
    """1 for a window in which an incident (of app, when given; noise left out) is going on, or which ends at most horizon before one
    starts; else 0. An incident not yet resolved lasts until now."""
    y = np.zeros(len(starts), dtype=np.int64)
    end_of_open = np.datetime64(_ms(now or datetime.now(timezone.utc)), "ms")
    h = np.timedelta64(int(horizon.total_seconds() * 1000), "ms")
    for inc in incidents:
        if inc.is_noise or (app is not None and inc.app != app):
            continue
        a = np.datetime64(_ms(inc.start), "ms")
        b = np.datetime64(_ms(inc.resolved_at), "ms") if inc.resolved_at else end_of_open
        # going on in the window: [a, b) overlaps [start, end); or starting within horizon after the window
        y |= ((a < ends) & (b > starts)) | ((a >= ends) & (a < ends + h))
    return y


@dataclass
class Splits:
    train: np.ndarray
    val: np.ndarray
    test: np.ndarray


def time_split(starts: np.ndarray, ends: np.ndarray, train: float = 0.7, val: float = 0.15) -> Splits:
    """Splits windows by time: the earliest for training, then validation, then test, and drops every window that overlaps the one
    before it in another split, so no step is in two splits."""
    if not (0 < train < 1 and 0 <= val < 1 and train + val < 1):
        raise ValueError("train and val are fractions that add up to less than 1")
    order = np.argsort(starts, kind="stable")
    n = len(order)
    a, b = int(n * train), int(n * (train + val))
    tr, va, te = order[:a], order[a:b], order[b:]

    def after(idx: np.ndarray, boundary: np.datetime64 | None) -> np.ndarray:
        return idx if boundary is None or len(idx) == 0 else idx[starts[idx] >= boundary]

    va = after(va, ends[tr].max() if len(tr) else None)
    te = after(te, ends[va].max() if len(va) else (ends[tr].max() if len(tr) else None))
    return Splits(train=tr, val=va, test=te)


@dataclass
class Dataset:
    """Windows of metrics and their labels, ready to train on."""

    X: np.ndarray  # [n, window, features], float32
    y: np.ndarray  # [n], int64
    starts: np.ndarray
    ends: np.ndarray
    features: list[str]
    incidents: list[Incident] = field(default_factory=list)

    def split(self, train: float = 0.7, val: float = 0.15) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        s = time_split(self.starts, self.ends, train, val)
        return s.train, s.val, s.test

    def torch(self, indices: np.ndarray | None = None):
        """A torch.utils.data.Dataset of (x float32 [window, features], y int64). Needs PyTorch."""
        try:
            import torch
            from torch.utils.data import TensorDataset
        except ImportError as e:  # pragma: no cover - depends on the environment
            raise ImportError("Dataset.torch needs PyTorch: pip install 'fleet-telemetry[torch]'") from e
        idx = np.arange(len(self.y)) if indices is None else indices
        return TensorDataset(torch.from_numpy(np.ascontiguousarray(self.X[idx], dtype=np.float32)), torch.from_numpy(self.y[idx]))


def _split_metrics(metrics: Sequence[str]) -> tuple[list[str], list[str]]:
    """Gauges and counters (_total): counters are folded per step by their last value, whose step-to-step increase is the rate."""
    return [m for m in metrics if not m.endswith("_total")], [m for m in metrics if m.endswith("_total")]


def make_dataset(tables: Sequence[pa.Table], incidents: Sequence[Incident], start: datetime, end: datetime, *, step: int = 60,
                 window: int = 30, stride: int = 1, app: str | None = None, horizon: timedelta = timedelta(0),
                 keep_labels: Sequence[str] | None = None, series_filter: SeriesFilter | None = None, fill: str = "ffill") -> Dataset:
    """A Dataset from metrics already exported at step (gauges with any agg, counters with agg="last") and the incidents: lined up,
    counters turned into rates, cut into windows and labelled. build_dataset and build_dataset_async fetch and call this."""
    tables = [t for t in tables if t.num_rows]
    table = pa.concat_tables(tables, promote_options="default") if tables else pa.table({})
    m = to_matrix(table, step, start, end, keep_labels, series_filter).fill(fill).rate()
    m = Matrix(m.times, m.features, np.nan_to_num(m.values, nan=0.0))
    X, starts, ends = windows(m, window, stride)
    y = label_windows(starts, ends, incidents, app=app, horizon=horizon)
    return Dataset(X=X.astype(np.float32), y=y, starts=starts, ends=ends, features=m.features, incidents=list(incidents))


def build_dataset(client: Client, metrics: Sequence[str], start: datetime, end: datetime, *, step: int = 60, window: int = 30,
                  stride: int = 1, match: dict[str, str] | None = None, app: str | None = None, horizon: timedelta = timedelta(0),
                  keep_labels: Sequence[str] | None = None, series_filter: SeriesFilter | None = None, agg: str = "avg",
                  fill: str = "ffill") -> Dataset:
    """Exports the metrics at step seconds, lines them up, turns counters (_total) into rates, cuts windows of window steps and labels
    them with the incidents of app (all incidents when app is None). Gauges are folded per step by agg; counters always by their last
    value, whose step-to-step increase is the rate. keep_labels picks the labels that tell features apart; series_filter picks the
    series (ml.app_series(app) keeps one application's containers, whatever their pod)."""
    gauges, counters = _split_metrics(metrics)
    tables = []
    if gauges:
        tables.append(client.export.metrics(gauges, start, end, match=match, step=step, agg=agg).to_arrow())
    if counters:
        tables.append(client.export.metrics(counters, start, end, match=match, step=step, agg="last").to_arrow())
    return make_dataset(tables, client.export.incidents(start, end), start, end, step=step, window=window, stride=stride, app=app,
                        horizon=horizon, keep_labels=keep_labels, series_filter=series_filter, fill=fill)


async def build_dataset_async(client: AsyncClient, metrics: Sequence[str], start: datetime, end: datetime, *, step: int = 60,
                              window: int = 30, stride: int = 1, match: dict[str, str] | None = None, app: str | None = None,
                              horizon: timedelta = timedelta(0), keep_labels: Sequence[str] | None = None,
                              series_filter: SeriesFilter | None = None, agg: str = "avg", fill: str = "ffill") -> Dataset:
    """build_dataset with an AsyncClient."""
    gauges, counters = _split_metrics(metrics)
    tables = []
    if gauges:
        tables.append(await client.export.metrics(gauges, start, end, match=match, step=step, agg=agg).to_arrow())
    if counters:
        tables.append(await client.export.metrics(counters, start, end, match=match, step=step, agg="last").to_arrow())
    return make_dataset(tables, await client.export.incidents(start, end), start, end, step=step, window=window, stride=stride, app=app,
                        horizon=horizon, keep_labels=keep_labels, series_filter=series_filter, fill=fill)
