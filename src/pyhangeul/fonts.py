"""Fonts: find the font file of a face name, measure characters, substitute missing faces.

Korean public documents name their fonts (휴먼명조, 한양중고딕, HY헤드라인M …), and what a
document looks like, and where its lines break, depends on them. A ``FontSet`` indexes font
files (the system's font folders and any folders you give) by every family name they carry,
Korean and English (``나눔고딕`` and ``NanumGothic`` are the same file), and resolves a
document's face name to a file, through a substitution table when the face is not installed
(the Hancom fonts that come with Hancom Office are not free)::

    fonts = pyhangeul.FontSet(["fonts/"])          # plus the system fonts
    face = fonts.resolve("휴먼명조")               # Face(...), maybe a substitute
    face.advance("가") / face.units_per_em         # width in em
    doc.to_html(fonts=fonts)                       # @font-face per script slot
    pyhangeul.use_fonts(fonts)                     # measured line breaks (HWP 5 line cache)

TrueType and OpenType (CFF) fonts and collections (.ttc) are read with the standard library
only: the ``name``, ``cmap``, ``hmtx``/``hhea``, ``head`` and ``OS/2`` tables.
"""

from __future__ import annotations

import os
import struct
import sys
from bisect import bisect_right
from collections.abc import Iterable
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path

FONT_SUFFIXES = (".ttf", ".otf", ".ttc", ".otc")

# Faces that are not free (they come with Hancom Office, or with Windows) and what to use when
# they are missing: the first installed candidate wins. Serif faces (명조, 바탕, 궁서) fall back
# to serif ones, the rest to sans-serif ones.
SERIF = ("함초롬바탕", "나눔명조", "Noto Serif KR", "Noto Serif CJK KR", "바탕")
SANS = ("함초롬돋움", "나눔고딕", "Noto Sans KR", "Noto Sans CJK KR", "맑은 고딕", "돋움")
HEADLINE = ("나눔고딕 ExtraBold", "함초롬돋움", "나눔고딕", "Noto Sans KR")
SUBSTITUTES: dict[str, tuple[str, ...]] = {
    **{
        name: SERIF
        for name in (
            "휴먼명조",
            "한양신명조",
            "신명조",
            "HY신명조",
            "한컴바탕",
            "바탕",
            "바탕체",
            "궁서",
            "궁서체",
            "한양궁서",
            "HY견명조",
            "#신문명조",
            "신명 신명조",
            "새바탕",
            "Batang",
            "BatangChe",
        )
    },
    **{
        name: SANS
        for name in (
            "한양중고딕",
            "휴먼고딕",
            "중고딕",
            "HY중고딕",
            "한컴돋움",
            "돋움",
            "돋움체",
            "굴림",
            "굴림체",
            "맑은 고딕",
            "#중고딕",
            "HCI Poppy",
            "새굴림",
            "Dotum",
            "Gulim",
            "Malgun Gothic",
        )
    },
    **{name: HEADLINE for name in ("HY헤드라인M", "HY견고딕", "한양견고딕", "HY그래픽M")},
}
_SERIF_HINTS = ("명조", "바탕", "궁서", "Myeongjo", "Batang", "Serif", "Times")


def _norm(name: str) -> str:
    return "".join(name.split()).casefold()


def system_font_dirs() -> list[Path]:
    """The folders the operating system installs fonts into."""
    home = Path.home()
    if sys.platform == "win32":
        windir = Path(os.environ.get("WINDIR", r"C:\Windows"))
        local = Path(os.environ.get("LOCALAPPDATA", home / "AppData" / "Local"))
        dirs = [windir / "Fonts", local / "Microsoft" / "Windows" / "Fonts"]
    elif sys.platform == "darwin":
        dirs = [Path("/System/Library/Fonts"), Path("/Library/Fonts"), home / "Library" / "Fonts"]
    else:
        dirs = [Path("/usr/share/fonts"), Path("/usr/local/share/fonts")]
        dirs += [home / ".local" / "share" / "fonts", home / ".fonts"]
    return [d for d in dirs if d.is_dir()]


# -- reading one font -------------------------------------------------------------------------


class FontError(ValueError):
    """Not a font file pyhangeul can read."""


