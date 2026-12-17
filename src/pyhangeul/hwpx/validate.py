"""Tier-1 invariant checks for HWPX documents (calibrated on Hancom-written files)."""

from __future__ import annotations

import itertools
from typing import TYPE_CHECKING

from .._tables import grid_problems
from .._xml import child, children, localname
from ..model import CHAR_RANGES, LINE_SPACING_PERCENT
from ..page import PAGE_NUMBER_FORMATS, PAGE_NUMBER_POSITIONS
from ..placement import HWPX_OBJECT_VALUES, HWPX_POS_VALUES
from .extract import _t_text

if TYPE_CHECKING:
    from .document import HwpxDocument

# refList containers and the element they count.
_LISTS = {
    "fontfaces": "fontface",
    "borderFills": "borderFill",
    "charProperties": "charPr",
    "tabProperties": "tabPr",
    "numberings": "numbering",
    "bullets": "bullet",
    "paraProperties": "paraPr",
    "styles": "style",
    "memoProperties": "memoPr",
}
# Lists whose IDRefs Hancom resolves by position: ids must be exactly 0..n-1.
_POSITIONAL = ("charPr", "paraPr", "style")


def check_document(doc: HwpxDocument) -> list[str]:
    problems: list[str] = []
    pkg = doc.pkg
    for item in pkg.manifest.values():
        # Linked (not embedded) media may point outside the package.
        linked = item.href.startswith(("http:", "https:", "file:", "/")) or ":\\" in item.href
        if item.href and not linked and not pkg.exists(item.href):
            problems.append(f"manifest item {item.id!r} points to missing part {item.href!r}")
    if not pkg.section_names:
        problems.append("package has no sections")

    header = doc.header.root
    ids: dict[str, set[str]] = {}
    for container, item in _LISTS.items():
        for el in header.iter():
            if localname(el.tag) != container:
                continue
            items = children(el, item)
            cnt = el.get("itemCnt")
            if cnt is not None and int(cnt) != len(items):
                problems.append(f"header: {container} itemCnt={cnt} but {len(items)} items")
            ids[item] = {i.get("id", "") for i in items}
            if item in _POSITIONAL and ids[item] != {str(n) for n in range(len(items))}:
                # Old Hancom versions write ids out of order, but always 0..n-1.
                problems.append(f"header: {item} ids are not 0..{len(items) - 1}")
    for ff in (e for e in header.iter() if localname(e.tag) == "fontface"):
        fonts = children(ff, "font")
        cnt = ff.get("fontCnt")
        if cnt is not None and int(cnt) != len(fonts):
            problems.append(f"header: fontface {ff.get('lang')} fontCnt={cnt} but {len(fonts)}")

    for cp in (e for e in header.iter() if localname(e.tag) == "charPr"):
        _check_char_pr(cp, problems)
    for pp in (e for e in header.iter() if localname(e.tag) == "paraPr"):
        _check_para_pr(pp, problems)
        _check_line_spacing(pp, problems)
        _check_heading(pp, ids, problems)
    _check_head_definitions(header, problems)
    _check_styles(header, ids, problems)

    for sec in doc.sections:
        _check_section(sec, ids, problems)
        _check_page(sec, problems)
        _check_fields(sec, problems)
        _check_shapes(sec, problems)
    for el in (e for sec in doc.sections for e in sec.root.iter() if localname(e.tag) == "img"):
        ref = el.get("binaryItemIDRef")
        if ref and ref not in pkg.manifest:
            problems.append(f"picture refers to missing manifest item {ref!r}")
    return problems


_PAGE_NUM_POS = {p.upper().replace("-", "_") for p in PAGE_NUMBER_POSITIONS}
_NUM_FORMATS = {f.upper() for f in PAGE_NUMBER_FORMATS} | {"CIRCLED_LATIN_CAPTION"}


