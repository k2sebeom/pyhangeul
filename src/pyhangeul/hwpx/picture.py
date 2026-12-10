"""Building inline pictures in HWPX documents.

Element order and attributes follow what Hancom Office writes for a picture
treated as a character (≈700 such pictures in the corpus share this order; it
differs from the OWPML schema's):

    offset orgSz curSz flip rotationInfo renderingInfo img imgRect imgClip
    inMargin imgDim effects sz pos outMargin

The image is embedded as ``BinData/<id>.<ext>`` and declared in the OPF manifest
with ``isEmbeded="1"``. Like the HWP 5 builder, the original size equals the
current size so every matrix is the identity; ``imgDim`` is the 96-dpi size.
"""

from __future__ import annotations

from lxml import etree

from .._xml import Element

HC = "http://www.hancom.co.kr/hwpml/2011/core"
_IDENTITY = {"e1": "1", "e2": "0", "e3": "0", "e4": "0", "e5": "1", "e6": "0"}


def _el(parent: Element, ns: str, name: str, **attrs: str) -> Element:
    el = etree.SubElement(parent, f"{{{ns}}}{name}")
    for k, v in attrs.items():
        el.set(k, v)
    return el


def build_pic(
    hp: str, *, bin_ref: str, width: int, height: int, dim: tuple[int, int], inst: int, pic_id: int
) -> Element:
    w, h = str(width), str(height)
    pic = etree.Element(f"{{{hp}}}pic", nsmap={"hp": hp, "hc": HC})
    for k, v in (
        ("id", str(pic_id)),
        ("zOrder", "0"),
        ("numberingType", "PICTURE"),
        ("textWrap", "TOP_AND_BOTTOM"),
        ("textFlow", "BOTH_SIDES"),
        ("lock", "0"),
        ("dropcapstyle", "None"),
        ("href", ""),
        ("groupLevel", "0"),
        ("instid", str(inst)),
        ("reverse", "0"),
    ):
        pic.set(k, v)
    _el(pic, hp, "offset", x="0", y="0")
    _el(pic, hp, "orgSz", width=w, height=h)
    _el(pic, hp, "curSz", width=w, height=h)
    _el(pic, hp, "flip", horizontal="0", vertical="0")
    _el(pic, hp, "rotationInfo", angle="0", centerX=str(width // 2), centerY=str(height // 2),
        rotateimage="1")  # fmt: skip
    ri = _el(pic, hp, "renderingInfo")
    for m in ("transMatrix", "scaMatrix", "rotMatrix"):
        _el(ri, HC, m, **_IDENTITY)
    _el(pic, HC, "img", binaryItemIDRef=bin_ref, bright="0", contrast="0", effect="REAL_PIC",
        alpha="0")  # fmt: skip
    rect = _el(pic, hp, "imgRect")
    for i, (x, y) in enumerate(((0, 0), (width, 0), (width, height), (0, height))):
        _el(rect, HC, f"pt{i}", x=str(x), y=str(y))
    _el(pic, hp, "imgClip", left="0", right=str(dim[0]), top="0", bottom=str(dim[1]))
    _el(pic, hp, "inMargin", left="0", right="0", top="0", bottom="0")
    _el(pic, hp, "imgDim", dimwidth=str(dim[0]), dimheight=str(dim[1]))
    _el(pic, hp, "effects")
    _el(pic, hp, "sz", width=w, widthRelTo="ABSOLUTE", height=h, heightRelTo="ABSOLUTE",
        protect="0")  # fmt: skip
    _el(pic, hp, "pos", treatAsChar="1", affectLSpacing="0", flowWithText="1", allowOverlap="0",
        holdAnchorAndSO="0", vertRelTo="PARA", horzRelTo="COLUMN", vertAlign="TOP",
        horzAlign="LEFT", vertOffset="0", horzOffset="0")  # fmt: skip
    _el(pic, hp, "outMargin", left="0", right="0", top="0", bottom="0")
    return pic
