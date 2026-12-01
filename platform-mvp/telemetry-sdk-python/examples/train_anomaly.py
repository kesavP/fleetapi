"""Train a small incident detector on a project's metrics, labelled by its incidents.

    export FLEET_API_KEY_FILE=~/.config/fleet/shop.export.key
    python examples/train_anomaly.py --hub https://hub.example.com --project shop --app /k8s/shop/checkout --days 7

It exports the metrics at one-minute steps, cuts 30-minute windows, labels a window 1 when the application has an incident in it (or
one starts within --horizon after it), splits by time, and fits a logistic regression on simple window statistics with numpy alone.
It is a baseline to beat: swap the model for your own (ds.torch(train) gives a PyTorch dataset).
"""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone

import numpy as np

from fleet_telemetry import Client, ml

METRICS = [
    "container_resources_cpu_usage_seconds_total",
    "container_resources_memory_rss_bytes",
    "container_net_tcp_failed_connects_total",
    "container_net_tcp_successful_connects_total",
    "container_restarts_total",
]


def features(X: np.ndarray) -> np.ndarray:
    """Per window and metric: mean, max, last, and the change from the first step to the last."""
    return np.concatenate([X.mean(1), X.max(1), X[:, -1], X[:, -1] - X[:, 0]], axis=1)


def fit_logistic(F: np.ndarray, y: np.ndarray, epochs: int = 500, lr: float = 0.1, l2: float = 1e-3) -> tuple[np.ndarray, float]:
    """Logistic regression by gradient descent, with the classes weighted to balance them."""
    w, b = np.zeros(F.shape[1]), 0.0
    pos = max(y.mean(), 1e-6)
    weight = np.where(y == 1, 0.5 / pos, 0.5 / max(1 - pos, 1e-6))
    for _ in range(epochs):
        p = 1 / (1 + np.exp(-(F @ w + b)))
        g = weight * (p - y)
        w -= lr * (F.T @ g / len(y) + l2 * w)
        b -= lr * g.mean()
    return w, b


def scores(F: np.ndarray, w: np.ndarray, b: float) -> np.ndarray:
    return 1 / (1 + np.exp(-(F @ w + b)))


def report(name: str, y: np.ndarray, s: np.ndarray, threshold: float = 0.5) -> dict[str, float]:
    pred = s >= threshold
    tp, fp, fn = int((pred & (y == 1)).sum()), int((pred & (y == 0)).sum()), int((~pred & (y == 1)).sum())
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    print(f"{name:5} windows={len(y):5} incidents={int(y.sum()):4} precision={precision:.2f} recall={recall:.2f}")
    return {"precision": precision, "recall": recall}


def train(ds: ml.Dataset) -> dict[str, dict[str, float]]:
    train_i, val_i, test_i = ds.split()
    F = features(ds.X)
    mu, sd = F[train_i].mean(0), F[train_i].std(0) + 1e-9  # scaled with the training split only: nothing leaks from the future
    F = (F - mu) / sd
    w, b = fit_logistic(F[train_i], ds.y[train_i])
    return {name: report(name, ds.y[i], scores(F[i], w, b)) for name, i in (("train", train_i), ("val", val_i), ("test", test_i))}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--hub", required=True)
    ap.add_argument("--project", required=True)
    ap.add_argument("--app", required=True, help="the application id, e.g. /k8s/shop/checkout")
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--horizon", type=int, default=15, help="minutes of early warning")
    a = ap.parse_args()
    end = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    start = end - timedelta(days=a.days)
    with Client(a.hub, a.project) as c:
        # every pod of the application, averaged into one series per metric
        ds = ml.build_dataset(c, METRICS, start, end, step=60, window=30, stride=5, app=a.app, horizon=timedelta(minutes=a.horizon),
                              series_filter=ml.app_series(a.app), keep_labels=[])
    print(f"{ds.X.shape[0]} windows of {ds.X.shape[1]} steps, {len(ds.features)} features, {len(ds.incidents)} incidents")
    if ds.y.sum() == 0:
        print("no incident of", a.app, "in the range: nothing to learn from yet")
        return
    train(ds)


if __name__ == "__main__":
    main()
