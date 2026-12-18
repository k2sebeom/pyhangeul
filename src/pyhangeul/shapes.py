"""Drawing objects (그리기 개체): lines, rectangles, text boxes, groups and charts.

Parts shared by the HWP 5 and HWPX backends: the kind names, the defaults Hancom writes for a
new shape, the estimate of a text box's height, and reading chart data.

* HWP 5 — a 'gso ' control: CTRL_HEADER (common object attributes, see ``placement``), one
  SHAPE_COMPONENT (kind id twice for a top-level object, position, size, matrices, then line,
  fill and shadow for drawings), and under it the kind's record (SHAPE_COMPONENT_LINE,
  _RECTANGLE …) and, for a text box, a LIST_HEADER followed by its paragraphs. A group ($con)
  holds the SHAPE_COMPONENTs of its members.
* HWPX — ``hp:line``, ``hp:rect``, ``hp:ellipse`` … in a run; a text box is a shape with
  ``hp:drawText/hp:subList``; a group is ``hp:container``; a chart is ``hp:chart`` whose
  ``chartIDRef`` names an OOXML chart part (``Chart/chart1.xml``).

HWP 5 charts are OLE objects holding Hancom's own chart format (one ``Contents`` stream of
``VtChart`` objects); pyhangeul recognises them but does not read their data.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from lxml import etree

from ._linebreak import Metrics, Unit, soft_breaks
from .borders import Border
from .fonts import active_fonts
from .units import mm

# HWP 5 SHAPE_COMPONENT kind ids → kind names.
HWP5_KINDS = {
    "$lin": "line", "$rec": "rect", "$ell": "ellipse", "$arc": "arc", "$pol": "polygon",
    "$cur": "curve", "$col": "connector", "$con": "group", "$pic": "picture", "$ole": "ole",
    "$tat": "textart", "$vid": "video",
}  # fmt: skip
# HWPX element names → kind names.
HWPX_KINDS = {
    "line": "line", "rect": "rect", "ellipse": "ellipse", "arc": "arc", "polygon": "polygon",
    "curve": "curve", "connectLine": "connector", "container": "group", "pic": "picture",
    "ole": "ole", "chart": "chart", "textart": "textart", "video": "video",
}  # fmt: skip
KINDS = tuple(dict.fromkeys([*HWP5_KINDS.values(), *HWPX_KINDS.values()]))

DEFAULT_TEXT_MARGIN = 283  # 1 mm, what Hancom gives a new text box on every side
DEFAULT_LINE_WIDTH = 33  # 0.12 mm, Hancom's default outline
DEFAULT_OUTLINE = Border()  # solid black 0.12 mm (34: Border snaps to Hancom's widths)


@dataclass(frozen=True)
class ChartSeries:
    """One data series of a chart: its name, the category labels and the values."""

    name: str
    categories: tuple[str, ...]
    values: tuple[float | None, ...]


@dataclass(frozen=True)
class ChartData:
    """What a chart shows: ``type`` is the OOXML plot name without ``Chart`` (``"bar"``,
    ``"bar3D"``, ``"line"``, ``"pie"`` …; several joined by ``+`` for a combined chart)."""

    type: str
    title: str
    series: tuple[ChartSeries, ...]


_C = "{http://schemas.openxmlformats.org/drawingml/2006/chart}"
_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"


def _points(el) -> list[str | None]:
    """Values of a ``strCache``/``numCache``/``strLit``/``numLit`` (by ``idx``)."""
    if el is None:
        return []
    cache = next(
        (c for c in el.iter() if c.tag in {f"{_C}{n}" for n in ("strCache", "numCache",
                                                                 "strLit", "numLit")}),
        None,
    )  # fmt: skip
    if cache is None:
        v = el.find(f"{_C}v")
        return [v.text] if v is not None else []
    count_el = cache.find(f"{_C}ptCount")
    pts = cache.findall(f"{_C}pt")
    n = int(count_el.get("val", "0")) if count_el is not None else len(pts)
    out: list[str | None] = [None] * max(n, len(pts))
    for i, pt in enumerate(pts):
        v = pt.find(f"{_C}v")
        idx = int(pt.get("idx", i))
        if 0 <= idx < len(out):
            out[idx] = v.text if v is not None else None
    return out


def _number(s: str | None) -> float | None:
    try:
        return float(s) if s is not None else None
    except ValueError:
        return None


def parse_ooxml_chart(data: bytes) -> ChartData:
    """Chart type, title and series of an OOXML chart part (``c:chartSpace``)."""
    root = etree.fromstring(data, etree.XMLParser(resolve_entities=False, no_network=True))
    chart = root.find(f"{_C}chart")
    if chart is None:
        return ChartData("", "", ())
    title_el = chart.find(f"{_C}title")
    title = "".join(t.text or "" for t in title_el.iter(f"{_A}t")) if title_el is not None else ""
    plot = chart.find(f"{_C}plotArea")
    types, series = [], []
    for group in plot if plot is not None else ():
        name = etree.QName(group).localname if isinstance(group.tag, str) else ""
        if not name.endswith("Chart"):
            continue
        types.append(name[: -len("Chart")])
        for ser in group.findall(f"{_C}ser"):
            names = _points(ser.find(f"{_C}tx"))
            cats = _points(ser.find(f"{_C}cat")) or _points(ser.find(f"{_C}xVal"))
            vals = _points(ser.find(f"{_C}val")) or _points(ser.find(f"{_C}yVal"))
            series.append(
                ChartSeries(
                    (names[0] or "") if names else "",
                    tuple(c or "" for c in cats),
                    tuple(_number(v) for v in vals),
                )
            )
    return ChartData("+".join(dict.fromkeys(types)), title, tuple(series))


def is_hwp_chart_storage(streams: list[str]) -> bool:
    """An OLE storage holding a Hancom chart: one ``Contents`` stream (Hancom's own chart
    format), and in Hancom 2024's also the chart as OOXML (``OOXMLChartContents``, the
    HWPX ``Chart/chart*.xml`` of the same document) and a picture of it (#76)."""
    names = [s.split("/")[-1] for s in streams]
    return names == ["Contents"] or OOXML_CHART_STREAM in names


OOXML_CHART_STREAM = "OOXMLChartContents"


def hwp_ole_chart(data: bytes | None) -> tuple[bool, bytes | None]:
    """(is it a chart, its OOXML chart part or None) of an HWP 5 OLE BinData item: a
    4-byte length, then the OLE compound file."""
    from .hwp5.cfb import CompoundFile

    if data is None or len(data) < 8:
        return False, None
    try:
        cf = CompoundFile(data[4:])
        streams = cf.streams()
    except Exception:  # not a compound file
        return False, None
    if not is_hwp_chart_storage(streams):
        return False, None
    name = next((s for s in streams if s.split("/")[-1] == OOXML_CHART_STREAM), None)
    return True, cf.read(name) if name is not None else None


def _char_width(ch: str, size: int) -> float:
    """Rough advance of a character: full width for Hangul/CJK/full-width forms, half for
    the rest (Hancom's fonts draw Latin letters and digits at about half the size)."""
    o = ord(ch)
    if (
        0x1100 <= o <= 0x11FF
        or 0x2E80 <= o <= 0xA4CF
        or 0xAC00 <= o <= 0xD7A3
        or 0xF900 <= o <= 0xFAFF
        or 0xFF00 <= o <= 0xFF60
        or 0x25A0 <= o <= 0x25FF  # □ ○ ■ shapes are full width in Hangul fonts
    ):
        return size
    return size * 0.5


def text_lines(text: str, size: int, width: int, fonts=None) -> int:
    """How many lines ``text`` (one paragraph) takes in ``width`` HWPUNIT (estimate). With
    fonts in use (``pyhangeul.use_fonts``) and the run's ``fonts`` (a ``model.Fonts``), lines
    are broken as for the HWP 5 line cache, with measured widths."""
    if width <= 0:
        return 1
    if fonts is not None and active_fonts() is not None:
        metrics = Metrics(size, fonts=fonts)
        lines = 0
        for line in text.split("\n"):
            units = [Unit(i, ch, metrics) for i, ch in enumerate(line)]
            lines += 1 + len(soft_breaks(units, width))
        return lines
    total = sum(_char_width(ch, size) for ch in text)
    return max(1, math.ceil(total / width))


def text_box_height(paragraphs: list[tuple], inner_width: int, margins: int) -> int:
    """Height for a text box showing ``paragraphs`` — (text, character size, line gap) or
    (text, size, gap, fonts) each — in ``inner_width`` HWPUNIT, plus the top and bottom
    ``margins`` (an estimate with a little room to spare: Hancom does not grow a text box
    with its text, it hides the rest)."""
    total, last_gap = 0, 0
    for text, size, gap, *fonts in paragraphs:
        total += text_lines(text, size, inner_width, *fonts) * (size + gap)
        last_gap = gap
    return max(total - last_gap, 0) + margins + mm(1)


def group_box(
    width: int, height: int, matrices: list[tuple[float, ...]]
) -> tuple[int, int, int, int] | None:
    """Where a member of a group is drawn in its group: (x, y, width, height) of the
    member's original ``width`` × ``height`` box mapped by its rendering matrices (the
    translation, then each scale and rotation pair, 6 numbers ``e1``…``e6`` each: x' =
    e1·x + e2·y + e3, y' = e4·x + e5·y + e6). Hancom's member matrices compose in the
    order stored, the translation outermost (T·S1·R1·S2·R2…), and map into the group's
    current size (docs/hwp5/hancom-verified-rules.md, "묶음 개체의 크기와 자리"). None
    without a translation matrix."""
    if not matrices or any(len(m) != 6 for m in matrices):
        return None
    a, b, c, d, e, f = 1.0, 0.0, 0.0, 0.0, 1.0, 0.0  # the product so far
    for m1, m2, m3, m4, m5, m6 in matrices:
        a, b, c, d, e, f = (
            a * m1 + b * m4, a * m2 + b * m5, a * m3 + b * m6 + c,
            d * m1 + e * m4, d * m2 + e * m5, d * m3 + e * m6 + f,
        )  # fmt: skip
    corners = [(0, 0), (width, 0), (0, height), (width, height)]
    xs = [a * x + b * y + c for x, y in corners]
    ys = [d * x + e * y + f for x, y in corners]
    if not all(math.isfinite(v) for v in (*xs, *ys)):
        return None
    x, y = round(min(xs)), round(min(ys))
    return x, y, round(max(xs)) - x, round(max(ys)) - y


class ShapeMixin:
    """What both backends' shapes share; they provide ``kind``, ``width``, ``height``,
    ``children``, ``paragraphs``, ``is_text_box``, ``_text_room()`` and ``set_size()``."""

    def walk(self):
        """This shape, then the members of a group (depth first)."""
        yield self
        for c in self.children:
            yield from c.walk()

    def fit_height(self) -> None:
        """Make a text box tall enough for its text (estimated from the paragraphs' text,
        character sizes and line spacing; Hancom keeps the size it is given)."""
        if not self.is_text_box:
            raise ValueError(f"a {self.kind} has no text")
        inner, margins = self._text_room()
        paras = []
        for p in self.paragraphs:
            formats = [r.char_format for r in p.runs]
            size = max((f.size for f in formats), default=0) or 1000
            fonts = formats[0].fonts if formats else None
            paras.append((p.text, size, p.para_format.line_spacing.gap(size), fonts))
        self.set_size(self.width, text_box_height(paras, inner, margins))

    def __repr__(self) -> str:
        text = f" {self.text[:20]!r}" if self.is_text_box else ""
        return f"<Shape {self.kind} {self.width}x{self.height}{text}>"
