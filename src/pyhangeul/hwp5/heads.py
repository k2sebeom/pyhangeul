"""HWP 5 NUMBERING and BULLET records (문단 번호 / 글머리표 definitions).

Both start with a 12-byte paragraph head info: attr UINT32 (bits 0-1 align, 2 use
instance width, 3 auto indent, 4 text offset unit, 5-9 number format), width adjust
UINT16, text offset UINT16, char shape UINT32 (0xFFFFFFFF: the paragraph's own).

NUMBERING: per level 1-7 head info + WORD length + WCHAR format; UINT16 start; (5.0.2.5+)
7 × UINT32 level starts; (newer) levels 8-10 the same way + 3 × UINT32 starts.
BULLET: head info + WCHAR bullet + UINT32 image flag + 5 bytes picture info + WCHAR check
bullet (25 bytes, what Hancom writes since 5.0.3.4).
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

from ..page import PAGE_NUMBER_FORMATS

HEAD = struct.Struct("<IHHI")
NO_CHAR_SHAPE = 0xFFFFFFFF
# Hancom's default head attr: useInstWidth + autoIndent (template numbering, corpus bullets
# have autoIndent only)
NUMBER_ATTR = 0x0C
BULLET_ATTR = 0x08


@dataclass
class Level:
    attr: int = NUMBER_ATTR
    width_adjust: int = 0
    text_offset: int = 50
    char_shape: int = NO_CHAR_SHAPE
    format: str = ""
    start: int = 1

    @property
    def style(self) -> str:
        code = (self.attr >> 5) & 0x1F
        return PAGE_NUMBER_FORMATS[code] if code < len(PAGE_NUMBER_FORMATS) else "digit"

    def head(self) -> bytes:
        return HEAD.pack(self.attr, self.width_adjust, self.text_offset, self.char_shape)


@dataclass
class NumberingRecord:
    levels: list[Level] = field(default_factory=list)
    start: int = 0
    level_starts: bool = True  # files older than 5.0.2.5 have none
    tail: bytes = b""  # anything after what we understand, kept verbatim

    @classmethod
    def parse(cls, data: bytes) -> NumberingRecord:
        out = cls()
        pos = 0

        def level() -> Level | None:
            nonlocal pos
            if pos + 14 > len(data):
                return None
            attr, wa, off, cs = HEAD.unpack_from(data, pos)
            (n,) = struct.unpack_from("<H", data, pos + 12)
            end = pos + 14 + 2 * n
            if end > len(data):
                return None
            fmt = data[pos + 14 : end].decode("utf-16-le", "replace")
            pos = end
            return Level(attr, wa, off, cs, fmt)

        for _ in range(7):
            lv = level()
            if lv is None:
                return out
            out.levels.append(lv)
        if pos + 2 <= len(data):
            (out.start,) = struct.unpack_from("<H", data, pos)
            pos += 2
        if pos + 28 <= len(data):
            for lv, s in zip(out.levels, struct.unpack_from("<7I", data, pos), strict=True):
                lv.start = s
            pos += 28
        else:
            out.level_starts = False
        save = pos
        extra = []
        for _ in range(3):
            lv = level()
            if lv is None:
                break
            extra.append(lv)
        if len(extra) == 3 and pos + 12 <= len(data):
            for lv, s in zip(extra, struct.unpack_from("<3I", data, pos), strict=True):
                lv.start = s
            pos += 12
            out.levels += extra
        else:
            pos = save
        out.tail = data[pos:]
        return out

    def to_bytes(self) -> bytes:
        def one(lv: Level) -> bytes:
            text = lv.format.encode("utf-16-le")
            return lv.head() + struct.pack("<H", len(text) // 2) + text

        first, rest = self.levels[:7], self.levels[7:]
        out = b"".join(one(lv) for lv in first) + struct.pack("<H", self.start)
        if self.level_starts:
            out += struct.pack(f"<{len(first)}I", *(lv.start for lv in first))
        if rest:
            out += b"".join(one(lv) for lv in rest)
            out += struct.pack(f"<{len(rest)}I", *(lv.start for lv in rest))
        return out + self.tail


def build_numbering(formats, styles, start: int) -> bytes:
    levels = [
        Level(attr=NUMBER_ATTR | (PAGE_NUMBER_FORMATS.index(s) << 5), format=f)
        for f, s in zip(formats, styles, strict=True)
    ]
    levels[0].start = start
    return NumberingRecord(levels, start=start).to_bytes()


def bullet_char(data: bytes) -> str | None:
    if len(data) < HEAD.size + 2:
        return None
    (code,) = struct.unpack_from("<H", data, HEAD.size)
    return chr(code) if code else None


def build_bullet(char: str) -> bytes:
    head = HEAD.pack(BULLET_ATTR, 0, 50, NO_CHAR_SHAPE)
    return head + struct.pack("<HI", ord(char), 0) + bytes(5) + struct.pack("<H", 0)