def _tables(data: bytes, offset: int) -> dict[str, tuple[int, int]]:
    if len(data) < offset + 12:
        raise FontError("too short for a font")
    (n,) = struct.unpack_from(">H", data, offset + 4)
    out = {}
    for i in range(n):
        tag, _, start, length = struct.unpack_from(">4sIII", data, offset + 12 + 16 * i)
        out[tag.decode("latin-1")] = (start, length)
    return out


def _face_offsets(data: bytes) -> list[int]:
    if data[:4] in (b"ttcf",):
        (n,) = struct.unpack_from(">I", data, 8)
        return list(struct.unpack_from(f">{n}I", data, 12))
    if data[:4] in (b"\x00\x01\x00\x00", b"OTTO", b"true"):
        return [0]
    raise FontError("not a TrueType/OpenType font")


def _names(data: bytes, start: int) -> dict[int, list[str]]:
    """name table: name id → strings (Windows Unicode and Mac Roman records)."""
    _, count, strings = struct.unpack_from(">HHH", data, start)
    out: dict[int, list[str]] = {}
    for i in range(count):
        pid, eid, _, nid, length, off = struct.unpack_from(">6H", data, start + 6 + 12 * i)
        raw = data[start + strings + off : start + strings + off + length]
        if pid == 3 or pid == 0:
            text = raw.decode("utf-16-be", "replace")
        elif pid == 1 and eid == 0:
            text = raw.decode("mac-roman", "replace")
        else:
            continue
        text = text.strip("\x00 ")
        if text and text not in out.setdefault(nid, []):
            out[nid].append(text)
    return out


