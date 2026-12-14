"""Shared pieces of the HWP 5 → HWPX converter: a record cursor, XML fragments, colours and
the enumeration names both formats share.

The field layouts and enumeration tables follow the HWP 5.0 specification, hwp2hwpx
(neolord0, Apache-2.0) and kordoc's ``src/hwp5/to-hwpx`` (chrisryugj, MIT), which this
package ports; see NOTICE. They were checked against documents Hancom saved as both
``.hwp`` and ``.hwpx`` (the hwp2hwpx test pairs).
"""

from __future__ import annotations

import re
import struct
from collections.abc import Iterable, Sequence

from ..hwp5.records import Record

_U8 = struct.Struct("<B")
_I8 = struct.Struct("<b")
_U16 = struct.Struct("<H")
_I16 = struct.Struct("<h")
_U32 = struct.Struct("<I")
_I32 = struct.Struct("<i")
_F64 = struct.Struct("<d")


class Cur:
    """Sequential reader over a record payload. Reads past the end give 0 (old, shorter
    record versions simply lack the trailing fields)."""

    __slots__ = ("d", "o")

    def __init__(self, data: bytes, offset: int = 0):
        self.d = data
        self.o = offset

    @property
    def rest(self) -> int:
        return len(self.d) - self.o

    def _get(self, st: struct.Struct) -> int:
        o = self.o
        self.o = o + st.size
        if o + st.size <= len(self.d) and o >= 0:
            return st.unpack_from(self.d, o)[0]
        return 0

    def u8(self) -> int:
        return self._get(_U8)

    def i8(self) -> int:
        return self._get(_I8)

    def u16(self) -> int:
        return self._get(_U16)

    def i16(self) -> int:
        return self._get(_I16)

    def u32(self) -> int:
        return self._get(_U32)

    def i32(self) -> int:
        return self._get(_I32)

    def f64(self) -> float:
        return float(self._get(_F64))

    def str(self) -> str:
        """WORD length + UTF-16LE text."""
        n = self.u16()
        start = min(max(self.o, 0), len(self.d))
        s = self.d[start : min(len(self.d), self.o + n * 2)]
        self.o += n * 2
        return s[: len(s) & ~1].decode("utf-16-le", "replace")

    def skip(self, n: int) -> Cur:
        self.o += n
        return self


