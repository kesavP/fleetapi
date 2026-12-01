# Telemetry ingest: Coroot agent data stored and served by the hub

`platform-mvp/telemetry-ingest` is a hub service that receives what the Coroot
node-agent and cluster-agent send from each spoke, stores it in ClickHouse, and
serves it back through a small read API, one project per fleet cluster. It
replaces the Coroot **server's collector and storage** for the fleet. Coroot's
UI is not part of it: [19-coroot-agents.md](19-coroot-agents.md) describes the
upstream server this can stand in for.

**Status:** the service, its ClickHouse schema and the Chainsaw checks are
written and tested outside a cluster: unit tests, an integration test against
a real ClickHouse 24.8, and the Chainsaw helper checks run against the built
image. **Not yet run:** the Chainsaw tests through Chainsaw itself, the chart on
a cluster, and a real Coroot node-agent sending to it. Whether the agents accept
this server in place of Coroot's (they also poll `GET /v1/config`) is untested.

## Where it sits

```mermaid
graph LR
    subgraph Spoke["Spoke (us, eu)"]
        NA["Coroot node-agent<br/>(eBPF, per node)"]
        CA["Coroot cluster-agent"]
    end
    subgraph Hub["Hub"]
        TI["telemetry-ingest<br/>:8080 HTTP  :4317 OTLP/gRPC"]
        CH[("ClickHouse<br/>one database, Project column")]
        KEYS["projects file<br/>(Secret): key to project"]
        USER["Operators / dashboards"]
    end
    NA -->|"POST /v1/metrics /v1/traces /v1/logs /v1/profiles<br/>X-API-Key"| TI
    CA -->|"same"| TI
    TI -->|"batched inserts"| CH
    KEYS --> TI
    USER -->|"GET /api/v1/projects/{project}/...<br/>read key"| TI
    TI -->|"SELECT ... WHERE Project = ?"| CH
```

It follows the pattern the platform already uses: spokes push to the hub, the
hub never reaches into a spoke to collect. The agents only need a URL and an
API key, so the spoke chart's `coroot.corootURL` can point at this service
instead of the Coroot server without any spoke-side change, provided the
agents accept what it implements (below).

## Endpoints

Ingest, same paths and header as the Coroot agents use:

| Endpoint | Body | Notes |
|---|---|---|
| `POST /v1/metrics` | Prometheus remote-write, `Content-Encoding: snappy` | 204 on success |
| `POST /v1/traces` | OTLP, protobuf or JSON | answered in the encoding it was sent in |
| `POST /v1/logs` | OTLP, protobuf or JSON | same |
| `POST /v1/profiles?service.name=...&k=v` | pprof, gzip or plain | other query parameters become labels; answers **200**, because the node-agent treats any other status as a failed upload |
| OTLP/gRPC `:4317` | traces and logs | key in `x-api-key` metadata |

`GET /v1/config` is **not** implemented: agents that poll it for database
instrumentation will get 404. See "Left out".

Authentication: `X-API-Key: <key>` or `Authorization: Bearer <key>`. A missing
or unknown key is **401**: there is no default project. A full buffer answers
**503** with `Retry-After`, so the agent retries instead of the data being lost.

Read API, scoped to one project. A read key opens only its own project's path;
anything else is 403, whether or not the project exists. Responses are
`{"data": ...}`. `from` and `to` take RFC 3339 or unix seconds (default: the
last hour).

| Endpoint | Query parameters |
|---|---|
| `GET /api/v1/projects/{p}/metrics` | none: metric names |
| `GET .../metrics/series` | `name`, `match.<label>=<value>`, `limit` |
| `GET .../metrics/query_range` | `name`, `match.*`, `from`, `to`, `step` (seconds), `rate=true`, `from_zero=true` |
| `GET .../traces/services`, `.../traces` | `service`, `name`, `status`, `min_duration_ms`, `root=true`, `limit` |
| `GET .../traces/{trace_id}` | the spans of one trace |
| `GET .../logs/services`, `.../logs` | `service`, `severity`, `q` (substring), `trace_id`, `limit` |
| `GET .../profiles` | services and profile types seen |
| `GET .../profiles/top` | `service`, `type` (e.g. `cpu:nanoseconds`), `limit`, `format=folded` |
| `GET .../clickhouse` | none: how the service is connected to ClickHouse and what the project has stored (below) |
| `POST .../enrollments`, `GET .../enrollments`, `DELETE .../enrollments/{id}` | enrolling a cluster: make a one-time token (manage key), list what has been enrolled (read key), revoke (manage key). A cluster redeems its token with `POST /v1/enroll`, which takes **no API key**. See [24-enrollment.md](24-enrollment.md) |
| `GET .../inventory`, `.../inventory/{kind}`, `.../inventory/{kind}/{uid}/history`, `.../inventory/events` | what the cluster collectors report: what is IN each cluster, how an object changed, and its events: see [23-cluster-collector.md](23-cluster-collector.md). Ingested with `POST /v1/inventory` (ingest key) |
| `GET .../databases`, `.../databases/{target}/statements`, `/activity`, `/slow`, `/pools` | what the database collectors report: see [22-database-collector.md](22-database-collector.md). Ingested with `POST /v1/db` and the ingest key |

`rate=true` turns a counter into a per-second rate over `step`-second buckets
and treats a drop as a counter reset.

`from_zero=true` (with `rate=true`) counts a counter's **first appearance** as an
increase. The node-agent creates counters such as a failed-connect counter, or a request
status like `5xx`, at the first event, so the first stored value is that event; a rate
needs two readings and would drop it, which makes the first error ever invisible. The
option applies only to a series that was **created inside the query range**, decided
from the series' first stored sample. A counter that already existed holds an accumulated
value, and treating that as an increase would produce a large false spike, so it is left
alone. The birth value is spread over one step (`value / step`). Two limits: it assumes the
counter started at zero when it was created, which is true for the agent's event counters
but not for counters that start from an accumulated value, such as the cgroup CPU counter, so
use it only for the former; and "created" means the first sample still within retention. Most node-agent metrics are counters
(`container_net_tcp_successful_connects_total`), so this is what you want for
them. `format=folded` gives the text flamegraph tools read.

```sh
curl -H "X-API-Key: $READ_KEY" \
  "http://telemetry-ingest/api/v1/projects/us/metrics/query_range?name=container_net_tcp_successful_connects_total&match.container_id=/k8s/shop/cart/app&step=15&rate=true"
```

## Projects and keys

A JSON file, mounted from a Secret and re-read every 10 seconds:

```json
{"projects": [
  {"name": "us", "ingestKeys": ["<agent key, 16+ chars>"], "readKeys": ["<reader key>"]},
  {"name": "eu", "ingestKeys": ["..."]}
]}
```

A key belongs to exactly one project and one role; ingest keys cannot read and
read keys cannot write. Duplicate keys, short keys and bad names are rejected.
A reload that does not validate is logged and the previous file stays in force;
a bad file at startup stops the service. Keys are held as SHA-256 digests.

## Storage

One ClickHouse database; **every table starts its sort key with `Project`**, so
a project's rows are contiguous and a query for one project does not read
another's. Each table has a daily partition and a TTL that is re-applied on
every start (`--ttl-metrics`, `--ttl-traces`, `--ttl-logs`, `--ttl-profiles`).

| Table | Holds | Notes |
|---|---|---|
| `metrics_samples` | project, metric, series hash, time (ms), value | narrow: no labels |
| `metrics_series` | project, metric, series hash, labels | each label set once; `ReplacingMergeTree` |
| `metrics_metadata` | metric family, type, help, unit | |
| `traces_spans` | OTLP spans with events and links | bloom index on trace id |
| `logs_records` | OTLP log records | token index on the body |
| `profiling_samples` | service, type, window, labels, value, stack hash | |
| `profiling_stacks` | stack hash to frames (leaf first) | each stack once |
| `profiling_services` | services and types seen | filled by a materialized view |
| `schema_migrations` | applied migration versions | |

Differences from the Coroot server's schema, on purpose:

- **Labels once.** Coroot repeats the label map on every sample row; here a
  sample is `(hash, time, value)` and the labels live in `metrics_series`.
- **One database, project column,** not one database per project.
- **Millisecond timestamps** are kept; Coroot truncates to seconds.
- **No silent loss.** Inserts are retried; when the buffer fills, ingest
  answers 503 instead of dropping the batch.
- **Versioned migrations.** `migrations` in `store/schema.go` is append-only:
  a shipped entry is never edited, a change is a new entry.