@dataclass
class Face:
    """One font of a font file (a collection holds several)."""

    path: Path
    index: int = 0
    families: tuple[str, ...] = ()  # every family name it carries (Korean, English …)
    subfamily: str = ""  # "Regular", "Bold" …
    weight: int = 400
    italic: bool = False
    full_name: str = ""  # "NanumGothic ExtraBold": what CSS local() matches
    _data: bytes | None = field(default=None, repr=False, compare=False)

    @classmethod
    def read(cls, path: str | os.PathLike[str]) -> list[Face]:
        """The faces of a font file."""
        path = Path(path)
        data = path.read_bytes()
        return [cls._parse(path, i, data, off) for i, off in enumerate(_face_offsets(data))]

    @classmethod
    def _parse(cls, path: Path, index: int, data: bytes, offset: int) -> Face:
        tables = _tables(data, offset)
        names = _names(data, tables["name"][0]) if "name" in tables else {}
        families = tuple(dict.fromkeys([*names.get(16, []), *names.get(1, [])]))
        sub = (names.get(17) or names.get(2) or [""])[0]
        weight, italic = 400, "italic" in sub.casefold()
        if "OS/2" in tables:
            os2 = tables["OS/2"][0]
            (weight,) = struct.unpack_from(">H", data, os2 + 4)
            (selection,) = struct.unpack_from(">H", data, os2 + 62)
            italic = bool(selection & 1)
        full = (names.get(4) or [""])[0]
        face = cls(path, index, families, sub, weight, italic, full)
        face._offset = offset
        return face

    @property
    def data(self) -> bytes:
        if self._data is None:
            self._data = self.path.read_bytes()
        return self._data

    @cached_property
    def _table(self) -> dict[str, tuple[int, int]]:
        return _tables(self.data, _face_offsets(self.data)[self.index])

    @cached_property
    def units_per_em(self) -> int:
        return struct.unpack_from(">H", self.data, self._table["head"][0] + 18)[0]

    @cached_property
    def vertical(self) -> tuple[float, float]:
        """(ascent, descent) in em, as a browser lays a line out: OS/2 typo values when the
        font asks for them (USE_TYPO_METRICS), else the Windows ones, else hhea."""
        d, t, u = self.data, self._table, self.units_per_em
        if "OS/2" in t and t["OS/2"][1] >= 78:
            os2 = t["OS/2"][0]
            (selection,) = struct.unpack_from(">H", d, os2 + 62)
            typo_a, typo_d, _, win_a, win_d = struct.unpack_from(">hhhHH", d, os2 + 68)
            if selection & 0x80:
                return typo_a / u, -typo_d / u
            if win_a or win_d:
                return win_a / u, win_d / u
        if "hhea" in t:
            a, dsc = struct.unpack_from(">hh", d, t["hhea"][0] + 4)
            return a / u, -dsc / u
        return 0.8, 0.2

    @cached_property
    def _advances(self) -> tuple[int, ...]:
        (n,) = struct.unpack_from(">H", self.data, self._table["hhea"][0] + 34)
        # n long metrics (advance width, left side bearing); later glyphs use the last width
        return struct.unpack_from(f">{2 * n}H", self.data, self._table["hmtx"][0])[0::2]

    @cached_property
    def _cmap(self):
        """(starts, ends, lookup) of the best Unicode subtable."""
        start = self._table["cmap"][0]
        _, n = struct.unpack_from(">HH", self.data, start)
        subtables = {}
        for i in range(n):
            pid, eid, off = struct.unpack_from(">HHI", self.data, start + 4 + 8 * i)
            subtables[(pid, eid)] = start + off
        for key in ((3, 10), (0, 6), (0, 4), (3, 1), (0, 3), (0, 2), (0, 1), (0, 0), (3, 0)):
            if key in subtables:
                at = subtables[key]
                fmt = struct.unpack_from(">H", self.data, at)[0]
                if fmt == 12:
                    return self._format12(at)
                if fmt == 4:
                    return self._format4(at)
        return ([], [], lambda i, cp: 0)

    def _format4(self, at: int):
        d = self.data
        (seg2,) = struct.unpack_from(">H", d, at + 6)
        seg = seg2 // 2
        ends = list(struct.unpack_from(f">{seg}H", d, at + 14))
        starts = list(struct.unpack_from(f">{seg}H", d, at + 16 + seg2))
        deltas = struct.unpack_from(f">{seg}h", d, at + 16 + 2 * seg2)
        range_at = at + 16 + 3 * seg2
        ranges = struct.unpack_from(f">{seg}H", d, range_at)

        def lookup(i: int, cp: int) -> int:
            if ranges[i] == 0:
                return (cp + deltas[i]) & 0xFFFF
            where = range_at + 2 * i + ranges[i] + 2 * (cp - starts[i])
            (g,) = struct.unpack_from(">H", d, where)
            return (g + deltas[i]) & 0xFFFF if g else 0

        return starts, ends, lookup

    def _format12(self, at: int):
        d = self.data
        (n,) = struct.unpack_from(">I", d, at + 12)
        groups = [struct.unpack_from(">III", d, at + 16 + 12 * i) for i in range(n)]
        starts = [g[0] for g in groups]
        ends = [g[1] for g in groups]

        def lookup(i: int, cp: int) -> int:
            return groups[i][2] + cp - starts[i]

        return starts, ends, lookup

    def glyph(self, ch: str) -> int:
        """Glyph id of ``ch`` (0: the font has no glyph for it)."""
        starts, ends, lookup = self._cmap
        cp = ord(ch)
        i = bisect_right(starts, cp) - 1
        return lookup(i, cp) if i >= 0 and cp <= ends[i] else 0

    def has(self, ch: str) -> bool:
        return self.glyph(ch) != 0

    def advance(self, ch: str) -> int:
        """Advance width of ``ch`` in font units (``units_per_em`` per em); the font's
        missing-glyph width when it has no glyph for it."""
        adv = self._advances
        g = self.glyph(ch)
        return adv[g] if g < len(adv) else adv[-1]

    @property
    def bold(self) -> bool:
        return self.weight >= 600

    def __hash__(self) -> int:
        return hash((self.path, self.index))


# -- a set of fonts ---------------------------------------------------------------------------


