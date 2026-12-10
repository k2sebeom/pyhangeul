"""Building new tables in HWPX documents.

Attributes follow the Hancom-saved twin of the HWP 5 template table
(hwp2hwpx ``table_numbering_bits``); empty cells are written as python-hwpx
does (``<hp:run><hp:t/></hp:run>``, no line cache — Hancom lays HWPX out again).
"""

from __future__ import annotations

from lxml import etree

from .._xml import Element

OUT_MARGIN = 141
IN_MARGINS = {"left": "510", "right": "510", "top": "141", "bottom": "141"}
SOLID_BORDER_FILL = (
    '<hh:borderFill xmlns:hh="{hh}" id="0" threeD="0" shadow="0" centerLine="NONE" '
    'breakCellSeparateLine="0"><hh:slash type="NONE" Crooked="0" isCounter="0"/>'
    '<hh:backSlash type="NONE" Crooked="0" isCounter="0"/>'
    '<hh:leftBorder type="SOLID" width="0.12 mm" color="#000000"/>'
    '<hh:rightBorder type="SOLID" width="0.12 mm" color="#000000"/>'
    '<hh:topBorder type="SOLID" width="0.12 mm" color="#000000"/>'
    '<hh:bottomBorder type="SOLID" width="0.12 mm" color="#000000"/>'
    '<hh:diagonal type="SOLID" width="0.1 mm" color="#000000"/></hh:borderFill>'
)


def _el(ns: str, name: str, attrs: dict[str, str] | None = None) -> Element:
    el = etree.Element(f"{{{ns}}}{name}")
    for k, v in (attrs or {}).items():
        el.set(k, v)
    return el


def build_table(
    ns: str,
    *,
    rows: int,
    cols: int,
    widths: list[int],
    row_height: int,
    border_fill: str,
    para_pr: str,
    style: str,
    char_pr: str,
    inst: int,
) -> Element:
    width = sum(widths)
    tbl = _el(ns, "tbl", {
        "id": str(inst), "zOrder": "0", "numberingType": "TABLE", "textWrap": "TOP_AND_BOTTOM",
        "textFlow": "BOTH_SIDES", "lock": "0", "dropcapstyle": "None", "pageBreak": "CELL",
        "repeatHeader": "1", "rowCnt": str(rows), "colCnt": str(cols), "cellSpacing": "0",
        "borderFillIDRef": border_fill, "noAdjust": "0",
    })  # fmt: skip
    tbl.append(_el(ns, "sz", {
        "width": str(width), "widthRelTo": "ABSOLUTE", "height": str(row_height * rows),
        "heightRelTo": "ABSOLUTE", "protect": "0",
    }))  # fmt: skip
    tbl.append(_el(ns, "pos", {
        "treatAsChar": "1", "affectLSpacing": "0", "flowWithText": "1", "allowOverlap": "0",
        "holdAnchorAndSO": "0", "vertRelTo": "PARA", "horzRelTo": "PARA", "vertAlign": "TOP",
        "horzAlign": "LEFT", "vertOffset": "0", "horzOffset": "0",
    }))  # fmt: skip
    m = str(OUT_MARGIN)
    tbl.append(_el(ns, "outMargin", {"left": m, "right": m, "top": m, "bottom": m}))
    tbl.append(_el(ns, "inMargin", IN_MARGINS))
    for r in range(rows):
        tr = _el(ns, "tr")
        tbl.append(tr)
        for c in range(cols):
            tc = _el(ns, "tc", {
                "name": "", "header": "0", "hasMargin": "0", "protect": "0", "editable": "0",
                "dirty": "0", "borderFillIDRef": border_fill,
            })  # fmt: skip
            tr.append(tc)
            sub = _el(ns, "subList", {
                "id": "", "textDirection": "HORIZONTAL", "lineWrap": "BREAK",
                "vertAlign": "CENTER", "linkListIDRef": "0", "linkListNextIDRef": "0",
                "textWidth": "0", "textHeight": "0", "hasTextRef": "0", "hasNumRef": "0",
            })  # fmt: skip
            tc.append(sub)
            p = _el(ns, "p", {
                "id": "0", "paraPrIDRef": para_pr, "styleIDRef": style, "pageBreak": "0",
                "columnBreak": "0", "merged": "0",
            })  # fmt: skip
            sub.append(p)
            run = _el(ns, "run", {"charPrIDRef": char_pr})
            run.append(_el(ns, "t"))
            p.append(run)
            tc.append(_el(ns, "cellAddr", {"colAddr": str(c), "rowAddr": str(r)}))
            tc.append(_el(ns, "cellSpan", {"colSpan": "1", "rowSpan": "1"}))
            tc.append(_el(ns, "cellSz", {"width": str(widths[c]), "height": str(row_height)}))
            tc.append(_el(ns, "cellMargin", IN_MARGINS))
    return tbl