def _check_page(sec, problems) -> None:
    """``hp:pagePr`` leaves room for the body; ``hp:pageNum`` uses known values."""
    el = sec._page_pr()
    if el is not None:
        if el.get("landscape", "WIDELY") not in ("WIDELY", "NARROWLY"):
            problems.append(f"{sec.part}: pagePr landscape={el.get('landscape')!r}")
        size, landscape, m = sec._page()
        w, h = (size.height, size.width) if landscape else size
        if m.left + m.right + m.gutter >= w or m.top + m.bottom + m.header + m.footer >= h:
            problems.append(f"{sec.part}: page margins leave no room on the page")
    for e in sec.root.iter():
        if localname(e.tag) != "pageNum":
            continue
        if e.get("pos", "BOTTOM_CENTER") not in _PAGE_NUM_POS:
            problems.append(f"{sec.part}: pageNum pos={e.get('pos')!r}")
        if e.get("formatType", "DIGIT") not in _NUM_FORMATS:
            problems.append(f"{sec.part}: pageNum formatType={e.get('formatType')!r}")


_HEADING_KINDS = {"NONE": None, "OUTLINE": None, "NUMBER": "numbering", "BULLET": "bullet"}


def _check_heading(pp, ids, problems) -> None:
    """``hh:heading`` names a known kind, and a number/bullet head an existing definition
    (or 0: Hancom keeps idRef 0 on heads it never got a definition for, e.g. the
    python-hwpx hancom_saved/list_bullet_* fixtures)."""
    h = child(pp, "heading")
    if h is None:
        return
    kind = h.get("type", "NONE")
    if kind not in _HEADING_KINDS:
        problems.append(f"header: paraPr {pp.get('id')} heading type={kind!r}")
        return
    target = _HEADING_KINDS[kind]
    ref = h.get("idRef", "0")
    if target is not None and ref != "0" and ref not in ids.get(target, set()):
        problems.append(
            f"header: paraPr {pp.get('id')} {kind} heading refers to missing "
            f"{target} {h.get('idRef')!r}"
        )
    if not 0 <= int(h.get("level", "0") or 0) <= 9:
        problems.append(f"header: paraPr {pp.get('id')} heading level={h.get('level')!r}")


def _check_head_definitions(header, problems) -> None:
    """Bullets have one character (or an image); numbering levels use known formats."""
    for el in header.iter():
        name = localname(el.tag)
        if name == "bullet" and el.get("useImage", "0") == "0" and len(el.get("char", "")) != 1:
            problems.append(f"header: bullet {el.get('id')} char={el.get('char')!r}")
        elif name == "paraHead" and el.get("numFormat", "DIGIT") not in _NUM_FORMATS:
            problems.append(f"header: paraHead numFormat={el.get('numFormat')!r}")


def _number(value: str | None) -> int | None:
    try:
        return int(value) if value is not None else None
    except ValueError:
        return None


def _check_char_pr(cp, problems) -> None:
    """``height`` is a size Hancom's dialog takes (1–4096 pt): every corpus charPr does."""
    lo, hi = CHAR_RANGES["size"]
    h = _number(cp.get("height"))
    if h is None or not lo <= h <= hi:
        problems.append(f"header: charPr {cp.get('id')} height {cp.get('height')!r} out of range")


def _check_line_spacing(pp, problems) -> None:
    """A percent line spacing is 0–500 (Hancom's dialog), a length is not negative (Hancom
    saves a negative one to HWP 5 as 4294967286 %)."""
    for ls in (e for e in pp.iter() if localname(e.tag) == "lineSpacing"):
        v = _number(ls.get("value", "160"))
        lo, hi = LINE_SPACING_PERCENT if ls.get("type", "PERCENT") == "PERCENT" else (0, None)
        if v is None or v < lo or (hi is not None and v > hi):
            problems.append(
                f"header: paraPr {pp.get('id')} line spacing {ls.get('value')!r} out of range"
            )


def _check_para_pr(pp, problems) -> None:
    """The ``hp:default`` margins are the ``hp:case`` ones doubled (HWPUNIT) or doubled plus
    one (CHAR): true for all 125,837 Hancom-written values in the corpus. Line spacing is
    not checked (a few Hancom files break the rule there)."""
    for sw in children(pp, "switch"):
        case = next((b for b in sw if localname(b.tag) == "case"), None)
        default = next((b for b in sw if localname(b.tag) == "default"), None)
        cm = children(case, "margin") if case is not None else []
        dm = children(default, "margin") if default is not None else []
        if not cm or not dm:
            continue
        for c in cm[0]:
            name = localname(c.tag)
            d = next((x for x in dm[0] if localname(x.tag) == name), None)
            if not name or d is None:
                continue
            try:
                cv, dv = int(c.get("value", "0")), int(d.get("value", "0"))
            except ValueError:
                problems.append(f"header: paraPr {pp.get('id')} margin {name} is not a number")
                continue
            want = 2 * cv + 1 if c.get("unit") == "CHAR" else 2 * cv
            if dv != want:
                problems.append(
                    f"header: paraPr {pp.get('id')} margin {name}: default {dv} is not "
                    f"twice the case value {cv}"
                )


