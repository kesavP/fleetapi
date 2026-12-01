"""The layer between the hand-written API and the generated one (_generated): the key, retries, and the hub's errors as exceptions.

Every call goes through a generated operation module (_generated.api.<tag>.<operation>): Transport.call runs its sync_detailed,
Transport.acall its asyncio_detailed, and the stream methods send the request its _get_kwargs builds, with the generated client's httpx
client, so an export is read as it arrives instead of being buffered. The key is the generated client's token, sent in X-API-Key; it is
never in a repr or an exception.
"""

from __future__ import annotations

import asyncio
import json
import os
import random
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import ModuleType
from typing import Any, Iterator

import httpx

from ._generated.client import AuthenticatedClient
from ._generated.errors import UnexpectedStatus
from ._generated.models.error import Error
from .errors import APIError, ConfigError, ExportTooLarge, RateLimited

USER_AGENT = "fleet-telemetry-python"
RETRY_STATUSES = {429, 502, 503, 504}
NETWORK_ERRORS = (httpx.ConnectError, httpx.ReadTimeout, httpx.WriteTimeout, httpx.PoolTimeout, httpx.RemoteProtocolError)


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
    s = as_utc(start) if start is not None else e - (since if since is not None else default)
    if not s < e:
        raise ValueError("start must be before end")
    return s, e


class RawClient(AuthenticatedClient):
    """The generated client, with a repr that leaves the key out (the generated one shows every field)."""

    __slots__ = ()

    def __repr__(self) -> str:
        return f"AuthenticatedClient(base_url={self._base_url!r})"


def raw_client(hub: str, key: str, *, timeout: float, httpx_args: dict[str, Any] | None, verify_ssl: Any) -> RawClient:
    u = httpx.URL(hub.strip())
    if u.scheme not in ("http", "https") or not u.host:
        raise ConfigError(f"the hub must be an http(s) URL such as https://hub.example.com, not {hub!r}")
    if u.query or u.fragment:
        raise ConfigError("the hub URL must not have a query or a fragment")
    return RawClient(base_url=str(u).rstrip("/") + "/api/v1", token=key, prefix="", auth_header_name="X-API-Key",
                     headers={"User-Agent": USER_AGENT}, timeout=httpx.Timeout(timeout, connect=10.0), verify_ssl=verify_ssl,
                     follow_redirects=False, raise_on_unexpected_status=True, httpx_args=dict(httpx_args or {}))


def error_of(status: int, parsed: Any, content: bytes | None, headers: Any = None) -> APIError:
    """The SDK's exception for an answer that is not a success: the hub's own message, from the generated Error model or the raw body."""
    msg, rows = None, None
    if isinstance(parsed, Error):
        msg = parsed.error or None
        rows = parsed.additional_properties.get("rows")
    elif content:
        try:
            body = json.loads(content)
            if isinstance(body, dict):
                msg, rows = body.get("error"), body.get("rows")
        except ValueError:
            pass
    msg = msg or httpx.codes.get_reason_phrase(status) or "error"
    if status == 429:
        return RateLimited(status, msg, retry_after=(headers or {}).get("Retry-After"))
    if status == 413:
        return ExportTooLarge(status, msg, rows=rows)
    return APIError(status, msg)


def _backoff(attempt: int, retry_after: str | None) -> float:
    if retry_after:
        try:
            return min(float(retry_after), 60.0)
        except ValueError:
            pass
    return min(0.5 * 2**attempt, 20.0) * (0.5 + random.random() / 2)


class Transport:
    def __init__(self, raw: RawClient, retries: int):
        self.raw = raw
        self.retries = max(0, retries)

    def __repr__(self) -> str:
        return f"Transport({self.raw!r})"

    # -- one generated operation, with retries; returns its parsed answer or raises

    def _outcome(self, attempt: int, status: int, parsed: Any, content: bytes | None, headers: Any) -> tuple[bool, float]:
        """Whether to retry, and after how long; raises when it is an error not to retry."""
        if status in RETRY_STATUSES and attempt < self.retries:
            return True, _backoff(attempt, (headers or {}).get("Retry-After"))
        if status >= 400:
            raise error_of(status, parsed, content, headers)
        return False, 0.0

    def call(self, op: ModuleType, *args: Any, **kw: Any) -> Any:
        for attempt in range(self.retries + 1):
            try:
                res = op.sync_detailed(*args, client=self.raw, **kw)
                status, parsed, content, headers = int(res.status_code), res.parsed, res.content, res.headers
            except UnexpectedStatus as e:
                status, parsed, content, headers = e.status_code, None, e.content, None
            except NETWORK_ERRORS as e:
                if attempt == self.retries:
                    raise APIError(0, f"the hub could not be reached: {type(e).__name__}") from None
                time.sleep(_backoff(attempt, None))
                continue
            retry, wait = self._outcome(attempt, status, parsed, content, headers)
            if not retry:
                return parsed
            time.sleep(wait)
        raise AssertionError("unreachable")

    async def acall(self, op: ModuleType, *args: Any, **kw: Any) -> Any:
        for attempt in range(self.retries + 1):
            try:
                res = await op.asyncio_detailed(*args, client=self.raw, **kw)
                status, parsed, content, headers = int(res.status_code), res.parsed, res.content, res.headers
            except UnexpectedStatus as e:
                status, parsed, content, headers = e.status_code, None, e.content, None
            except NETWORK_ERRORS as e:
                if attempt == self.retries:
                    raise APIError(0, f"the hub could not be reached: {type(e).__name__}") from None
                await asyncio.sleep(_backoff(attempt, None))
                continue
            retry, wait = self._outcome(attempt, status, parsed, content, headers)
            if not retry:
                return parsed
            await asyncio.sleep(wait)
        raise AssertionError("unreachable")

    # -- a streamed answer: the generated module builds the request, httpx streams it; the caller closes the response

    def _request(self, http: httpx.Client | httpx.AsyncClient, op: ModuleType, args: tuple, kw: dict, accept: str) -> httpx.Request:
        k = op._get_kwargs(*args, **kw)
        return http.build_request(k["method"].upper(), k["url"], params=k.get("params"), headers={"Accept": accept})

    def stream(self, op: ModuleType, *args: Any, accept: str, **kw: Any) -> httpx.Response:
        http = self.raw.get_httpx_client()
        for attempt in range(self.retries + 1):
            try:
                res = http.send(self._request(http, op, args, kw, accept), stream=True)
            except NETWORK_ERRORS as e:
                if attempt == self.retries:
                    raise APIError(0, f"the hub could not be reached: {type(e).__name__}") from None
                time.sleep(_backoff(attempt, None))
                continue
            if res.status_code < 400:
                return res
            res.read()
            res.close()
            retry, wait = self._outcome(attempt, res.status_code, None, res.content, res.headers)
            time.sleep(wait)
        raise AssertionError("unreachable")

    async def astream(self, op: ModuleType, *args: Any, accept: str, **kw: Any) -> httpx.Response:
        http = self.raw.get_async_httpx_client()
        for attempt in range(self.retries + 1):
            try:
                res = await http.send(self._request(http, op, args, kw, accept), stream=True)
            except NETWORK_ERRORS as e:
                if attempt == self.retries:
                    raise APIError(0, f"the hub could not be reached: {type(e).__name__}") from None
                await asyncio.sleep(_backoff(attempt, None))
                continue
            if res.status_code < 400:
                return res
            await res.aread()
            await res.aclose()
            retry, wait = self._outcome(attempt, res.status_code, None, res.content, res.headers)
            await asyncio.sleep(wait)
        raise AssertionError("unreachable")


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