The tables are **not** compatible with Coroot's UI. Pointing Coroot at this
database would need the upstream schema.

### ClickHouse information

`GET /api/v1/projects/{p}/clickhouse` feeds the UI's Configuration → ClickHouse tab. It answers:

- `connection`: `reachable`, `protocol` (`native`), `database`, `tls`, `version`, `ping_ms`. When ClickHouse does not answer, `reachable` is false and `error` is the fixed sentence "ClickHouse did not answer.": the driver's own message can carry the address.
- `storage`: per kind (`metrics`, `traces`, `logs`, `profiles`) **this project's** `rows`, `estimated_bytes`, `compression` (uncompressed over compressed), `ttl_seconds` and `oldest`. The size is an estimate: each table's compressed bytes (from `system.parts`) times the project's share of its rows.
- `cluster` and the whole-table `table_bytes` / `table_rows`: **only with `--expose-cluster-info`** (chart: `telemetryIngest.exposeClusterInfo`, default off). They are the platform's totals and the server's disks, which say something about other projects, so a project's key does not see them unless the operator chooses.
- `warnings`: set when a system table could not be read.

The address, user and password are never in the answer. The endpoint is read-only: a read key held in a browser must not be able to repoint the service's database.

## Tiered storage (Google Cloud Storage)

Recent data stays on the ClickHouse volume; older data moves to a GCS bucket and is still read through the same tables. Only the four big tables (`metrics_samples`, `traces_spans`, `logs_records`, `profiling_samples`) move; the small lookup tables (`metrics_series`, `profiling_stacks`, `profiling_services`) stay local.

Turn it on in the hub chart (`telemetryIngest.clickhouse.coldStorage`):

```sh
gsutil hmac create <service-account>        # the service account needs roles/storage.objectAdmin on the bucket
kubectl -n monitoring create secret generic telemetry-gcs \
  --from-literal=accessKeyId=<access id> --from-literal=secretAccessKey=<secret>
helm template ... --set telemetryIngest.clickhouse.coldStorage.enabled=true \
  --set telemetryIngest.clickhouse.coldStorage.bucket=<bucket> \
  --set telemetryIngest.clickhouse.coldStorage.existingSecret=telemetry-gcs \
  --set telemetryIngest.clickhouse.coldStorage.coldAfter=48h
```

What the chart does: a ConfigMap puts a `gcs` disk (ClickHouse's S3 disk type against GCS's S3-compatible API, keys read from the environment, `support_batch_delete=false` because GCS has none) with a local `gcs_cache` in front of it, and a storage policy `tiered` with volumes `default` (the local disk) and `cold` (the bucket). ClickHouse restarts when that configuration changes. The service gets `--storage-policy=tiered --cold-volume=cold --cold-after=<coldAfter>`, and on every start it puts the four big tables on that policy and sets their TTL to *move after `coldAfter`, delete after the retention*.

Things to know:
- A move is decided **per part**, by the part's newest row, and tables are partitioned by day, so data usually moves up to about a day after `coldAfter`.
- `coldAfter` must be shorter than every retention (`--ttl-*`); the service refuses to start otherwise (it would delete data before moving it).
- The service changes an existing table's policy with `MODIFY SETTING storage_policy`, which ClickHouse only allows when the new policy keeps the old one's volumes and disks: hence the volume named `default`.
- Turning it off later stops new moves but does not bring data back; it stays in the bucket, and the tables keep the policy (so ClickHouse must keep its configuration, or it will not start the tables).
- Queries over cold data are slower and cost bucket requests; the cache helps repeated reads.
- The Cluster Topology tab (with `exposeClusterInfo`) shows a bucket disk as "Object storage", unlimited, with how much is stored on it.
- Verified: the SQL and the move against a real ClickHouse with a second local disk (integration test `TestTieredStorage`), and the generated ClickHouse configuration (disks, keys from the environment, policy, move, reads, cache) against an S3-compatible server. **Not verified against real GCS**: its authentication and request behaviour. Try it on a throwaway bucket first.

## Incidents API

The lifecycle of an incident (the record that someone is dealing with it), kept by the service so that it is shared and survives a browser. Detection (`telemetry-ui/src/incidents`) finds trouble; this is where a found or reported incident is **opened, taken on, worked, resolved and closed**, with a timeline and references to the evidence.

