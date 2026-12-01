# fleet-telemetry (Python)

Read a fleet project's logs, traces and metrics from the hub, and export them in bulk, as Arrow or Parquet, to train your own models.

```sh
pip install fleet-telemetry            # httpx, pyarrow, numpy
pip install 'fleet-telemetry[pandas]'  # .to_pandas()
pip install 'fleet-telemetry[torch]'   # ml.Dataset.torch()
```

## Keys

| Key | What it can do |
|---|---|
| read key | the search calls: `logs`, `traces`, `metrics` |
| export key | the same, and bulk export (`export`) |

Give the key as `key=...`, or put it in a file and set `FLEET_API_KEY_FILE` (the SDK also reads fleetctl's `FLEET_READ_KEY_FILE`). The
key is sent in the `X-API-Key` header and is never in a repr, a log or an exception.

## Search

```python
from datetime import timedelta
from fleet_telemetry import Client

with Client("https://hub.example.com", "shop") as c:
    c.logs.services(since=timedelta(hours=1))                     # ['/k8s/shop/cart', '/k8s/shop/checkout']
    errs = c.logs.search(service="/k8s/shop/checkout", severity="error", since=timedelta(hours=1))
    slow = c.traces.search(service="/k8s/shop/checkout", min_duration=timedelta(milliseconds=500), root_only=True)
    spans = c.traces.get(slow[0].trace_id)
    cpu = c.metrics.query("container_resources_cpu_usage_seconds_total", step=60, rate=True, since=timedelta(hours=3))
```

Search returns at most 1000 records a call. For more, export.

## Export

```python
ex = c.export.logs("2026-11-01T00:00:00Z", "2026-11-08T00:00:00Z", service="/k8s/shop/checkout")
ex.count()                       # rows, counted by the hub
table = ex.to_arrow()            # a pyarrow.Table: time, service, severity, severity_number, body, trace_id, span_id, resource, attributes
df = ex.to_pandas()              # maps become dicts
ex.to_parquet("data/logs")       # one file per chunk; run it again after an interruption and it resumes
for chunk, t in ex.tables():     # one chunk at a time, for more than fits in memory
    ...

c.export.spans(start, end, status="error", root_only=True)
c.export.metrics(["container_resources_cpu_usage_seconds_total"], start, end, step=60, agg="last", match={"namespace": "shop"})
c.export.incidents(start, end)   # the labels: incidents with started_at, resolved_at and their timings
c.export.describe()              # the datasets, their columns and the hub's limits
```

How it moves the data:

- The range is cut into chunks: an hour by default (`chunk=`), never longer than the hub allows (`max_range_seconds`). Each chunk is one
  streamed call. Ranges are half-open (`from` included, `to` not), so chunks never share a row.
- A chunk with more rows than the hub returns in one call (413) is split in two until it fits.
- A busy project (429: it already runs as many exports as it may) is waited for, using `Retry-After`; network errors and 502/503 are retried.
- Each stream is checked against the count the hub sends first (`X-Fleet-Rows`). A stream that broke off is retried, then raises
  `ExportIncomplete`; it never returns short data silently.
- `progress=lambda chunk, rows: ...` reports each chunk.

## Training data (`fleet_telemetry.ml`)

```python
from datetime import timedelta
from fleet_telemetry import ml

app = "/k8s/shop/checkout"
ds = ml.build_dataset(c, ["container_resources_cpu_usage_seconds_total", "container_net_tcp_failed_connects_total",
                          "container_resources_memory_rss_bytes"],
                      start, end, step=60, window=30, app=app, horizon=timedelta(minutes=15),
                      series_filter=ml.app_series(app), keep_labels=[])
ds.X.shape, ds.y.mean(), ds.features
train, val, test = ds.split()                 # by time, with no step in two splits
loader = torch.utils.data.DataLoader(ds.torch(train), batch_size=64, shuffle=True)
```

- **Features:** the metrics exported at `step` seconds and put on one time grid (`ml.to_matrix`). Gaps are carried forward, and counters
  (`_total`) become per-second rates; gauges are folded per step by `agg`, counters by their last value. Series are named
  `metric{label="value"}`, with only `keep_labels` kept: series that become the same name are averaged. `series_filter=ml.app_series(app)`
  keeps one application's containers whatever their pod, so `keep_labels=[]` gives one series per metric for the application.
- **Windows:** `window` steps, every `stride` steps (`ml.windows`).
- **Labels** (`ml.label_windows`): 1 when an incident of `app` is going on in the window. With `horizon`, a window is also 1 when an
  incident starts within `horizon` after it ends, which is the early-warning target. False positives and duplicates are not incidents.
- **Splits** (`ml.time_split`): the earliest windows for training, then validation, then test. A window that overlaps one in the split
  before it is dropped, so no step leaks into two splits.

The pieces work on their own too, for other shapes: `to_matrix`, `Matrix.fill`, `Matrix.rate`, `windows`, `label_windows` and
`time_split`. `examples/train_anomaly.py` trains a small detector end to end.

## Errors

| Exception | When |
|---|---|
| `ConfigError` | no key, a bad hub URL or project, before any call |
| `APIError` (`.status`, `.message`) | the hub refused (400, 401, 403, 404, 5xx), or could not be reached (status 0) |
| `RateLimited` | still 429 after the retries |
| `ExportTooLarge` | a one-second chunk is still too large |
| `ExportIncomplete` | a stream ended short again after the retries |

## The API

The SDK covers every operation in `platform-mvp/telemetry-client/api/openapi.json` (OpenAPI 3), and a test checks this. Its tests decode
the same fixtures the hub's own tests write from its real handlers.
