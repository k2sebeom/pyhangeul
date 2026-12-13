"""Building headers and footers (머리말/꼬리말) in HWPX documents.

Element shape and attribute order follow Hancom-saved files (32 corpus files,
45 headers/footers, e.g. hwp2hwpx ``header_footer/from.hwpx``)::

    <hp:ctrl>
      <hp:header id="1" applyPageType="BOTH">
        <hp:subList id="" textDirection="HORIZONTAL" lineWrap="BREAK" vertAlign="TOP"
                    linkListIDRef="0" linkListNextIDRef="0" textWidth=".." textHeight=".."
                    hasTextRef="0" hasNumRef="0">
          <hp:p …>…</hp:p>

The footer is the same with ``hp:footer`` and ``vertAlign="BOTTOM"``. ``textWidth`` is
the body width and ``textHeight`` the page's header/footer margin, as in HWP 5.
"""

from __future__ import annotations

from ..model import PageType
from .table import _el


def build(
    ns: str,
    *,
    footer: bool,
    page: PageType,
    index: int,
    width: int,
    height: int,
    para_pr: str,
    style: str,
    char_pr: str,
):
    ctrl = _el(ns, "ctrl")
    el = _el(ns, "footer" if footer else "header", {"id": str(index), "applyPageType": page.value})
    sub = _el(
        ns,
        "subList",
        {
            "id": "",
            "textDirection": "HORIZONTAL",
            "lineWrap": "BREAK",
            "vertAlign": "BOTTOM" if footer else "TOP",
            "linkListIDRef": "0",
            "linkListNextIDRef": "0",
            "textWidth": str(width),
            "textHeight": str(height),
            "hasTextRef": "0",
            "hasNumRef": "0",
        },
    )
    p = _el(
        ns,
        "p",
        {
            "id": "0",
            "paraPrIDRef": para_pr,
            "styleIDRef": style,
            "pageBreak": "0",
            "columnBreak": "0",
            "merged": "0",
        },
    )
    p.append(_el(ns, "run", {"charPrIDRef": char_pr}))
    sub.append(p)
    el.append(sub)
    ctrl.append(el)
    return ctrl, el
