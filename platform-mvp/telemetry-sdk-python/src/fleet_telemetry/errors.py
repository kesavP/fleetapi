"""The SDK's exceptions. None of them ever holds the key."""

from __future__ import annotations


class FleetError(Exception):
    """Every error the SDK raises."""


class ConfigError(FleetError):
    """The hub, project or key is missing or wrong, before any call."""


class APIError(FleetError):
    """The hub refused, or could not be reached (status 0). `message` is the hub's own."""

    def __init__(self, status: int, message: str):
        super().__init__(f"the hub answered {status}: {message}" if status else message)
        self.status = status
        self.message = message


class RateLimited(APIError):
    """The project already runs as many exports as it may (429), after the retries."""

    def __init__(self, status: int, message: str, retry_after: str | None = None):
        super().__init__(status, message)
        self.retry_after = retry_after


class ExportTooLarge(APIError):
    """One range has more rows than one export may return (413). The SDK splits the range itself; this is raised only when a range of
    one second is still too large."""

    def __init__(self, status: int, message: str, rows: int | None = None):
        super().__init__(status, message)
        self.rows = rows


class ExportIncomplete(FleetError):
    """A stream ended with fewer rows than the hub counted (X-Fleet-Rows): the connection or the export broke off. Retry the range."""

    def __init__(self, dataset: str, start: str, end: str, expected: int, got: int):
        super().__init__(f"the {dataset} export of [{start}, {end}) ended after {got} of {expected} rows")
        self.expected, self.got = expected, got
