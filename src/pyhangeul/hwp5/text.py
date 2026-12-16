"""Decoding ``PARA_TEXT`` payloads (spec §4.3.1, table 6).

The text is UTF-16LE. Code units below 32 are control characters of three kinds:

* *char*      — occupies 1 WCHAR
* *inline*    — occupies 8 WCHARs: code, 6 WCHARs of data, code
* *extended*  — like inline, but refers to a ``CTRL_HEADER`` record; the first
  4 data bytes hold its control id
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from enum import Enum

from ..errors import InvalidFileError

CHAR_CODES = frozenset({0, 10, 13, 24, 25, 26, 27, 28, 29, 30, 31})
INLINE_CODES = frozenset({4, 5, 6, 7, 8, 9, 19, 20})
EXTENDED_CODES = frozenset({1, 2, 3, 11, 12, 14, 15, 16, 17, 18, 21, 22, 23})

TAB = 9
LINE_BREAK = 10
PARA_BREAK = 13
HYPHEN = 24
NB_SPACE = 30
FW_SPACE = 31


class Kind(Enum):
    TEXT = "text"
    CHAR = "char"
    INLINE = "inline"
    EXTENDED = "extended"


@dataclass(frozen=True)
class Segment:
    kind: Kind
    pos: int  # position in WCHARs
    text: str = ""  # TEXT only
    code: int = 0  # control code for CHAR / INLINE / EXTENDED
    data: bytes = b""  # 12 data bytes for INLINE / EXTENDED

    @property
    def ctrl_id(self) -> int:
        """Control id of an EXTENDED segment (``MAKE_4CHID`` value)."""
        return struct.unpack_from("<I", self.data, 0)[0] if self.data else 0

    @property
    def width(self) -> int:
        if self.kind is Kind.TEXT:
            return len(self.text.encode("utf-16-le")) // 2
        return 1 if self.kind is Kind.CHAR else 8


def decode_para_text(payload: bytes) -> list[Segment]:
    if len(payload) % 2:
        payload = payload[:-1]  # odd trailing byte: ignore rather than fail
    n = len(payload) // 2
    units = struct.unpack(f"<{n}H", payload)
    segs: list[Segment] = []
    i = start = 0

    def flush(end: int) -> None:
        if end > start:
            segs.append(
                Segment(
                    Kind.TEXT,
                    start,
                    payload[start * 2 : end * 2].decode("utf-16-le", "surrogatepass"),
                )
            )

    while i < n:
        c = units[i]
        if c >= 32:
            i += 1
            continue
        flush(i)
        if c in CHAR_CODES:
            segs.append(Segment(Kind.CHAR, i, code=c))
            i += 1
        else:
            if i + 8 > n:
                raise InvalidFileError(f"PARA_TEXT: truncated control {c} at {i}")
            kind = Kind.EXTENDED if c in EXTENDED_CODES else Kind.INLINE
            segs.append(Segment(kind, i, code=c, data=payload[i * 2 + 2 : i * 2 + 14]))
            i += 8
        start = i
    flush(n)
    return segs


# HYPHEN is a soft hyphen: Hancom draws nothing mid-line ("Word<hypen/>processor" prints as
# "Wordprocessor", #63)
_CHAR_TEXT = {TAB: "\t", LINE_BREAK: "\n", HYPHEN: "\u00ad", NB_SPACE: " ", FW_SPACE: " "}


def plain_text(segs: list[Segment]) -> str:
    """Readable text of one paragraph (without the paragraph break)."""
    out = []
    for s in segs:
        if s.kind is Kind.TEXT:
            out.append(s.text)
        elif s.code in _CHAR_TEXT:
            out.append(_CHAR_TEXT[s.code])
    return "".join(out)
