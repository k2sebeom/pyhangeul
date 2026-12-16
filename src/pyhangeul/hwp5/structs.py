"""Typed views of the record payloads pyhangeul understands."""

from __future__ import annotations

import struct
from dataclasses import dataclass
from typing import ClassVar

from .binstruct import BinStruct

LANGS = ("hangul", "latin", "hanja", "japanese", "other", "symbol", "user")


class ParaHeader(BinStruct):
    FIELDS: ClassVar[list[tuple[str, str]]] = [
        ("nchars_raw", "I"),  # bit 31: last paragraph in its list
        ("ctrl_mask", "I"),
        ("para_shape_id", "H"),
        ("style_id", "B"),
        ("break_type", "B"),
        ("n_char_shapes", "H"),
        ("n_range_tags", "H"),
        ("n_line_segs", "H"),
        ("instance_id", "I"),
        ("track_merge", "H"),  # 5.0.3.2+
    ]

    @property
    def nchars(self) -> int:
        return self.nchars_raw & 0x7FFFFFFF

    @nchars.setter
    def nchars(self, v: int) -> None:
        self.nchars_raw = (self.nchars_raw & 0x80000000) | (v & 0x7FFFFFFF)

    @property
    def last_in_list(self) -> bool:
        return bool(self.nchars_raw & 0x80000000)

    @last_in_list.setter
    def last_in_list(self, v: bool) -> None:
        self.nchars_raw = (self.nchars_raw & 0x7FFFFFFF) | (0x80000000 if v else 0)


def parse_char_shape_runs(payload: bytes) -> list[tuple[int, int]]:
    """PARA_CHAR_SHAPE: [(position in WCHARs, CharShape id), …]."""
    n = len(payload) // 8
    vals = struct.unpack_from(f"<{n * 2}I", payload)
    return [(vals[i], vals[i + 1]) for i in range(0, n * 2, 2)]


def serialize_char_shape_runs(runs: list[tuple[int, int]]) -> bytes:
    return b"".join(struct.pack("<II", p, c) for p, c in runs)


@dataclass
class LineSeg:
    text_pos: int
    vert_pos: int
    vert_size: int
    text_height: int
    baseline: int
    spacing: int
    horz_pos: int
    horz_size: int
    flags: int

    FMT = "<IiiiiiiiI"
    SIZE = 36


