"""The HTTP layer: the key, retries, and the hub's errors as exceptions. The key is sent in X-API-Key and is never in a repr, a log line or
an exception."""

from __future__ import annotations

import os
import random
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator, Mapping, Sequence

import httpx

from .errors import APIError, ConfigError, RateLimited

USER_AGENT = "fleet-telemetry-python"
RETRY_STATUSES = {429, 502, 503, 504}


def resolve_key(key: str | None) -> str:
    """The key: the argument, else FLEET_API_KEY_FILE / FLEET_API_KEY, else FLEET_READ_KEY_FILE / FLEET_READ_KEY (fleetctl's)."""
    if key is not None:
        if not key.strip():
            raise ConfigError("the key is empty")
        return key.strip()
    for file_var, value_var in (("FLEET_API_KEY_FILE", "FLEET_API_KEY"), ("FLEET_READ_KEY_FILE", "FLEET_READ_KEY")):
        path = os.environ.get(file_var, "").strip()
        if path:
            try:
                k = Path(path).expanduser().read_text().strip()
            except OSError as e:
                raise ConfigError(f"cannot read the key file {path} ({file_var}): {e.strerror}") from None
            if not k:
                raise ConfigError(f"the key file {path} ({file_var}) is empty")
            return k
        if os.environ.get(value_var, "").strip():
            return os.environ[value_var].strip()
    raise ConfigError("no key: pass key=..., or set FLEET_API_KEY_FILE to a file holding the project's key")


def iso(t: datetime | str | None) -> str | None:
    """A time as the API takes it: RFC 3339 in UTC. A naive datetime is taken to be UTC."""
    if t is None or isinstance(t, str):
        return t
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    return t.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def as_utc(t: datetime | str) -> datetime:
    if isinstance(t, str):
        t = datetime.fromisoformat(t.replace("Z", "+00:00"))
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    return t.astimezone(timezone.utc)


def time_range(since: timedelta | None, start: datetime | str | None, end: datetime | str | None,
               default: timedelta = timedelta(hours=1)) -> tuple[datetime, datetime]:
    """[start, end): end defaults to now, start to end - since (or end - default)."""
    e = as_utc(end) if end is not None else datetime.now(timezone.utc)
    if start is not None:
        s = as_utc(start)
    else:
        s = e - (since if since is not None else default)
    if not s < e:
        raise ValueError("start must be before end")
    return s, e


class Transport:
    def __init__(self, hub: str, key: str, *, timeout: float, retries: int, http_client: httpx.Client | None = None):
        u = httpx.URL(hub.strip())
        if u.scheme not in ("http", "https") or not u.host:
            raise ConfigError(f"the hub must be an http(s) URL such as https://hub.example.com, not {hub!r}")
        if u.query or u.fragment:
            raise ConfigError("the hub URL must not have a query or a fragment")
        self.base = str(u).rstrip("/") + "/api/v1"
        self.retries = max(0, retries)
        self._key = key
        self._owned = http_client is None
        self.http = http_client or httpx.Client(timeout=httpx.Timeout(timeout, connect=10.0), follow_redirects=False)

    def __repr__(self) -> str:
        return f"Transport({self.base!r})"

    def close(self) -> None:
        if self._owned:
            self.http.close()

    def _headers(self, accept: str = "application/json") -> dict[str, str]:
        return {"X-API-Key": self._key, "Accept": accept, "User-Agent": USER_AGENT}

    @staticmethod
    def _params(params: Mapping[str, Any] | None) -> list[tuple[str, str]]:
        out: list[tuple[str, str]] = []
        for k, v in (params or {}).items():
            if v is None or v is False:  # an unset filter, or a switch that is off
                continue
            if isinstance(v, bool):
                if v:
                    out.append((k, "true"))
            elif isinstance(v, (list, tuple)):
                out.extend((k, str(x)) for x in v)
            elif isinstance(v, datetime):
                out.append((k, iso(v)))  # type: ignore[arg-type]
            else:
                out.append((k, str(v)))
        return out

    def _sleep(self, attempt: int, retry_after: str | None) -> None:
        if retry_after:
            try:
                time.sleep(min(float(retry_after), 60.0))
                return
            except ValueError:
                pass
        time.sleep(min(0.5 * 2**attempt, 20.0) * (0.5 + random.random() / 2))

    def _send(self, path: str, params: Mapping[str, Any] | None, accept: str, stream: bool) -> httpx.Response:
        url = self.base + path
        q = self._params(params)
        for attempt in range(self.retries + 1):
            try:
                req = self.http.build_request("GET", url, params=q, headers=self._headers(accept))
                res = self.http.send(req, stream=stream)
            except (httpx.ConnectError, httpx.ReadTimeout, httpx.RemoteProtocolError) as e:
                if attempt == self.retries:
                    raise APIError(0, f"the hub could not be reached: {type(e).__name__}") from None
                self._sleep(attempt, None)
                continue
            if res.status_code in RETRY_STATUSES and attempt < self.retries:
                retry_after = res.headers.get("Retry-After")
                res.close()
                self._sleep(attempt, retry_after)
                continue
            if res.status_code >= 400:
                raise error_of(res)
            return res
        raise AssertionError("unreachable")

    def get_json(self, path: str, params: Mapping[str, Any] | None = None) -> Any:
        res = self._send(path, params, "application/json", stream=False)
        return res.json().get("data")

    def stream(self, path: str, params: Mapping[str, Any] | None, accept: str) -> httpx.Response:
        """A streamed GET; the caller closes the response."""
        return self._send(path, params, accept, stream=True)


def error_of(res: httpx.Response) -> APIError:
    if not res.is_stream_consumed:
        res.read()
    body: dict[str, Any] = {}
    try:
        body = res.json()
    except ValueError:
        pass
    msg = body.get("error") if isinstance(body, dict) else None
    msg = msg or res.reason_phrase or "error"
    res.close()
    if res.status_code == 429:
        return RateLimited(res.status_code, msg, retry_after=res.headers.get("Retry-After"))
    if res.status_code == 413:
        from .errors import ExportTooLarge

        return ExportTooLarge(res.status_code, msg, rows=body.get("rows"))
    return APIError(res.status_code, msg)


class ResponseReader:
    """A file-like view of a streamed response, for pyarrow's stream reader."""

    def __init__(self, chunks: Iterator[bytes]):
        self._it = chunks
        self._buf = b""
        self.closed = False
        self.bytes_read = 0

    def readable(self) -> bool:
        return True

    def read(self, n: int = -1) -> bytes:
        while n < 0 or len(self._buf) < n:
            try:
                chunk = next(self._it)
            except StopIteration:
                break
            self._buf += chunk
        if n < 0:
            out, self._buf = self._buf, b""
        else:
            out, self._buf = self._buf[:n], self._buf[n:]
        self.bytes_read += len(out)
        return out

    def close(self) -> None:
        self.closed = True


def join(xs: Sequence[str] | str | None) -> list[str] | None:
    if xs is None:
        return None
    return [xs] if isinstance(xs, str) else list(xs)
