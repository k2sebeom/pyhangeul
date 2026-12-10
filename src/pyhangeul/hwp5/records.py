"""Record streams (DocInfo, BodyText/SectionN): flat parsing, tree building, serialization.

A record is ``header (DWORD) + payload``::

    header = TagID (bits 0-9) | Level (bits 10-19) | Size (bits 20-31)
    Size == 0xFFF  ->  the real size follows in an extra DWORD

Records are kept as raw bytes so that unmodified streams round-trip
byte-for-byte. Typed views are layered on top elsewhere.
"""

from __future__ import annotations

import struct
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field

from ..errors import InvalidFileError
from .tags import tag_name

_EXT = 0xFFF


@dataclass(eq=False)
class Record:
    tag: int
    level: int
    payload: bytes
    # True when the source used the 4-byte extended size even though the
    # payload would fit in 12 bits; preserved for byte-exact round-trips.
    force_ext_size: bool = False
    children: list[Record] = field(default_factory=list, repr=False)

    @property
    def name(self) -> str:
        return tag_name(self.tag)

    def __repr__(self) -> str:
        return f"<Record {self.name} level={self.level} size={len(self.payload)}>"

    def walk(self) -> Iterator[Record]:
        """This record and all descendants in stream order."""
        yield self
        for c in self.children:
            yield from c.walk()

    def child(self, tag: int) -> Record | None:
        return next((c for c in self.children if c.tag == tag), None)

    def children_of(self, tag: int) -> list[Record]:
        return [c for c in self.children if c.tag == tag]


def parse_records(data: bytes) -> list[Record]:
    """Parse a decompressed record stream into a flat list."""
    out = []
    pos, n = 0, len(data)
    while pos < n:
        if n - pos < 4:
            # Some writers pad streams; trailing garbage shorter than a header is ignored.
            if data[pos:].strip(b"\0"):
                raise InvalidFileError(f"record stream: truncated header at {pos}")
            break
        (h,) = struct.unpack_from("<I", data, pos)
        pos += 4
        tag, level, size = h & 0x3FF, (h >> 10) & 0x3FF, h >> 20
        ext = size == _EXT
        if ext:
            if n - pos < 4:
                raise InvalidFileError(f"record stream: truncated size at {pos}")
            (size,) = struct.unpack_from("<I", data, pos)
            pos += 4
        if pos + size > n:
            raise InvalidFileError(
                f"record stream: {tag_name(tag)} at {pos} needs {size} bytes, {n - pos} left"
            )
        out.append(Record(tag, level, data[pos : pos + size], ext and size < _EXT))
        pos += size
    return out


def build_tree(records: Iterable[Record]) -> list[Record]:
    """Nest records by ``level``; returns the top-level records.

    A record becomes a child of the nearest preceding record with a smaller
    level. Level jumps (e.g. 0 -> 2) are tolerated: the record is attached to
    the deepest open ancestor.
    """
    roots: list[Record] = []
    stack: list[Record] = []
    for r in records:
        r.children = []
        while stack and stack[-1].level >= r.level:
            stack.pop()
        (stack[-1].children if stack else roots).append(r)
        stack.append(r)
    return roots


def flatten(roots: Iterable[Record]) -> Iterator[Record]:
    for r in roots:
        yield from r.walk()


def serialize_records(records: Iterable[Record]) -> bytes:
    """Serialize a flat record sequence (use :func:`flatten` for a tree)."""
    parts = []
    for r in records:
        size = len(r.payload)
        if not (0 <= r.tag <= 0x3FF and 0 <= r.level <= 0x3FF):
            raise ValueError(f"record tag/level out of range: {r!r}")
        if size >= _EXT or r.force_ext_size:
            parts.append(struct.pack("<II", r.tag | (r.level << 10) | (_EXT << 20), size))
        else:
            parts.append(struct.pack("<I", r.tag | (r.level << 10) | (size << 20)))
        parts.append(r.payload)
    return b"".join(parts)
