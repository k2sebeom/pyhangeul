"""Tiny declarative struct helper for record payloads.

Records grow new trailing fields between HWP versions. A :class:`BinStruct`
parses as many declared fields as the payload holds, remembers how many were
present, and keeps any unknown trailing bytes, so ``to_bytes()`` of an
unmodified record reproduces the original payload exactly.
"""

from __future__ import annotations

import struct
from typing import ClassVar, Self


class BinStruct:
    # (attribute name, struct format without byte-order prefix)
    FIELDS: ClassVar[list[tuple[str, str]]] = []

    _present: int
    tail: bytes

    def __init__(self, **values):
        for name, fmt in self.FIELDS:
            default = values.pop(name, None)
            if default is None:
                n = _count(fmt)
                default = [0] * n if n > 1 else 0
            setattr(self, name, default)
        self.tail = values.pop("tail", b"")
        self._present = values.pop("present", len(self.FIELDS))
        if values:
            raise TypeError(f"unknown fields for {type(self).__name__}: {sorted(values)}")

    @classmethod
    def parse(cls, payload: bytes) -> Self:
        obj = cls.__new__(cls)
        pos = 0
        present = 0
        for name, fmt in cls.FIELDS:
            size = struct.calcsize("<" + fmt)
            if pos + size > len(payload):
                break
            vals = struct.unpack_from("<" + fmt, payload, pos)
            setattr(obj, name, list(vals) if _count(fmt) > 1 else vals[0])
            pos += size
            present += 1
        for name, fmt in cls.FIELDS[present:]:
            n = _count(fmt)
            setattr(obj, name, [0] * n if n > 1 else 0)
        obj._present = present
        obj.tail = payload[pos:]
        return obj

    def to_bytes(self) -> bytes:
        out = []
        for name, fmt in self.FIELDS[: self._present]:
            v = getattr(self, name)
            out.append(struct.pack("<" + fmt, *v) if _count(fmt) > 1 else struct.pack("<" + fmt, v))
        return b"".join(out) + self.tail

    def has(self, name: str) -> bool:
        return any(n == name for n, _ in self.FIELDS[: self._present])

    def __repr__(self) -> str:
        vals = ", ".join(f"{n}={getattr(self, n)!r}" for n, _ in self.FIELDS[: self._present])
        return f"{type(self).__name__}({vals})"


def _count(fmt: str) -> int:
    return len(struct.unpack("<" + fmt, bytes(struct.calcsize("<" + fmt))))
