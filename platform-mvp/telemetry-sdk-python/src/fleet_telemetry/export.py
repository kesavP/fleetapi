"""Bulk export: a dataset over a time range, as Arrow, pandas or Parquet files.

The range is cut into chunks (an hour by default, never longer than the hub allows); each chunk is one streamed call. A chunk the hub
finds too big (413) is split in two until it fits, a busy project (429) is waited for, and every stream is checked against the row count
the hub sent first (X-Fleet-Rows), so an export that broke off is retried rather than silently short. Ranges are half-open, so chunks
never share a row.
"""

from __future__ import annotations

import os
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Iterator

import pyarrow as pa
import pyarrow.parquet as pq

from ._http import ResponseReader, iso
from .errors import ExportIncomplete, ExportTooLarge

if TYPE_CHECKING:
    from .client import Client

MEDIA = {"arrow": "application/vnd.apache.arrow.stream", "parquet": "application/vnd.apache.parquet"}
MIN_CHUNK = timedelta(seconds=1)


@dataclass(frozen=True, slots=True)
class Chunk:
    start: datetime
    end: datetime

    def stamp(self) -> str:
        return f"{self.start:%Y%m%dT%H%M%S}{self.start.microsecond:06d}Z-{self.end:%Y%m%dT%H%M%S}{self.end.microsecond:06d}Z"


ProgressFn = Callable[[Chunk, int], None]


class Export:
    """A planned export; nothing is fetched until it is read. Make one with client.export.logs(), .spans() or .metrics()."""

    def __init__(self, client: Client, dataset: str, start: datetime, end: datetime, params: dict[str, Any],
                 chunk: timedelta | None, progress: ProgressFn | None):
        self._client = client
        self.dataset = dataset
        self.start, self.end = start, end
        self.params = params
        self._chunk = chunk
        self._progress = progress

    def __repr__(self) -> str:
        return f"Export({self.dataset!r}, {iso(self.start)} .. {iso(self.end)}, {self.params})"

    # -- planning

    def chunk_size(self) -> timedelta:
        limit = self._client.export.max_range()
        size = min(self._chunk or timedelta(hours=1), limit)
        if size < MIN_CHUNK:
            raise ValueError("chunk must be at least one second")
        return size

    def chunks(self) -> list[Chunk]:
        size, out, t = self.chunk_size(), [], self.start
        while t < self.end:
            out.append(Chunk(t, min(t + size, self.end)))
            t = out[-1].end
        return out

    def _path(self, sub: str = "") -> str:
        return f"/projects/{self._client.project}/export/{self.dataset}{sub}"

    def _query(self, c: Chunk, **extra: Any) -> dict[str, Any]:
        return {"from": iso(c.start), "to": iso(c.end), **self.params, **extra}

    def count(self) -> int:
        """How many rows the export has, counted by the hub chunk by chunk (whatever their size)."""
        return sum(int(self._client._t.get_json(self._path("/count"), self._query(c))["rows"]) for c in self.chunks())

    # -- reading

    def _with_splits(self, fetch: Callable[[Chunk], Any]) -> Iterator[tuple[Chunk, Any]]:
        todo = deque(self.chunks())
        while todo:
            c = todo.popleft()
            try:
                yield c, fetch(c)
            except ExportTooLarge:
                if c.end - c.start <= MIN_CHUNK:
                    raise
                mid = c.start + (c.end - c.start) / 2
                todo.appendleft(Chunk(mid, c.end))
                todo.appendleft(Chunk(c.start, mid))

    def _retrying(self, fetch: Callable[[Chunk], Any]) -> Callable[[Chunk], Any]:
        def run(c: Chunk) -> Any:
            for attempt in range(self._client._t.retries + 1):
                try:
                    return fetch(c)
                except ExportIncomplete:
                    if attempt == self._client._t.retries:
                        raise
            raise AssertionError("unreachable")
        return run

    def _arrow_chunk(self, c: Chunk) -> pa.Table:
        res = self._client._t.stream(self._path(), self._query(c, format="arrow"), MEDIA["arrow"])
        try:
            expected = int(res.headers.get("X-Fleet-Rows", "-1"))
            src = ResponseReader(res.iter_bytes())
            try:
                table = pa.ipc.open_stream(src).read_all()
            except (pa.ArrowInvalid, OSError) as e:
                if expected == 0 and src.bytes_read == 0:
                    return pa.table({})
                raise ExportIncomplete(self.dataset, iso(c.start), iso(c.end), expected, 0) from e  # type: ignore[arg-type]
        finally:
            res.close()
        if expected >= 0 and table.num_rows < expected:
            raise ExportIncomplete(self.dataset, iso(c.start), iso(c.end), expected, table.num_rows)  # type: ignore[arg-type]
        return table

    def tables(self) -> Iterator[tuple[Chunk, pa.Table]]:
        """Each chunk as an Arrow table, in time order, one in memory at a time: for data larger than memory."""
        for c, table in self._with_splits(self._retrying(self._arrow_chunk)):
            if self._progress:
                self._progress(c, table.num_rows)
            yield c, table

    def batches(self) -> Iterator[pa.RecordBatch]:
        for _, table in self.tables():
            yield from table.to_batches()

    def to_arrow(self) -> pa.Table:
        """The whole export as one Arrow table (it must fit in memory; see tables() and to_parquet() otherwise)."""
        tables = [t for _, t in self.tables() if t.num_columns]
        if not tables:
            return pa.table({})
        return pa.concat_tables(tables, promote_options="default")

    def to_pandas(self):
        """The whole export as a pandas DataFrame; maps (labels, attributes) become dicts. Needs pandas."""
        return self.to_arrow().to_pandas(maps_as_pydicts="strict")

    def to_parquet(self, directory: str | os.PathLike[str], *, overwrite: bool = False) -> list[Path]:
        """Writes one Parquet file per chunk into directory and returns their paths, in time order. A chunk whose file is already there
        (and complete) is not fetched again, so an interrupted export picks up where it stopped."""
        d = Path(directory)
        d.mkdir(parents=True, exist_ok=True)

        def fetch(c: Chunk) -> Path:
            path = d / f"{self.dataset}-{c.stamp()}.parquet"
            if path.exists() and not overwrite:
                try:
                    pq.read_metadata(path)
                    return path
                except (pa.ArrowInvalid, OSError):
                    pass  # an unfinished file: fetch it again
            part = path.with_suffix(".parquet.part")
            res = self._client._t.stream(self._path(), self._query(c, format="parquet"), MEDIA["parquet"])
            try:
                expected = int(res.headers.get("X-Fleet-Rows", "-1"))
                with open(part, "wb") as f:
                    for b in res.iter_bytes():
                        f.write(b)
            finally:
                res.close()
            try:
                got = pq.read_metadata(part).num_rows
            except (pa.ArrowInvalid, OSError):
                got = 0
            if expected >= 0 and got < expected:
                part.unlink(missing_ok=True)
                raise ExportIncomplete(self.dataset, iso(c.start), iso(c.end), expected, got)  # type: ignore[arg-type]
            os.replace(part, path)
            return path

        paths = []
        for c, path in self._with_splits(self._retrying(fetch)):
            if self._progress:
                self._progress(c, pq.read_metadata(path).num_rows)
            paths.append(path)
        return paths