def _check_section(sec, ids, problems) -> None:
    refs = (
        ("p", "paraPrIDRef", "paraPr"),
        ("p", "styleIDRef", "style"),
        ("run", "charPrIDRef", "charPr"),
        ("tbl", "borderFillIDRef", "borderFill"),
        ("tc", "borderFillIDRef", "borderFill"),
    )
    for el in sec.root.iter():
        name = localname(el.tag)
        for tag, attr, target in refs:
            if name == tag and target in ids:
                v = el.get(attr)
                if v is not None and v not in ids[target]:
                    problems.append(f"{sec.part}: {tag}@{attr}={v} does not exist")
        if name == "p":
            _check_linesegs(sec.part, el, problems)
        elif name == "tbl":
            _check_table(sec.part, el, problems)
        if name in _PLACED:
            _check_placement(sec.part, el, problems)
        elif name in ("header", "footer") and localname(el.getparent().tag) == "ctrl":
            _check_header_footer(sec.part, el, problems)


def _check_linesegs(part: str, p, problems) -> None:
    arr = children(p, "linesegarray")
    if not arr:
        return
    text = "".join(_t_text(t) for r in children(p, "run") for t in children(r, "t"))
    pos = [int(s.get("textpos", "0")) for s in children(arr[0], "lineseg")]
    breaks = text.count("\n")
    if pos and len(pos) < breaks + 1:
        problems.append(f"{part}: paragraph has {breaks} line breaks but {len(pos)} cached lines")
    if any(a > b for a, b in itertools.pairwise(pos)):
        problems.append(f"{part}: lineseg textpos decreases")


def _check_header_footer(part: str, el, problems) -> None:
    name = localname(el.tag)
    page = el.get("applyPageType")
    if page is not None and page not in ("BOTH", "EVEN", "ODD"):
        problems.append(f"{part}: {name} applyPageType={page!r} is not BOTH, EVEN or ODD")
    subs = children(el, "subList")
    if len(subs) != 1:
        problems.append(f"{part}: {name} has {len(subs)} subList elements, expected 1")
    elif not children(subs[0], "p"):
        problems.append(f"{part}: {name} has no paragraphs")


def _check_table(part: str, tbl, problems) -> None:
    if tbl.get("rowCnt") is None or tbl.get("colCnt") is None:
        return
    rows, cols = int(tbl.get("rowCnt")), int(tbl.get("colCnt"))
    trs = children(tbl, "tr")
    if len(trs) != rows:
        problems.append(f"{part}: table rowCnt={rows} but {len(trs)} rows")
    spans = []
    for i, tr in enumerate(trs):
        for tc in children(tr, "tc"):
            addr = next((c for c in tc if localname(c.tag) == "cellAddr"), None)
            span = next((c for c in tc if localname(c.tag) == "cellSpan"), None)
            if addr is None:
                return
            r, c = int(addr.get("rowAddr", "0")), int(addr.get("colAddr", "0"))
            rs = int(span.get("rowSpan", "1")) if span is not None else 1
            cs = int(span.get("colSpan", "1")) if span is not None else 1
            if r + rs > rows or c + cs > cols:
                problems.append(f"{part}: cell ({r},{c}) outside the {rows}x{cols} table")
                return
            if r != i:
                problems.append(f"{part}: cell ({r},{c}) is in hp:tr {i}")
                return
            spans.append((r, c, rs, cs))
    problems += [f"{part}: {p}" for p in grid_problems(rows, cols, spans)]


# Objects with a ``hp:pos`` placement (tables, pictures, shapes, OLE, equations …).
_PLACED = {
    "tbl", "pic", "rect", "line", "ellipse", "arc", "polygon", "curve", "connectLine",
    "container", "ole", "equation", "textart", "video", "chart",
}  # fmt: skip


