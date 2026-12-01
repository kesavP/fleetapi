import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from fleet_telemetry import OPERATIONS, APIError, Client, ConfigError, Export, Incident, LogRecord, Span

from .conftest import KEY

OPENAPI = Path(__file__).resolve().parents[2] / "telemetry-client" / "api" / "openapi.json"


def test_every_operation_of_the_api_description_has_a_method():
    spec = json.loads(OPENAPI.read_text())
    ops = {op["operationId"] for methods in spec["paths"].values() for op in methods.values()}
    assert ops == set(OPERATIONS), f"described but not covered: {ops - set(OPERATIONS)}; covered but not described: {set(OPERATIONS) - ops}"
    c = Client("http://hub.invalid", "us", "k" * 20)
    for method in OPERATIONS.values():
        if "(...)." in method:  # a method of what the call returns: an Export
            assert callable(getattr(Export, method.split("(...).")[1], None)), f"{method} does not exist"
            method = method.split("(...)")[0]
        obj = c
        for part in method.split("."):
            obj = getattr(obj, part, None)
            assert obj is not None, f"{method} does not exist"


def test_search_decodes_what_the_real_handlers_write(client, hub):
    logs = client.logs.search(service="/k8s/shop/checkout", severity="error", text="timeout", since=timedelta(hours=2), limit=5)
    assert logs == [LogRecord(time=datetime(2026, 11, 23, 10, tzinfo=timezone.utc), service="/k8s/shop/checkout", severity="ERROR",
                              severity_number=17, body="payment failed: upstream timeout", trace_id="4bf92f3577b34da6a3ce929d0e0e4736",
                              span_id="00f067aa0ba902b7", resource={"container.id": "/k8s/shop/checkout-7d9f8-x2bq4/app"},
                              attributes={"log.source": "stdout"})]
    path, q, key = hub.asks[-1]
    assert path.endswith("/projects/us/logs") and q["service"] == ["/k8s/shop/checkout"] and q["q"] == ["timeout"] and q["limit"] == ["5"]
    assert key == KEY
    start, end = datetime.fromisoformat(q["from"][0].replace("Z", "+00:00")), datetime.fromisoformat(q["to"][0].replace("Z", "+00:00"))
    assert end - start == timedelta(hours=2)

    spans = client.traces.search(status="ERROR", min_duration=timedelta(milliseconds=500), root_only=True)
    assert hub.asks[-1][1]["status"] == ["error"] and hub.asks[-1][1]["min_duration_ms"] == ["500"] and hub.asks[-1][1]["root"] == ["true"]
    assert isinstance(spans[0], Span) and spans[0].duration_ms == 1250 and spans[0].status == "ERROR"
    assert spans[0].attributes == {"http.status_code": "504"}
    trace = client.traces.get("4BF92F3577B34DA6A3CE929D0E0E4736")
    assert hub.asks[-1][0].endswith("/traces/4bf92f3577b34da6a3ce929d0e0e4736") and trace[1].parent_span_id == "00f067aa0ba902b7"
    assert trace[1].time == datetime(2026, 11, 23, 10, 0, 0, 10000, tzinfo=timezone.utc)
    with pytest.raises(ValueError):
        client.traces.get("../logs")

    assert client.logs.services() == ["/k8s/shop/cart", "/k8s/shop/checkout"]
    assert "container_resources_cpu_usage_seconds_total" in client.metrics.names()
    assert client.metrics.series("x", match={"job": "a"}) == [{"container_id": "/k8s/shop/checkout-7d9f8-x2bq4/app"}]
    assert hub.asks[-1][1]["match"] == ["job=a"]
    r = client.metrics.query("cpu", match={"container_id": "x", "job": "a"}, step=60, rate=True)
    assert hub.asks[-1][1]["match"] == ["container_id=x", "job=a"] and hub.asks[-1][1]["rate"] == ["true"]
    assert r.series[0].points[1] == (datetime(2026, 11, 23, 10, 1, tzinfo=timezone.utc), 0.5) and r.truncated is False
    with pytest.raises(ValueError):
        client.metrics.query("cpu", rate=True)


def test_export_description_and_incidents(client):
    d = client.export.describe()
    assert [c["name"] for c in d["datasets"]["metrics"]["columns"]] == ["metric", "labels", "time", "value"]
    assert client.export.max_range() == timedelta(days=1)
    [inc] = client.export.incidents("2026-11-01T00:00:00Z", "2026-11-24T00:00:00Z")
    assert isinstance(inc, Incident) and inc.app == "/k8s/shop/checkout" and inc.resolve_seconds == 2400 and inc.detect_seconds == 120
    assert inc.resolved_at == datetime(2026, 11, 23, 10, 40, tzinfo=timezone.utc) and not inc.is_noise


def test_the_key(hub, tmp_path, monkeypatch):
    for v in ("FLEET_API_KEY_FILE", "FLEET_API_KEY", "FLEET_READ_KEY_FILE", "FLEET_READ_KEY"):
        monkeypatch.delenv(v, raising=False)
    with pytest.raises(ConfigError, match="no key"):
        Client(hub.url, "us")
    f = tmp_path / "key"
    f.write_text(KEY + "\n")
    monkeypatch.setenv("FLEET_API_KEY_FILE", str(f))
    c = Client(hub.url, "us")
    assert c.logs.services() and hub.asks[-1][2] == KEY
    assert KEY not in repr(c) and KEY not in repr(c._t) and KEY not in repr(c.export.logs("2026-11-23T10:00:00Z", "2026-11-23T11:00:00Z"))
    monkeypatch.setenv("FLEET_API_KEY_FILE", str(tmp_path / "missing"))
    with pytest.raises(ConfigError, match="cannot read the key file"):
        Client(hub.url, "us")
    monkeypatch.delenv("FLEET_API_KEY_FILE")
    monkeypatch.setenv("FLEET_READ_KEY", KEY)  # fleetctl's variable works too
    assert Client(hub.url, "us").logs.services()
    for hub_url, project in [("hub.example.com", "us"), ("ftp://h", "us"), ("https://h/?x=1", "us"), ("https://h", "Bad_Name")]:
        with pytest.raises(ConfigError):
            Client(hub_url, project, KEY)


def test_the_hubs_refusal_is_an_api_error_without_the_key(hub):
    c = Client(hub.url, "us", "not-the-key-00000001", retries=0)
    with pytest.raises(APIError) as e:
        c.logs.search()
    assert e.value.status == 403 and e.value.message == "this key cannot read that project"
    assert "not-the-key" not in str(e.value)
    down = Client("http://127.0.0.1:9", "us", KEY, retries=0)
    with pytest.raises(APIError) as e:
        down.logs.services()
    assert e.value.status == 0 and "could not be reached" in str(e.value)