def parse_line_segs(payload: bytes) -> list[LineSeg]:
    return [
        LineSeg(*struct.unpack_from(LineSeg.FMT, payload, i * LineSeg.SIZE))
        for i in range(len(payload) // LineSeg.SIZE)
    ]


def serialize_line_segs(segs: list[LineSeg]) -> bytes:
    return b"".join(
        struct.pack(
            LineSeg.FMT,
            s.text_pos,
            s.vert_pos,
            s.vert_size,
            s.text_height,
            s.baseline,
            s.spacing,
            s.horz_pos,
            s.horz_size,
            s.flags,
        )
        for s in segs
    )


class IdMappings:
    NAMES = (
        "bin_data",
        *(f"face_{lang}" for lang in LANGS),
        "border_fill",
        "char_shape",
        "tab_def",
        "numbering",
        "bullet",
        "para_shape",
        "style",
        "memo_shape",
        "track_change",
        "track_change_author",
    )

    def __init__(self, counts: list[int], tail: bytes = b""):
        self.counts = counts
        self.tail = tail

    @classmethod
    def parse(cls, payload: bytes) -> IdMappings:
        n = len(payload) // 4
        return cls(list(struct.unpack_from(f"<{n}i", payload)), payload[n * 4 :])

    def to_bytes(self) -> bytes:
        return struct.pack(f"<{len(self.counts)}i", *self.counts) + self.tail

    def get(self, name: str) -> int:
        i = self.NAMES.index(name)
        return self.counts[i] if i < len(self.counts) else 0

    def set(self, name: str, value: int) -> None:
        i = self.NAMES.index(name)
        if i >= len(self.counts):
            raise IndexError(f"ID_MAPPINGS of this version has no {name} slot")
        self.counts[i] = value


FACE_TTF = 0x01  # FACE_NAME attribute bits 0-1: font type (0 representative, 1 TTF, 2 HFT)


class FaceName:
    """FACE_NAME: we decode the attribute byte and the name; the rest is kept raw."""

    def __init__(self, attr: int, name: str, rest: bytes = b""):
        self.attr, self.name, self.rest = attr, name, rest

    @classmethod
    def parse(cls, payload: bytes) -> FaceName:
        attr = payload[0]
        (n,) = struct.unpack_from("<H", payload, 1)
        name = payload[3 : 3 + n * 2].decode("utf-16-le", "replace")
        return cls(attr, name, payload[3 + n * 2 :])

    def to_bytes(self) -> bytes:
        enc = self.name.encode("utf-16-le")
        return bytes([self.attr]) + struct.pack("<H", len(enc) // 2) + enc + self.rest


class CharShape(BinStruct):
    FIELDS: ClassVar[list[tuple[str, str]]] = [
        ("face_ids", "7H"),
        ("ratios", "7B"),
        ("spacings", "7b"),
        ("rel_sizes", "7B"),
        ("offsets", "7b"),
        ("base_size", "i"),
        ("attr", "I"),
        ("shadow_gap_x", "b"),
        ("shadow_gap_y", "b"),
        ("text_color", "I"),
        ("underline_color", "I"),
        ("shade_color", "I"),
        ("shadow_color", "I"),
        ("border_fill_id", "H"),  # 5.0.2.1+
        ("strike_color", "I"),  # 5.0.3.0+
    ]

    # attribute bits
    ITALIC = 1 << 0
    BOLD = 1 << 1
    SUPERSCRIPT = 1 << 15
    SUBSCRIPT = 1 << 16

    def bit(self, mask: int) -> bool:
        return bool(self.attr & mask)

    def set_bit(self, mask: int, on: bool) -> None:
        self.attr = (self.attr | mask) if on else (self.attr & ~mask)

    def field(self, lo: int, hi: int) -> int:
        return (self.attr >> lo) & ((1 << (hi - lo + 1)) - 1)

    def set_field(self, lo: int, hi: int, v: int) -> None:
        mask = ((1 << (hi - lo + 1)) - 1) << lo
        self.attr = (self.attr & ~mask) | ((v << lo) & mask)

    def copy(self) -> CharShape:
        return CharShape.parse(self.to_bytes())


class ParaShape(BinStruct):
    """PARA_SHAPE. Lengths are stored doubled (twice HWPUNIT; odd values mean character
    units, which pyhangeul does not write). Line spacing kind: attr1 bits 0-1 (old) and
    attr3 bits 0-4 (5.0.2.5+); its value: ``line_space`` (old) and ``line_space2``."""

    FIELDS: ClassVar[list[tuple[str, str]]] = [
        ("attr1", "I"),
        ("left", "i"),
        ("right", "i"),
        ("indent", "i"),
        ("before", "i"),
        ("after", "i"),
        ("line_space", "i"),
        ("tab_def_id", "H"),
        ("head_id", "H"),
        ("border_fill_id", "H"),
        ("border_spaces", "4h"),
        ("attr2", "I"),  # 5.0.1.7+
        ("attr3", "I"),  # 5.0.2.5+
        ("line_space2", "I"),
    ]

    def field(self, lo: int, hi: int) -> int:
        return (self.attr1 >> lo) & ((1 << (hi - lo + 1)) - 1)

    def set_field(self, lo: int, hi: int, v: int) -> None:
        mask = ((1 << (hi - lo + 1)) - 1) << lo
        self.attr1 = (self.attr1 & ~mask) | ((v << lo) & mask)


class TableRecord(BinStruct):
    """TABLE record. Only the fixed head is typed; row sizes etc. live in ``tail``."""

    FIELDS: ClassVar[list[tuple[str, str]]] = [
        ("attr", "I"),
        ("rows", "H"),
        ("cols", "H"),
        ("cell_spacing", "H"),
        ("margins", "4H"),
    ]


class CellListHeader(BinStruct):
    """LIST_HEADER of a table cell (paragraph list header + cell properties)."""

    FIELDS: ClassVar[list[tuple[str, str]]] = [
        ("para_count", "i"),  # spec says INT16 + padding; hwplib reads 4 bytes
        ("list_attr", "I"),
        ("col", "H"),
        ("row", "H"),
        ("col_span", "H"),
        ("row_span", "H"),
        ("width", "I"),
        ("height", "I"),
        ("margins", "4H"),
        ("border_fill_id", "H"),
    ]


class Style:
    """STYLE: names, then attr, next style, language, para shape id, char shape id."""

    def __init__(self, name: str, eng_name: str, rest: bytes):
        self.name, self.eng_name, self.rest = name, eng_name, rest

    @classmethod
    def parse(cls, payload: bytes) -> Style:
        pos = 0
        names = []
        for _ in range(2):
            (n,) = struct.unpack_from("<H", payload, pos)
            names.append(payload[pos + 2 : pos + 2 + n * 2].decode("utf-16-le", "replace"))
            pos += 2 + n * 2
        return cls(names[0], names[1], payload[pos:])

    @property
    def para_shape_id(self) -> int:
        return struct.unpack_from("<H", self.rest, 4)[0] if len(self.rest) >= 6 else 0

    @property
    def char_shape_id(self) -> int:
        return struct.unpack_from("<H", self.rest, 6)[0] if len(self.rest) >= 8 else 0
