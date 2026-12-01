#!/usr/bin/env bash
# The Python SDK end to end: a throwaway ClickHouse and telemetry-ingest with bulk export on, three hours of logs, spans and metrics
# written straight into ClickHouse, two incidents opened and resolved through the API (one a false positive), then the SDK's e2e tests
# (tests/test_e2e.py) run in a Python container against it: Arrow and Parquet from ClickHouse itself, chunking, counts, the incidents and
# a training dataset. Needs Docker and network (images, pip). Fresh random keys; everything is removed at the end.
set -euo pipefail

root="$(cd "$(dirname "$0")/../.." && pwd)"
pm="$root/platform-mvp"
ch_image="${CLICKHOUSE_IMAGE:-clickhouse/clickhouse-server:24.8}"
py_image="${PYTHON_IMAGE:-python:3.12-slim}"
curl_image="${CURL_IMAGE:-curlimages/curl:8.11.1}"
suffix="$$"
net="sdk-e2e-net-$suffix"
ch="sdk-e2e-ch-$suffix"
ti="sdk-e2e-ingest-$suffix"
cfg="$(mktemp -d)"

cleanup() {
  docker rm -f "$ch" "$ti" >/dev/null 2>&1 || true
  docker network rm "$net" >/dev/null 2>&1 || true
  if [ -n "$cfg" ] && [ -d "$cfg" ]; then find "$cfg" -mindepth 1 -delete && rmdir "$cfg"; fi
}
trap cleanup EXIT

key() { openssl rand -hex 16; }
ingest_key="$(key)" export_key="$(key)" manage_key="$(key)" other_key="$(key)"
cat >"$cfg/projects.json" <<EOF
{"projects":[{"name":"shop","ingestKeys":["$ingest_key"],"exportKeys":["$export_key"],"manageKeys":["$manage_key"]},
 {"name":"other","readKeys":["$other_key"]}]}
