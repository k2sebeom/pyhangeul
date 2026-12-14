"""Independent implementations used as tier-1 oracles (built by scripts/build-oracles.sh)."""

from __future__ import annotations

import base64
import re
import shutil
import subprocess
from collections import Counter
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[2]
CLASSES = ROOT / ".oracles" / "classes"


def java_available() -> bool:
    return (CLASSES / "Oracle.class").exists() and shutil.which("java") is not None


def java_read(paths: list[Path]) -> dict[str, tuple[bool, str]]:
    """Read files with hwplib / hwpxlib. Returns {path: (ok, text or error)}."""
    return {k: (ok, text) for k, (ok, text, _) in java_read_full(paths).items()}


Picture = tuple[str, int, int, int]  # bin ref, width, height, embedded bytes (-1: none)
HeaderFooter = tuple[str, str, str]  # "header" | "footer", "BOTH" | "EVEN" | "ODD", text


class Table(NamedTuple):
    depth: int  # 0: in the body; 1: inside a cell of a top-level table …
    rows: int
    cols: int
    width: int
    cells: list[tuple[int, int, int, int, int, int]]  # row, col, row span, col span, w, h
    formats: list[CellFormat]  # one per cell, same order


class CellFormat(NamedTuple):
    """Cell format as the Java library read it. Colors are 0xRRGGBB, -1 when absent."""

    v_align: int  # 0 top, 1 center, 2 bottom
    margins: tuple[int, int, int, int] | None  # left, right, top, bottom; None: table's
    header: bool
    borders: tuple[tuple[int, int, int], ...]  # (type, width code, rgb) for left/right/top/bottom
    fill: int


def _cell_format(n: list[int]) -> CellFormat:
    margins = None if n[1] < 0 else (n[1], n[2], n[3], n[4])
    borders = tuple((n[i], n[i + 1], n[i + 2]) for i in range(6, 18, 3))
    return CellFormat(n[0], margins, bool(n[5]), borders, n[18])


class Para(NamedTuple):
    """Paragraph shape of a top-level body paragraph, as the Java library read it."""

    align: str  # JUSTIFY, LEFT, RIGHT, CENTER, DISTRIBUTE, DISTRIBUTE_SPACE
    left: int
    right: int
    indent: int
    before: int
    after: int
    spacing_kind: str  # PERCENT, FIXED, BETWEEN_LINES, AT_LEAST
    spacing: int


class Chars(NamedTuple):
    """Character shape of the first run of a top-level body paragraph (Hangul slot values)."""

    spacing: int
    ratio: int
    relative_size: int
    offset: int
    shade: str  # "#RRGGBB" or "none"
    mark: str  # NONE, DOT_ABOVE …
    hangul: str  # face names
    latin: str


class Page(NamedTuple):
    """Page setup of a section as the Java library read it."""

    width: int
    height: int
    landscape: bool
    margins: tuple[int, int, int, int, int, int, int]  # left right top bottom header footer gutter
    start_page: int
    number: tuple[str, str, int] | None  # position, format (HWPX names / HWP 5 codes), side


class Head(NamedTuple):
    """Paragraph head of a top-level body paragraph as the Java library read it."""

    kind: str  # NONE, OUTLINE, NUMBER, BULLET
    id: int
    level: int
    definition: str  # bullet char, or "format|NUMFORMAT" of the level
    marker: str  # what the library's own ParaHeadMaker draws


def _b64(s: str) -> str:
    return base64.b64decode(s).decode("utf-8", "replace")


class Place(NamedTuple):
    treat_as_char: bool
    wrap: str  # HWPX names: SQUARE, TOP_AND_BOTTOM …
    vert_rel: str
    horz_rel: str
    vert_align: str
    horz_align: str
    vert_offset: int  # as the library reads it (HWPX: unsigned 32-bit)
    horz_offset: int


class Shape(NamedTuple):
    kind: str  # RECT, LINE, ELLIPSE, GROUP
    width: int
    height: int
    line_type: str  # HWP 5 code or HWPX name, "-1" for none
    line_width: int
    line_rgb: int  # 0xRRGGBB, -1 for none
    fill_rgb: int
    text: str


class Result(NamedTuple):
    ok: bool
    text: str  # extracted text, or the error message
    pictures: list[Picture]  # cells included, in reading order
    headers_footers: list[HeaderFooter]
    tables: list[Table]  # nested ones right after their parent
    paras: list[Para]
    chars: list[Chars]
    pages: list[Page]
    breaks: list[list[bool]]  # per section, the page-break flag of each body paragraph
    heads: list[Head]  # paragraph heads of the top-level body paragraphs
    places: list[Place]  # placement of each picture/table, in reading order
    shapes: list[Shape] = []  # noqa: RUF012  # rectangles, lines, ellipses, groups of the top-level body


