"""fleet-telemetry: a project's logs, traces and metrics from the fleet hub, and bulk export of them for training your own models.

    from datetime import timedelta
    from fleet_telemetry import Client

    with Client("https://hub.example.com", "shop") as c:     # the key from FLEET_API_KEY_FILE
        errors = c.logs.search(service="/k8s/shop/checkout", severity="error", since=timedelta(hours=1))
        table = c.export.logs("2026-11-01T00:00:00Z", "2026-11-08T00:00:00Z").to_arrow()

AsyncClient is the same, awaited. fleet_telemetry.ml makes training datasets; fleet_telemetry.lowlevel is the generated layer underneath
(every operation as sync, sync_detailed, asyncio and asyncio_detailed).
"""

from .client import OPERATIONS, AsyncClient, Client
from .errors import APIError, ConfigError, ExportIncomplete, ExportTooLarge, FleetError, RateLimited
from .export import AsyncExport, Chunk, Export
from .models import Incident, LogRecord, MetricResult, MetricSeries, Span

__version__ = "0.1.0"

__all__ = [
    "Client", "AsyncClient", "OPERATIONS", "Export", "AsyncExport", "Chunk", "LogRecord", "Span", "MetricSeries", "MetricResult", "Incident",
    "FleetError", "ConfigError", "APIError", "RateLimited", "ExportTooLarge", "ExportIncomplete", "__version__",
]