EOF
printf '%s' "$export_key" >"$cfg/export.key"
printf 'X-API-Key: %s\n' "$manage_key" >"$cfg/manage.hdr"
printf 'it-pass' >"$cfg/chpass"
chmod 755 "$cfg" && chmod 644 "$cfg"/*  # read by the containers' non-root users

echo "==> building telemetry-ingest"
docker build -q -t "telemetry-ingest:sdk-e2e" "$pm/telemetry-ingest" >/dev/null
docker network create "$net" >/dev/null
docker run -d --name "$ch" --network "$net" -e CLICKHOUSE_USER=it -e CLICKHOUSE_PASSWORD=it-pass "$ch_image" >/dev/null
q() { docker exec -i "$ch" clickhouse-client --user it --password it-pass "$@"; }
for _ in $(seq 1 60); do q -q 'SELECT 1' >/dev/null 2>&1 && break; sleep 1; done

docker run -d --name "$ti" --network "$net" -v "$cfg":/cfg:ro "telemetry-ingest:sdk-e2e" \
  --projects-file=/cfg/projects.json --clickhouse-addr="$ch:9000" --clickhouse-user=it --clickhouse-password-file=/cfg/chpass \
  --export --clickhouse-http-url="http://$ch:8123" --export-max-range=2h --export-max-rows=500 >/dev/null
echo "==> waiting for telemetry-ingest to create its tables"
for _ in $(seq 1 90); do q -q 'SELECT count() FROM telemetry.metrics_samples' >/dev/null 2>&1 && ready=1 && break; sleep 1; done
[ "${ready:-}" = 1 ] || { echo "telemetry-ingest did not start:" >&2; docker logs "$ti" 2>&1 | tail -20 >&2; exit 1; }

# Three hours, starting on the hour: base = the hour three hours ago. Logs: one a minute from checkout, one every 6 minutes from cart, and
# one for the other project. Spans: a root and a child a minute. Metrics: every 15 s, cpu on two containers (a gauge) and
# http_requests_total on one (a counter, 60 a minute).
base="$(q -q "SELECT toUnixTimestamp(toStartOfHour(now()) - INTERVAL 3 HOUR)")"
echo "==> seeding from $(date -u -d "@$base" +%FT%TZ)"
q -d telemetry -n <<SQL
INSERT INTO logs_records (Project, Timestamp, TraceId, SpanId, SeverityText, SeverityNumber, ServiceName, Body, ResourceAttributes, LogAttributes)
SELECT 'shop', fromUnixTimestamp64Nano(toInt64(($base + number * 60) * 1000000000)), '', '', if(number % 10 = 0, 'ERROR', 'INFO'),
  if(number % 10 = 0, 17, 9), '/k8s/shop/checkout', concat('checkout line ', toString(number)), map('k8s.pod', 'checkout-1'), map('log.source', 'stdout')
FROM numbers(180);
INSERT INTO logs_records (Project, Timestamp, TraceId, SpanId, SeverityText, SeverityNumber, ServiceName, Body, ResourceAttributes, LogAttributes)
SELECT 'shop', fromUnixTimestamp64Nano(toInt64(($base + number * 360) * 1000000000)), '', '', 'INFO', 9, '/k8s/shop/cart', 'cart', map(), map()
FROM numbers(30);
INSERT INTO logs_records (Project, Timestamp, TraceId, SpanId, SeverityText, SeverityNumber, ServiceName, Body, ResourceAttributes, LogAttributes)
VALUES ('other', fromUnixTimestamp64Nano(toInt64(($base + 60) * 1000000000)), '', '', 'ERROR', 17, '/k8s/other/x', 'not shop''s', map(), map());
INSERT INTO traces_spans (Project, Timestamp, TraceId, SpanId, ParentSpanId, SpanName, SpanKind, ServiceName, DurationNs, StatusCode, StatusMessage, ResourceAttributes, SpanAttributes)
SELECT 'shop', fromUnixTimestamp64Nano(toInt64(($base + number * 60) * 1000000000)), lower(hex(toUInt128(number + 1))), 'a' || toString(number), '',
  'POST /checkout', 'SPAN_KIND_SERVER', '/k8s/shop/checkout', 200000000 + number * 1000000, if(number % 10 = 0, 'ERROR', 'OK'), '', map(), map()
FROM numbers(180);
INSERT INTO traces_spans (Project, Timestamp, TraceId, SpanId, ParentSpanId, SpanName, SpanKind, ServiceName, DurationNs, StatusCode, StatusMessage, ResourceAttributes, SpanAttributes)
SELECT 'shop', fromUnixTimestamp64Nano(toInt64(($base + number * 60) * 1000000000 + 1000000)), lower(hex(toUInt128(number + 1))), 'b' || toString(number),
  'a' || toString(number), 'POST /pay', 'SPAN_KIND_CLIENT', '/k8s/shop/checkout', 150000000, 'OK', '', map(), map()
FROM numbers(180);
INSERT INTO metrics_series (Project, MetricName, SeriesHash, Labels, LastSeen) VALUES
 ('shop', 'container_resources_cpu_usage_ratio', 1, map('container_id', '/k8s/shop/checkout/a', 'job', 'node-agent'), now()),
 ('shop', 'container_resources_cpu_usage_ratio', 2, map('container_id', '/k8s/shop/checkout/b', 'job', 'node-agent'), now()),
 ('shop', 'http_requests_total', 3, map('container_id', '/k8s/shop/checkout/a', 'job', 'node-agent'), now());
INSERT INTO metrics_samples (Project, MetricName, SeriesHash, Timestamp, Value)
SELECT 'shop', 'container_resources_cpu_usage_ratio', 1, fromUnixTimestamp64Milli(toInt64(($base + number * 15) * 1000)), 0.25 FROM numbers(720)
UNION ALL SELECT 'shop', 'container_resources_cpu_usage_ratio', 2, fromUnixTimestamp64Milli(toInt64(($base + number * 15) * 1000)), 0.75 FROM numbers(720)
UNION ALL SELECT 'shop', 'http_requests_total', 3, fromUnixTimestamp64Milli(toInt64(($base + number * 15) * 1000)), toFloat64(1000 + number * 15) FROM numbers(720);
SQL

echo "==> opening and resolving two incidents through the API"
api() {
  docker run --rm --network "$net" -v "$cfg":/cfg:ro "$curl_image" -sS -f -H @/cfg/manage.hdr -H 'Content-Type: application/json' \
    -X POST "http://$ti:8080/api/v1/projects/shop/incidents$1" -d "$2"
}
iso() { date -u -d "@$1" +%FT%TZ; }
id1="$(api "" "{\"title\":\"checkout errors\",\"app\":\"/k8s/shop/checkout\",\"severity\":\"critical\",\"started_at\":\"$(iso $((base + 5400)))\"}" | sed -E 's/.*"id":"([^"]+)".*/\1/')"
api "/$id1/transitions" '{"to":"resolved","resolution":"fixed"}' >/dev/null
id2="$(api "" "{\"title\":\"cart noise\",\"app\":\"/k8s/shop/cart\",\"severity\":\"warning\",\"started_at\":\"$(iso $((base + 3600)))\"}" | sed -E 's/.*"id":"([^"]+)".*/\1/')"
api "/$id2/transitions" '{"to":"resolved","resolution":"false_positive"}' >/dev/null

echo "==> running the SDK's e2e tests"
docker run --rm --network "$net" -v "$pm":/pm:ro -v "$cfg/export.key":/run/export.key:ro \
  -e FLEET_E2E_HUB="http://$ti:8080" -e FLEET_E2E_PROJECT=shop -e FLEET_E2E_BASE="$(iso "$base")" -e FLEET_API_KEY_FILE=/run/export.key \
  -e PIP_DISABLE_PIP_VERSION_CHECK=1 -e PIP_ROOT_USER_ACTION=ignore \
  "$py_image" sh -c 'cp -r /pm/telemetry-sdk-python /pm/telemetry-client /tmp/ && cd /tmp/telemetry-sdk-python &&
    pip install -q ".[dev]" && python -m pytest -q -m e2e tests'