def java_read_full(paths: list[Path]) -> dict[str, tuple[bool, str, list[Picture]]]:
    """Like java_read, plus the pictures each library found: (bin ref, width, height, bytes)."""
    return {k: (r.ok, r.text, r.pictures) for k, r in java_read_results(paths).items()}


def java_read_results(paths: list[Path]) -> dict[str, Result]:
    """Everything the oracle reports per file (text, pictures, top-level headers/footers)."""
    out: dict[str, Result] = {}
    for i in range(0, len(paths), 200):
        chunk = [str(p) for p in paths[i : i + 200]]
        res = subprocess.run(
            ["java", "-Xss8m", "-cp", str(CLASSES), "Oracle", *chunk],
            capture_output=True,
            text=True,
            timeout=900,
        )
        for line in res.stdout.splitlines():
            fields = [*line.split("\t", 12), "", "", "", "", "", "", "", "", "", "", ""]
            status, path, payload, pics, hfs, tbls, prs, chs, pgs, brks, hds, plc, shp = fields[:13]
            if status == "OK":
                found = []
                for item in filter(None, pics.split(";")):
                    ref, w, h, n = item.rsplit(":", 3)
                    found.append((ref, int(w), int(h), int(n)))
                heads = []
                for item in filter(None, hfs.split(";")):
                    kind, page, text = item.split(":", 2)
                    heads.append(
                        (
                            "footer" if kind == "F" else "header",
                            page,
                            base64.b64decode(text).decode("utf-8", "replace"),
                        )
                    )
                tables = []
                for item in filter(None, tbls.split(";")):
                    depth, rows, cols, width, cells = item.split(":", 4)
                    nums = [list(map(int, c.split("."))) for c in filter(None, cells.split(","))]
                    spec = [tuple(n[:6]) for n in nums]
                    fmts = [_cell_format(n[6:]) for n in nums]
                    tables.append(Table(int(depth), int(rows), int(cols), int(width), spec, fmts))
                paras = []
                for item in filter(None, prs.split(";")):
                    a, *nums, kind, val = item.split(":")
                    paras.append(Para(a, *map(int, nums), kind, int(val)))
                chars = []
                for item in filter(None, chs.split(";")):
                    *nums, shade, mark, hangul, latin = item.split(":", 7)
                    chars.append(Chars(*map(int, nums), shade, mark, hangul, latin))
                pages = []
                for item in filter(None, pgs.split(";")):
                    *nums, pos, fmt, side = item.split(":")
                    w, h, land, *margins, start = map(int, nums)
                    number = None if pos == "-" else (pos, fmt, int(side))
                    pages.append(Page(w, h, bool(land), tuple(margins), start, number))
                breaks = [[c == "1" for c in sec] for sec in brks.split(";")[:-1]]
                paras_heads = []
                for item in filter(None, hds.split(";")):
                    kind, id_, level, definition, marker = item.split(":")
                    paras_heads.append(
                        Head(kind, int(id_ or 0), int(level), _b64(definition), _b64(marker))
                    )
                places = []
                for item in filter(None, plc.split(";")):
                    inline, *names, vo, ho = item.split(":")
                    places.append(Place(inline == "1", *names, int(vo), int(ho)))
                shapes = []
                for item in filter(None, shp.split(";")):
                    kind, w, h, lt, lw, lc, fill, text_ = item.split(":")
                    shapes.append(
                        Shape(kind, int(w), int(h), lt, int(lw), int(lc), int(fill), _b64(text_))
                    )
                text = base64.b64decode(payload).decode("utf-8", "replace")
                out[path] = Result(
                    True, text, found, heads, tables, paras, chars, pages, breaks, paras_heads,
                    places, shapes,
                )  # fmt: skip
            elif status == "FAIL":
                out[path] = Result(False, payload, [], [], [], [], [], [], [], [], [])
    return out


def chars(s: str) -> Counter:
    return Counter(re.findall(r"[가-힣A-Za-z0-9]", s))


def coverage(ours: str, theirs: str) -> float:
    """Share of our letters/digits that the other implementation also extracted."""
    want = chars(ours)
    total = sum(want.values())
    return 1.0 if total == 0 else sum((want & chars(theirs)).values()) / total
