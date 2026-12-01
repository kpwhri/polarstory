"""Standalone, chainable editor for JSON column metadata in local Parquet files."""
from __future__ import annotations

import copy
import json
import os
import shutil
import stat
import struct
import tempfile
from collections.abc import Mapping
from pathlib import Path

from polarstory.parquet_footer import get_metadata, read_footer, replace_metadata


def _snapshot(path: Path) -> tuple[int, int, int, int, int]:
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode):
        raise ValueError('Metadata requires a regular local Parquet file, not a symlink')
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


class Metadata:
    """Edit a single Parquet file's column metadata without decoding its data.

    All attributes are descriptive, arbitrary JSON-compatible values. Changes
    are staged until write(); existing attributes are merged by column/field.
    With no path, build metadata for a new file via to_polars().
    Writing defaults to a temporary sibling and atomic replacement.
    """

    def __init__(self, path: str | os.PathLike[str] | None = None, *, key: str = 'columns') -> None:
        self.path = None if path is None else Path(path).absolute()
        if not isinstance(key, str) or not key or key == 'ARROW:schema':
            raise ValueError('Choose a nonempty custom metadata key, not ARROW:schema')
        self.key = key
        self._columns: dict[str, dict[str, object]] = {}
        self._original = {}
        if self.path is None:
            return
        self._identity = _snapshot(self.path)
        with self.path.open('rb') as file:
            self._offset, self._footer = read_footer(file)
        if _snapshot(self.path) != self._identity:
            raise RuntimeError('Parquet file changed while opening; reopen Metadata')
        raw = get_metadata(self._footer, self.key.encode('utf8'))
        self._columns = {} if raw is None else json.loads(raw.decode('utf8'))
        # Do not silently destroy an existing payload with an incompatible shape.
        if not isinstance(self._columns, dict) or any(not isinstance(v, dict) for v in self._columns.values()):
            raise ValueError('Existing metadata must map column names to objects')
        self._original = copy.deepcopy(self._columns)

    def to_polars(self) -> dict[str, str]:
        """Return Parquet-ready file metadata for Polars write_parquet(metadata=...)."""
        return {self.key: _json(self._columns)}

    def to_columns(self) -> dict[str, dict[str, object]]:
        """Return a detached copy of the underlying column-to-attributes mapping."""
        return copy.deepcopy(self._columns)

    def add(self, column: str, **attributes: object) -> Metadata:
        """Merge attributes for one column; repeated fields overwrite earlier values."""
        if not isinstance(column, str):
            raise TypeError('column must be a string')
        # Check serialization now and canonicalize JSON object keys (e.g. value labels).
        normalized = json.loads(_json(attributes))
        if normalized:
            self._columns.setdefault(column, {}).update(normalized)
        return self

    def update(self, columns: Mapping[str, Mapping[str, object]]) -> Metadata:
        """Merge a mapping of columns to attributes."""
        for column, attrs in columns.items():
            self.add(column, **attrs)
        return self

    def remove(self, column: str, *fields: str) -> Metadata:
        """Remove selected fields, or all metadata for the column if none given."""
        if not fields:
            self._columns.pop(column, None)
        elif column in self._columns:
            for field in fields:
                self._columns[column].pop(field, None)
            if not self._columns[column]:
                del self._columns[column]
        return self

    def write(self, path: str | os.PathLike[str] | None = None, *, overwrite: bool = False,
              inplace: bool = False) -> Path:
        """Commit to the original path, or create a new file (no overwrite by default).

        Returns the destination. A new destination does not rebind this editor.
        inplace=True rewrites only the original footer, without a temporary file.
        It is not atomic: power loss or process termination may corrupt the file.
        Concurrent writes are unsupported; stale source snapshots are rejected.
        A pathless builder must be used with DataFrame.write_parquet instead.
        """
        if self.path is None:
            raise ValueError('No source Parquet file; pass to_polars() to write_parquet(metadata=...)')
        dest = self.path if path is None else Path(path).absolute()
        same = dest == self.path
        if inplace and not same:
            raise ValueError('inplace=True requires the original source path')
        if _snapshot(self.path) != self._identity:
            raise RuntimeError('Parquet file changed; reopen Metadata before writing')
        if not same and os.path.lexists(dest):
            _snapshot(dest)  # refuse symlinks and special files
            if os.path.samefile(self.path, dest):
                raise ValueError('Destination aliases source; use write() instead')
            if not overwrite:
                raise FileExistsError(dest)
        if same and self._columns == self._original:
            return dest
        if self._columns == self._original:
            footer = self._footer
        else:
            footer = replace_metadata(self._footer, self.key.encode('utf8'), _json(self._columns).encode('utf8'))
        trailer = struct.pack('<I4s', len(footer), b'PAR1')
        if inplace:
            self._write_inplace(footer, trailer)
            return dest
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode='wb', dir=dest.parent, prefix=f'.{dest.name}.', suffix='.tmp',
                                             delete=False) as out:
                temporary = Path(out.name)
                with self.path.open('rb') as source:
                    remaining = self._offset
                    while remaining:
                        chunk = source.read(min(remaining, 8 * 1024 * 1024))
                        if not chunk:
                            raise OSError('Source truncated during metadata write')
                        out.write(chunk)
                        remaining -= len(chunk)
                out.write(footer)
                out.write(trailer)
                out.flush()
                os.fsync(out.fileno())
            shutil.copymode(self.path, temporary)
            if _snapshot(self.path) != self._identity:
                raise RuntimeError('Parquet file changed during write; source left untouched')
            if same or overwrite:
                os.replace(temporary, dest)
            else:
                # Atomic no-clobber publication on filesystems supporting hard links.
                os.link(temporary, dest)
            if same:
                self._identity = _snapshot(self.path)
                self._footer = footer
                self._original = copy.deepcopy(self._columns)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        return dest

    def _write_inplace(self, footer: bytes, trailer: bytes) -> None:
        """Write only the footer; attempt restoration on a recoverable I/O failure."""
        assert self.path is not None
        original = self._footer + struct.pack('<I4s', len(self._footer), b'PAR1')
        restored = False
        try:
            with self.path.open('r+b') as out:
                info = os.fstat(out.fileno())
                identity = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)
                # windows stat and fstat can report different ctime values
                if identity != self._identity[:4] or _snapshot(self.path) != self._identity:
                    raise RuntimeError('Parquet file changed; reopen Metadata before writing')
                if read_footer(out) != (self._offset, self._footer):
                    raise RuntimeError('Parquet footer changed; reopen Metadata before writing')

                def write_tail(tail: bytes) -> None:
                    out.seek(self._offset)
                    if out.write(tail) != len(tail):
                        raise OSError('Short Parquet footer write')
                    out.truncate(self._offset + len(tail))
                    out.flush()
                    os.fsync(out.fileno())

                try:
                    write_tail(footer + trailer)
                except BaseException:
                    try:
                        write_tail(original)
                    except BaseException as rollback_error:
                        raise RuntimeError('In-place footer update and restoration failed; '
                                           'file may be corrupt; recover from backup') from rollback_error
                    restored = True
                    raise
        finally:
            if restored:
                # windows may update timestamps when the writable handle closes
                self._identity = _snapshot(self.path)
        self._identity = _snapshot(self.path)
        self._footer = footer
        self._original = copy.deepcopy(self._columns)
