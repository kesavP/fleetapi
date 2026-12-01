"""Bulk export: a dataset over a time range, as Arrow, pandas or Parquet files, with Export (sync) and AsyncExport (async).

The range is cut into chunks (an hour by default, never longer than the hub allows); each chunk is one streamed call of the generated
export operation. A chunk the hub finds too big (413) is split in two until it fits, a busy project (429) is waited for, and every
stream is checked against the row count the hub sent first (X-Fleet-Rows), so an export that broke off is retried rather than silently
short. Ranges are half-open, so chunks never share a row.
"""

from __future__ import annotations

import os
import tempfile
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, Any, AsyncIterator, Callable, Iterator

import httpx
import pyarrow as pa
import pyarrow.parquet as pq

from ._generated.api.export import count_logs, count_metrics, count_spans, export_logs, export_metrics, export_spans
from ._generated.models.count_metrics_agg import CountMetricsAgg
from ._generated.models.count_spans_status import CountSpansStatus
from ._generated.models.export_logs_format import ExportLogsFormat
from ._generated.models.export_metrics_agg import ExportMetricsAgg
from ._generated.models.export_metrics_format import ExportMetricsFormat
from ._generated.models.export_spans_format import ExportSpansFormat
from ._generated.models.export_spans_status import ExportSpansStatus
from ._http import ResponseReader, iso
from .errors import ExportIncomplete, ExportTooLarge

if TYPE_CHECKING:
    from .client import AsyncClient, Client

MEDIA = {"arrow": "application/vnd.apache.arrow.stream", "parquet": "application/vnd.apache.parquet"}
MIN_CHUNK = timedelta(seconds=1)
SPOOL_BYTES = 64 << 20  # an async chunk is kept in memory up to this, then on disk, before it is read


@dataclass(frozen=True)
class _Dataset:
    export: ModuleType
    count: ModuleType
    format: type
    enums: dict[str, tuple[type, type]]  # parameter -> (its enum in the export operation, in the count operation)


DATASETS = {
    "logs": _Dataset(export_logs, count_logs, ExportLogsFormat, {}),
    "spans": _Dataset(export_spans, count_spans, ExportSpansFormat, {"status": (ExportSpansStatus, CountSpansStatus)}),
    "metrics": _Dataset(export_metrics, count_metrics, ExportMetricsFormat, {"agg": (ExportMetricsAgg, CountMetricsAgg)}),
}


@dataclass(frozen=True, slots=True)
class Chunk:
    start: datetime
    end: datetime

    def stamp(self) -> str:
        return f"{self.start:%Y%m%dT%H%M%S}{self.start.microsecond:06d}Z-{self.end:%Y%m%dT%H%M%S}{self.end.microsecond:06d}Z"


ProgressFn = Callable[[Chunk, int], None]


class _ExportBase:
    def __init__(self, client: Any, dataset: str, start: datetime, end: datetime, params: dict[str, Any],
                 chunk: timedelta | None, progress: ProgressFn | None):
        self._client = client
        self.dataset = dataset
        self.start, self.end = start, end
        self.params = {k: v for k, v in params.items() if v is not None}
        self._chunk = chunk
        self._progress = progress
        self._ds = DATASETS[dataset]

    def __repr__(self) -> str:
        return f"{type(self).__name__}({self.dataset!r}, {iso(self.start)} .. {iso(self.end)}, {self.params})"

    def _plan(self, limit: timedelta) -> list[Chunk]:
        size = min(self._chunk or timedelta(hours=1), limit)
        if size < MIN_CHUNK:
            raise ValueError("chunk must be at least one second")
        out, t = [], self.start
        while t < self.end:
            out.append(Chunk(t, min(t + size, self.end)))
            t = out[-1].end
        return out

    def _kw(self, c: Chunk, *, count: bool, fmt: str | None = None) -> dict[str, Any]:
        """The generated operation's keyword arguments for a chunk."""
        kw: dict[str, Any] = {"from_": iso(c.start), "to": iso(c.end)}
        for k, v in self.params.items():
            enums = self._ds.enums.get(k)
            kw[k] = (enums[1] if count else enums[0])(v) if enums else v
        if fmt is not None:
            kw["format_"] = self._ds.format(fmt)
        return kw

    @staticmethod
    def _halves(c: Chunk) -> tuple[Chunk, Chunk] | None:
        """The chunk's two halves, or None when it is already as short as a chunk may be."""
        if c.end - c.start <= MIN_CHUNK:
            return None
        mid = c.start + (c.end - c.start) / 2
        return Chunk(c.start, mid), Chunk(mid, c.end)

    def _checked(self, c: Chunk, expected: int, got: int) -> None:
        if expected >= 0 and got < expected:
            raise ExportIncomplete(self.dataset, iso(c.start), iso(c.end), expected, got)  # type: ignore[arg-type]

    def _parquet_path(self, d: Path, c: Chunk) -> Path:
        return d / f"{self.dataset}-{c.stamp()}.parquet"

    @staticmethod
    def _complete(path: Path) -> bool:
        try:
            pq.read_metadata(path)
            return True
        except (pa.ArrowInvalid, OSError):
            return False

    def _arrow_from(self, c: Chunk, src: Any, expected: int, read: Callable[[], int]) -> pa.Table:
        try:
            table = pa.ipc.open_stream(src).read_all()
        except (pa.ArrowInvalid, OSError) as e:
            if expected == 0 and read() == 0:
                return pa.table({})
            raise ExportIncomplete(self.dataset, iso(c.start), iso(c.end), expected, 0) from e  # type: ignore[arg-type]
        self._checked(c, expected, table.num_rows)
        return table

    def _finish_parquet(self, c: Chunk, part: Path, path: Path, expected: int) -> Path:
        got = pq.read_metadata(part).num_rows if self._complete(part) else 0
        if expected >= 0 and got < expected:
            part.unlink(missing_ok=True)
            self._checked(c, expected, got)
        os.replace(part, path)
        return path