_XML_FORBIDDEN = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f￾￿\ud800-\udfff]")
_ATTR_ESC = str.maketrans({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"})
_TEXT_ESC = str.maketrans({"&": "&amp;", "<": "&lt;", ">": "&gt;"})


def esc(s: str) -> str:
    """An attribute value; characters XML cannot carry are dropped."""
    return _XML_FORBIDDEN.sub("", s).translate(_ATTR_ESC)


def esc_text(s: str) -> str:
    """Element text; quotes stay as they are (as Hancom writes them)."""
    return _XML_FORBIDDEN.sub("", s).translate(_TEXT_ESC)


Attrs = Iterable[tuple[str, "str | int"]]


def attrs(items: Attrs) -> str:
    return "".join(f' {k}="{v}"' if isinstance(v, int) else f' {k}="{esc(v)}"' for k, v in items)


def el(name: str, items: Attrs = (), inner: str | None = None) -> str:
    """One element; ``inner=None`` makes it empty (``<a/>``)."""
    if inner is None:
        return f"<{name}{attrs(items)}/>"
    return f"<{name}{attrs(items)}>{inner}</{name}>"


def color(c: int) -> str:
    """COLORREF (0xAABBGGRR) → ``#RRGGBB``; 0xFFFFFFFF → ``none``. A non-zero alpha byte is
    put in front without padding, as Hancom does (``#FF000000``)."""
    c &= 0xFFFFFFFF
    if c == 0xFFFFFFFF:
        return "none"
    a = c >> 24
    return (
        f"#{a:X}{c & 0xFF:02X}{(c >> 8) & 0xFF:02X}{(c >> 16) & 0xFF:02X}"
        if a
        else (f"#{c & 0xFF:02X}{(c >> 8) & 0xFF:02X}{(c >> 16) & 0xFF:02X}")
    )


def bit(v: int, n: int) -> int:
    return (v >> n) & 1


def bits(v: int, start: int, width: int) -> int:
    return (v >> start) & ((1 << width) - 1)


def pick(names: Sequence[str], i: int) -> str:
    """Enumeration name; out of range → the first one."""
    return names[i] if 0 <= i < len(names) else names[0]


def u32(v: int) -> int:
    return v & 0xFFFFFFFF


BORDER_TYPES = (
    "NONE", "SOLID", "DOT", "DASH", "DASH_DOT", "DASH_DOT_DOT", "LONG_DASH", "CIRCLE",
    "DOUBLE_SLIM", "SLIM_THICK", "THICK_SLIM", "SLIM_THICK_SLIM", "WAVE", "DOUBLEWAVE",
    "THICK3D", "THICKREV3D", "3D", "REV3D",
)  # fmt: skip
# The names after SLIM_THICK_SLIM are the ones in the OWPML schema (WAVE, DOUBLEWAVE) and in
# Hancom-saved corpus files (THICK3D, THICKREV3D, 3D, REV3D).
LINE_SHAPES = BORDER_TYPES[1:]
BORDER_WIDTHS = (
    "0.1 mm", "0.12 mm", "0.15 mm", "0.2 mm", "0.25 mm", "0.3 mm", "0.4 mm", "0.5 mm",
    "0.6 mm", "0.7 mm", "1.0 mm", "1.5 mm", "2.0 mm", "3.0 mm", "4.0 mm", "5.0 mm",
)  # fmt: skip
NUM_FORMATS = (
    "DIGIT", "CIRCLED_DIGIT", "ROMAN_CAPITAL", "ROMAN_SMALL", "LATIN_CAPITAL", "LATIN_SMALL",
    "CIRCLED_LATIN_CAPITAL", "CIRCLED_LATIN_SMALL", "HANGUL_SYLLABLE",
    "CIRCLED_HANGUL_SYLLABLE", "HANGUL_JAMO", "CIRCLED_HANGUL_JAMO", "HANGUL_PHONETIC",
    "IDEOGRAPH", "CIRCLED_IDEOGRAPH", "DECAGON_CIRCLE", "DECAGON_CIRCLE_HANJA",
)  # fmt: skip

XML_DECL = '<?xml version="1.0" encoding="UTF-8" standalone="yes" ?>'
NS = (
    'xmlns:ha="http://www.hancom.co.kr/hwpml/2011/app" '
    'xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph" '
    'xmlns:hp10="http://www.hancom.co.kr/hwpml/2016/paragraph" '
    'xmlns:hs="http://www.hancom.co.kr/hwpml/2011/section" '
    'xmlns:hc="http://www.hancom.co.kr/hwpml/2011/core" '
    'xmlns:hh="http://www.hancom.co.kr/hwpml/2011/head" '
    'xmlns:hhs="http://www.hancom.co.kr/hwpml/2011/history" '
    'xmlns:hm="http://www.hancom.co.kr/hwpml/2011/master-page" '
    'xmlns:hpf="http://www.hancom.co.kr/schema/2011/hpf" '
    'xmlns:dc="http://purl.org/dc/elements/1.1/" '
    'xmlns:opf="http://www.idpf.org/2007/opf/" '
    'xmlns:ooxmlchart="http://www.hancom.co.kr/hwpml/2016/ooxmlchart" '
    'xmlns:hwpunitchar="http://www.hancom.co.kr/hwpml/2016/HwpUnitChar" '
    'xmlns:epub="http://www.idpf.org/2007/ops" '
    'xmlns:config="urn:oasis:names:tc:opendocument:xmlns:config:1.0"'
)


# -- parameter sets (CTRL_DATA) ------------------------------------------------

ParamSet = dict
_MAX_PARAM_DEPTH = 16


def read_param_set(d: bytes, at: list[int] | None = None, depth: int = 0) -> ParamSet:
    """CTRL_DATA parameter set: set id WORD, item count, then items of id WORD, type WORD
    and a value. Nested sets (0x8000) and arrays (0x8001) are unfolded."""
    at = at if at is not None else [0]
    out: ParamSet = {}
    if depth > _MAX_PARAM_DEPTH:
        at[0] = len(d)
        return out
    if at[0] + 6 > len(d):
        return out
    (n,) = _U32.unpack_from(d, at[0] + 2)
    at[0] += 6
    i = 0
    while i < n and at[0] + 4 <= len(d):
        iid, typ = struct.unpack_from("<HH", d, at[0])
        at[0] += 4
        head = 0 if typ == 0x8000 else 2 if typ in (0x8001, 0x8002, 1) else 4
        if at[0] + head > len(d):
            at[0] = len(d)
            break
        if typ == 0x8000:
            out[iid] = read_param_set(d, at, depth + 1)
        elif typ == 0x8001:
            (cnt,) = _U16.unpack_from(d, at[0])
            at[0] += 4
            arr = []
            j = 0
            while j < cnt and at[0] + 6 <= len(d):
                arr.append(_U32.unpack_from(d, at[0] + 2)[0])
                at[0] += 6
                j += 1
            out[iid] = arr
        elif typ == 0x8002:
            out[iid] = _U16.unpack_from(d, at[0])[0]
            at[0] += 2
        elif typ == 1:
            (k,) = _U16.unpack_from(d, at[0])
            raw = d[at[0] + 2 : min(len(d), at[0] + 2 + k * 2)]
            out[iid] = raw[: len(raw) & ~1].decode("utf-16-le", "replace")
            at[0] += 2 + k * 2
        else:
            out[iid] = _I32.unpack_from(d, at[0])[0] if at[0] + 4 <= len(d) else 0
            at[0] += 4
        i += 1
    return out


def sub_set(s: ParamSet | None, key: int) -> ParamSet | None:
    v = s.get(key) if s else None
    return v if isinstance(v, dict) else None


# -- record helpers ------------------------------------------------------------


def ctrl_id(rec: Record) -> str:
    d = rec.payload
    return d[3::-1].decode("latin-1") if len(d) >= 4 else ""


def kids_of(rec: Record, tag: int) -> Record | None:
    for k in rec.children:
        if k.tag == tag:
            return k
    return None
