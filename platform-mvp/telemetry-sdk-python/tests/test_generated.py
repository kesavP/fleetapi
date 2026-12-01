"""The generated layer: one module per operation of the API description, used by the hand-written one, and usable on its own."""

import asyncio
import json
import re
from pathlib import Path

import pytest

from fleet_telemetry import OPERATIONS, AsyncClient, AsyncExport, Client, Export, lowlevel
from fleet_telemetry.lowlevel import models, search_logs

from .conftest import KEY

OPENAPI = Path(__file__).resolve().parents[2] / "telemetry-client" / "api" / "openapi.json"


def snake(name: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


def operation_ids() -> set[str]:
    spec = json.loads(OPENAPI.read_text())
    return {op["operationId"] for methods in spec["paths"].values() for op in methods.values()}


def test_every_operation_is_a_generated_module_with_four_functions():
    for op in operation_ids():
        module = getattr(lowlevel, snake(op), None)
        assert module is not None, f"{op}: no fleet_telemetry.lowlevel.{snake(op)} (run make generate)"
        for fn in ("sync", "sync_detailed", "asyncio", "asyncio_detailed"):
            assert callable(getattr(module, fn, None)), f"{op}.{fn}"


@pytest.mark.parametrize("cls,export_cls", [(Client, Export), (AsyncClient, AsyncExport)])
def test_every_operation_has_a_method_on_both_clients(cls, export_cls):
    assert operation_ids() == set(OPERATIONS)
    c = cls("http://hub.invalid", "us", "k" * 20)
    for method in OPERATIONS.values():
        if "(...)." in method:  # a method of what the call returns
            assert callable(getattr(export_cls, method.split("(...).")[1], None)), f"{cls.__name__}: {method}"
            method = method.split("(...)")[0]
        obj = c
        for part in method.split("."):
            obj = getattr(obj, part, None)
            assert obj is not None, f"{cls.__name__}: {method} does not exist"


def test_the_low_level_layer_with_the_clients_raw_client(client, hub):
    r = search_logs.sync_detailed("us", client=client.raw, service="/k8s/shop/checkout", from_="2026-11-23T09:00:00Z")
    assert r.status_code == 200 and r.headers["content-type"] == "application/json"
    assert isinstance(r.parsed, models.LogsResponse) and r.parsed.data[0].body == "payment failed: upstream timeout"
    assert hub.asks[-1][2] == KEY and hub.asks[-1][1]["service"] == ["/k8s/shop/checkout"]
    denied = search_logs.sync_detailed("not-us", client=client.raw)
    assert denied.status_code == 403 and isinstance(denied.parsed, models.Error)
    assert denied.parsed.error == "this key cannot read that project"
    assert asyncio.run(search_logs.asyncio("us", client=client.raw)).data[0].severity == "ERROR"
    assert KEY not in repr(client.raw) and KEY not in repr(client)


def test_the_hand_written_layer_calls_the_generated_operations(client, monkeypatch):
    calls = []
    real = search_logs.sync_detailed

    def spy(*args, **kw):
        calls.append((args, sorted(kw)))
        return real(*args, **kw)
    monkeypatch.setattr(search_logs, "sync_detailed", spy)
    client.logs.search(service="/k8s/shop/checkout")
    assert calls and calls[0][0] == ("us",) and "client" in calls[0][1] and "from_" in calls[0][1]