def _rows(res: httpx.Response) -> int:
    return int(res.headers.get("X-Fleet-Rows", "-1"))


def _concat(tables: list[pa.Table]) -> pa.Table:
    tables = [t for t in tables if t.num_columns]
    return pa.concat_tables(tables, promote_options="default") if tables else pa.table({})


class Export(_ExportBase):
    """A planned export; nothing is fetched until it is read. Make one with client.export.logs(), .spans() or .metrics()."""

    _client: Client

    def chunk_size(self) -> timedelta:
        return min(self._chunk or timedelta(hours=1), self._client.export.max_range())

    def chunks(self) -> list[Chunk]:
        return self._plan(self._client.export.max_range())

    def count(self) -> int:
        """How many rows the export has, counted by the hub chunk by chunk (whatever their size)."""
        t = self._client._t
        return sum(int(t.call(self._ds.count, self._client.project, **self._kw(c, count=True)).data.rows) for c in self.chunks())

    def _each(self, fetch: Callable[[Chunk], Any]) -> Iterator[tuple[Chunk, Any]]:
        """Each chunk's result in time order: a chunk too large is split, one that broke off is fetched again (up to the retries)."""
        todo = deque(self.chunks())
        while todo:
            c = todo.popleft()
            for attempt in range(self._client._t.retries + 1):
                try:
                    result = fetch(c)
                    break
                except ExportTooLarge:
                    halves = self._halves(c)
                    if halves is None:
                        raise
                    todo.extendleft(reversed(halves))
                    result = None
                    break
                except ExportIncomplete:
                    if attempt == self._client._t.retries:
                        raise
            if result is not None:
                yield c, result

    def _arrow_chunk(self, c: Chunk) -> pa.Table:
        res = self._client._t.stream(self._ds.export, self._client.project, accept=MEDIA["arrow"], **self._kw(c, count=False, fmt="arrow"))
        try:
            src = ResponseReader(res.iter_bytes())
            return self._arrow_from(c, src, _rows(res), lambda: src.bytes_read)
        finally:
            res.close()

    def tables(self) -> Iterator[tuple[Chunk, pa.Table]]:
        """Each chunk as an Arrow table, in time order, one in memory at a time: for data larger than memory."""
        for c, table in self._each(self._arrow_chunk):
            if self._progress:
                self._progress(c, table.num_rows)
            yield c, table

    def batches(self) -> Iterator[pa.RecordBatch]:
        for _, table in self.tables():
            yield from table.to_batches()

    def to_arrow(self) -> pa.Table:
        """The whole export as one Arrow table (it must fit in memory; see tables() and to_parquet() otherwise)."""
        return _concat([t for _, t in self.tables()])

    def to_pandas(self):
        """The whole export as a pandas DataFrame; maps (labels, attributes) become dicts. Needs pandas."""
        return self.to_arrow().to_pandas(maps_as_pydicts="strict")

    def to_parquet(self, directory: str | os.PathLike[str], *, overwrite: bool = False) -> list[Path]:
        """Writes one Parquet file per chunk into directory and returns their paths, in time order. A chunk whose file is already there
        (and complete) is not fetched again, so an interrupted export picks up where it stopped."""
        d = Path(directory)
        d.mkdir(parents=True, exist_ok=True)

        def fetch(c: Chunk) -> Path:
            path = self._parquet_path(d, c)
            if path.exists() and not overwrite and self._complete(path):
                return path
            part = path.with_suffix(".parquet.part")
            res = self._client._t.stream(self._ds.export, self._client.project, accept=MEDIA["parquet"],
                                         **self._kw(c, count=False, fmt="parquet"))
            try:
                with open(part, "wb") as f:
                    for b in res.iter_bytes():
                        f.write(b)
            finally:
                res.close()
            return self._finish_parquet(c, part, path, _rows(res))

        paths = []
        for c, path in self._each(fetch):
            if self._progress:
                self._progress(c, pq.read_metadata(path).num_rows)
            paths.append(path)
        return paths