**Keys.** A project has a third kind of key beside ingest and read: a **manage** key (`manageKeys` in the projects file; `<cluster>.manage` in the hub's `telemetry-ingest-keys` Secret). Reading incidents works with a read key or a manage key; every change needs a manage key. They are separate so that the read key a browser holds can look and never touch. The manage key stays on the hub and is not copied to spokes. As everywhere in this API, a key for another project (or none) gets the same 403 for any project, and an incident of one project does not exist in another (404).

| Endpoint | Key | What |
|---|---|---|
| `GET .../incidents` | read | list, newest first: `state=open,acknowledged` `app=` `severity=` `limit=` (1 to 200; looks through the 500 newest). `meta.skipped` appears if a record would not fold. |
| `GET .../incidents/{id}` | read | the incident, with its evidence and the moves it may make now (`allowed_transitions`) |
| `GET .../incidents/{id}/events` | read | the timeline: `after=<seq>` `limit=` (1 to 500) |
| `GET .../incidents/{id}/evidence` | read | its evidence references |
| `POST .../incidents` | manage | open one: `title` (required), `app`, `severity` (critical, warning (default), info), `summary`, `started_at`, `source` (manual (default) or detected), `dedupe_key` |
| `PATCH .../incidents/{id}` | manage | change `title`, `severity`, `summary`, `assignee` (`""` clears it). A change that changes nothing is a 400 |
| `POST .../incidents/{id}/transitions` | manage | `{"to": "...", "note": "...", "resolution": "..."}` |
| `POST .../incidents/{id}/comments` | manage | `{"text": "..."}` |
| `GET .../rules` | read or manage | every rule as it is in force for the project (see *Rules*) |
| `PUT .../rules/{name}` | manage | `{"enabled": true, "percent": 40, "days": 7, "percentile": 95, "expected_version": 1}`: save a new version of one rule |
| `POST .../incidents/{id}/analysis` | manage | no body: asks Claude for resolution steps and keeps them as a comment by `claude` (see below) |
| `POST .../incidents/{id}/evidence` | manage | attach a reference (below) |
| `DELETE .../incidents/{id}/evidence/{evidence_id}?reason=` | manage | detach one |

Bodies are `application/json`, at most 64 KiB, and a field the call does not have is a 400, not ignored. `X-Actor: ana@example.com` says who is acting (1 to 64 letters, digits, spaces and `. _ @ + -`); it is recorded on each event, and defaults to `api`. It is **self-reported**: a key is shared by whoever holds it, so the actor is an attribution, not authentication.

**States.** Anything else is a 409 that says what is allowed:

```
open          -> acknowledged, investigating, mitigated, resolved
acknowledged  -> investigating, mitigated, resolved
investigating -> mitigated, resolved
mitigated     -> investigating (it came back), resolved
resolved      -> closed, open (reopened)
closed        -> open (reopened)
```

Resolving needs a `resolution` (`fixed`, `workaround`, `false_positive`, `duplicate`, `not_reproducible`); reopening needs a `note` saying why. The incident keeps `acknowledged_at` (when first taken on, also when it went straight to investigating), `mitigated_at` (first time), `resolved_at` and `closed_at` (latest; cleared on reopening) and `reopened` (a count), so time to acknowledge, mitigate and resolve can be worked out.

**Evidence** is a pointer to where to look, never a copy of the data: `trace` (`trace_id`), `logs` (`service` and/or `query`, `severity`, `from`, `to`), `profile` (`service`, `profile_type` such as `cpu:nanoseconds`, `from`, `to`), `metric` (`metric`, `match`, `from`, `to`), `application` (`service`) and `url` (an `http(s)` address; `javascript:`, `data:`, relative addresses and addresses with credentials are refused, since it is shown as a link). Each kind takes only its own fields, and any may carry a `note`. The id is a hash of the reference, so attaching the same one twice is one (200, not 201). At most 100 per incident.

**Changing safely.**
- *Version.* Every incident has a `version` (the number of events so far). Send it back as `If-Match: "3"` or `expected_version` in the body; if somebody changed the incident meanwhile the answer is a 409 with `current_version`, and nothing is written. Without one, the change applies to whatever the incident is now.
- *Idempotent create.* `dedupe_key` (for example `<application>|<start>` of a detected incident) makes creating the same incident twice return the first (200 instead of 201), so whatever finds incidents can say "this one" as often as it likes.
- *Errors* are `{"error": "..."}`: 400 input, 401 no key, 403 wrong key, 404 no such incident, 409 state or version, 413 too big, 415 not JSON; a failure inside the service is a 500 with a plain sentence and nothing internal.

```sh
H="X-API-Key: $MANAGE_KEY"; B=http://telemetry-ingest/api/v1/projects/us/incidents
id=$(curl -s -H "$H" -H 'Content-Type: application/json' -d '{"title":"frontend errors","app":"/k8s/shop/frontend","severity":"critical"}' $B | jq -r .data.id)
curl -s -H "$H" -H 'Content-Type: application/json' -H 'X-Actor: ana' -d '{"to":"investigating","note":"looking at redis"}' $B/$id/transitions
curl -s -H "$H" -H 'Content-Type: application/json' -d '{"kind":"trace","trace_id":"<32 hex>","note":"a failing request"}' $B/$id/evidence
curl -s -H "$H" -H 'Content-Type: application/json' -d '{"to":"resolved","resolution":"fixed","note":"network policy removed"}' $B/$id/transitions
```

**How it is stored.** Nothing is updated in place. Every change is an **event** appended to `incident_events` (a plain MergeTree, no TTL: an incident is a record), and the incident as it stands is the fold of its events (`incident/fold.go`). That gives the timeline for free, makes every change a single append (ClickHouse has no row updates and no transactions), and means the rules above are the only way a state can come about: a log that breaks them does not fold, and is reported (500 on that incident, `meta.skipped` in the list) rather than shown wrongly. Restarts lose nothing.

**Limits.**
- **One replica.** "Read the incident, check the rule, append" is made safe by the service doing one change at a time, which is correct for the single replica this service runs as (the tables are not replicated either). The store refuses a repeated sequence number, which narrows the window for a second writer but is not atomic. Do not scale it out without a database that can refuse the second event.
- **No delete.** Incidents are closed, not removed; a wrong reference can be detached and a wrong state reopened, and the timeline keeps both.
- **The UI does not use it yet.** The telemetry UI's proxy passes only GET, so it can read incidents but not change them, and its detection page does not create them (the server-side detector below does). A write path from a UI needs its own decision on who may hold a manage key.
- **No notifications**, assignment rules, SLA timers or links between incidents.

### Rules

A **rule** is a few settings that decide when a detector speaks, kept on the hub so that a person can change them **without a deploy**. There are three, all for right-sizing (below): `rightsize.memory`, `rightsize.cpu` and `rightsize.storage`. Each has:

| Setting | Meaning | Limits |
|---|---|---|
| `enabled` | the rule is on | memory and CPU on by default, storage off |
| `percent` | a container is over-provisioned when its use stayed **below** this share of its limit | above 0, at most 100 (default 50) |
| `days` | how far back to look | 1 to 30 (default 7); metrics are kept for 14 days by default, so a longer window sees less than it asks for and the detector then leaves the container alone |
| `percentile` | which of the highest uses to judge by: 95 is "the use exceeded only 5% of the time", 100 the highest there was | 50 to 100 (default 95; 100 for storage) |

`GET /api/v1/projects/{project}/rules` lists all three with the settings in force, whether they were `saved`, the `version` (0 when nothing is saved), `updated_by` and `updated_at`, and the `default` they have when nothing is saved. `PUT .../rules/{name}` saves a new version (all four settings are required). Keys are the incidents API's: **a read key looks and a manage key changes**, and a key for another project, or for none, gets the same answer whatever the project. Who made a change is the `X-Actor` header (`api` without one) and when is the hub's clock. Every save is a **new version** and nothing is overwritten: the table `rule_versions` (migration 7) keeps the history, and the newest version is the one in force. With `expected_version` in the body (or an `If-Match` header; `0` means "I read the default") a save is refused with `409` and the current version when the rule moved on since it was read.

What a project has not saved is the **default**: the built-in one, overlaid with `--rules-defaults` (a JSON object of rule name to the settings that differ, chart `telemetryIngest.rules.defaults`). A typo in it stops the service at start. The detector reads the rules at the start of each look, so a saved rule takes effect at the next one; **a failure to read the rules is an error and never the defaults**, so a rule someone tightened does not quietly loosen. The API is always there and needs no property; running the detector is `detection.rightsizing`.

### Right-sizing

`--detect-rightsize` (chart `telemetryIngest.detection.rightsizing.enabled`, off by default) opens an **information** incident (`<namespace>/<name>: memory over-provisioned`) for an application whose containers used far less of a resource than they were given, as the project's rules say. The node-agent already sends both sides:

| Resource | Use | Given |
|---|---|---|
| memory | `container_resources_memory_rss_bytes` | `container_resources_memory_limit_bytes` |
| CPU | rate of `container_resources_cpu_usage_seconds_total` (cores) | `container_resources_cpu_limit_cores` |
| storage | `container_resources_disk_used_bytes` | `container_resources_disk_size_bytes`, per **volume** (a container's own filesystem is not one) |

How it judges, because that is what decides whether a suggestion is safe:
- **Peaks, not averages.** A gauge is read as the **highest reading of each step** (`MetricQuery.Max`), and the step grows with the window (`days x 5 minutes`, at most 2 hours), so a window is about 288 points a series. CPU can only be the average over a step, as a counter says no more. A rule then judges by a **percentile of those peaks**: the 95th ignores the one spike in twenty, 100 never does.
- **The busiest pod sets each step**, and the containers of a pod (and the volumes) are judged apart.
- **Not judged:** a container watched for less than four fifths of the window (it may be new), one with no limit, a limit under 32 MiB, 50m CPU or a 100 MiB volume (too little to give back), the namespaces in `--detect-rightsize-exclude`, and anything when the read was cut short by the series or point limit (a partial read would look quiet).
- **The suggestion** is the use at the percentile plus **30% headroom**, rounded up (16 MiB, 50m, 1 GiB) and never above what it has. It says what it measured and over how long, and that it comes from usage alone: a rare large request, a start-up or a monthly batch is not in a window of days. A volume usually cannot be made smaller, so a storage incident says it is for the next one.
- **Not nagging:** one incident per application and resource, kept apart from the other kinds (`rightsize:<resource>:...` keys), is not opened again while one is active, nor for the rule's `days` after one was resolved or closed. It looks only every `--detect-rightsize-every` (1 hour, at least 10 minutes) as it reads days of metrics, and a look that failed is tried again at the next tick.

### Analysis with Claude

`POST .../incidents/{id}/analysis` sends one incident to the Anthropic Messages API and keeps what comes back as a **comment by the actor `claude`**, so it shows in the timeline like anything a person wrote. It is **off** unless the service is given a key (`--analysis-key-file`, the chart's `telemetryIngest.analysis`); without one the call answers `501`.

**What leaves the cluster is decided in one place, `analysis.Prompt`:** the incident's title, severity, state, source, application and times, the summary the detector wrote (what was measured), and **where** its evidence points (an application, "logs of X (severity error)", "a trace", "a link", a metric name). **Not** sent: log lines, traces, search text, web addresses, evidence notes, people's names (assignee, who added evidence), the dedupe key, and the project name. The incident text goes in as *data*, and the instructions tell the model not to follow anything inside it. The prompt asks for four things: likely cause (and how sure), numbered resolution steps with `kubectl` commands, how to confirm, and when to escalate. The comment begins by saying Claude wrote it, with which model, and that it has not seen logs, traces or the cluster.

- **A manage key is needed** (the answer is written to the incident, and the call costs money). The UI asks for it per click and keeps it nowhere.
- **Limits:** one incident is analysed at most every **2 minutes** (`429` with `Retry-After`; a failed analysis does not start the wait), and at most **4** run at once across all projects. One may take up to 3 minutes (the model thinks first); the UI's proxy allows 200 seconds.
- **Errors say what kind and never repeat the key or what the API said:** the key was refused (`502`), rate limited (`429`), unreachable (`502`), the model declined, the answer was cut off, or "the analysis failed". The comment is cut to the 4000 characters an incident accepts, and control characters are removed.
- **Model and cost:** `--analysis-model` (default `claude-opus-5-5`); each call is one request of about a page of input and a short answer, plus the model's thinking. Use a cheaper model by naming it (for example `claude-sonnet-5-5`).
- The service uses the official Anthropic Go SDK, which needs **Go 1.25**: `go.mod` and the Dockerfile moved from 1.23. The SDK sends the key as a bearer token.

Not done: server-side refusal fallbacks (a refusal is reported as "declined"), streaming, and running it on every new incident (it is on demand only, so nothing is sent unless a person asks).

## Incident detection (server side)

The incident page finds incidents in the browser, while it is open (`telemetry-ui/src/incidents/detect.js`). Switched on, the service does the same on a timer and **opens** the incidents itself, through the incident manager above, so one is there when nobody is looking. Off by default: `--detect-interval=0`.

**What it judges.** An application's inbound HTTP requests (`container_http_inbound_requests_total`, and the duration histogram for slow ones), the server's own view of its callers. An objective such as "99.9% of requests should not fail" leaves a 0.1% error budget; the **burn rate** is how many times faster than allowed it is being used (1.44% failing = 14.4x). An incident is declared when a 5-minute window **and** a 1-hour window both burn at `--detect-burn` (14.4: a 30-day budget gone in two days) or more: the long window says it matters, the short one says it is still happening. Availability (5xx and gRPC server-side failures; a 4xx is the caller's) and latency (slower than `--detect-latency-seconds`, read from the histogram's bound at or above it) are judged separately and merged when they overlap. The algorithm is the page's, ported to Go (`detect/`), so the two agree.

**What it opens.** For each breach, an incident with `source: detected`, `app` the application id, a title such as `shop/web: availability objective burning`, severity `critical` when the burn reached twice the threshold and `warning` otherwise, `started_at` the first minute that was itself burning, and a summary in plain words (how many requests, what share failed or were slow, how fast the budget burned). Two evidence references are attached: the application, and its error logs around the incident. The actor is `detector`.

**Silent applications.** The same detector opens an incident for an application that has **stopped sending data**, found by putting what the
[cluster collector](23-cluster-collector.md) says a workload is *set to run* beside what the node-agent still sends from it (its memory gauge, one
series per container). It is the Applications page's "Silent" status, narrowed to what is worth an incident:

| Case | Incident? | Title, severity |
|---|---|---|
| Set to run N (N > 0), fewer are ready, and nothing is sending | **yes** | `shop/payment: not ready (0 of 3)`, critical when none is ready, else warning; the summary says why the pods are not ready (`CrashLoopBackOff (OOMKilled) ×3`, `Unschedulable`, ...) |
| Ready, was sending earlier in the last hour, and nothing is now | **yes** | `shop/ads: ready but sending no data`, warning |
| Scaled to zero (set to run nothing) | no | a decision, not a failure |
| Ready and **never** seen sending | no | the node-agent may not cover it; an incident for every such workload would be noise |
| A cron job | no | idle between runs |
| Removed from the cluster | no | |
| Namespaces matching `--detect-silence-exclude` | no | the platform's own, by default (`kube-*`, `gke-*`, `istio-system`, ...) |

Not on every look: an application is opened once it has been silent for `--detect-silence-after` (5 minutes) by the detector's **own** count, from its first
sight of it, so a rollout, a blip or a restart of the service does not open one; the incident's `started_at` is nevertheless when the application **last sent**,
when that is known. An application that starts sending again resets the count. Nothing is judged, and nothing opened, when:
- there is **no inventory**, or the collector has not reported for ten minutes: "stopped sending" cannot then be told from "scaled down", and guessing would open
  an incident for every scale-down;
- **nothing at all is sending**: that is the node-agent or the way to the hub, which is not an application's incident (the UI's banner says it once); or
- the project has no memory gauge.

A silence incident is kept apart from a burn-rate one: an application with one open still gets the other. Each has its own `dedupe_key` (`silence:...` and `detect:...`).
Like the others, it is never closed by the detector, and one a person resolves while the application is still silent is not opened again at once.

**Dependencies that callers cannot connect to** (`--detect-deps`, off by default). A database that has stopped accepting connections is not an HTTP service, and the application in front of it may answer with a redirect to an error page, which is not a 5xx: no request metric shows it, so the burn-rate rule never fires. What shows it is the callers' side. The node-agent counts every connect that failed (`container_net_tcp_failed_connects_total`, by the address dialled) and every one that worked, and the detector opens an incident when, over five minutes, at least `--detect-deps-share` (20%) of the connection attempts into an application fail and at least `--detect-deps-min-failed` (5) did, for at least two minutes. This is the UI's "Connections failing" alert rule, but it opens a **recorded** incident that outlasts the browser tab, and it is kept apart from the other two kinds (`deps:...` keys).

The address dialled is turned into an application the way the UI's map does it: a pod's address is the application whose container listens there (`container_net_tcp_listen_info`), and a **Service's address is learned from the connections that worked**, each of which pairs the address dialled with the pod reached. That table is learned from the whole look-back, so a Service that has been refusing for an hour is still known: it did connect before. An address nothing can be named for (a service outside the cluster) is **left out** rather than guessed at, as are an application's connections to itself and the namespaces in `--detect-deps-exclude`.

The incident is titled `<namespace>/<name>: connections failing`, is critical when 90% or more of the attempts failed and a warning otherwise, and points at the dependency, its busiest callers and the busiest caller's error logs. A dependency **scaled down on purpose fails its callers' connections the same**, and is reported: callers still depend on it. When the cluster collector's inventory is current the summary says what it reports ("set to run no replicas", "set to run 1 and 0 are ready", or "all of its pods are ready"), so whoever is on call can tell a meant scale-down from an outage and close it; without it the incident says nothing about that.

**Not opening twice.** Each look re-reads the last `--detect-lookback` (3 h, at least 1 h 5 min), so the same trouble is seen again and again. A breach is **not** opened when
- it ended more than `--detect-max-age` (30 min) ago when first seen: that is history, and switching detection on must not open an incident for everything of the last three hours;
- the detector already has an incident for that application that is **active** (not resolved or closed): a trouble that outlasts the lookback has a start that moves forward on every look, and stays one incident; or
- the detector's incident for it was resolved or closed **after the breach began**: resolving something that is still burning does not open another a minute later.

Creation also carries a `dedupe_key` (application and start). An incident a person opened is not considered either way: it may be stale, and a duplicate is cheaper than a missed incident.

**It never changes an incident.** It does not acknowledge, resolve or comment: whoever is on call does. So an incident that is never resolved keeps its application from being opened again until it is.

| Flag (chart value `telemetryIngest.detection.*`) | Default | |
|---|---|---|
| `--detect-interval` (`enabled`, `interval`) | `0` (off); chart `1m` when enabled | how often to look |
| `--detect-lookback` | `3h` | how far back each look reaches |
| `--detect-max-age` | `30m` | how recently an already-ended breach may have ended |
| `--detect-availability` | `0.999` | share of requests that should not fail |
| `--detect-latency` / `--detect-latency-seconds` | `0.999` / `0.5` | share that should be faster than the limit, and the limit |
| `--detect-burn` | `14.4` | burn rate that declares an incident |
| `--detect-silence-after` (`silence.after`) | `5m` | how long an application must be silent before an incident is opened; `0` switches silence detection off, else at least `1m` |
| `--detect-silence-exclude` (`silence.exclude`) | the platform's namespaces | a regular expression for namespaces not judged for silence; empty judges all |
| `--detect-deps` (`dependencies.enabled`) | off | also open incidents for applications that callers cannot connect to; **nothing is passed to the service while it is off**, so an image without it still starts |
| `--detect-deps-share` (`dependencies.share`) | `0.2` | the share of connection attempts into an application that must fail (0 to 1) |
| `--detect-deps-min-failed` (`dependencies.minFailed`) | `5` | failed connections in five minutes before the share means anything |
| `--detect-rightsize` (`rightsizing.enabled`) | off | also open information incidents for over-provisioned containers; **nothing is passed while it is off** |
| `--detect-rightsize-every` (`rightsizing.every`) | `1h` | how often it looks (at least `10m`) |
| `--detect-rightsize-exclude` (`rightsizing.exclude`) | the platform's namespaces | namespaces not judged; empty judges all |
| `--rules-defaults` (`telemetryIngest.rules.defaults`) | built-in | JSON of rule name to the settings that differ, such as `{"rightsize.memory":{"percent":40}}`; passed only when given |
| `--analysis-key-file` (`analysis.enabled`, `analysis.existingSecret`, `analysis.secretKey`) | off | a file holding an Anthropic API key: switches on analysis of incidents with Claude; the chart mounts your Secret (`kubectl -n monitoring create secret generic anthropic-api-key --from-literal=apiKey=<key>`) as that file; nothing is passed while it is off |
| `--analysis-model` (`analysis.model`) | `claude-opus-5-5` | the model that writes the analysis |
| `--detect-deps-exclude` (`dependencies.exclude`) | the platform's namespaces | a regular expression for namespaces whose applications are not judged for failing connections; empty judges all |

Every project in the projects file is looked at, with the same objectives (the page's per-application objectives are per browser and are not known here). The service must have a read of the metrics and write of incidents: it uses the store directly, so no key is involved.

**Limits.**
- **One replica**, as for the incident API: "check, then append" is one change at a time inside the process. Two replicas would each open their own incident (the `dedupe_key` makes the same start one, but two replicas can see different starts).
- **Request metrics, silence and failing connections.** Other trouble (a disk filling, a queue) is not detected; that would need rules of a different kind. Silence needs the cluster collector. Failing connections need the node-agent's connection and listen-address metrics; the collector only adds the note about whether it was meant, and a dependency outside the cluster, whose address no container listens on, is not named and so not judged.
- **A burn-rate breach needs requests.** An application that stopped serving has no share to judge: that is what the silence rule above is for. An agent that stopped sending altogether is still not reported here (the UI's "node-agent is not set up" notice is the signal for that).
- **A quiet minute counts as no data**, and an application with fewer than 20 requests in a window is not judged (`MinRequests`), so a rarely called service cannot page on one failure.
- **Not stored**: the detector keeps nothing of its own between looks; everything it knows is the metrics and the incident log, so a restart loses nothing.

## Configuration

Flags (`--help` lists all): `--listen`, `--grpc-listen`, `--projects-file`,
`--clickhouse-addr`, `--clickhouse-database`, `--clickhouse-user`,
`--clickhouse-password-file`, `--clickhouse-tls`, the four `--ttl-*`, `--ttl-databases`, `--ttl-inventory`, `--storage-policy`, `--cold-volume`, `--cold-after`, `--expose-cluster-info`, `--detect-*` (see above),
`--batch-rows`, `--max-buffered-rows`, `--flush-interval`, `--max-body-bytes`.

`/healthz` answers as soon as the process runs, so a ClickHouse outage does not
get a healthy service restarted. `/readyz` needs ClickHouse reachable and the
schema migrated. `/metrics` exposes request counts by signal and status, and
per-signal rows written, dropped, failed and buffered.

## Deploy

Off by default. On the hub, with the image built and loaded or pushed:

```sh
make deploy-local TELEMETRY_HUB=true      # whole lab, image loaded into kind
make deploy-wave3 TELEMETRY_HUB=true      # or only the hub services, on an existing hub
```

The `hub-services` chart (`telemetryIngest.*` values) then runs a one-replica
ClickHouse StatefulSet and the service in `monitoring`. It generates an ingest
key and a read key per fleet cluster into Secret `telemetry-ingest-keys`
(`<cluster>.ingest`, `<cluster>.read`), and derives the service's projects file
from the same Secret, so the two cannot disagree. Keys are kept on upgrades.

```sh
kubectl -n monitoring get secret telemetry-ingest-keys -o go-template='{{index .data "us.read"}}' | base64 -d
```

### Chainsaw tests against a GKE cluster

`tests/telemetry-ingest-gke/` is a second Chainsaw suite for a cluster that runs
the service and the node-agent together, such as a GKE cluster, rather than the
kind lab. It shares the helpers in `tests/telemetry-ingest/helpers`.

```sh
make validate-telemetry-ingest-gke GKE_CONTEXT=gke_<project>_<zone>_<cluster> [TI_GKE_PROJECT=gke]
```

It needs the Chainsaw CLI, `kubectl`, `jq`, `curl` and `python3`. The target writes
a kubeconfig for that one context (`tests/telemetry-ingest-gke/kubeconfig-hub`,
mode 600, ignored by git) and refuses a `kind-*` context.

| Test | What it proves |
|---|---|
| `01-deployed` | ClickHouse and telemetry-ingest are up, and the project has an ingest and a read key (the failure message lists the projects that do exist) |
| `02-ingest-and-query` | the same ingest and read-back checks as the kind suite |
| `03-auth` | the same key and role checks |
| `04-node-agent` | the real node-agent: the DaemonSet is ready on every node, containers are attributed to pods (`/k8s/<namespace>/<pod>/<container>`), every node reports container metrics, samples are under five minutes old, and the service dropped no metric rows. Rows written for traces, logs and profiles are printed but not required, because they depend on what the cluster runs. |

Differences from the kind suite, and what to know before running it:

- **One project.** `TI_PROJECT` names the project the checks use (default `gke`).
  The two-project isolation checks need `TI_OTHER_PROJECT`; the Makefile target
  leaves it empty, so they print `skipped` and say why, rather than pass without
  testing anything. Adding a second project means re-rendering the chart, which
  generates new keys if you install with `helm template | kubectl apply`, so rerun
  `copy-telemetry-credentials.sh` afterwards.
- **No NodePort or spoke-reachability step.** The Service is a ClusterIP here.
- **It writes test data into the real project.** The metric
  `chainsaw_ti_connects_total` (container `/k8s/shop/cart/app`, which no pod
  has, so the service map ignores it), the service `chainsaw-cart` and a few
  log lines and spans. Retention removes them (14 days for metrics, 7 for the
  rest). Every check reads only the rows of its own run.
- **Run against your own cluster only.** The checks create unauthenticated and
  wrong-key requests on purpose (401 and 403 counters rise) but change nothing in
  Kubernetes.

The checks can also run without Chainsaw, against any reachable service, for a
quick look: set `TI_URL` (for example a port-forward), `TI_PROJECT`,
`TI_OTHER_PROJECT=`, `TI_KEY_<PROJECT>_INGEST` and `TI_KEY_<PROJECT>_READ`, then
`bash tests/telemetry-ingest/helpers/checks.sh <check>` for `ingest_all`,
`check_metrics`, `check_traces`, `check_logs`, `check_profiles`, `check_auth`,
`check_isolation` or `check_node_agent` (which also uses `TI_KUBE_CONTEXT`).

## Reaching the service from the spokes

Inside its own cluster the service is always `telemetry-ingest.monitoring.svc`.
Other clusters need an address on the hub, which `telemetryIngest.service` in the
hub chart provides:

| `service.type` | Use | A spoke's `nodeAgent.collectorURL` |
|---|---|---|
| `ClusterIP` (default) | agents in the same cluster as the service | `http://telemetry-ingest.monitoring.svc.cluster.local` |
| `NodePort` | the kind lab | `http://hub-control-plane:30081` |
| `LoadBalancer` | a cloud | `http://<load balancer address>` (port 80) |

`make deploy-local TELEMETRY_HUB=true` (or `deploy-wave3`) selects `NodePort`:
HTTP on 30081 and OTLP/gRPC on 30318, chosen to be clear of Coroot (30080,
30317) and the metrics ingest (30909). Spoke pods reach it over the Docker
network the way they reach the metrics ingest.

On a cloud, use a load balancer that is internal to your network, not a public
one. For example on GKE:

```sh
helm upgrade --install hub-services deploy/platform-mvp/chart/hub-services \
  --set telemetryIngest.enabled=true \
  --set telemetryIngest.service.type=LoadBalancer \
  --set 'telemetryIngest.service.annotations.networking\.gke\.io/load-balancer-type=Internal' \
  --set 'telemetryIngest.service.loadBalancerSourceRanges={10.0.0.0/8}'

kubectl -n monitoring get svc telemetry-ingest \
  -o jsonpath='{.status.loadBalancer.ingress[0].ip}'     # the address to give the spokes
```

Add `networking.gke.io/internal-load-balancer-allow-global-access: "true"` if a
spoke is in another region. The two clusters' networks must be able to reach each
other (the same VPC or peered VPCs, with a firewall rule that allows it). The
GKE annotations are from GKE's documentation; they have not been tried here.

Be aware of two properties of this exposure:

- **One port serves both ingest and the read API.** Whoever can reach the ingest
  endpoint can also try the read endpoints. The keys are the only protection,
  and a spoke only ever holds its ingest key. Keep the address private and
  restrict it (`loadBalancerSourceRanges`, firewall rules, or a NetworkPolicy).
- **The traffic is plain HTTP**, so keys cross the network in clear. That is
  acceptable on the lab's private Docker network, and not across the internet.
  The node-agent supports https with a CA (`nodeAgent.caSecret`); the service
  itself does not terminate TLS yet, so put a TLS-terminating proxy or load
  balancer in front for anything beyond a private network.

The Chainsaw test `01-deployed` checks that the Service is a NodePort on the
pinned ports and that a pod on the `us` spoke reaches
`hub-control-plane:30081`, getting 200 from `/healthz` and 401 for an
unauthenticated ingest, which shows it is telemetry-ingest answering.

```sh
make test-ti-chart   # the Service for each type, bad values refused; rendering only
```

## Node-agent on the spokes, without the Coroot operator

The spoke chart can run Coroot's node-agent as a plain DaemonSet
(`templates/node-agent.yaml`, values `nodeAgent.*`). No Coroot operator, `Coroot`
CRD or Coroot Helm chart is involved: the agent is one image configured by two
environment variables, `COLLECTOR_ENDPOINT` (it appends `/v1/metrics`,
`/v1/logs`, `/v1/traces` and `/v1/profiles`) and `API_KEY` (sent as
`X-Api-Key`). It does not call `/v1/config`; that is the cluster-agent's job,
and this path does not run the cluster-agent.

```sh
# 1. this cluster's ingest key, from the hub to the spoke (never in values)
hack/platform-mvp/copy-telemetry-credentials.sh us kind-us kind-hub
#   or, for every spoke in the kind lab:  make spoke-telemetry-credentials

# 2. the chart: a pinned image and the hub's address as the spoke sees it
helm upgrade --install spoke deploy/platform-mvp/chart/spoke --kube-context <spoke> \
  --set nodeAgent.enabled=true \
  --set nodeAgent.collectorURL=http://<hub address>:<port> \
  --set nodeAgent.image.tag=<pinned version>
```

### Delivering the key

> **Preferred: enroll the cluster from the UI** (Configuration, Clusters): a one-time token and one command, no key copied by hand, a key per cluster that
> can be revoked. See [24-enrollment.md](24-enrollment.md). What follows is the older way, which still works and uses the project's own ingest key.

`copy-telemetry-credentials.sh <project> [spoke-context] [hub-context]` copies
`<project>.ingest` from the hub's Secret `telemetry-ingest-keys` into Secret
`hub-telemetry-credentials` (entry `apiKey`) in the spoke's `telemetry-agent`
namespace, creating the namespace if needed. The contexts default to
`kind-<project>` and `kind-hub`; on GKE pass them explicitly, for example
`copy-telemetry-credentials.sh gke gke_proj_zone_spoke gke_proj_zone_hub`
(`kubectl config get-contexts` lists them). Only the **ingest** key goes to the
spoke. The read key never leaves the hub.

- **The key is never in an argument or in the output.** It travels through a
  pipe, so it does not appear in a process list or a log.
- **Safe to rerun.** It reports `created`, `updated` or `unchanged`. A key
  shorter than 16 characters, a project the hub has no ingest key for (the error
  lists the projects that have one) and an unreadable hub Secret all stop it
  before anything is written to the spoke.
- **Rotating a key.** Delete the hub Secret and re-apply the hub chart for a new
  key, then run the script again. The agents read the key when a pod starts, so
  running pods keep the old one until restarted: the script prints the command,
  or `RESTART=1` runs it. Until then the old key is refused (401) and the agents
  spool and retry.
- **Variables** for other names: `HUB_NAMESPACE`, `HUB_SECRET`, `AGENT_NAMESPACE`,
  `AGENT_SECRET`, `AGENT_DAEMONSET`, `KUBECTL`.

```sh
make test-telemetry-credentials   # against a stub kubectl; needs no cluster or Docker
```

Things the chart settles for you, and why:

- **`hostPID` and `privileged` stay on.** The agent loads eBPF programs and reads
  the host's files (machine id, container runtime sockets, logs) through
  `/proc/1/root`. Without them it cannot identify nodes or containers.
- **No Kubernetes API access.** No token, no RBAC: it reads cgroups and runtime
  sockets on the node.
- **A spool for metrics the hub cannot take.** The agent keeps up to
  `nodeAgent.spoolSize` on disk (an `emptyDir`, so it survives a container
  restart) and retries with a 5 to 60 second backoff. A full hub buffer answers
  503 and a wrong key 401: both are retried, never dropped. Only 400 and 413
  discard a batch. So a bad key shows up as a growing spool and repeated
  warnings in the agent's log.
- **Pinned image.** `nodeAgent.image.tag` has no default; the render fails
  without one, so a deploy never floats on `latest`.
- **One agent path at a time.** `coroot.enabled` and `nodeAgent.enabled` together
  are refused: two agents would report the same containers.

The hub address has to be reachable from the spoke's pods: see "Reaching the
service from the spokes" below. Plain http is fine on a private network; for
https set `nodeAgent.caSecret.name` for a private CA.

Without the cluster-agent there is no Kubernetes inventory (which workload owns
a pod). Containers are still identified as `/k8s/<namespace>/<pod>/<container>`.

```sh
make test-node-agent-chart   # render checks and a real API server (k3s); needs Docker. SKIP_APISERVER=1 skips k3s,
                             # which needs fs.inotify.max_user_instances raised while kind clusters run
```

## Test

```sh
make test-ti               # unit tests: decoders, auth, batching, handlers
make test-ti-integration   # the whole path against a real ClickHouse (needs Docker)
make validate-telemetry-ingest   # the Chainsaw tests, against a deployed hub
```

The integration test posts remote-write, OTLP and pprof through the real
handlers and reads everything back through the query API.

### Chainsaw tests

`tests/telemetry-ingest/` is a separate Chainsaw suite, not part of
`make validate`, because the service is opt-in. Deploy with `TELEMETRY_HUB=true`
first. It needs the Chainsaw CLI (`make install-chainsaw`), `kubectl`, `jq`,
`curl` and `python3` on the machine that runs it; the Makefile target sets
`TI_HELPERS` so the tests find their scripts.

| Test | What it proves |
|---|---|
| `01-deployed` | ClickHouse and telemetry-ingest are up; every fleet cluster has an ingest and a read key |
| `02-ingest-and-query` | remote-write metrics (with a counter reset), OTLP/JSON traces with hex ids, logs and a pprof profile are stored and read back through the API: labels, values, millisecond times, `rate=true`, trace and log search, top and folded stacks; the same metric in `us` and `eu` stays separate and eu sees none of us' traces, logs or profiles |
| `03-auth` | no key or an unknown key is 401, an ingest key cannot read and a read key cannot write, another project's path or one that does not exist is 403, a malformed query is 400 |

Each test creates its own data and reads only that, so they pass in any order
and on repeat runs. The logic is in `tests/telemetry-ingest/helpers/`;
`checks.sh` can also run against any URL (`TI_URL` plus `TI_KEY_<PROJECT>_<INGEST|READ>`),
which is how it was exercised against a locally built image.

## Service map

`hack/platform-mvp/servicemap/` draws the services and who calls whom from the
node-agent's data. It is a small local program plus a page; it reads the read API
and `kubectl`, and stores nothing. Standard library Python only.

```sh
kubectl --context <ctx> -n monitoring port-forward svc/telemetry-ingest 8080:80 &
export TELEMETRY_READ_KEY=$(kubectl --context <ctx> -n monitoring get secret telemetry-ingest-keys \
    -o go-template='{{index .data "gke.read"}}' | base64 -d)
python3 hack/platform-mvp/servicemap/server.py --project gke --kube-context <ctx>
# open http://127.0.0.1:8099
python3 hack/platform-mvp/servicemap/server.py --project gke --kube-context <ctx> --print 1h   # the graph as JSON
```

**Looking back at something that is over.** The default view is the last N minutes, which
averages a short incident away. Give a fixed range instead (RFC 3339 or unix seconds; `--to`
defaults to now, and a range is limited to 30 days):

```sh
python3 hack/platform-mvp/servicemap/server.py --project gke --kube-context <ctx> \
    --from 2026-11-07T13:48:00Z --to 2026-11-07T13:52:00Z          # prints the graph as JSON
# or in the page: http://127.0.0.1:8099/?from=2026-11-07T13:48:00Z&to=2026-11-07T13:52:00Z
```

With a fixed range the page shows the range in its status badge, disables the window picker
and stops refreshing. `/api/graph?from=...&to=...` takes the same parameters and answers
a 400 that says why for a backwards, malformed or too-long range.

How it works:

1. **Edges** are the node-agent's per-connection counters, read as rates over the
   window through `metrics/query_range?...&rate=true`:
   `container_net_tcp_successful_connects_total{destination, actual_destination}`,
   `container_net_tcp_failed_connects_total{destination}` and
   `container_http_requests_total{status}`. For each series the rate points are added up and
   divided by **every bucket of the range**, then the series of one caller and destination are
   summed. A bucket in which a series sent nothing has no point, so it counts as zero: a quiet
   stretch lowers the rate, and an outage reads as one. Averaging only the points that exist
   would skip every quiet moment. It would also count a restart twice, because the pod IP is a
   label (`actual_destination`), so the replacement pod is a new series that starts as the old
   one ends.
2. **Loopback is not an edge.** A connection to `127.0.0.0/8`, `::1` or `localhost` stays
   inside one host or one pod, so it is not a call between services and is dropped (either
   the address dialled or the peer actually reached being loopback is enough). Look-alikes
   such as `128.0.0.1` or `10.0.0.127` are kept. The graph reports how many container to
   destination pairs it dropped as `ignored.loopback`. With a service mesh this means the
   app's calls to its own sidecar disappear, and the sidecar's calls to other pods remain, as
   the workload's calls.
3. **Names** come from `kubectl get pods,services -A`: the caller's
   `container_id` (`/k8s/<namespace>/<pod>/<container>`) maps to a pod and its
   owning workload, and the destination address to a pod IP or a Service
   ClusterIP. `actual_destination` (the pod behind a Service address) is tried
   first. An address no pod or Service owns is drawn as an external node.
4. **Edge health** is the share of failed calls on an edge:
   - **Request errors:** HTTP 5xx, and the gRPC codes `UNKNOWN`, `DEADLINE_EXCEEDED`,
     `UNIMPLEMENTED`, `INTERNAL`, `UNAVAILABLE` and `DATA_LOSS`. gRPC runs over HTTP/2,
     which the agent counts in `container_http_requests_total` with status
     `grpc:<CODE>`. Codes the caller causes (`NOT_FOUND`, `INVALID_ARGUMENT`,
     `PERMISSION_DENIED`, `UNAUTHENTICATED`, ...) are not counted, as 4xx is not.
   - **Failed connects:** a refused or timed-out connection never becomes a request, so
     the request counters cannot see it. Each failed connect counts as one failed call:
     `(request errors + failed connects) / (requests + failed connects)`. This is an
     approximation, since a client that retries makes several attempts, but it keeps a
     callee that is refusing connections from looking healthy while some requests still
     get through. The edge's `errBasis` is `http`, `http+tcp` or `tcp`.
   - **No requests seen at all** (a database, a queue): the share of connects that
     failed, `failed / (successful + failed)`.
   The map asks for `from_zero=true`, so the first failure a counter ever records
   counts too. This needs a telemetry-ingest that supports the option; an older one ignores
   it, and the map then behaves as before.
   Latency (p95) is not wired in.

**Database and broker edges.** The agent counts a client's queries to a data store the way it
counts HTTP requests: `container_<db>_queries_total{status}` with the destination labels and a status of
`ok`, `failed` or `unknown`, and a latency histogram for most protocols. The map reads these for
Postgres, MySQL, Redis, Memcached, MongoDB, ClickHouse, Cassandra, FoundationDB, Kafka, RabbitMQ and
NATS. It first asks which metric names the project has and queries only the protocols the cluster
reports, so a cluster without Postgres costs nothing. ZooKeeper (a different status vocabulary), Dubbo
(an RPC protocol) and DNS are not mapped.

- **The edge** is the same edge as the connection edge to that database, now with a rate (`queries/s`,
  `req/s` or `msgs/s`), an error share (the failed queries, plus failed connects as for HTTP; `unknown` is
  a call, not an error) and a p95. It also carries `protocol` and `protocols`, and the database node
  carries `serves` (for example `["redis"]`), which the page shows on the node. The `errBasis` is `calls`
  or `calls+tcp`.
- **p95** is computed from the latency histogram with linear interpolation inside the bucket that holds
  the rank, as Prometheus does. When the rank falls in the overflow bucket it is the largest finite bound
  ("at least this"). It is the **client's** measurement. RabbitMQ and NATS count messages and keep no
  histogram, so their edges show no p95.
- **One workload reached over several protocols** (say ClickHouse over HTTP and over its native
  protocol) is one edge. Rates add, the unit becomes `calls/s`, and the p95 is that of the protocol that
  carries most of the calls, because HTTP and database histograms have different buckets and cannot be
  added.
- **How far to trust the latency.** The agent matches each request to its response, and that can go wrong
  for a protocol that keeps a connection open across statements. It was checked against the server's own
  view on a real cluster. For **Redis** the client's and the server's histograms agree (p50 2.5 ms and p95
  4.8 ms in both). For **ClickHouse** they did not: the client reported p95 8.7 s with 10% of calls over 5 s,
  while the ClickHouse container's own histogram said 22 ms and its `query_log` said 72 ms. So ClickHouse
  edges show rate and errors and **no latency**. The other protocols' latency has not been checked this way;
  compare the client's histogram with the matching `container_<db>_inbound_queries_duration_seconds_total`
  of the database container before relying on one.

- **The key** comes from `TELEMETRY_READ_KEY` or `--read-key-file`, never an
  argument, and the program refuses abbreviations of the option names so a
  mistyped `--read-key <secret>` is not taken as a file name and echoed.
- **Errors are shown, not hidden.** A rejected key, an unreachable service (it says
  to check the port-forward) and a wrong project each give a clear message; the
  page shows it instead of an empty map.
- **Partial data is flagged.** One call returns at most 500 series. If a metric
  has more, the page shows "(partial data)" and the reason on hover; use a shorter
  window.
- **What is missing:** only outbound connections of containers the agent tracked
  appear (a container is reported after about 30 seconds), and nothing is named
  for a workload `kubectl` cannot see. A map from traces (cross-service parent
  spans) is not built.

### Several clusters on one map

A project in `telemetry-ingest` is already one cluster, so the read API needs no change. The map reads one
project per cluster and names things from that cluster's own Kubernetes API. Describe the fleet in a JSON file
and pass it with `--clusters`:

```json
{"api": "http://127.0.0.1:8080",
 "clusters": [
   {"name": "us",  "project": "gke-us", "kubeContext": "gke_proj_zone_us", "readKeyFile": "us.key"},
   {"name": "dc1", "project": "dc1", "k8sFile": "dc1-inventory.json", "readKeyEnv": "DC1_READ_KEY",
    "api": "https://telemetry.dc1.example.com"}]}
```

```sh
python3 hack/platform-mvp/servicemap/server.py --clusters fleet.json            # the page, with a cluster filter
python3 hack/platform-mvp/servicemap/server.py --clusters fleet.json --print 1h  # the graph as JSON
```

- **Keys are never in the file.** Each cluster takes its read key from a file (`readKeyFile`) or an environment
  variable (`readKeyEnv`). A field such as `readKey` or `token` is refused with a message that does not repeat the value.
- **The map never guesses which cluster to read.** Each cluster must give exactly one of `kubeContext` and `k8sFile`
  (the output of `kubectl get pods,services,nodes -A -o json`, for a cluster the map host cannot reach). The current
  `kubectl` context is never used, because the wrong cluster would give a plausible, wrong map. Relative paths are
  relative to the file.
- **Ids carry the cluster** (`us/shop/frontend`, `dc1/shop/frontend`), because every cluster has its own `shop/frontend`.
  A single cluster (`--project`) keeps its plain ids. Each node and edge says which `cluster` it belongs to, and an
  external endpoint is one node however many clusters call it.
- **Calls between clusters** are recognised only by an address the target cluster **exposes**: a load balancer IP or
  host name, an external IP, or a node address with a NodePort. Pod and Service addresses are never matched across
  clusters, because they overlap: `10.0.0.11` in one cluster is a different pod from `10.0.0.11` in another, so such an
  address always means the caller's own cluster. The caller's own exposed addresses are tried first. An address two
  *other* clusters both claim cannot be told apart, so it is left as an external endpoint and counted in
  `ignored.ambiguous`. Such an edge has `crossCluster: true`, is drawn dashed, and belongs to the caller's cluster.
- **One cluster failing does not blank the map.** Clusters are read in parallel. One whose telemetry or inventory cannot
  be read is reported (`clusters[].ok` and `error`, and a warning, shown in the page's badge and overview) and the others
  are drawn. A cluster whose inventory is unreadable has no known exposed addresses, so calls to its load balancer show as
  external. A cluster whose telemetry alone failed is still known by its addresses, so calls *to* it are still drawn,
  and its own outgoing calls are what is missing. Only when no cluster can be read is it an error.

What this does not do yet: the map host still needs `kubectl` access to every cluster (or an exported inventory file),
so a datacenter the host cannot reach has to supply a file; each spoke pushing its own inventory is not built. A call is
recognised only by the exposed addresses above, so traffic through a path that rewrites addresses (a proxy or NAT that
is not one of those) shows as external. Everything is read over plain HTTP with static keys.

```sh
make test-servicemap   # the real code against a stub of the read API and a fixture cluster; python3 only
```

The tests check the numbers (summed series, error share, counter-derived edges),
that self-edges, host processes and unknown pods are skipped, that the key is
sent in a header and never in a URL or message, and each failure message. They
use a stub, so they do not prove the map against a real node-agent's data.

## Left out, on purpose

- **`GET /v1/config`.** Coroot uses it to tell agents which databases and
  services to scrape and with what credentials. Dropped for now; agents
  without it still send node, container and connection telemetry.
- **Coroot's analysis and UI** (service map, inspections, incidents, RCA).
  The read API returns raw telemetry; building a service map from the
  connection metrics is separate work (see `hack/platform-mvp/servicemap/`).
- **Per-tenant scoping.** A project is a fleet cluster. Telemetry inside a
  cluster is not split by tenant.
- **ServiceAccount-token auth.** The platform's other services use projected
  tokens; the Coroot agents only send an API key, so this uses keys for now.
- **Clustered ClickHouse.** Tables are plain `MergeTree` and
  `ReplacingMergeTree`; replicated and distributed variants are not created.
- **Automatic key delivery.** `copy-telemetry-credentials.sh` is run by hand or
  from the Makefile, and enrollment ([24-enrollment.md](24-enrollment.md)) replaces it with a command the cluster runs itself. A hub controller that
  pushes the key to each spoke through the connection the hub already holds (and restarts the agents on rotation) would remove that step; it is not written.

## Incident timing, MTTR and the instant summary

Every incident carries `timing`: `detect_seconds` (start of the trouble → opened), `acknowledge_seconds` (opened → first taken on),
`mitigate_seconds` and `resolve_seconds` (start of the trouble → first mitigated / last resolved). A stage that has not happened is absent.

`GET /api/v1/projects/{project}/incidents/stats?days=7` (1–90; a read key) gives, over the window, how many incidents were opened, resolved
and are still open, and MTTD, MTTA, MTTM and MTTR as count, mean, median, p90 and max (MTTR also by severity). Incidents resolved as
`false_positive` or `duplicate` are counted apart and left out of MTTR. Only the newest 500 incidents are read; `partial: true` says they did
not reach back to the start of the window.

`GET /api/v1/projects/{project}/incidents/{id}/summary` (a read key) is the incident's **instant summary**, computed in the service with no model:
a one-line headline (state, how long, and the most likely related change), the timing, up to five **findings** ranked by how often that kind of
thing is the cause and how close to the start it happened, a merged **timeline**, and the **gaps** (what could not be read or was not there).
It looks from 30 minutes before the start of the trouble to 5 minutes after its resolution (or now), at most a day of the incident. Its sources:

| Source | From | Needs |
|---|---|---|
| Rollouts | the workload's inventory history: versions whose `generation` went up, with the image change | the cluster collector |
| Kubernetes events | events about the workload, its ReplicaSets and pods, grouped by reason | the cluster collector (`--events=all` for Normal ones) |
| Process lineage | log records with `log.source=process` from fleet-node-agent: OOM kills, abnormal exits, binaries run for the first time, fork bursts | fleet-node-agent with `--process-lineage` |

A source that fails is named in the gaps and the rest is answered. The Claude analysis (`POST .../analysis`) is unchanged and separate.

To turn process lineage on in a spoke, run fleet-node-agent (`nodeAgent.image.repository`) with
`--set 'nodeAgent.extraArgs={--process-lineage}'`; its records go through the agent's logs, so the spoke must be sending logs to the hub.

## The read API's description, client and Claude skill

The logs, traces and metrics read API is described in `platform-mvp/telemetry-client/api/swagger.json` (Swagger 2.0). The module there holds
the Go client generated from it (go-swagger), a thin wrapper (`fleet.New(hub, project, readKey)`) and `fleetctl`, a command-line tool; see its
README. `server/apispec_test.go` checks that the server answers every operation the description has and that every logs/traces/metrics route
is described, and writes the answers as the client's test fixtures (`-update-fixtures`). Metric label matchers can also be given as a repeated
`match=<label>=<value>`, the form the description uses; `match.<label>=<value>` keeps working.

The Claude Code skill `.claude/skills/fleet-telemetry` lets Claude answer questions about the data ("what errors did checkout log in the
last hour?") by running `fleetctl` with a project's read key from `FLEET_READ_KEY_FILE`; it never sees or prints the key. The skill only
reads, but it applies only when it is used: what else Claude may run in a session is up to Claude Code's permission settings, so keep
cluster-changing commands (kubectl, helm) behind a prompt there.

### The MCP server (Claude Code, Azure AI Foundry)

`platform-mvp/telemetry-client/cmd/fleet-mcp` serves the same reads as MCP tools, read only: over stdio for Claude Code (with your key
file), and over HTTP for remote clients such as an Azure AI Foundry agent. Over HTTP it holds no key: each request sends a project's read
key (`X-API-Key`), which the server passes to telemetry-ingest for that request only. Deploy it with the hub chart:

```sh
make build-fleet-mcp-image push-fleet-mcp DOCKER_REGISTRY=... IMAGE_TAG=...
# hub-services values:
fleetMcp:
  enabled: true
  image: { repository: <registry>/fleet-mcp, tag: <tag> }
  ingress:            # Foundry needs an HTTPS endpoint it can reach
    enabled: true
    className: nginx
    host: mcp.example.com
    tlsSecretName: fleet-mcp-tls
    annotations: { cert-manager.io/cluster-issuer: <issuer> }
```

The Ingress publishes `/mcp` only and refuses to render without TLS. `hack/platform-mvp/test-fleet-mcp-chart.sh` checks the template. The
client README has the Claude Code command and the Foundry set-up.

## Bulk export and the Python SDK (training your own models)

`GET /api/v1/projects/{project}/export/{logs|spans|metrics}` streams a time range as Arrow (default), Parquet or NDJSON, and
`/export/incidents` gives the incidents that overlap it, with their timings: the labels. ClickHouse writes the format itself, through its
HTTP interface (`--clickhouse-http-url`), so no row passes through Go; every value a caller chooses is a ClickHouse query parameter.

| Rule | How |
|---|---|
| Who | an **export key** (`exportKeys` in the projects file; the chart adds `<cluster>.export` to `telemetry-ingest-keys` when `telemetryIngest.export.enabled`). It reads like a read key; a read key gets 403 on export, so the key a browser holds cannot pull a project's history. |
| Ranges | half-open, `[from, to)`: consecutive ranges never share a row. At most `--export-max-range` (24h) a call. |
| Size | each export is counted first; over `--export-max-rows` (10M) answers 413 with the count, and `/export/{dataset}/count` answers whatever the size. The count goes out as `X-Fleet-Rows`, so a client can tell a stream that broke off. |
| Load | `--export-concurrency` (2) exports per project at a time, 429 beyond; `--export-max-execution` (10m) per query in ClickHouse. |
| Usage | every export is logged with its project, dataset, format, rows and bytes: the record to bill or limit from. |

Metrics come with their labels (`metric, labels, time, value`), raw or one row per series and `step`, folded by `agg` (avg, min, max, or last
for counters). Off unless `--export`.

The API is described twice from one source: `telemetry-client/api/swagger.json` (Swagger 2.0, which go-swagger reads) and
`telemetry-client/api/openapi.json` (OpenAPI 3.0.3, the published description, converted by `api/openapi3.py` in `make generate`).
`server/apispec_test.go` checks that every route, export included, is described and answers.

`platform-mvp/telemetry-sdk-python` (`fleet-telemetry` on PyPI) reads it all: search, export to Arrow, pandas or resumable Parquet files
(chunked, split on 413, waiting on 429, checked against `X-Fleet-Rows`), the incidents, and `fleet_telemetry.ml` to turn metrics and incidents
into labelled windows with time-based splits (and a PyTorch dataset). `hack/platform-mvp/test-telemetry-sdk-e2e.sh` runs it against a real
ClickHouse and telemetry-ingest.

