"""Minimal compact-protocol framing for editing a Parquet key-value footer.

No data pages are decoded. Untouched field payloads are copied verbatim.
See Apache parquet-format FileMetaData and Thrift Compact Protocol specs.
"""
from __future__ import annotations

import struct
from typing import BinaryIO


class _Reader:
    def __init__(self, data: bytes):
        self.data = data
        self.pos = 0

    def take(self, n: int) -> bytes:
        end = self.pos + n
        if n < 0 or end > len(self.data):
            raise ValueError('Truncated Parquet footer')
        out = self.data[self.pos:end]
        self.pos = end
        return out

    def byte(self) -> int:
        return self.take(1)[0]

    def varint(self) -> int:
        result = 0
        for shift in range(0, 70, 7):
            b = self.byte()
            result |= (b & 127) << shift
            if b < 128:
                if result >= 1 << 64:
                    raise ValueError('Invalid compact-protocol integer')
                return result
        raise ValueError('Invalid compact-protocol integer')

    def binary(self) -> bytes:
        return self.take(self.varint())

    def collection(self) -> tuple[int, int]:
        header = self.byte()
        n, typ = header >> 4, header & 15
        if n == 15:
            n = self.varint()
        if n > len(self.data) - self.pos:
            raise ValueError('Invalid compact-protocol collection size')
        return n, typ

    def skip(self, typ: int, *, field: bool = False, depth: int = 0) -> None:
        if depth > 100:
            raise ValueError('Parquet footer nesting too deep')
        if typ in (1, 2):
            if not field and self.byte() not in (1, 2):
                raise ValueError('Invalid compact-protocol Boolean')
        elif typ == 3:
            self.take(1)
        elif typ in (4, 5, 6):
            self.varint()
        elif typ == 7:
            self.take(8)
        elif typ == 8:
            self.binary()
        elif typ in (9, 10):
            n, element = self.collection()
            for _ in range(n):
                self.skip(element, depth=depth + 1)
        elif typ == 11:
            n = self.varint()
            if n:
                types = self.byte()
                if n > (len(self.data) - self.pos) // 2:
                    raise ValueError('Invalid compact-protocol map size')
                for _ in range(n):
                    self.skip(types >> 4, depth=depth + 1)
                    self.skip(types & 15, depth=depth + 1)
        elif typ == 12:
            for _ in self.fields(depth=depth + 1):
                pass
        elif typ == 13:
            self.take(16)
        else:
            raise ValueError(f'Unsupported compact-protocol type {typ}')

    def fields(self, *, depth: int = 0):
        previous = 0
        while True:
            header = self.byte()
            if header == 0:
                return
            typ, delta = header & 15, header >> 4
            if delta:
                fid = previous + delta
            else:
                number = self.varint()
                fid = (number >> 1) ^ -(number & 1)
            if not -32768 <= fid <= 32767:
                raise ValueError('Invalid compact-protocol field ID')
            start = self.pos
            self.skip(typ, field=True, depth=depth)
            yield fid, typ, start, self.pos
            previous = fid


def _varint(n: int) -> bytes:
    out = bytearray()
    while n >= 128:
        out.append((n & 127) | 128)
        n >>= 7
    out.append(n)
    return bytes(out)


def _binary(value: bytes) -> bytes:
    return _varint(len(value)) + value


def _fields(data: bytes) -> list[tuple[int, int, bytes]]:
    reader = _Reader(data)
    fields = [(fid, typ, data[start:end]) for fid, typ, start, end in reader.fields()]
    if reader.pos != len(data):
        raise ValueError('Unsupported signed footer or trailing footer bytes')
    return fields


def _encode_fields(fields: list[tuple[int, int, bytes]]) -> bytes:
    # Explicit field IDs avoid depending on the previous field when inserting.
    return b''.join(bytes([typ]) + _varint((fid << 1) ^ (fid >> 15)) + payload
                    for fid, typ, payload in fields) + b'\x00'


def _entries(payload: bytes) -> list[tuple[bytes, bytes | None, bytes]]:
    reader = _Reader(payload)
    count, typ = reader.collection()
    if typ != 12:
        raise ValueError('Unsupported Parquet key-value metadata list')
    result = []
    for _ in range(count):
        start = reader.pos
        key = value = None
        seen = set()
        for fid, typ, a, b in reader.fields():
            if fid in (1, 2):
                if fid in seen or typ != 8:
                    raise ValueError('Invalid Parquet key-value entry')
                seen.add(fid)
                item = _Reader(payload[a:b]).binary()
                if fid == 1:
                    key = item
                else:
                    value = item
        if key is None:
            raise ValueError('Missing Parquet metadata key')
        result.append((key, value, payload[start:reader.pos]))
    if reader.pos != len(payload):
        raise ValueError('Invalid Parquet key-value metadata length')
    return result


def read_footer(file: BinaryIO) -> tuple[int, bytes]:
    file.seek(0, 2)
    size = file.tell()
    if size < 12:
        raise ValueError('Not a complete Parquet file')
    file.seek(0)
    if file.read(4) != b'PAR1':
        raise ValueError('Only ordinary, unencrypted PAR1 files are supported')
    file.seek(-8, 2)
    trailer = file.read(8)
    length, magic = struct.unpack('<I4s', trailer)
    offset = size - 8 - length
    if magic != b'PAR1' or offset < 4 or length == 0:
        raise ValueError('Invalid or encrypted Parquet footer')
    file.seek(offset)
    footer = file.read(length)
    if len(footer) != length:
        raise ValueError('Truncated Parquet footer')
    return offset, footer


def _split(footer: bytes):
    fields = _fields(footer)
    ids = [fid for fid, _, _ in fields]
    if len(set(ids)) != len(ids) or not {1, 2, 3, 4}.issubset(ids):
        raise ValueError('Invalid Parquet FileMetaData')
    if 8 in ids or 9 in ids:
        raise ValueError('Encrypted or signed Parquet files are unsupported')
    for fid, typ, payload in fields:
        if fid == 5:
            if typ != 9:
                raise ValueError('Invalid Parquet key-value metadata field')
            return fields, _entries(payload)
    return fields, []


def get_metadata(footer: bytes, key: bytes) -> bytes | None:
    _, entries = _split(footer)
    matches = [value for name, value, _ in entries if name == key]
    if len(matches) > 1 or (matches and matches[0] is None):
        raise ValueError('Duplicate or valueless target metadata key')
    return matches[0] if matches else None


def replace_metadata(footer: bytes, key: bytes, value: bytes) -> bytes:
    fields, entries = _split(footer)
    new_entry = _encode_fields([(1, 8, _binary(key)), (2, 8, _binary(value))])
    # Preserve each unrelated KeyValue struct, including binary and null values.
    values = [raw for name, _, raw in entries if name != key]
    values.append(new_entry)
    count = len(values)
    header = bytes([(count << 4) | 12]) if count < 15 else b'\xfc' + _varint(count)
    payload = header + b''.join(values)
    if any(fid == 5 for fid, _, _ in fields):
        fields = [(fid, typ, payload if fid == 5 else raw) for fid, typ, raw in fields]
    else:
        fields.append((5, 9, payload))
    return _encode_fields(fields)