class AsyncExport(_ExportBase):
    """Export for AsyncClient: the same, awaited. `async for chunk, table in ex.tables()`, `await ex.to_arrow()`."""

    _client: AsyncClient

    async def chunks(self) -> list[Chunk]:
        return self._plan(await self._client.export.max_range())

    async def count(self) -> int:
        t, n = self._client._t, 0
        for c in await self.chunks():
            n += int((await t.acall(self._ds.count, self._client.project, **self._kw(c, count=True))).data.rows)
        return n

    async def _each(self, fetch: Callable[[Chunk], Any]) -> AsyncIterator[tuple[Chunk, Any]]:
        todo = deque(await self.chunks())
        while todo:
            c = todo.popleft()
            for attempt in range(self._client._t.retries + 1):
                try:
                    result = await fetch(c)
                    break
                except ExportTooLarge:
                    halves = self._halves(c)
                    if halves is None:
                        raise
                    todo.extendleft(reversed(halves))
                    result = None
                    break
                except ExportIncomplete:
                    if attempt == self._client._t.retries:
                        raise
            if result is not None:
                yield c, result

    async def _arrow_chunk(self, c: Chunk) -> pa.Table:
        res = await self._client._t.astream(self._ds.export, self._client.project, accept=MEDIA["arrow"],
                                            **self._kw(c, count=False, fmt="arrow"))
        # pyarrow reads from a file: the chunk is spooled (in memory up to SPOOL_BYTES, then on disk) as it arrives, then read
        with tempfile.SpooledTemporaryFile(max_size=SPOOL_BYTES) as spool:
            try:
                async for b in res.aiter_bytes():
                    spool.write(b)
            finally:
                await res.aclose()
            size = spool.tell()
            spool.seek(0)
            return self._arrow_from(c, spool, _rows(res), lambda: size)

    async def tables(self) -> AsyncIterator[tuple[Chunk, pa.Table]]:
        async for c, table in self._each(self._arrow_chunk):
            if self._progress:
                self._progress(c, table.num_rows)
            yield c, table

    async def to_arrow(self) -> pa.Table:
        return _concat([t async for _, t in self.tables()])

    async def to_pandas(self):
        return (await self.to_arrow()).to_pandas(maps_as_pydicts="strict")

    async def to_parquet(self, directory: str | os.PathLike[str], *, overwrite: bool = False) -> list[Path]:
        d = Path(directory)
        d.mkdir(parents=True, exist_ok=True)

        async def fetch(c: Chunk) -> Path:
            path = self._parquet_path(d, c)
            if path.exists() and not overwrite and self._complete(path):
                return path
            part = path.with_suffix(".parquet.part")
            res = await self._client._t.astream(self._ds.export, self._client.project, accept=MEDIA["parquet"],
                                                **self._kw(c, count=False, fmt="parquet"))
            try:
                with open(part, "wb") as f:
                    async for b in res.aiter_bytes():
                        f.write(b)
            finally:
                await res.aclose()
            return self._finish_parquet(c, part, path, _rows(res))

        paths = []
        async for c, path in self._each(fetch):
            if self._progress:
                self._progress(c, pq.read_metadata(path).num_rows)
            paths.append(path)
        return paths