class FontSet:
    """Font files indexed by family name. ``dirs`` are searched before the system font
    folders (``system=False`` leaves those out); ``substitutes`` adds to or overrides
    ``SUBSTITUTES`` (face name → candidates, the first installed one wins)."""

    def __init__(
        self,
        dirs: Iterable[str | os.PathLike[str]] = (),
        *,
        system: bool = True,
        substitutes: dict[str, Iterable[str]] | None = None,
    ):
        self.dirs = [Path(d) for d in dirs] + (system_font_dirs() if system else [])
        self.substitutes = {**SUBSTITUTES, **{k: tuple(v) for k, v in (substitutes or {}).items()}}
        self.substituted: dict[str, str | None] = {}  # face asked for → face used (None: none)

    @cached_property
    def _index(self) -> dict[str, list[Face]]:
        index: dict[str, list[Face]] = {}
        for d in self.dirs:
            for path in sorted(d.rglob("*")) if d.is_dir() else [d]:
                if path.suffix.lower() not in FONT_SUFFIXES:
                    continue
                try:
                    faces = Face.read(path)
                except (OSError, FontError, struct.error, KeyError):
                    continue
                for face in faces:
                    face._data = None  # read again when measured
                    for name in face.families:
                        index.setdefault(_norm(name), []).append(face)
        return index

    def families(self) -> list[str]:
        """Every family name in the set."""
        return sorted({n for faces in self._index.values() for f in faces for n in f.families})

    def find(self, name: str, *, bold: bool = False, italic: bool = False) -> Face | None:
        """The installed face of family ``name`` closest to bold/italic, or None."""
        faces = self._index.get(_norm(name))
        if not faces:
            return None
        return min(faces, key=lambda f: (f.bold != bold, f.italic != italic, abs(f.weight - 400)))

    def resolve(self, name: str | None, *, bold: bool = False, italic: bool = False) -> Face | None:
        """The face to use for ``name``: itself if installed, else the first installed
        substitute (recorded in ``substituted``); None if nothing fits."""
        if name:
            face = self.find(name, bold=bold, italic=italic)
            if face is not None:
                return face
        hint = any(h in (name or "") for h in _SERIF_HINTS)
        candidates = self.substitutes.get(name or "", SERIF if hint else SANS)
        for candidate in candidates:
            face = self.find(candidate, bold=bold, italic=italic)
            if face is not None:
                self.substituted[name or ""] = candidate
                return face
        self.substituted[name or ""] = None
        return None


# Which character slot of a char format (hangul, latin, …) a character uses, as Hancom splits
# text by script: Hangul, Latin, Hanja (CJK ideographs), Japanese (kana), symbols, other.
def script_slot(ch: str) -> str:
    o = ord(ch)
    if 0xAC00 <= o <= 0xD7A3 or 0x1100 <= o <= 0x11FF or 0x3130 <= o <= 0x318F:
        return "hangul"
    if o < 0x250 or 0x1E00 <= o <= 0x1EFF:
        return "latin"
    if 0x4E00 <= o <= 0x9FFF or 0x3400 <= o <= 0x4DBF or 0xF900 <= o <= 0xFAFF:
        return "hanja"
    if 0x3040 <= o <= 0x30FF or 0x31F0 <= o <= 0x31FF:
        return "japanese"
    if 0x2000 <= o <= 0x2BFF or 0x3000 <= o <= 0x303F or 0xFF00 <= o <= 0xFFEF:
        return "symbol"
    return "other"


# unicode-range of each slot, for @font-face rules (the complement of the others is "other")
SLOT_RANGES = {
    "hangul": "U+1100-11FF, U+3130-318F, U+AC00-D7A3",
    "latin": "U+0000-024F, U+1E00-1EFF",
    "hanja": "U+3400-4DBF, U+4E00-9FFF, U+F900-FAFF",
    "japanese": "U+3040-30FF, U+31F0-31FF",
    "symbol": "U+2000-2BFF, U+3000-303F, U+FF00-FFEF",
}


# -- the fonts used for measuring ------------------------------------------------------------

_active: FontSet | None = None
_faces: dict[tuple[int, str, bool], Face | None] = {}


def use_fonts(fonts: FontSet | None) -> FontSet | None:
    """Measure characters with ``fonts`` from now on (``None``: guessed widths, the default);
    returns the set used before.

    With fonts, the line cache pyhangeul writes for an edited HWP 5 paragraph and the height
    ``add_textbox`` picks come from the real character widths (on Hancom's cached lines of
    the corpus, 98% of lines then break where Hancom broke them, 90% with guessed widths).
    It is not the default because a saved file would then depend on the fonts installed on
    the machine that wrote it."""
    global _active
    before, _active = _active, fonts
    _faces.clear()
    return before


def active_fonts() -> FontSet | None:
    return _active


def measuring_face(name: str | None, bold: bool = False) -> Face | None:
    """The face of the active font set that measures ``name`` (a substitute if needed)."""
    if _active is None:
        return None
    key = (id(_active), name or "", bold)
    if key not in _faces:
        _faces[key] = _active.resolve(name, bold=bold)
    return _faces[key]