def _check_placement(part: str, el, problems) -> None:
    """``textWrap``/``textFlow`` and the ``hp:pos`` bases and alignments use known names,
    offsets are 32-bit numbers (true for every object in the Hancom-written corpus)."""
    name = localname(el.tag)
    for attr, allowed in HWPX_OBJECT_VALUES.items():
        v = el.get(attr)
        if v is not None and v not in allowed:
            problems.append(f"{part}: {name}@{attr}={v!r}")
    pos = child(el, "pos")
    if pos is None:
        return
    for attr, allowed in HWPX_POS_VALUES.items():
        v = pos.get(attr)
        if v is not None and v not in allowed:
            problems.append(f"{part}: {name} pos@{attr}={v!r}")
    for attr in ("vertOffset", "horzOffset"):
        v = pos.get(attr, "0")
        try:
            ok = -(2**31) <= int(v) < 2**32
        except ValueError:
            ok = False
        if not ok:
            problems.append(f"{part}: {name} pos@{attr}={v!r} is not a 32-bit number")


# hp:lineShape@style (OWPML LineType2 and the names Hancom writes beyond it).
_LINE_STYLES = {
    "NONE", "SOLID", "DOT", "DASH", "DASH_DOT", "DASH_DOT_DOT", "LONG_DASH", "CIRCLE",
    "DOUBLE_SLIM", "SLIM_THICK", "THICK_SLIM", "SLIM_THICK_SLIM", "WAVE", "DOUBLEWAVE",
    "THICK3D", "THICKREV3D", "3D", "REV3D",
}  # fmt: skip
_SHAPE_POINTS = {
    "rect": ("pt0", "pt1", "pt2", "pt3"),
    "line": ("startPt", "endPt"),
    "connectLine": ("startPt", "endPt"),
    "ellipse": ("center", "ax1", "ax2"),
}


def _check_shapes(sec, problems) -> None:
    """Rectangles carry their four corners, lines their end points, outlines a known line
    type, and a text box's ``hp:drawText`` a ``hp:subList`` with paragraphs (true for
    every Hancom-written file in the corpus)."""
    for el in sec.root.iter():
        name = localname(el.tag) if isinstance(el.tag, str) else ""
        points = _SHAPE_POINTS.get(name)
        if points is None and name not in ("arc", "polygon", "curve", "container"):
            continue
        kids = {localname(c.tag) for c in el if isinstance(c.tag, str)}
        missing = [p for p in points or () if p not in kids]
        if missing:
            problems.append(f"{sec.part}: {name} has no {', '.join(missing)}")
        ls = child(el, "lineShape")
        if ls is not None and ls.get("style", "SOLID") not in _LINE_STYLES:
            problems.append(f"{sec.part}: {name} lineShape style={ls.get('style')!r}")
        dt = child(el, "drawText")
        if dt is not None:
            sub = child(dt, "subList")
            if sub is None or child(sub, "p") is None:
                problems.append(f"{sec.part}: {name} text box has no paragraphs")


def _check_styles(header, ids, problems) -> None:
    """A paragraph style points at existing paraPr/charPr and next style (character styles
    carry paraPrIDRef values that are not paraPr ids, so only their charPr is checked).
    Names may repeat, as in Hancom-written files (#53)."""
    for st in (e for e in header.iter() if localname(e.tag) == "style"):
        sid = st.get("id")
        refs = [("charPrIDRef", "charPr"), ("nextStyleIDRef", "style")]
        if st.get("type", "PARA") == "PARA":
            refs.append(("paraPrIDRef", "paraPr"))
        for attr, target in refs:
            v = st.get(attr)
            if v is not None and target in ids and v not in ids[target]:
                problems.append(f"header: style {sid} {attr}={v} does not exist")


def _check_fields(sec, problems) -> None:
    """Every ``hp:fieldEnd`` closes a ``hp:fieldBegin`` before it in the section (true for
    every Hancom-written file in the corpus)."""
    begun: set[str] = set()
    for el in sec.root.iter():
        name = localname(el.tag)
        if name == "fieldBegin":
            begun.add(el.get("id", ""))
        elif name == "fieldEnd" and el.get("beginIDRef") not in begun:
            problems.append(f"{sec.part}: fieldEnd refers to no field begun before it")
