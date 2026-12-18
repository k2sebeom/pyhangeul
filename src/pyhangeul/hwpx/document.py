"""High-level model for HWPX documents: views over lxml elements, with editing."""

from __future__ import annotations

import copy
import itertools
import posixpath
from collections.abc import Iterator
from functools import cached_property
from pathlib import Path

from lxml import etree

from .. import _textedit as te
from .. import _xml
from .. import image as img
from .._ids import IdSource
from .._paths import target_suffix
from .._tables import (
    CellFormatMixin,
    TableFormatMixin,
    check_v_align,
    coerce_margins,
    table_layout,
)
from .._xml import Element, child, children, localname
from ..borders import Border, BorderFill, Borders, Margins
from ..compose import Compose
from ..errors import UnsupportedFileError
from ..fields import FieldDocumentMixin, FieldSpan
from ..forms import FieldBase, FormDocumentMixin, parse_guide
from ..lists import (
    KINDS,
    Heading,
    ListDocumentMixin,
    ListParagraphMixin,
    Numbering,
    split_list_keywords,
)
from ..model import (
    CHAR_FORMAT_FIELDS,
    LINE_SPACING_TYPES,
    Align,
    CharFormat,
    Emphasis,
    Fonts,
    LineSpacing,
    PageType,
    ParaFormat,
    Underline,
    add_para_props,
    check_char_changes,
    check_char_value,
    check_para_changes,
    color_from_hwpx,
    parse_color,
    split_format,
)
from ..page import (
    A4,
    PAGE_NUMBER_POSITIONS,
    NewNumber,
    PageHiding,
    PageMargins,
    PageNumber,
    PageSetupMixin,
    PageSize,
    check_page,
    from_hwpx_format,
    hwpx_position,
    para_room,
)
from ..placement import Placement, hwpx_object_attrs, hwpx_pos_attrs
from ..placement import from_hwpx as placement_from_hwpx
from ..render import RenderMixin
from ..shapes import (
    DEFAULT_OUTLINE,
    DEFAULT_TEXT_MARGIN,
    HWPX_KINDS,
    ChartData,
    ShapeMixin,
    parse_ooxml_chart,
)
from ..styles import StyleDocumentMixin, StyleMixin, StyleParagraphMixin
from . import headerfooter as hwpx_hf
from . import picture as hwpx_picture
from . import shape as hwpx_shape
from . import table as hwpx_table
from .extract import _t_text
from .package import HwpxPackage

_LANG = {
    "HANGUL": "hangul",
    "LATIN": "latin",
    "HANJA": "hanja",
    "JAPANESE": "japanese",
    "OTHER": "other",
    "SYMBOL": "symbol",
    "USER": "user",
}
# Hancom's paraHead attributes (template numbering, A_form.hwpx bullets)
_HEAD_COMMON = {
    "align": "LEFT",
    "useInstWidth": "1",
    "autoIndent": "1",
    "widthAdjust": "0",
    "textOffsetType": "PERCENT",
    "textOffset": "50",
}
_NUMBER_HEAD = _HEAD_COMMON
_BULLET_HEAD = {
    "level": "0",
    **_HEAD_COMMON,
    "useInstWidth": "0",
    "numFormat": "DIGIT",
    "charPrIDRef": "4294967295",
    "checkable": "0",
}
_LANG_ATTRS = ("hangul", "latin", "hanja", "japanese", "other", "symbol", "user")
_UNDERLINE = {u.value: u for u in Underline}
# strikeout shapes that draw a line; Hancom puts shape="3D" on char shapes with no strikeout
# (#45). DOUBLE_WAVE is the OWPML schema's spelling, DOUBLEWAVE Hancom's.
_STRIKE_LINES = frozenset(
    ("SOLID", "DOT", "DASH", "DASH_DOT", "DASH_DOT_DOT", "LONG_DASH", "CIRCLE", "DOUBLE_SLIM",
     "SLIM_THICK", "THICK_SLIM", "SLIM_THICK_SLIM", "WAVE", "DOUBLEWAVE", "DOUBLE_WAVE")
)  # fmt: skip
# OWPML CharShapeType child order.
_CHARPR_ORDER = (
    "fontRef", "ratio", "spacing", "relSz", "offset", "italic", "bold", "underline",
    "strikeout", "outline", "shadow", "emboss", "engrave", "supscript", "subscript",
)  # fmt: skip


def _ns(el: Element) -> str:
    return el.tag[1:].split("}")[0] if el.tag.startswith("{") else ""


def _make(parent: Element, name: str, **attrs) -> Element:
    """A new element in ``parent``'s namespace (not yet attached)."""
    ns = _ns(parent)
    el = etree.Element(f"{{{ns}}}{name}" if ns else name, nsmap=None)
    for k, v in attrs.items():
        el.set(k, v)
    return el


class Header:
    """Typed access to Contents/header.xml, with interning of new charPr / fonts."""

    def __init__(self, root: Element):
        self.root = root
        self.dirty = False
        self.fontfaces: dict[str, Element] = {}
        self.char_properties: Element | None = None
        self.para_properties: Element | None = None
        for el in root.iter():
            name = localname(el.tag)
            if name == "fontface":
                self.fontfaces[_LANG.get(el.get("lang", ""), el.get("lang", "").lower())] = el
            elif name == "charProperties":
                self.char_properties = el
            elif name == "paraProperties":
                self.para_properties = el

    @property
    def char_props(self) -> list[Element]:
        return children(self.char_properties, "charPr") if self.char_properties is not None else []

    def _char_pr(self, idref: str | None) -> Element | None:
        for el in self.char_props:
            if el.get("id") == idref:
                return el
        return None

    def border_fill(self, idref: str | None) -> Element | None:
        fills = next((e for e in self.root.iter() if localname(e.tag) == "borderFills"), None)
        if fills is None:
            return None
        return next((b for b in children(fills, "borderFill") if b.get("id") == idref), None)

    def intern_border_fill(self, template: str) -> str:
        """id (1-based) of an identical borderFill, appending one when none exists."""
        fills = next((e for e in self.root.iter() if localname(e.tag) == "borderFills"), None)
        if fills is None:
            raise UnsupportedFileError("header has no borderFills list")
        items = children(fills, "borderFill")
        new = _xml.fromstring(template.format(hh=_ns(fills)).encode())
        key = _canon(new)
        for b in items:
            if _canon(b) == key:
                return b.get("id")
        new.set("id", str(len(items) + 1))
        (items[-1].addnext(new) if items else fills.append(new))
        fills.set("itemCnt", str(len(items) + 1))
        self.dirty = True
        return new.get("id")

    def find_style(self, *names: str) -> Element | None:
        """The first style whose name or engName is one of ``names``."""
        for el in self.root.iter():
            if localname(el.tag) == "style" and (
                el.get("name") in names or el.get("engName") in names
            ):
                return el
        return None

    def style_elements(self) -> list[Element]:
        lst = self._ref_list_child("styles")
        return children(lst, "style") if lst is not None else []

    def add_style(self, name: str, eng_name: str, base: Element, para: str, char: str) -> Element:
        """Append a ``hh:style`` copied from ``base`` (its own next style; ids stay 0..n-1)."""
        lst = self._ref_list_child("styles")
        new_id = str(len(children(lst, "style")))
        el = copy.deepcopy(base)
        for k, v in (
            ("id", new_id), ("type", "PARA"), ("name", name), ("engName", eng_name),
            ("paraPrIDRef", para), ("charPrIDRef", char), ("nextStyleIDRef", new_id),
        ):  # fmt: skip
            el.set(k, v)
        lst.append(el)
        lst.set("itemCnt", str(len(children(lst, "style"))))
        self.dirty = True
        return el

    def style_char_pr(self, style_id: str | None) -> str | None:
        for el in self.root.iter():
            if localname(el.tag) == "style" and el.get("id") == style_id:
                return el.get("charPrIDRef")
        return None

    def face(self, lang: str, idref: str | None) -> str | None:
        ff = self.fontfaces.get(lang)
        if ff is None or idref is None:
            return None
        for f in children(ff, "font"):
            if f.get("id") == idref:
                return f.get("face")
        return None

    def char_format(self, idref: str | None) -> CharFormat:
        el = self._char_pr(idref)
        if el is None:
            return CharFormat()
        font_ref = child(el, "fontRef")
        underline = child(el, "underline")
        strike = child(el, "strikeout")
        color = color_from_hwpx(el.get("textColor", "#000000")) or "#000000"
        shade = color_from_hwpx(el.get("shadeColor"))
        refs = font_ref if font_ref is not None else {}
        fonts = Fonts(**{lang: self.face(lang, refs.get(lang)) for lang in _LANG_ATTRS})
        return CharFormat(
            font=fonts.hangul,
            size=int(el.get("height", "1000")),
            bold=child(el, "bold") is not None,
            italic=child(el, "italic") is not None,
            underline=_UNDERLINE.get(
                underline.get("type", "NONE") if underline is not None else "NONE",
                Underline.NONE,
            ),
            strike=strike is not None and strike.get("shape", "NONE") in _STRIKE_LINES,
            superscript=child(el, "supscript") is not None,
            subscript=child(el, "subscript") is not None,
            color=color,
            spacing=_lang_value(el, "spacing", 0),
            ratio=_lang_value(el, "ratio", 100),
            relative_size=_lang_value(el, "relSz", 100),
            offset=_lang_value(el, "offset", 0),
            shade_color=shade,
            emphasis=_EMPHASIS.get(el.get("symMark", "NONE"), Emphasis.NONE),
            fonts=fonts,
        )

    @property
    def para_props(self) -> list[Element]:
        return children(self.para_properties, "paraPr") if self.para_properties is not None else []

    def _para_pr(self, idref: str | None) -> Element | None:
        return next((el for el in self.para_props if el.get("id") == idref), None)

    def para_format(self, idref: str | None) -> ParaFormat:
        el = self._para_pr(idref)
        if el is None:
            return ParaFormat()
        align = child(el, "align")
        brk = child(el, "breakSetting")
        margin, spacing = _margin_and_spacing(el)[0]
        kw = {}
        if align is not None:
            kw["align"] = _ALIGNS.get(align.get("horizontal", "JUSTIFY"), Align.JUSTIFY)
        if margin is not None:
            for key, name in _MARGIN_NAMES.items():
                v = child(margin, name)
                if v is not None:
                    kw[key] = _int(v.get("value"))
        if spacing is not None:
            kind = _SPACING_KINDS.get(spacing.get("type", "PERCENT"), "percent")
            kw["line_spacing"] = LineSpacing(kind, _int(spacing.get("value", "160")))
        if brk is not None:
            kw["word_break"] = "word" if brk.get("breakNonLatinWord") == "KEEP_WORD" else "char"
            kw["latin_break"] = _LATIN_BREAKS.get(brk.get("breakLatinWord", ""), "word")
            for key, attr in _BREAK_FLAGS.items():
                kw[key] = brk.get(attr) == "1"
        return ParaFormat(**kw)

    def derive_para_pr(self, base_id: str | None, **changes) -> str:
        """Copy paraPr ``base_id``, apply ParaFormat changes, intern it."""
        changes = check_para_changes(changes)
        base = self._para_pr(base_id)
        if base is None:
            if not self.para_props:
                raise UnsupportedFileError("document has no paraPr list to derive formats from")
            base = self.para_props[0]
        el = copy.deepcopy(base)
        for key, value in changes.items():
            if key == "align":
                align = child(el, "align")
                if align is None:
                    align = _make(el, "align", horizontal="JUSTIFY", vertical="BASELINE")
                    el.insert(0, align)
                align.set("horizontal", value.value)
            elif key in _MARGIN_NAMES:
                _set_margin(el, _MARGIN_NAMES[key], value)
            elif key == "line_spacing":
                _set_line_spacing(el, value)
            else:
                brk = child(el, "breakSetting")
                if brk is None:
                    brk = _make(el, "breakSetting", **_DEFAULT_BREAK)
                    (child(el, "align") if child(el, "align") is not None else el).addnext(brk)
                if key == "word_break":
                    brk.set("breakNonLatinWord", "KEEP_WORD" if value == "word" else "BREAK_WORD")
                elif key == "latin_break":
                    brk.set("breakLatinWord", {v: k for k, v in _LATIN_BREAKS.items()}[value])
                else:
                    brk.set(_BREAK_FLAGS[key], "1" if value else "0")
        return self.intern_para_pr(el)

    def intern_para_pr(self, el: Element) -> str:
        key = _canon(el)
        props = self.para_props
        for p in props:
            if _canon(p) == key:
                return p.get("id")
        el.set("id", str(len(props)))  # Hancom resolves IDRefs by position
        props[-1].addnext(el)
        self.para_properties.set("itemCnt", str(len(props) + 1))
        self.dirty = True
        return el.get("id")

    # -- paragraph heads (bullets, numbering) ------------------------------------

    def _ref_list_child(self, name: str) -> Element | None:
        return next((e for e in self.root.iter() if localname(e.tag) == name), None)

    def heading(self, idref: str | None) -> Heading | None:
        el = self._para_pr(idref)
        h = child(el, "heading") if el is not None else None
        kind = (h.get("type", "NONE") if h is not None else "NONE").lower()
        if kind not in KINDS or kind == "none":
            return None
        return Heading(kind, _int(h.get("idRef", "0")), _int(h.get("level", "0")))

    def derive_heading(self, base_id: str | None, kind: str, head_id: int, level: int) -> str:
        """Copy paraPr ``base_id`` with another ``hh:heading``, intern it."""
        base = self._para_pr(base_id)
        el = copy.deepcopy(base if base is not None else self.para_props[0])
        h = child(el, "heading")
        if h is None:
            h = _make(el, "heading")
            align = child(el, "align")
            (align.addnext(h) if align is not None else el.insert(0, h))
        h.set("type", kind.upper())
        h.set("idRef", str(head_id))
        h.set("level", str(level))
        return self.intern_para_pr(el)

    def _definition(self, list_name: str, item: str, def_id: int) -> Element | None:
        lst = self._ref_list_child(list_name)
        if lst is None:
            return None
        return next((e for e in children(lst, item) if e.get("id") == str(def_id)), None)

    def numbering_def(self, numbering_id: int) -> tuple | None:
        el = self._definition("numberings", "numbering", numbering_id)
        if el is None:
            return None
        heads = sorted(children(el, "paraHead"), key=lambda h: _int(h.get("level", "0")))
        return (
            [h.text or "" for h in heads],
            [from_hwpx_format(h.get("numFormat")) for h in heads],
            [_int(h.get("start", "1")) for h in heads],
        )

    def bullet_char(self, bullet_id: int) -> str | None:
        el = self._definition("bullets", "bullet", bullet_id)
        return (el.get("char") or None) if el is not None else None

    def _head_list(self, name: str) -> Element:
        """``hh:numberings`` / ``hh:bullets``, created in refList order (… tabProperties,
        numberings, bullets, paraProperties …) when missing."""
        lst = self._ref_list_child(name)
        if lst is not None:
            return lst
        props = self.para_properties
        if props is None:
            raise UnsupportedFileError("header has no paraProperties list")
        lst = _make(props, name, itemCnt="0")
        bullets = self._ref_list_child("bullets")
        (bullets if name == "numberings" and bullets is not None else props).addprevious(lst)
        return lst

    def _add_definition(self, name: str, el: Element) -> int:
        lst = self._head_list(name)
        items = list(lst)
        new_id = max((_int(e.get("id", "0")) for e in items), default=0) + 1
        el.set("id", str(new_id))
        for k, v in list(el.attrib.items()):  # keep Hancom's attribute order: id first
            del el.attrib[k]
            el.set(k, v)
        lst.append(el)
        lst.set("itemCnt", str(len(items) + 1))
        self.dirty = True
        return new_id

    def intern_bullet(self, char: str) -> int:
        lst = self._ref_list_child("bullets")
        for b in children(lst, "bullet") if lst is not None else []:
            if b.get("char") == char and b.get("useImage", "0") == "0":
                return _int(b.get("id"))
        props = self.para_properties
        el = _make(props, "bullet", id="0", char=char, useImage="0")
        el.append(_make(props, "paraHead", **_BULLET_HEAD))
        return self._add_definition("bullets", el)

    def add_numbering(self, n: Numbering) -> int:
        props = self.para_properties
        el = _make(props, "numbering", id="0", start=str(n.start))
        for i, (fmt, style) in enumerate(zip(n.formats, n.styles, strict=True)):
            head = _make(
                props,
                "paraHead",
                start=str(n.start if i == 0 else 1),
                level=str(i + 1),
                **_NUMBER_HEAD,
            )
            head.set("numFormat", style.upper())
            head.set("charPrIDRef", "4294967295")
            head.set("checkable", "0")
            head.text = fmt
            el.append(head)
        return self._add_definition("numberings", el)

    # -- interning ------------------------------------------------------------

    def font_id(self, lang: str, name: str) -> str:
        ff = self.fontfaces.get(lang)
        if ff is None:
            raise ValueError(f"header has no fontface for {lang}")
        fonts = children(ff, "font")
        for f in fonts:
            if f.get("face") == name:
                return f.get("id")
        new = _make(ff, "font", id=str(len(fonts)), face=name, type="TTF", isEmbedded="0")
        (fonts[-1].addnext(new) if fonts else ff.append(new))
        ff.set("fontCnt", str(len(fonts) + 1))
        self.dirty = True
        return new.get("id")

    def intern_char_pr(self, el: Element) -> str:
        key = _canon(el)
        props = self.char_props
        for p in props:
            if _canon(p) == key:
                return p.get("id")
        el.set("id", str(len(props)))  # Hancom resolves IDRefs by position
        props[-1].addnext(el)
        self.char_properties.set("itemCnt", str(len(props) + 1))
        self.dirty = True
        return el.get("id")

    def derive_char_pr(self, base_id: str | None, **changes) -> str:
        changes = check_char_changes(changes)
        base = self._char_pr(base_id)
        if base is None:
            if not self.char_props:
                raise UnsupportedFileError("document has no charPr list to derive formats from")
            base = self.char_props[0]
        el = copy.deepcopy(base)
        for key, value in changes.items():
            if key == "font":
                ref = child(el, "fontRef")
                if ref is None:
                    ref = _make(el, "fontRef")
                    el.insert(0, ref)
                for lang in _LANG_ATTRS:
                    if lang in self.fontfaces:
                        ref.set(lang, self.font_id(lang, value))
            elif key == "size":
                el.set("height", str(int(value)))
            elif key == "color":
                el.set("textColor", parse_color(value))
            elif key in ("bold", "italic", "superscript", "subscript"):
                name = {"superscript": "supscript"}.get(key, key)
                _set_flag(el, name, bool(value))
                if value and key in ("superscript", "subscript"):
                    _set_flag(el, "subscript" if key == "superscript" else "supscript", False)
            elif key == "underline":
                u = Underline.coerce(value)
                ul = child(el, "underline")
                if ul is None:
                    ul = _make(el, "underline", type="NONE", shape="SOLID", color="#000000")
                    _insert_ordered(el, ul)
                ul.set("type", u.value)
            elif key == "strike":
                st = child(el, "strikeout")
                if st is None:
                    st = _make(el, "strikeout", shape="NONE", color="#000000")
                    _insert_ordered(el, st)
                st.set("shape", "SOLID" if value else "NONE")
            elif key in _PER_LANG:
                name = _PER_LANG[key]
                item = child(el, name)
                if item is None:
                    item = _make(el, name)
                    _insert_ordered(el, item)
                v = str(check_char_value(key, value))
                for lang in _LANG_ATTRS:
                    item.set(lang, v)
            elif key == "shade_color":
                v = check_char_value(key, value)
                el.set("shadeColor", v if v is not None else "none")
            elif key == "emphasis":
                el.set("symMark", check_char_value(key, value).value)
            elif key == "fonts":
                ref = child(el, "fontRef")
                if ref is None:
                    ref = _make(el, "fontRef")
                    el.insert(0, ref)
                for lang, face in check_char_value(key, value).items():
                    if lang in self.fontfaces:
                        ref.set(lang, self.font_id(lang, face))
            else:
                raise TypeError(f"unknown character format field {key!r}")
        return self.intern_char_pr(el)


_EMPHASIS = {e.value: e for e in Emphasis}
_PER_LANG = {"spacing": "spacing", "ratio": "ratio", "relative_size": "relSz", "offset": "offset"}


def _lang_value(char_pr: Element, name: str, default: int) -> int:
    """The Hangul slot's value of a per-language charPr child (ratio, spacing …)."""
    item = child(char_pr, name)
    return _int(item.get("hangul")) if item is not None and item.get("hangul") else default


def _canon(el: Element) -> tuple:
    """Comparison key for interning: tag, attributes (except ``id``), text and children.

    Namespace declarations do not count (a template parsed on its own declares its
    namespaces itself; the same element in header.xml inherits them from the root), and
    neither does whitespace-only text between elements.
    """
    attrs = tuple(sorted((k, v) for k, v in el.attrib.items() if k != "id"))
    return (el.tag, attrs, *_content_key(el))


def _content_key(el: Element) -> tuple:
    text = el.text if el.text and el.text.strip() else None
    kids = tuple(
        (c.tag, tuple(sorted(c.attrib.items())), *_content_key(c), _tail(c))
        for c in el
        if isinstance(c.tag, str)
    )
    return text, kids


def _tail(el: Element) -> str | None:
    return el.tail if el.tail and el.tail.strip() else None


_ALIGNS = {a.value: a for a in Align}
_MARGIN_NAMES = {
    "indent": "intent",  # sic: OWPML spells it "intent"
    "left": "left",
    "right": "right",
    "space_before": "prev",
    "space_after": "next",
}
_SPACING_KINDS = {v: k for k, v in LINE_SPACING_TYPES.items()}
_LATIN_BREAKS = {"KEEP_WORD": "word", "HYPHENATION": "hyphen", "BREAK_WORD": "char"}
_BREAK_FLAGS = {
    "keep_with_next": "keepWithNext",
    "keep_lines": "keepLines",
    "widow_orphan": "widowOrphan",
    "page_break_before": "pageBreakBefore",
}
_DEFAULT_BREAK = {
    "breakLatinWord": "KEEP_WORD", "breakNonLatinWord": "BREAK_WORD", "widowOrphan": "0",
    "keepWithNext": "0", "keepLines": "0", "pageBreakBefore": "0", "lineWrap": "BREAK",
}  # fmt: skip


def _margin_and_spacing(para_pr: Element) -> list[tuple[Element | None, Element | None]]:
    """(margin, lineSpacing) pairs: the ``hp:case`` branch first (real HWPUNIT values), then
    ``hp:default`` (lengths doubled, as HWP 5 stores them). Without a switch: one pair."""
    for sw in children(para_pr, "switch"):
        branches = [b for b in sw if localname(b.tag) in ("case", "default")]
        if any(child(b, "margin") is not None for b in branches):
            branches.sort(key=lambda b: localname(b.tag) != "case")
            return [(child(b, "margin"), child(b, "lineSpacing")) for b in branches]
    return [(child(para_pr, "margin"), child(para_pr, "lineSpacing"))]


def _scale(branch_index: int, pairs: list) -> int:
    """Lengths in the ``hp:default`` branch are twice the ``hp:case`` ones."""
    return 2 if len(pairs) > 1 and branch_index > 0 else 1


def _set_margin(para_pr: Element, name: str, value: int) -> None:
    pairs = _margin_and_spacing(para_pr)
    for i, (margin, _) in enumerate(pairs):
        if margin is None:
            continue
        v = child(margin, name)
        if v is None:
            v = margin.makeelement(f"{{{_ns_of(margin, 'hc')}}}{name}")
            v.set("value", "0")
            v.set("unit", "HWPUNIT")
            margin.append(v)
        v.set("value", str(value * _scale(i, pairs)))
        v.set("unit", "HWPUNIT")


def _set_line_spacing(para_pr: Element, ls: LineSpacing) -> None:
    pairs = _margin_and_spacing(para_pr)
    for i, (_, spacing) in enumerate(pairs):
        if spacing is None:
            continue
        spacing.set("type", LINE_SPACING_TYPES[ls.kind])
        scale = 1 if ls.kind == "percent" else _scale(i, pairs)
        spacing.set("value", str(ls.value * scale))
        spacing.set("unit", "HWPUNIT")


def _ns_of(el: Element, prefix: str) -> str:
    return el.nsmap.get(prefix) or "http://www.hancom.co.kr/hwpml/2011/core"


def _insert_ordered(parent: Element, el: Element) -> None:
    rank = _CHARPR_ORDER.index(localname(el.tag))
    for i, c in enumerate(parent):
        name = localname(c.tag)
        if name in _CHARPR_ORDER and _CHARPR_ORDER.index(name) > rank:
            parent.insert(i, el)
            return
    parent.append(el)


def _set_flag(el: Element, name: str, on: bool) -> None:
    cur = child(el, name)
    if on and cur is None:
        _insert_ordered(el, _make(el, name))
    elif not on and cur is not None:
        el.remove(cur)


class HwpxStyle(StyleMixin):
    """An ``hh:style`` (paragraphs refer to it by ``styleIDRef``)."""

    def __init__(self, doc: HwpxDocument, el: Element):
        self.doc, self.element = doc, el

    @property
    def id(self) -> int:
        return _int(self.element.get("id"))

    @property
    def name(self) -> str:
        return self.element.get("name", "")

    @property
    def eng_name(self) -> str:
        return self.element.get("engName", "")

    @property
    def kind(self) -> str:
        """``"para"`` (문단 스타일) or ``"char"`` (글자 스타일)."""
        return "char" if self.element.get("type") == "CHAR" else "para"

    def _para_ref(self) -> str:
        return self.element.get("paraPrIDRef", "0")

    def _char_ref(self) -> str:
        return self.element.get("charPrIDRef", "0")

    def _set_refs(self, *, para: str | None = None, char: str | None = None) -> None:
        if para is not None:
            self.element.set("paraPrIDRef", para)
        if char is not None:
            self.element.set("charPrIDRef", char)
        self.doc.header.dirty = True


def _field_command(begin: Element) -> str:
    """A ``hp:fieldBegin``'s ``Command`` parameter (a bookmark has none)."""
    for el in begin.iter():
        if localname(el.tag) == "stringParam" and el.get("name") == "Command":
            return el.text or ""
    return ""


class HwpxField(FieldBase):
    """A click-here field: ``hp:fieldBegin type="CLICK_HERE"`` … ``hp:fieldEnd`` (matched
    by ``beginIDRef``), each inside an ``hp:ctrl`` of a run."""

    def __init__(self, doc: HwpxDocument, begin: Element):
        self.doc, self.begin = doc, begin

    @property
    def name(self) -> str:
        return self.begin.get("name", "")

    @property
    def guide(self) -> str:
        return parse_guide(_field_command(self.begin))

    def _end(self) -> Element | None:
        bid = self.begin.get("id")
        root = self.begin.getroottree().getroot()
        started = False
        for el in root.iter():
            if el is self.begin:
                started = True
            elif started and localname(el.tag) == "fieldEnd" and el.get("beginIDRef") == bid:
                return el
        return None

    def _between(self) -> Iterator[Element]:
        """Elements after the begin mark's ``hp:ctrl``, in document order, up to the end."""
        start, end = self.begin.getparent(), self._end()
        stop = end.getparent() if end is not None else None
        started = False
        for el in self.begin.getroottree().getroot().iter():
            if el is start:
                started = True
                continue
            if not started:
                continue
            if el is stop:
                return
            if start in el.iterancestors():
                continue
            yield el

    @property
    def value(self) -> str:
        """The field's text; "" while it is untouched (``dirty="0"``: its text is then the
        guide Hancom shows in its place, #74)."""
        if self.begin.get("dirty") == "0":
            return ""
        out: list[str] = []
        seen_p = False
        guide = None  # id of an untouched field inside: its text is its guide, no value
        for el in self._between():
            name = localname(el.tag)
            if guide is not None:
                if name == "fieldEnd" and el.get("beginIDRef") == guide:
                    guide = None
                continue
            if name == "fieldBegin" and el.get("type") == "CLICK_HERE" and el.get("dirty") == "0":
                guide = el.get("id")
            elif name == "p":
                if seen_p or out:
                    out.append("\n")
                seen_p = True
            elif name == "t":
                out.append(_t_text(el))
        return "".join(out)

    @value.setter
    def value(self, text: str) -> None:
        if text:
            te.check_text(str(text), "value")
        ctrl, end = self.begin.getparent(), self._end()
        if end is None:
            raise ValueError(f"field {self.name!r} has no end mark")
        para = next(a for a in ctrl.iterancestors() if localname(a.tag) == "p")
        end_para = next(a for a in end.iterancestors() if localname(a.tag) == "p")
        if para is not end_para:
            raise ValueError(f"field {self.name!r} spans paragraphs; only one-paragraph fields "
                             "can be filled")  # fmt: skip
        run = ctrl.getparent()
        between = list(self._between())
        for el in between:
            if localname(el.tag) == "t" and el.getparent() is not None:
                el.getparent().remove(el)
        for el in between:  # the guide's own run (Hancom's guide char shape) goes with it
            if localname(el.tag) == "run" and el is not run and len(el) == 0:
                el.getparent().remove(el)
        if text:
            ctrl.addnext(_make_t(run, str(text)))
        self.begin.set("dirty", "1")  # as Hancom marks a field filled in, or emptied
        HwpxParagraph(self.doc, para)._touched()


class HwpxDocument(
    ListDocumentMixin, StyleDocumentMixin, FormDocumentMixin, FieldDocumentMixin, RenderMixin
):
    format = "hwpx"

    def __init__(self, pkg: HwpxPackage):
        self.pkg = pkg
        self.ids = IdSource(pkg.source)

    @classmethod
    def open(cls, path: str | Path) -> HwpxDocument:
        return cls(HwpxPackage.open(path))

    @cached_property
    def header(self) -> Header:
        name = self.pkg.header_name
        if not self.pkg.exists(name):
            return Header(_xml.fromstring(b"<head/>"))
        return Header(self.pkg.xml(name))

    @cached_property
    def sections(self) -> list[HwpxSection]:
        return [HwpxSection(self, n, self.pkg.xml(n)) for n in self.pkg.section_names]

    @property
    def paragraphs(self) -> list[HwpxParagraph]:
        return [p for s in self.sections for p in s.paragraphs]

    def iter_paragraphs(self, *, nested: bool = True) -> Iterator[HwpxParagraph]:
        for p in self.paragraphs:
            yield p
            if nested:
                yield from p.iter_nested()

    @property
    def tables(self) -> list[HwpxTable]:
        """Tables in the body text (not those inside cells: see ``iter_tables``)."""
        return [t for p in self.paragraphs for t in p.tables]

    @property
    def text(self) -> str:
        return "\n".join(p.text for p in self.iter_paragraphs())

    def _numbering_def(self, numbering_id: int):
        return self.header.numbering_def(numbering_id)

    def _bullet_char(self, bullet_id: int):
        return self.header.bullet_char(bullet_id)

    def _intern_bullet(self, char: str) -> int:
        return self.header.intern_bullet(char)

    def _intern_numbering(self, n: Numbering) -> int:
        lst = self.header._ref_list_child("numberings")
        ids = (
            [_int(e.get("id", "0")) for e in children(lst, "numbering")] if lst is not None else []
        )
        found = self._matching_numbering(n, max(ids, default=0))
        return found if found is not None else self.header.add_numbering(n)

    # -- editing --------------------------------------------------------------

    def iter_tables(self, *, nested: bool = True) -> Iterator[HwpxTable]:
        """Every table in reading order; ``nested``: also those inside cells (and headers,
        footers, text boxes), each right after the paragraph holding it."""
        for p in self.iter_paragraphs(nested=nested):
            yield from p.tables

    def iter_pictures(self, *, nested: bool = True) -> Iterator[HwpxPicture]:
        for p in self.iter_paragraphs(nested=nested):
            yield from p.pictures

    def add_paragraph(self, text: str = "", **fmt) -> HwpxParagraph:
        return self.sections[-1].add_paragraph(text, **fmt)

    def _click_fields(self) -> list[HwpxField]:
        return [
            HwpxField(self, el)
            for s in self.sections
            for el in s.root.iter()
            if localname(el.tag) == "fieldBegin" and el.get("type") == "CLICK_HERE"
        ]

    # -- style hooks (see styles.py) ------------------------------------------------

    def _style_list(self) -> list[HwpxStyle]:
        return [HwpxStyle(self, el) for el in self.header.style_elements()]

    def _create_style(self, name, eng_name, base, para_ref, char_ref) -> HwpxStyle:
        return HwpxStyle(
            self, self.header.add_style(name, eng_name, base.element, para_ref, char_ref)
        )

    def _derive_para(self, base: str, **changes) -> str:
        return self.header.derive_para_pr(base, **changes)

    def _derive_char(self, base: str, **changes) -> str:
        return self.header.derive_char_pr(base, **changes)

    def _para_format_of(self, ref: str) -> ParaFormat:
        return self.header.para_format(ref)

    def _char_format_of(self, ref: str) -> CharFormat:
        return self.header.char_format(ref)

    def add_table(self, rows: int, cols: int, **kw) -> HwpxTable:
        """Append a table (rows × cols, as wide as the column) at the end of the document."""
        return self.sections[-1].add_table(rows, cols, **kw)

    def add_picture(self, image, **kw) -> HwpxPicture:
        """Append a paragraph holding an inline picture (path or bytes of PNG/JPEG/GIF/BMP)."""
        return self.sections[-1].add_picture(image, **kw)

    @property
    def pictures(self) -> list[HwpxPicture]:
        return [x for p in self.iter_paragraphs() for x in p.pictures]

    @property
    def shapes(self) -> list[HwpxShape]:
        """Drawing objects (lines, rectangles, text boxes, groups, pictures, OLE objects,
        charts …) in reading order, those in cells and text boxes included; the members of
        a group are its ``children``."""
        return [x for p in self.iter_paragraphs() for x in p.shapes]

    def iter_shapes(self) -> Iterator[HwpxShape]:
        """Every shape, group members right after their group."""
        for s in self.shapes:
            yield from s.walk()

    @property
    def charts(self) -> list[HwpxShape]:
        """Chart objects (``hp:chart``); ``chart.chart`` reads its data."""
        return [s for s in self.iter_shapes() if s.kind == "chart"]

    def add_textbox(self, text: str = "", **kw) -> HwpxShape:
        """Append a paragraph holding a text box (see ``HwpxParagraph.add_textbox``)."""
        return self.sections[-1].add_textbox(text, **kw)

    def add_rect(self, width: int, height: int, **kw) -> HwpxShape:
        return self.sections[-1].add_rect(width, height, **kw)

    def add_line(self, length: int | None = None, **kw) -> HwpxShape:
        return self.sections[-1].add_line(length, **kw)

    @property
    def headers(self) -> list[HwpxHeaderFooter]:
        """Every header (머리말) in the document, in reading order."""
        return [h for s in self.sections for h in s.headers]

    @property
    def footers(self) -> list[HwpxHeaderFooter]:
        """Every footer (꼬리말) in the document, in reading order."""
        return [f for s in self.sections for f in s.footers]

    def add_header(self, text: str = "", *, page="both") -> HwpxHeaderFooter:
        """Add a header from the first page on (``page``: 'both', 'even' or 'odd')."""
        return self.sections[0].add_header(text, page=page)

    def add_footer(self, text: str = "", *, page="both") -> HwpxHeaderFooter:
        """Add a footer from the first page on (``page``: 'both', 'even' or 'odd')."""
        return self.sections[0].add_footer(text, page=page)

    def _embed(self, data: bytes) -> tuple[str, img.ImageInfo]:
        info = img.probe(data)
        taken = set(self.pkg.manifest) | {
            posixpath.splitext(posixpath.basename(n))[0] for n in self.pkg.names()
        }
        n = 1
        while f"image{n}" in taken:
            n += 1
        ref, href = f"image{n}", f"BinData/image{n}.{info.ext}"
        self.pkg.set_part(href, data, compress=not info.compressed)
        self.pkg.add_manifest_item(ref, href, info.media_type)
        return ref, info

    def _bin_bytes(self, ref: str) -> tuple[str, bytes] | None:
        item = self.pkg.manifest.get(ref)
        if item is None or not self.pkg.exists(item.href):
            return None
        return posixpath.splitext(item.href)[1].lstrip("."), self.pkg.read(item.href)

    def replace(self, old: str, new: str) -> int:
        te.check_text(new, "new")
        if not old:
            raise ValueError("old must not be empty")
        return sum(p.replace(old, new) for p in list(self.iter_paragraphs()))

    def _header_footer_elements(self) -> Iterator[Element]:
        for s in self.sections:
            for el in s.root.iter():
                if localname(el.tag) in ("header", "footer"):
                    yield el

    def _section_of(self, el: Element) -> HwpxSection | None:
        root = el.getroottree().getroot()
        return next((s for s in self.sections if s.root is root), None)

    # -- saving ---------------------------------------------------------------

    def validate(self) -> list[str]:
        from .validate import check_document

        return check_document(self)

    def to_bytes(self, *, validate: bool = True) -> bytes:
        """The package. After body edits the text preview (``Preview/PrvText.txt``) is
        rebuilt and the preview image, which would show the old content, is dropped (Hancom
        itself saves most files without one)."""
        if "sections" in self.__dict__:
            changed = False
            for s in self.sections:
                if s.dirty:
                    self.pkg.set_part(s.part, _xml.tostring(s.root))
                    s.dirty = False
                    changed = True
            if changed:
                self._refresh_preview()
        if "header" in self.__dict__ and self.header.dirty:
            self.pkg.set_part(self.pkg.header_name, _xml.tostring(self.header.root))
            self.header.dirty = False
        if validate:
            problems = self.validate()
            if problems:
                from ..errors import ValidationError

                raise ValidationError(problems)
        return self.pkg.to_bytes()

    def save(self, path: str | Path, *, validate: bool = True) -> None:
        """Write this HWPX document to ``path``, which must end in ``.hwpx`` (any case).

        A ``.hwp`` name, or any other (``.txt``, ``.pdf``, none), raises :class:`ValueError`
        instead of leaving a ZIP under a name that claims another format. ``to_bytes`` gives
        the bytes for other targets."""
        if Path(path).suffix.lower() == ".hwp":  # a ZIP named .hwp (#68)
            raise ValueError("save writes HWPX: converting HWPX to HWP 5 is not supported yet")
        target_suffix(path, (".hwpx",), "save")  # .txt, .pdf, no extension (#95)
        Path(path).write_bytes(self.to_bytes(validate=validate))

    #: What a conversion from HWP 5 could not carry over (see ``Hwp5Document.to_hwpx``).
    conversion_warnings: list[str] = []  # noqa: RUF012 (replaced per instance, never mutated)

    def save_as(self, path: str | Path, *, validate: bool = True) -> list[str]:
        """Save as ``.hwpx`` (any case). Converting HWPX to HWP 5 is not supported yet
        (:class:`~pyhangeul.UnsupportedFileError` for ``.hwp``); any other name raises
        :class:`ValueError`."""
        if Path(path).suffix.lower() == ".hwp":
            from ..errors import UnsupportedFileError

            raise UnsupportedFileError("converting HWPX to HWP 5 is not supported yet")
        target_suffix(path, (".hwpx",), "save_as")
        self.save(path, validate=validate)
        return []

    @property
    def preview_text(self) -> str:
        """The text preview as Hancom writes it (cells as ``<…>``, CRLF lines, ≤ 1022 chars)."""
        from .preview import preview_text

        return preview_text([s.root for s in self.sections])

    def _refresh_preview(self) -> None:
        from .package import PREVIEW_IMAGE, PREVIEW_TEXT

        self.pkg.set_part(PREVIEW_TEXT, self.preview_text.encode("utf-8"))
        if self.pkg.exists(PREVIEW_IMAGE):
            self.pkg.delete_part(PREVIEW_IMAGE)


class HwpxSection(PageSetupMixin):
    def __init__(self, doc: HwpxDocument, part: str, root: Element):
        self.doc, self.part, self.root = doc, part, root
        self.dirty = False

    @property
    def paragraphs(self) -> list[HwpxParagraph]:
        return [HwpxParagraph(self.doc, p) for p in children(self.root, "p")]

    def add_paragraph(self, text: str = "", **fmt) -> HwpxParagraph:
        return self.paragraphs[-1].insert_paragraph_after(text, **fmt)

    def add_table(self, rows: int, cols: int, **kw) -> HwpxTable:
        return self.paragraphs[-1].insert_table_after(rows, cols, **kw)

    def add_picture(self, image, **kw) -> HwpxPicture:
        return self.paragraphs[-1].insert_paragraph_after().add_picture(image, **kw)

    def add_textbox(self, text: str = "", **kw) -> HwpxShape:
        te.check_text(text)
        return self.paragraphs[-1].insert_paragraph_after().add_textbox(text, **kw)

    def add_rect(self, width: int, height: int, **kw) -> HwpxShape:
        return self.paragraphs[-1].insert_paragraph_after().add_rect(width, height, **kw)

    def add_line(self, length: int | None = None, **kw) -> HwpxShape:
        return self.paragraphs[-1].insert_paragraph_after().add_line(length, **kw)

    @property
    def headers(self) -> list[HwpxHeaderFooter]:
        return [x for x in self._headers_footers() if not x.is_footer]

    @property
    def footers(self) -> list[HwpxHeaderFooter]:
        return [x for x in self._headers_footers() if x.is_footer]

    def _headers_footers(self) -> list[HwpxHeaderFooter]:
        out = []
        for p in self.paragraphs:
            for q in (p, *p.iter_nested()):
                out += q.headers_footers
        return out

    def add_header(self, text: str = "", *, page="both") -> HwpxHeaderFooter:
        """Add a header to the section's first paragraph (it applies from the section start)."""
        return self.paragraphs[0].add_header_footer(text, footer=False, page=page)

    def add_footer(self, text: str = "", *, page="both") -> HwpxHeaderFooter:
        return self.paragraphs[0].add_header_footer(text, footer=True, page=page)

    def _page_pr(self) -> Element | None:
        return next((e for e in self.root.iter() if localname(e.tag) == "pagePr"), None)

    def _sec_pr(self) -> Element | None:
        return next((e for e in self.root.iter() if localname(e.tag) == "secPr"), None)

    @property
    def _outline_id(self) -> int:
        """numbering id the section's outline heads (개요 번호) count with."""
        sec = self._sec_pr()
        return _int(sec.get("outlineShapeIDRef", "0")) if sec is not None else 0

    @property
    def text_width(self) -> int:
        """Body width of the section's page (paper width minus left/right margins)."""
        el = self._page_pr()
        if el is None:
            return 42520
        m = child(el, "margin")
        w = int(el.get("width", "59528"))
        if el.get("landscape") == "NARROWLY":
            w = int(el.get("height", "84188"))
        if m is not None:
            w -= int(m.get("left", "0")) + int(m.get("right", "0"))
            w -= int(m.get("gutter", "0"))
        return w

    def _page(self) -> tuple[PageSize, bool, PageMargins]:
        el = self._page_pr()
        if el is None:
            return A4, False, PageMargins()
        m = child(el, "margin")
        get = (lambda k, d: _int(m.get(k, d))) if m is not None else (lambda k, d: int(d))
        margins = PageMargins(*(get(k, str(getattr(PageMargins(), k))) for k in _PAGE_MARGIN_KEYS))
        size = PageSize(_int(el.get("width", "59528")), _int(el.get("height", "84188")))
        return size, el.get("landscape") == "NARROWLY", margins

    def _set_page(self, size: PageSize, landscape: bool, m: PageMargins) -> None:
        check_page(size, landscape, m)
        el = self._page_pr()
        if el is None:
            raise ValueError("this section has no page definition (hp:pagePr)")
        old_width = self.text_width
        # hp:pagePr@landscape: WIDELY is upright, NARROWLY turned (corpus: the stored
        # size stays portrait in both formats)
        el.set("landscape", "NARROWLY" if landscape else "WIDELY")
        el.set("width", str(size.width))
        el.set("height", str(size.height))
        mel = child(el, "margin")
        if mel is None:
            mel = _make(el, "margin")
            el.append(mel)
        for k in _PAGE_MARGIN_KEYS:
            mel.set(k, str(getattr(m, k) & 0xFFFFFFFF))  # Hancom: negative as unsigned
        width, delta = self.text_width, self.text_width - old_width
        for hf in self.paragraphs[0].headers_footers:
            sub = child(hf.element, "subList")
            if sub is not None:
                sub.set("textWidth", str(width))
                sub.set("textHeight", str(max(m.footer if hf.is_footer else m.header, 0)))
            _widen_linesegs(hf.element, delta)
        if delta and self._columns() == 1:
            for p in children(self.root, "p"):
                _widen_linesegs(p, delta, nested=False)
        self.dirty = True

    def _columns(self) -> int:
        col = next((e for e in self.root.iter() if localname(e.tag) == "colPr"), None)
        return _int(col.get("colCount", "1")) or 1 if col is not None else 1

    # -- page numbers ----------------------------------------------------------

    def _page_num_el(self) -> Element | None:
        return next((e for e in self.root.iter() if localname(e.tag) == "pageNum"), None)

    @property
    def page_number(self) -> PageNumber | None:
        """쪽 번호 매기기 of this section (``hp:ctrl/hp:pageNum``), None when there is none."""
        el = self._page_num_el()
        if el is None:
            return None
        pos = el.get("pos", "BOTTOM_CENTER").lower().replace("_", "-")
        return PageNumber(
            pos if pos in PAGE_NUMBER_POSITIONS else "none",
            from_hwpx_format(el.get("formatType")),
            el.get("sideChar", ""),
        )

    @page_number.setter
    def page_number(self, value: PageNumber | None) -> None:
        el = self._page_num_el()
        if value is None:
            if el is not None:
                ctrl = el.getparent()
                ctrl.remove(el)
                if not len(ctrl):
                    ctrl.getparent().remove(ctrl)
                self.dirty = True
            return
        if not isinstance(value, PageNumber):
            raise TypeError(f"page_number must be PageNumber or None, not {value!r}")
        if el is None:
            first = self.paragraphs[0]
            ctrl = _make(first.element, "ctrl")
            el = _make(first.element, "pageNum")
            ctrl.append(el)
            # Hancom: right after the section/column definitions, before headers/footers
            defs = [
                e
                for r in children(first.element, "run")
                for e in r
                if localname(e.tag) == "secPr"
                or (localname(e.tag) == "ctrl" and child(e, "colPr") is not None)
            ]
            if defs:
                defs[-1].addnext(ctrl)
            else:
                runs = children(first.element, "run")
                (runs[0] if runs else first._new_run(first._base_char_pr())).insert(0, ctrl)
        el.set("pos", hwpx_position(value.pos))
        el.set("formatType", value.format.upper())
        el.set("sideChar", value.side_char)
        self.dirty = True

    @property
    def start_page(self) -> int:
        """Page number the section starts with; 0 continues from the previous section."""
        sec = self._sec_pr()
        num = child(sec, "startNum") if sec is not None else None
        return _int(num.get("page", "0")) if num is not None else 0

    @start_page.setter
    def start_page(self, value: int) -> None:
        sec = self._sec_pr()
        if sec is None:
            raise ValueError("this section has no section definition")
        if not 0 <= int(value) < 0x10000:
            raise ValueError(f"start_page must be 0 … 65535, not {value!r}")
        num = child(sec, "startNum")
        if num is None:
            num = _make(sec, "startNum", pageStartsOn="BOTH", pic="0", tbl="0", equation="0")
            sec.insert(1, num)
        num.set("page", str(int(value)))
        self.dirty = True

    def _margin(self, footer: bool) -> int:
        el = self._page_pr()
        m = child(el, "margin") if el is not None else None
        return int(m.get("footer" if footer else "header", "4252")) if m is not None else 4252


def _make_t(run: Element, text: str) -> Element:
    """<hp:t> with mixed content: tabs and line breaks become child elements."""
    t = _make(run, "t")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    last: Element | None = None
    buf: list[str] = []

    def flush() -> None:
        s = "".join(buf)
        buf.clear()
        if not s:
            return
        if last is None:
            t.text = (t.text or "") + s
        else:
            last.tail = (last.tail or "") + s

    for ch in text:
        if ch in "\t\n":
            flush()
            el = (
                _make(run, "tab", width="4000", leader="0", type="1")
                if ch == "\t"
                else _make(run, "lineBreak")
            )
            t.append(el)
            last = el
        elif ord(ch) >= 32:
            buf.append(ch)
    flush()
    return t


class HwpxRun:
    def __init__(self, para: HwpxParagraph, el: Element):
        self.paragraph, self.element = para, el

    @property
    def char_pr_id(self) -> str | None:
        return self.element.get("charPrIDRef")

    @property
    def text(self) -> str:
        return "".join(_t_text(t) for t in children(self.element, "t"))

    @text.setter
    def text(self, value: str) -> None:
        te.check_text(value)
        # the new text goes where the old text began, on its side of a field mark in the
        # run (a hyperlink's fieldBegin after "앞 "), as in HWP 5 (#92)
        ts = children(self.element, "t")
        at = self.element.index(ts[0]) if ts else len(self.element)
        for t in ts:
            self.element.remove(t)
        if value:
            self.element.insert(at, _make_t(self.element, value))
        self.paragraph._touched()

    @property
    def char_format(self) -> CharFormat:
        return self.paragraph.doc.header.char_format(self.char_pr_id)

    def set_format(self, **changes) -> None:
        new = self.paragraph.doc.header.derive_char_pr(self.char_pr_id, **changes)
        self.element.set("charPrIDRef", new)
        self.paragraph._touched()

    def __repr__(self) -> str:
        return f"<Run {self.text!r} charPr={self.char_pr_id}>"


def _add_run_props(cls):
    for name in CHAR_FORMAT_FIELDS:

        def getter(self, _n=name):
            return getattr(self.char_format, _n)

        def setter(self, value, _n=name):
            self.set_format(**{_n: value})

        setattr(cls, name, property(getter, setter))
    return cls


_add_run_props(HwpxRun)


class HwpxParagraph(te.TextEditMixin, ListParagraphMixin, StyleParagraphMixin):
    def __init__(self, doc: HwpxDocument, el: Element):
        self.doc, self.element = doc, el

    def __eq__(self, other) -> bool:
        return isinstance(other, HwpxParagraph) and other.element is self.element

    def __hash__(self) -> int:
        return hash(self.element)

    @property
    def runs(self) -> list[HwpxRun]:
        """The runs, without a trailing empty run (it only carries the paragraph break's
        character shape, like the hidden last char-shape run of HWP 5)."""
        runs = children(self.element, "run")
        if self._break_run() is not None:
            runs = runs[:-1]
        return [HwpxRun(self, r) for r in runs]

    @property
    def is_blank(self) -> bool:
        """No text and no controls (tables, pictures, fields, section definitions …): an
        empty line, such as a form's placeholder paragraph."""
        plain = ("run", "t", "linesegarray", "lineseg")
        if any(localname(e.tag) not in plain for e in self.element.iterdescendants()):
            return False
        return not self.text

    def _break_run(self) -> Element | None:
        """A trailing empty ``hp:run`` after other runs: Hancom writes one when the
        paragraph break's character shape differs from the last text's (761 corpus
        paragraphs)."""
        runs = children(self.element, "run")
        return runs[-1] if len(runs) > 1 and len(runs[-1]) == 0 else None

    def _break_char_pr(self) -> str:
        """Character shape of the paragraph break: the last run's (HWP 5: the shape on the
        paragraph break character)."""
        runs = children(self.element, "run")
        return runs[-1].get("charPrIDRef", "0") if runs else "0"

    @property
    def para_pr_id(self) -> str | None:
        return self.element.get("paraPrIDRef")

    @property
    def para_format(self) -> ParaFormat:
        return self.doc.header.para_format(self.para_pr_id)

    def set_para_format(self, **changes) -> None:
        """Change paragraph formatting, e.g. ``p.set_para_format(align="center")``."""
        changes = check_para_changes(changes, para_room(self.doc))
        if not changes:
            return
        self._replace_para_ref(self.doc.header.derive_para_pr(self.para_pr_id, **changes))

    # -- style hooks (see styles.py) ------------------------------------------------

    @property
    def _style_ref(self) -> int:
        return _int(self.element.get("styleIDRef"))

    @property
    def _para_ref(self) -> str:
        return self.element.get("paraPrIDRef", "0")

    def _replace_para_ref(self, new: str) -> None:
        self.element.set("paraPrIDRef", new)
        self._touched()

    def _replace_char_refs(self, mapping: dict[str, str]) -> None:
        changed = False
        for run in children(self.element, "run"):
            new = mapping.get(run.get("charPrIDRef"))
            if new is not None:
                run.set("charPrIDRef", new)
                changed = True
        if changed:
            self._touched()

    def _apply_style(self, style: HwpxStyle) -> None:
        self.element.set("styleIDRef", str(style.id))
        self.element.set("paraPrIDRef", style._para_ref())
        for run in children(self.element, "run"):
            run.set("charPrIDRef", style._char_ref())
        self._touched()

    @property
    def _list_key(self) -> Element:
        return self.element

    def _heading(self) -> Heading | None:
        return self.doc.header.heading(self.para_pr_id)

    def _set_heading(self, kind: str, head_id: int, level: int) -> None:
        new = self.doc.header.derive_heading(self.para_pr_id, kind, head_id, level)
        self.element.set("paraPrIDRef", new)
        self._touched()

    @property
    def text(self) -> str:
        return "".join(r.text for r in self.runs)

    @text.setter
    def text(self, value: str) -> None:
        """Replace the text. Objects in the runs (section definition, tables, pictures,
        controls …) are kept; the text goes into the first run that held text. A field
        that starts and ends in the paragraph (a hyperlink, a click-here field, a formula …)
        goes with the text it held, as when the paragraph's text is overtyped in Hancom;
        memos and the marks of fields reaching into other paragraphs are kept, and the text
        goes after them, as in HWP 5 (#92)."""
        te.check_text(value)
        marks = self._drop_fields()
        runs = children(self.element, "run")
        if not runs:
            runs = [self._new_run(self._base_char_pr())]
        target = next((r for r in runs if child(r, "t") is not None), runs[-1])
        if marks and runs.index(marks[-1]) >= runs.index(target):
            target = marks[-1]
        for r in runs:
            for t in children(r, "t"):
                r.remove(t)
            if r is not target and len(r) == 0 and len(runs) > 1:
                self.element.remove(r)
        if value:
            target.append(_make_t(target, value))
        self._touched()

    def _drop_fields(self) -> list[Element]:
        """Remove the marks of the fields that start and end in this paragraph (memos
        kept), and a ``hp:ctrl`` left empty; the runs that still hold a field mark."""
        begins, pairs = {}, []
        for run in children(self.element, "run"):
            for c in children(run, "ctrl"):
                for m in c:
                    name = localname(m.tag)
                    if name == "fieldBegin":
                        begins[m.get("id")] = m
                    elif name == "fieldEnd" and m.get("beginIDRef") in begins:
                        begin = begins.pop(m.get("beginIDRef"))
                        if begin.get("type") != "MEMO":
                            pairs += [begin, m]
        for m in pairs:
            ctrl = m.getparent()
            ctrl.remove(m)
            if len(ctrl) == 0:
                ctrl.getparent().remove(ctrl)
        return [
            run
            for run in children(self.element, "run")
            if any(
                localname(m.tag) in ("fieldBegin", "fieldEnd")
                for c in children(run, "ctrl")
                for m in c
            )
        ]

    def add_run(self, text: str, **fmt) -> HwpxRun:
        """Append a run. Like HWP 5, it starts from the paragraph break's character shape,
        not from the shape of the run before it; the break keeps that shape."""
        te.check_text(text)
        fmt = check_char_changes(fmt)
        base = self._break_char_pr()
        cs = self.doc.header.derive_char_pr(base, **fmt) if fmt else base
        had_break_run = self._break_run() is not None
        run = self._new_run(cs)
        if text:
            run.append(_make_t(run, text))
        if cs != base and not had_break_run:
            self._new_run(base)
        self._touched()
        return HwpxRun(self, run)

    @property
    def mark_format(self) -> CharFormat:
        """The character format of the paragraph mark (Hancom keeps it on the last run):
        what an empty paragraph shows, and the least a line of it is sized for."""
        runs = children(self.element, "run")
        ref = runs[-1].get("charPrIDRef", "0") if runs else "0"
        return self.doc.header.char_format(ref)

    def _base_char_pr(self) -> str:
        runs = children(self.element, "run")
        with_text = next((r for r in runs if child(r, "t") is not None), None)
        src = with_text if with_text is not None else (runs[-1] if runs else None)
        return src.get("charPrIDRef", "0") if src is not None else "0"

    def _new_run(self, char_pr: str) -> Element:
        """A run at the end of the paragraph (before a trailing break run)."""
        run = _make(self.element, "run", charPrIDRef=char_pr)
        runs = children(self.element, "run")
        brk = self._break_run()
        if brk is not None:
            brk.addprevious(run)
        elif runs:
            runs[-1].addnext(run)
        else:
            self.element.insert(0, run)
        return run

    def _objects(self) -> Iterator[Element]:
        for r in children(self.element, "run"):
            for item in r:
                if localname(item.tag) not in ("t", ""):
                    yield item

    @property
    def tables(self) -> list[HwpxTable]:
        return [HwpxTable(self.doc, o) for o in self._objects() if localname(o.tag) == "tbl"]

    def iter_nested(self) -> Iterator[HwpxParagraph]:
        for o in self._objects():
            yield from _nested_paragraphs(self.doc, o)

    # -- text pieces (see _textedit.py) ------------------------------------------------

    def _pieces(self):
        pieces = []
        for run in children(self.element, "run"):
            for node in run:
                if localname(node.tag) != "t":
                    pieces.append(te.Hard(node))
                    continue
                pieces.append(te.Text(node.text or "", (node, "text")))
                for c in node:
                    name = localname(c.tag)
                    if name in ("tab", "lineBreak"):
                        pieces.append(te.Soft("\t" if name == "tab" else "\n", c))
                    else:
                        pieces.append(te.Hard(c))
                    pieces.append(te.Text(c.tail or "", (c, "tail")))
        return None, pieces

    def _write_pieces(self, _state, pieces) -> None:
        touched = []
        for p in pieces:
            if isinstance(p, te.Text):
                node, attr = p.ref
                if (getattr(node, attr) or "") != p.text:
                    setattr(node, attr, p.text or None)
                    t = node if attr == "text" else node.getparent()
                    if t not in touched:
                        touched.append(t)
        for p in reversed(pieces):
            if isinstance(p, te.Soft) and p.deleted:
                el, prev, parent = p.ref, p.ref.getprevious(), p.ref.getparent()
                tail = el.tail or ""
                if prev is not None:
                    prev.tail = (prev.tail or "") + tail or None
                else:
                    parent.text = (parent.text or "") + tail or None
                parent.remove(el)
                if parent not in touched:
                    touched.append(parent)
        for t in touched:  # tabs/line breaks in new text become elements
            raw = (t.text or "") + "".join(c.tail or "" for c in t)
            if t.getparent() is not None and ("\t" in raw or "\n" in raw):
                run = t.getparent()
                run.replace(t, _make_t(run, _t_text(t)))
        if touched:
            self._touched()

    # -- structure ------------------------------------------------------------

    def insert_paragraph_after(self, text: str = "", **fmt) -> HwpxParagraph:
        """A new paragraph after this one, in its style. ``fmt`` may mix character format
        (``bold=True``) and paragraph format (``align="center"``) keywords;
        ``page_break=True`` starts it on a new page; ``bullet="-"`` / ``numbering=0`` (a level or
        a ``Numbering``) give it a head, ``bullet=None`` drops the one it would inherit.
        Bad text or format values raise before anything changes, as in HWP 5
        (``Hwp5Paragraph.insert_paragraph_after``)."""
        return self._new_paragraph(text, fmt, before=False)

    def insert_paragraph_before(self, text: str = "", **fmt) -> HwpxParagraph:
        """A new paragraph before this one, in its style (see ``insert_paragraph_after``).
        A hard page break before this paragraph moves to the new one. Before a section's
        first paragraph, the new one becomes the first: it takes ``hp:secPr``, ``colPr`` and
        the page number and header/footer controls that lead this one (as Enter at the start
        of a section in Hancom); tables and text stay here."""
        return self._new_paragraph(text, fmt, before=True)

    def _new_paragraph(self, text: str, fmt: dict, *, before: bool) -> HwpxParagraph:
        te.check_text(text)
        takes_definition = before and any(
            localname(e.tag) == "secPr" for r in children(self.element, "run") for e in r
        )
        page_break = fmt.pop("page_break", False)
        style = fmt.pop("style", None)
        if style is not None:
            style = self.doc.styles[style]
            if style.kind != "para":
                raise ValueError(f"{style.name!r} is a character style")
        fmt, bullet, numbering, has_list = split_list_keywords(fmt)
        fmt, para_fmt = split_format(fmt)
        fmt = check_char_changes(fmt)  # before the paragraph goes in
        para_fmt = check_para_changes(para_fmt, para_room(self.doc))
        el = _make(self.element, "p", id="0")  # Hancom's attribute order: id first
        for k in ("paraPrIDRef", "styleIDRef"):
            if self.element.get(k) is not None:
                el.set(k, self.element.get(k))
        if style is not None:
            el.set("paraPrIDRef", style._para_ref())
            el.set("styleIDRef", str(style.id))
        for k in ("pageBreak", "columnBreak", "merged"):
            el.set(k, "0")
        if before:
            self.element.addprevious(el)
            if self.page_break:
                self.page_break = False
                page_break = True
        else:
            self.element.addnext(el)
        p = HwpxParagraph(self.doc, el)
        # New text uses the style's character shape (as in the HWP 5 backend).
        base = self.doc.header.style_char_pr(el.get("styleIDRef")) or self._base_char_pr()
        cs = self.doc.header.derive_char_pr(base, **fmt) if fmt else base
        run = p._new_run(cs)
        if text:
            run.append(_make_t(run, text))
            if cs != base:  # the paragraph break keeps the base shape (as in HWP 5)
                p._new_run(base)
        p.set_para_format(**para_fmt)
        if has_list:
            p._apply_list(bullet, numbering)
        if page_break:
            p.page_break = True
        if takes_definition:
            self._give_definition(el)
            self._touched()
        p._touched()
        return p

    def _give_definition(self, el: Element) -> None:
        """Move the leading section/column definitions and page controls of this (first)
        paragraph into a run at the start of ``el``, the new first paragraph."""
        moved, ref = [], None
        for run in children(self.element, "run"):
            items = list(run)
            k = 0
            while k < len(items) and _is_definition(items[k]):
                k += 1
            if k:
                ref = ref or run.get("charPrIDRef")
                moved += items[:k]
                for item in items[:k]:
                    run.remove(item)
                if not len(run) and len(children(self.element, "run")) > 1:
                    self.element.remove(run)
            if k < len(items):
                break
        if not moved:
            return
        head = _make(el, "run", charPrIDRef=ref or self._base_char_pr())
        head.extend(moved)
        first = next(iter(children(el, "run")), None)
        if first is not None:
            first.addprevious(head)
        else:
            el.insert(0, head)

    @property
    def page_break(self) -> bool:
        """A hard page break before this paragraph (쪽 나누기, Ctrl+Enter)."""
        return self.element.get("pageBreak") == "1"

    @page_break.setter
    def page_break(self, value: bool) -> None:
        self.element.set("pageBreak", "1" if value else "0")
        self._touched()

    def insert_table_after(
        self,
        rows: int,
        cols: int,
        *,
        width: int | None = None,
        row_height: int | None = None,
        col_widths: list[int] | None = None,
        row_heights: list[int] | None = None,
        borders=None,
        placement: Placement | None = None,
    ) -> HwpxTable:
        """Insert a new paragraph holding a rows × cols table after this one (see HWP 5)."""
        widths, heights = table_layout(
            rows, cols, self.available_width - 2 * hwpx_table.OUT_MARGIN,
            width, row_height, col_widths, row_heights,
        )  # fmt: skip
        header = self.doc.header
        bf = header.intern_border_fill(hwpx_table.SOLID_BORDER_FILL)
        style0 = next((e for e in header.style_elements() if e.get("id") == "0"), None)
        anchor = self.insert_paragraph_after()
        if anchor._heading() is not None:
            anchor._set_heading("none", 0, 0)  # no bullet/number of the paragraph before
        run = children(anchor.element, "run")[0]
        rh = heights[0]
        el = hwpx_table.build_table(
            _ns(anchor.element),
            rows=rows,
            cols=cols,
            widths=widths,
            row_height=rh,
            border_fill=bf,
            # cell paragraphs are 바탕글 (style 0) in its shape, whatever the outer
            # paragraph's style, alignment, margins or spacing (#39, #70)
            para_pr=style0.get("paraPrIDRef", "0") if style0 is not None else "0",
            style="0",
            char_pr=header.style_char_pr("0") or "0",
            inst=self.doc.ids.next(),
        )
        for t in children(run, "t"):
            run.remove(t)
        run.append(el)
        run.append(_make(run, "t"))  # Hancom writes <hp:tbl>…</hp:tbl><hp:t/>
        if children(anchor.element.getparent(), "p")[-1] is anchor.element:
            anchor.insert_paragraph_after()
        anchor._touched()
        table = HwpxTable(self.doc, el)
        if len(set(heights)) > 1:
            table.row_heights = heights
        if borders is not None:
            for c in table.cells:
                c.borders = borders
        if placement is not None:
            table.placement = placement
        return table

    @property
    def pictures(self) -> list[HwpxPicture]:
        return [HwpxPicture(self.doc, o) for o in self._objects() if localname(o.tag) == "pic"]

    @property
    def available_width(self) -> int:
        """Width a line of this paragraph can use: the inner width of the table cell or
        text box it is in, otherwise the section's body width, less the paragraph's left
        and right margins (Hancom sizes a new table to it)."""
        holder = next(
            (a for a in self.element.iterancestors() if localname(a.tag) in ("tc", "drawText")),
            None,
        )
        if holder is not None and localname(holder.tag) == "tc":
            room = cell_inner_width(holder)
        elif holder is not None:
            m = hwpx_shape.text_margins(holder.getparent())
            room = hwpx_shape.size(holder.getparent())[0] - m[0] - m[1]
        else:
            sec = self.doc._section_of(self.element)
            room = sec.text_width if sec else 42520
        f = self.para_format
        return max(room - max(f.left, 0) - max(f.right, 0), 0)

    def add_picture(
        self,
        image: bytes | str | Path,
        *,
        width: int | None = None,
        height: int | None = None,
        placement: Placement | None = None,
    ) -> HwpxPicture:
        """Append a picture at the end of this paragraph (see the HWP 5 version)."""
        ref, info = self.doc._embed(img.load(image))
        w, h = img.fit_size(info, width, height, self.available_width)
        run = self._new_run(self._base_char_pr())
        el = hwpx_picture.build_pic(
            _ns(self.element),
            bin_ref=ref,
            width=w,
            height=h,
            dim=info.size,
            inst=self.doc.ids.next(),
            pic_id=self.doc.ids.next(),
        )
        run.append(el)
        run.append(_make(run, "t"))  # Hancom writes <hp:pic>…</hp:pic><hp:t/>
        self._touched()
        picture = HwpxPicture(self.doc, el)
        if placement is not None:
            picture.placement = placement
        return picture

    @property
    def shapes(self) -> list[HwpxShape]:
        """Drawing objects anchored in this paragraph (pictures included)."""
        out = []
        for o in self._objects():
            if localname(o.tag) == "switch":  # a chart: hp:case holds hp:chart, hp:default an OLE
                branch = child(o, "case")
                branch = branch if branch is not None else child(o, "default")
                o = next((c for c in branch if localname(c.tag) in HWPX_KINDS), None)
                if o is None:
                    continue
            if localname(o.tag) in HWPX_KINDS:
                out.append(HwpxShape(self.doc, o))
        return out

    @property
    def objects(self) -> list:
        """Tables, pictures and other drawing objects anchored in this paragraph, in text
        order (a picture comes as a picture, not as a shape)."""
        shapes = {s.element: s for s in self.shapes}
        out, offsets = [], None
        for o in self._objects():
            name = localname(o.tag)
            if name == "tbl":
                out.append(HwpxTable(self.doc, o))
            elif name == "pic":
                out.append(HwpxPicture(self.doc, o))
            elif name == "equation":
                if offsets is None:
                    offsets = self._item_offsets()
                out.append(HwpxEquation(self.doc, o, offsets.get(o)))
            elif name == "switch":
                out += [s for e in o.iter() if (s := shapes.get(e)) is not None]
            elif o in shapes:
                out.append(shapes[o])
        return out

    def _item_offsets(self) -> dict:
        """Where each run item sits in ``text``, by element. Keyed by the element itself,
        not its ``id``: that keeps lxml's proxy alive (a freed proxy's id is reused, #60)."""
        out, pos = {}, 0
        for run in children(self.element, "run"):
            for e in run:
                out[e] = pos
                if localname(e.tag) == "t":
                    pos += len(_t_text(e))
        return out

    def _append_shape(self, el: Element) -> HwpxShape:
        run = self._new_run(self._base_char_pr())
        run.append(el)
        run.append(_make(run, "t"))  # as after pictures
        self._touched()
        return HwpxShape(self.doc, el)

    def add_textbox(
        self,
        text: str = "",
        *,
        width: int | None = None,
        height: int | None = None,
        border: Border | None = DEFAULT_OUTLINE,
        fill: str | None = None,
        margin: int = DEFAULT_TEXT_MARGIN,
        vertical_align: str = "center",
        placement: Placement | None = None,
    ) -> HwpxShape:
        """Append a text box (see the HWP 5 version)."""
        te.check_text(text)
        if vertical_align not in hwpx_shape.VALIGNS:
            raise ValueError(f"vertical_align must be one of {tuple(hwpx_shape.VALIGNS)}")
        header = self.doc.header
        style = next((e for e in header.style_elements() if e.get("id") == "0"), None)
        para = _make(self.element, "p", id="0")
        para.set("paraPrIDRef", style.get("paraPrIDRef", "0") if style is not None else "0")
        para.set("styleIDRef", "0")
        for k in ("pageBreak", "columnBreak", "merged"):
            para.set(k, "0")
        char_pr = header.style_char_pr("0") or "0"
        para.append(_make(para, "run", charPrIDRef=char_pr))
        w = width or self.available_width
        size = header.char_format(char_pr).size
        el = hwpx_shape.build_rect(
            _ns(self.element), width=w, height=height or size + 2 * margin, line=border,
            fill=fill, shape_id=self.doc.ids.next(), inst=self.doc.ids.next(),
            text=(para, margin, vertical_align),
        )  # fmt: skip
        box = self._append_shape(el)
        if text:
            box.text = text
        if height is None:
            box.fit_height()
        if placement is not None:
            box.placement = placement
        return box

    def add_rect(
        self,
        width: int,
        height: int,
        *,
        border: Border | None = DEFAULT_OUTLINE,
        fill: str | None = None,
        placement: Placement | None = None,
    ) -> HwpxShape:
        """Append a rectangle (no text; see ``add_textbox``)."""
        el = hwpx_shape.build_rect(
            _ns(self.element), width=width, height=height, line=border, fill=fill,
            shape_id=self.doc.ids.next(), inst=self.doc.ids.next(),
        )  # fmt: skip
        shape = self._append_shape(el)
        if placement is not None:
            shape.placement = placement
        return shape

    def add_line(
        self, length: int | None = None, *, border: Border = DEFAULT_OUTLINE, placement=None
    ) -> HwpxShape:
        """Append a horizontal line (see the HWP 5 version)."""
        if border is None or border.type == "none":
            raise ValueError("a line needs a visible border")
        el = hwpx_shape.build_line(
            _ns(self.element), width=length or self.available_width, height=0, line=border,
            shape_id=self.doc.ids.next(), inst=self.doc.ids.next(),
        )  # fmt: skip
        shape = self._append_shape(el)
        if placement is not None:
            shape.placement = placement
        return shape

    @property
    def field_spans(self) -> list[FieldSpan]:
        """Fields (of every kind) whose start mark is in this paragraph, in text order
        (``pyhangeul.fields``)."""
        opened, out, pos = {}, [], 0
        for run in children(self.element, "run"):
            for e in run:
                name = localname(e.tag)
                if name == "t":
                    pos += len(_t_text(e))
                elif name == "ctrl":
                    for m in e:
                        if localname(m.tag) == "fieldBegin":
                            opened[m.get("id")] = (m, pos)
                        elif localname(m.tag) == "fieldEnd" and m.get("beginIDRef") in opened:
                            begin, start = opened.pop(m.get("beginIDRef"))
                            out.append((start, begin, pos, True))
        out += [(start, begin, pos, False) for begin, start in opened.values()]
        out.sort(key=lambda x: x[0])
        return [
            FieldSpan(
                begin.get("type", ""),
                begin.get("name", ""),
                _field_command(begin),
                self,
                start,
                end,
                ends_here,
            )
            for start, begin, end, ends_here in out
        ]

    def _ctrl_items(self, name: str) -> list[Element]:
        return [
            m
            for run in children(self.element, "run")
            for e in children(run, "ctrl")
            for m in e
            if localname(m.tag) == name
        ]

    @property
    def new_numbers(self) -> list[NewNumber]:
        """새 번호로 시작 in this paragraph (``pyhangeul.page.NewNumber``)."""
        return [
            NewNumber(e.get("numType", "PAGE"), int(e.get("num", "1")))
            for e in self._ctrl_items("newNum")
        ]

    @property
    def page_hiding(self) -> PageHiding | None:
        """감추기 in this paragraph: what its page does not show (``pyhangeul.page``)."""
        for e in self._ctrl_items("pageHiding"):
            names = ("Header", "Footer", "MasterPage", "Border", "Fill", "PageNum")
            return PageHiding(*(e.get(f"hide{n}") in ("1", "true") for n in names))
        return None

    @property
    def composes(self) -> list[Compose]:
        """글자 겹치기 in this paragraph, in text order (``pyhangeul.compose``)."""
        out, pos = [], 0
        for run in children(self.element, "run"):
            for e in run:
                name = localname(e.tag)
                if name == "t":
                    pos += len(_t_text(e))
                elif name == "compose":
                    out.append(
                        Compose(
                            e.get("composeText", ""),
                            e.get("circleType", "CHAR"),
                            e.get("composeType") == "OVERLAP",
                            pos,
                        )
                    )
        return out

    @property
    def notes(self) -> list[HwpxNote]:
        """Footnotes and endnotes whose reference is in this paragraph, in text order; each
        note's ``offset`` is where the reference sits in ``text``."""
        out, pos = [], 0
        for run in children(self.element, "run"):
            for e in run:
                name = localname(e.tag)
                if name == "t":
                    pos += len(_t_text(e))
                elif name == "ctrl":
                    out += [
                        HwpxNote(self.doc, n, self, pos)
                        for n in e
                        if localname(n.tag) in ("footNote", "endNote")
                    ]
        return out

    @property
    def headers_footers(self) -> list[HwpxHeaderFooter]:
        """Headers and footers defined in this paragraph (they apply from its page on)."""
        return [
            HwpxHeaderFooter(self.doc, el, self)
            for o in self._objects()
            if localname(o.tag) == "ctrl"
            for el in o
            if localname(el.tag) in ("header", "footer")
        ]

    def add_header_footer(self, text: str = "", *, footer: bool, page="both") -> HwpxHeaderFooter:
        """Define a header (or footer) here, after the section/column definitions."""
        te.check_text(text)
        page = PageType.coerce(page)
        kind = "footer" if footer else "header"
        if any(x.is_footer == footer and x.page is page for x in self.headers_footers):
            raise ValueError(f"this paragraph already has a {kind} for {page.name} pages")
        doc, header = self.doc, self.doc.header
        sec = doc._section_of(self.element)
        style = header.find_style(*_HEADER_STYLE_NAMES)
        if style is None:
            style_id = self.element.get("styleIDRef", "0")
            para_pr = self.element.get("paraPrIDRef", "0")
            char_pr = header.style_char_pr(style_id) or self._base_char_pr()
        else:
            style_id, para_pr = style.get("id"), style.get("paraPrIDRef", "0")
            char_pr = style.get("charPrIDRef", "0")
        ctrl, el = hwpx_hf.build(
            _ns(self.element),
            footer=footer,
            page=page,
            index=max((_int(e.get("id")) for e in doc._header_footer_elements()), default=0) + 1,
            width=sec.text_width if sec else 42520,
            height=sec._margin(footer) if sec else 4252,
            para_pr=para_pr,
            style=style_id,
            char_pr=char_pr,
        )
        # After the section/column definitions and earlier headers, before any text.
        runs = children(self.element, "run")
        anchor = None
        for r in runs:
            items = [i for i in r if localname(i.tag) != ""]
            lead = list(itertools.takewhile(_is_definition, items))
            if lead:
                anchor = lead[-1]
            if len(lead) < len(items):
                break
        if anchor is not None:
            anchor.addnext(ctrl)
        elif runs:
            runs[0].insert(0, ctrl)
        else:
            self._new_run(self._base_char_pr()).append(ctrl)
        self._touched()
        made = HwpxHeaderFooter(doc, el, self)
        if text:
            made.text = text
        return made

    def delete(self) -> None:
        parent = self.element.getparent()
        if any(localname(e.tag) == "secPr" for e in self.element.iter()):
            raise ValueError("cannot delete the paragraph holding the section definition")
        if len(children(parent, "p")) <= 1:
            raise ValueError("a paragraph list must keep at least one paragraph")
        self._touched()
        parent.remove(self.element)

    def _touched(self) -> None:
        """Text changed: drop the stale layout cache and mark the section dirty."""
        for ls in children(self.element, "linesegarray"):
            self.element.remove(ls)
        sec = self.doc._section_of(self.element)
        if sec is not None:
            sec.dirty = True

    def __repr__(self) -> str:
        return f"<Paragraph {self.text[:30]!r}>"


add_para_props(HwpxParagraph)

_HEADER_STYLE_NAMES = ("머리말", "Header")


def _is_definition(el: Element) -> bool:
    """Section/column definitions, the page number and header/footer controls at the start
    of a section."""
    name = localname(el.tag)
    if name == "secPr":
        return True
    return name == "ctrl" and all(
        localname(c.tag) in _DEFINITION_CTRLS for c in el if localname(c.tag)
    )


# What Enter at the start of a section leaves in the upper paragraph (see HWP 5 backend).
_DEFINITION_CTRLS = ("colPr", "pageNum", "header", "footer", "newNum", "pageHiding", "pageNumCtrl")


_PAGE_MARGIN_KEYS = ("left", "right", "top", "bottom", "header", "footer", "gutter")


def _widen_linesegs(el: Element, delta: int, *, nested: bool = True) -> None:
    """Cached line widths (``hp:lineseg@horzsize``) of a list that became ``delta`` wider."""
    if not delta:
        return
    segs = el.iter() if nested else (s for a in children(el, "linesegarray") for s in a)
    for seg in segs:
        if localname(seg.tag) == "lineseg" and seg.get("horzsize") is not None:
            seg.set("horzsize", str(max(_int(seg.get("horzsize")) + delta, 0)))


def cell_inner_width(tc: Element) -> int:
    """Cell width minus its left/right inner margins (the table's ``inMargin`` unless the
    cell has its own: ``hasMargin="1"`` selects ``cellMargin``)."""
    sz = child(tc, "cellSz")
    width = _int(sz.get("width")) if sz is not None else 0
    if tc.get("hasMargin") == "1":
        m = child(tc, "cellMargin")
    else:
        tbl = tc.getparent().getparent() if tc.getparent() is not None else None
        m = child(tbl, "inMargin") if tbl is not None else None
    if m is not None:
        width -= _int(m.get("left")) + _int(m.get("right"))
    return max(width, 0)


def _int(v: str | None) -> int:
    try:
        return int(v or 0)
    except ValueError:
        return 0


def _is_memo(el: Element) -> bool:
    return localname(el.tag) == "fieldBegin" and el.get("type") == "MEMO"


def _nested_paragraphs(doc: HwpxDocument, el: Element) -> Iterator[HwpxParagraph]:
    for c in el:
        if localname(c.tag) == "p":
            p = HwpxParagraph(doc, c)
            yield p
            yield from p.iter_nested()
        elif _is_memo(c):  # memo bodies are annotations, not body text (as in HWP 5)
            continue
        else:
            yield from _nested_paragraphs(doc, c)


class _SubList:
    """A paragraph list owned by an object: a table cell, a header or a footer."""

    doc: HwpxDocument
    element: Element

    def _sub_list(self) -> Element:
        sub = child(self.element, "subList")
        return self.element if sub is None else sub  # bare <hp:p> children: third-party files

    @property
    def paragraphs(self) -> list[HwpxParagraph]:
        return [HwpxParagraph(self.doc, p) for p in children(self._sub_list(), "p")]

    def _is_blank(self) -> bool:
        """One paragraph with no text and nothing but runs in it."""
        paras = children(self._sub_list(), "p")
        if len(paras) != 1:
            return False
        p = paras[0]
        plain = ("run", "t", "linesegarray", "lineseg")
        if any(localname(e.tag) not in plain for e in p.iterdescendants()):
            return False
        return not HwpxParagraph(self.doc, p).text

    def _spare(self) -> HwpxParagraph | None:
        """The last paragraph if it is empty and only there as a placeholder: the only one
        of a blank list, or the one following a table at the end."""
        paras = self.paragraphs
        plain = ("run", "t", "linesegarray", "lineseg")
        last = paras[-1]
        if last.text or any(localname(e.tag) not in plain for e in last.element.iterdescendants()):
            return None
        return last if len(paras) == 1 or paras[-2].tables else None

    @property
    def tables(self) -> list[HwpxTable]:
        """Tables directly in this list (not those inside their cells)."""
        return [t for p in self.paragraphs for t in p.tables]

    @property
    def pictures(self) -> list[HwpxPicture]:
        return [x for p in self.paragraphs for x in p.pictures]

    def add_paragraph(self, text: str = "", **fmt) -> HwpxParagraph:
        """Append a paragraph; a placeholder empty paragraph (a blank
        list's, or the one after a final table) is replaced."""
        spare = self._spare()
        p = self.paragraphs[-1].insert_paragraph_after(text, **fmt)
        if spare is not None:
            spare.delete()
        return p

    def add_table(self, rows: int, cols: int, **kw) -> HwpxTable:
        """Append a table sized to the room in the list (a cell: its inner width);
        see ``HwpxParagraph.insert_table_after``. A placeholder empty
        paragraph is replaced."""
        spare = self._spare()
        t = self.paragraphs[-1].insert_table_after(rows, cols, **kw)
        if spare is not None:
            spare.delete()
        return t

    def add_picture(self, image, **kw) -> HwpxPicture:
        """Append an inline picture (in a placeholder empty paragraph, else in a new one)."""
        spare = self._spare()
        if spare is not None:
            return spare.add_picture(image, **kw)
        return self.paragraphs[-1].insert_paragraph_after().add_picture(image, **kw)

    @property
    def text(self) -> str:
        return "\n".join(p.text for p in self.paragraphs)

    @text.setter
    def text(self, value: str) -> None:
        """Set the text; each line becomes a paragraph (the first one's format is kept)."""
        te.check_text(value)
        lines = value.replace("\r\n", "\n").split("\n")
        paras = self.paragraphs
        for p in paras[1:]:
            p.delete()
        first = paras[0]
        first.text = lines[0]
        last = first
        for line in lines[1:]:
            last = last.insert_paragraph_after(line)


class HwpxHeaderFooter(_SubList):
    """A header (``hp:header``) or footer (``hp:footer``) with its paragraphs."""

    def __init__(self, doc: HwpxDocument, el: Element, owner: HwpxParagraph):
        self.doc, self.element, self.owner = doc, el, owner

    def __eq__(self, other) -> bool:
        return isinstance(other, HwpxHeaderFooter) and other.element is self.element

    def __hash__(self) -> int:
        return hash(self.element)

    @property
    def is_footer(self) -> bool:
        return localname(self.element.tag) == "footer"

    @property
    def kind(self) -> str:
        return "footer" if self.is_footer else "header"

    @property
    def page(self) -> PageType:
        """Pages it applies to: ``PageType.BOTH``, ``EVEN`` or ``ODD``."""
        try:
            return PageType(self.element.get("applyPageType", "BOTH"))
        except ValueError:
            return PageType.BOTH

    @page.setter
    def page(self, value) -> None:
        page = PageType.coerce(value)
        if page is self.page:
            return
        if any(
            x.is_footer == self.is_footer and x.page is page for x in self.owner.headers_footers
        ):
            raise ValueError(f"this paragraph already has a {self.kind} for {page.name} pages")
        self.element.set("applyPageType", page.value)
        self.owner._touched()

    def delete(self) -> None:
        """Remove this header/footer from the document."""
        ctrl = self.element.getparent()
        ctrl.remove(self.element)
        if not any(localname(c.tag) for c in ctrl):  # an empty <hp:ctrl> goes too
            run = ctrl.getparent()
            run.remove(ctrl)
            if len(run) == 0 and len(children(self.owner.element, "run")) > 1:
                self.owner.element.remove(run)
        self.owner._touched()

    def __repr__(self) -> str:
        return f"<{self.kind.title()} {self.page.name} {self.text[:30]!r}>"


class HwpxNote(_SubList):
    """A footnote (``hp:footNote``) or endnote (``hp:endNote``) with its paragraphs.
    ``offset`` is where its reference sits in the owning paragraph's ``text``."""

    def __init__(self, doc: HwpxDocument, el: Element, owner: HwpxParagraph, offset: int):
        self.doc, self.element, self.owner, self.offset = doc, el, owner, offset

    def __eq__(self, other) -> bool:
        return isinstance(other, HwpxNote) and other.element is self.element

    def __hash__(self) -> int:
        return hash(self.element)

    @property
    def kind(self) -> str:
        return "endnote" if localname(self.element.tag) == "endNote" else "footnote"

    @property
    def number(self) -> int:
        """The number Hancom shows for it (counted per kind)."""
        try:
            return int(self.element.get("number", "0"))
        except ValueError:
            return 0

    def __repr__(self) -> str:
        return f"<{self.kind.title()} {self.number} {self.text.strip()[:30]!r}>"


class HwpxCaption(_SubList):
    """The caption (``hp:caption``) of a table, picture or drawing object."""

    def __init__(self, owner, el: Element):
        self.doc, self.owner, self.element = owner.doc, owner, el

    @property
    def side(self) -> str:
        """Where it sits: ``"top"``, ``"bottom"``, ``"left"`` or ``"right"``."""
        side = self.element.get("side", "BOTTOM").lower()
        return side if side in ("top", "bottom", "left", "right") else "bottom"

    def __repr__(self) -> str:
        return f"<Caption {self.side} {self.text[:30]!r}>"


class HwpxCell(_SubList, CellFormatMixin):
    def __init__(self, doc: HwpxDocument, el: Element):
        self.doc, self.element = doc, el
        addr, span = child(el, "cellAddr"), child(el, "cellSpan")
        self.row = int(addr.get("rowAddr", 0)) if addr is not None else 0
        self.col = int(addr.get("colAddr", 0)) if addr is not None else 0
        self.row_span = int(span.get("rowSpan", 1)) if span is not None else 1
        self.col_span = int(span.get("colSpan", 1)) if span is not None else 1

    def __eq__(self, other) -> bool:
        return isinstance(other, HwpxCell) and other.element is self.element

    def __hash__(self) -> int:
        return hash(self.element)

    @property
    def table(self) -> HwpxTable:
        return HwpxTable(self.doc, self.element.getparent().getparent())

    @property
    def width(self) -> int:
        sz = child(self.element, "cellSz")
        return _int(sz.get("width")) if sz is not None else 0

    @property
    def height(self) -> int:
        sz = child(self.element, "cellSz")
        return _int(sz.get("height")) if sz is not None else 0

    def _set_size(self, width: int, height: int) -> None:
        sz = child(self.element, "cellSz")
        if sz is None:
            sz = _make(self.element, "cellSz")
            self.element.append(sz)
        sz.set("width", str(width))
        sz.set("height", str(height))
        self._changed()

    def _set_addr(self, row: int, col: int) -> None:
        addr = child(self.element, "cellAddr")
        addr.set("rowAddr", str(row))
        addr.set("colAddr", str(col))
        self.row, self.col = row, col
        self._changed()

    def _set_span(self, rows: int, cols: int) -> None:
        span = child(self.element, "cellSpan")
        if span is None:
            span = _make(self.element, "cellSpan")
            self.element.append(span)
        span.set("rowSpan", str(rows))
        span.set("colSpan", str(cols))
        self.row_span, self.col_span = rows, cols
        self._changed()

    def _absorb(self, cells: list[HwpxCell]) -> None:
        """Move the paragraphs of ``cells`` (in order) to the end of this cell."""
        moved = [p for c in cells for p in children(c._sub_list(), "p")]
        if not moved:
            return
        sub = self._sub_list()
        blank = self._is_blank()
        old = children(sub, "p")
        for p in moved:
            sub.append(p)  # lxml moves the element
        if blank:
            sub.remove(old[0])
        self._changed()

    def _remove(self) -> None:
        self._changed()
        self.element.getparent().remove(self.element)

    def _clone_blank(self, row: int, col: int, rows: int, cols: int, w: int, h: int) -> None:
        """Insert an empty cell with this one's properties at (row, col), row-major."""
        tc = copy.deepcopy(self.element)
        new = HwpxCell(self.doc, tc)
        sub = new._sub_list()
        paras = children(sub, "p")
        for p in paras[1:]:
            sub.remove(p)
        p = paras[0]
        run = child(p, "run")
        for e in list(p):
            if e is not run:
                p.remove(e)
        if run is None:
            run = _make(p, "run")
            p.append(run)
        for e in list(run):
            run.remove(e)
        run.append(_make(run, "t"))
        new._set_addr(row, col)
        new._set_span(rows, cols)
        new._set_size(w, h)
        trs = children(self.element.getparent().getparent(), "tr")
        if row >= len(trs):  # a new row: the table puts it in its own hp:tr (_reshape)
            trs[-1].append(tc)
            self._changed()
            return
        tr = trs[row]
        later = next((t for t in children(tr, "tc") if HwpxCell(self.doc, t).col > col), None)
        if later is not None:
            later.addprevious(tc)
        else:
            tr.append(tc)
        self._changed()

    def _content_height(self) -> int | None:
        """Height of the cached lines plus the top/bottom inner margins (None: no cache)."""
        bottoms = []
        for p in children(self._sub_list(), "p"):
            segs = [s for a in children(p, "linesegarray") for s in a]
            if not segs:
                return None
            bottoms.append(max(_int(s.get("vertpos")) + _int(s.get("vertsize")) for s in segs))
        m = self.margin
        return max(bottoms) + m.top + m.bottom if bottoms else None

    def _border_fill(self) -> BorderFill:
        el = self.doc.header.border_fill(self.element.get("borderFillIDRef"))
        return BorderFill.from_hwpx(el) if el is not None else BorderFill(Borders.none())

    def _set_border_fill(self, bf: BorderFill) -> None:
        self.element.set("borderFillIDRef", self.doc.header.intern_border_fill(bf.to_hwpx()))
        self._changed()

    @property
    def margin(self) -> Margins:
        """Inner margins: the cell's own (``hasMargin="1"``) or the table's."""
        if self.element.get("hasMargin") == "1":
            m = child(self.element, "cellMargin")
        else:
            m = child(self.element.getparent().getparent(), "inMargin")
        if m is None:
            return Margins()
        return Margins(*(_int(m.get(k)) for k in ("left", "right", "top", "bottom")))

    @margin.setter
    def margin(self, value) -> None:
        value = coerce_margins(value)
        m = child(self.element, "cellMargin")
        if m is None:
            m = _make(self.element, "cellMargin")
            self.element.append(m)
        for k in ("left", "right", "top", "bottom"):
            m.set(k, str(getattr(value, k)))
        self.element.set("hasMargin", "1")
        self._changed()

    @property
    def vertical_align(self) -> str:
        sub = child(self.element, "subList")
        return (sub.get("vertAlign", "CENTER") if sub is not None else "CENTER").lower()

    @vertical_align.setter
    def vertical_align(self, value: str) -> None:
        sub = child(self.element, "subList")
        if sub is not None:
            sub.set("vertAlign", check_v_align(value).upper())
            self._changed()

    @property
    def header(self) -> bool:
        """A title cell (제목 셀): repeated on every page when the table repeats its header."""
        return self.element.get("header") == "1"

    @header.setter
    def header(self, value: bool) -> None:
        self.element.set("header", "1" if value else "0")
        self._changed()

    def _changed(self) -> None:
        sec = self.doc._section_of(self.element)
        if sec is not None:
            sec.dirty = True


def object_placement(el: Element) -> Placement:
    """Placement of a table, picture or shape element (``hp:pos``, ``hp:outMargin``)."""
    pos, om = child(el, "pos"), child(el, "outMargin")
    return placement_from_hwpx(
        dict(el.attrib),
        dict(pos.attrib) if pos is not None else {},
        dict(om.attrib) if om is not None else None,
    )


def set_object_placement(el: Element, p: Placement) -> None:
    p = p.merged(object_placement(el))
    for k, v in hwpx_object_attrs(p).items():
        el.set(k, v)
    pos = child(el, "pos")
    if pos is None:
        pos = _make(el, "pos", affectLSpacing="0", holdAnchorAndSO="0")
        sz = child(el, "sz")
        if sz is not None:
            sz.addnext(pos)
        else:
            el.insert(0, pos)
    for k, v in hwpx_pos_attrs(p).items():
        pos.set(k, v)
    om = child(el, "outMargin")
    if om is None:
        om = etree.Element(f"{{{_ns(el)}}}outMargin")
        pos.addnext(om)
    m = p.margins
    for k in ("left", "right", "top", "bottom"):
        om.set(k, str(getattr(m, k)))


class _Placed:
    """``placement`` and ``caption`` of a table, picture or drawing object."""

    @property
    def caption(self) -> HwpxCaption | None:
        """The object's caption (``hp:caption``), or None."""
        el = child(self.element, "caption")
        return HwpxCaption(self, el) if el is not None else None

    @property
    def placement(self) -> Placement:
        """Where the object sits and how text flows around it (see ``Placement``)."""
        return object_placement(self.element)

    @placement.setter
    def placement(self, value) -> None:
        set_object_placement(self.element, Placement.coerce(value))
        p = next((a for a in self.element.iterancestors() if localname(a.tag) == "p"), None)
        if p is not None:
            HwpxParagraph(self.doc, p)._touched()


class HwpxTable(TableFormatMixin, _Placed):
    def __init__(self, doc: HwpxDocument, el: Element):
        self.doc, self.element = doc, el

    def __eq__(self, other) -> bool:
        return isinstance(other, HwpxTable) and other.element is self.element

    def __hash__(self) -> int:
        return hash(self.element)

    @property
    def rows(self) -> int:
        return int(self.element.get("rowCnt", 0))

    @property
    def cols(self) -> int:
        return int(self.element.get("colCnt", 0))

    @property
    def cells(self) -> list[HwpxCell]:
        return [
            HwpxCell(self.doc, tc)
            for tr in children(self.element, "tr")
            for tc in children(tr, "tc")
        ]

    def cell(self, row: int, col: int) -> HwpxCell:
        for c in self.cells:
            if c.row <= row < c.row + c.row_span and c.col <= col < c.col + c.col_span:
                return c
        raise IndexError(f"no cell at ({row}, {col})")

    @property
    def width(self) -> int:
        sz = child(self.element, "sz")
        return _int(sz.get("width")) if sz is not None else 0

    @property
    def height(self) -> int:
        sz = child(self.element, "sz")
        return _int(sz.get("height")) if sz is not None else 0

    def _set_size(self, width: int, height: int) -> None:
        sz = child(self.element, "sz")
        if sz is not None:
            sz.set("width", str(width))
            sz.set("height", str(height))
        self._anchor()._touched()

    def _grid_changed(self, rows_out: list[int], cols_out: list[int]) -> None:
        """Remove the (now empty) ``hp:tr`` of rows ``rows_out``, fix ``rowCnt``/``colCnt``
        and the cell zones (old indices)."""
        trs = children(self.element, "tr")
        for r in sorted(rows_out, reverse=True):
            if r < len(trs) and not children(trs[r], "tc"):
                self.element.remove(trs[r])
        self.element.set("rowCnt", str(self.rows - len(rows_out)))
        self.element.set("colCnt", str(self.cols - len(cols_out)))
        for zone in (e for e in self.element.iter() if localname(e.tag) == "cellzone"):
            for kind, dropped in (("Row", rows_out), ("Col", cols_out)):
                start = int(zone.get(f"start{kind}Addr", 0))
                end = int(zone.get(f"end{kind}Addr", 0))
                start -= sum(1 for i in dropped if i < start)
                end -= sum(1 for i in dropped if i <= end)
                zone.set(f"start{kind}Addr", str(start))
                zone.set(f"end{kind}Addr", str(max(start, end)))
        self._anchor()._touched()

    def _reshape(self, rows: int, cols: int, row_range, col_range) -> None:
        """After cells were added, removed or moved: one ``hp:tr`` per row holding the cells
        that start in it in column order, ``rowCnt``/``colCnt``, and the table's cell zones
        through ``row_range``/``col_range`` ((start, end) → (start, end))."""
        trs = children(self.element, "tr")
        tcs = [tc for tr in trs for tc in children(tr, "tc")]
        at = self.element.index(trs[0])
        for tr in trs:
            self.element.remove(tr)
        new = [etree.Element(trs[0].tag) for _ in range(rows)]
        for i, tr in enumerate(new):
            self.element.insert(at + i, tr)
        cells = sorted((HwpxCell(self.doc, tc) for tc in tcs), key=lambda c: (c.row, c.col))
        for c in cells:
            new[c.row].append(c.element)
        self.element.set("rowCnt", str(rows))
        self.element.set("colCnt", str(cols))
        for zl in children(self.element, "cellzoneList"):
            for zone in children(zl, "cellzone"):
                for kind, fix in (("Row", row_range), ("Col", col_range)):
                    start = int(zone.get(f"start{kind}Addr", 0))
                    end = int(zone.get(f"end{kind}Addr", 0))
                    start, end = fix(start, end)
                    zone.set(f"start{kind}Addr", str(start))
                    zone.set(f"end{kind}Addr", str(end))
        self._anchor()._touched()

    def _anchor(self) -> HwpxParagraph:
        """The paragraph the table is anchored in."""
        p = next(a for a in self.element.iterancestors() if localname(a.tag) == "p")
        return HwpxParagraph(self.doc, p)

    @property
    def align(self) -> Align:
        """Horizontal position of a table treated as a character: its paragraph's alignment."""
        return self._anchor().align

    @align.setter
    def align(self, value) -> None:
        self._anchor().align = value

    @property
    def repeat_header(self) -> bool:
        """Repeat the title cells (``cell.header``) on every page the table spans."""
        return self.element.get("repeatHeader") == "1"

    @repeat_header.setter
    def repeat_header(self, value: bool) -> None:
        self.element.set("repeatHeader", "1" if value else "0")
        self._anchor()._touched()


class HwpxEquation(_Placed):
    """An equation (``hp:equation``): its script in Hancom's equation language, the base
    character size and colour, its size and caption."""

    def __init__(self, doc: HwpxDocument, el: Element, offset: int | None = None):
        self.doc, self.element = doc, el
        self.offset = offset  # where it sits in its paragraph's text

    def _size(self, attr: str) -> int:
        sz = child(self.element, "sz")
        return int(sz.get(attr, "0")) if sz is not None else 0

    @property
    def width(self) -> int:
        return self._size("width")

    @property
    def height(self) -> int:
        return self._size("height")

    @property
    def script(self) -> str:
        s = child(self.element, "script")
        return (s.text or "") if s is not None else ""

    @property
    def base_size(self) -> int:
        return int(self.element.get("baseUnit", "1000"))

    @property
    def color(self) -> str:
        return color_from_hwpx(self.element.get("textColor")) or "#000000"

    def __repr__(self) -> str:
        return f"<Equation {self.script!r}>"


class HwpxPicture(_Placed):
    def __init__(self, doc: HwpxDocument, el: Element):
        self.doc, self.element = doc, el

    @property
    def width(self) -> int:
        """Width (HWPUNIT): ``hp:sz``; a member of a group has none, its own size is its
        ``curSz`` (0 while not scaled) or ``orgSz``."""
        return hwpx_shape.size(self.element)[0]

    @property
    def height(self) -> int:
        return hwpx_shape.size(self.element)[1]

    @property
    def bin_ref(self) -> str | None:
        im = next((e for e in self.element if localname(e.tag) == "img"), None)
        return im.get("binaryItemIDRef") if im is not None else None

    @property
    def ext(self) -> str | None:
        found = self.doc._bin_bytes(self.bin_ref or "")
        return found[0] if found else None

    @property
    def data(self) -> bytes | None:
        found = self.doc._bin_bytes(self.bin_ref or "")
        return found[1] if found else None

    def __repr__(self) -> str:
        return f"<Picture {self.width}x{self.height} bin={self.bin_ref}>"


class HwpxShape(ShapeMixin, _SubList, _Placed):
    """A drawing object (``hp:rect``, ``hp:line``, ``hp:container`` …): its kind, size,
    placement, outline and fill and, for a text box, its paragraphs."""

    def __init__(self, doc: HwpxDocument, el: Element):
        self.doc, self.element = doc, el

    def __eq__(self, other) -> bool:
        return isinstance(other, HwpxShape) and other.element is self.element

    def __hash__(self) -> int:
        return id(self.element)

    @property
    def picture(self) -> HwpxPicture | None:
        """For a picture (a member of a group), the picture with its image; else None."""
        return HwpxPicture(self.doc, self.element) if self.kind == "picture" else None

    @property
    def kind(self) -> str:
        """ "line", "rect", "ellipse", "arc", "polygon", "curve", "connector", "group",
        "picture", "ole", "chart", "textart" … (see ``shapes.KINDS``)."""
        return HWPX_KINDS.get(localname(self.element.tag), localname(self.element.tag))

    @property
    def chart(self) -> ChartData | None:
        """Type, title and series of a chart (from its OOXML chart part), else None."""
        ref = self.element.get("chartIDRef") if self.kind == "chart" else None
        if not ref or not self.doc.pkg.exists(ref):
            return None
        return parse_ooxml_chart(self.doc.pkg.read(ref))

    @property
    def width(self) -> int:
        return hwpx_shape.size(self.element)[0]

    @property
    def height(self) -> int:
        return hwpx_shape.size(self.element)[1]

    @property
    def box(self) -> tuple[int, int, int, int] | None:
        """For a member of a group, where its group draws it: (x, y, width, height) in
        HWPUNIT from the group's top-left corner, after the scaling the group gives its
        members (``width``/``height`` are the member's own size); None for other shapes."""
        if child(self.element, "pos") is not None:
            return None
        return hwpx_shape.group_box(self.element)

    @property
    def placement(self) -> Placement | None:
        """Where the shape sits (None for a member of a group: the group places it)."""
        return object_placement(self.element) if child(self.element, "pos") is not None else None

    @placement.setter
    def placement(self, value) -> None:
        if child(self.element, "pos") is None:
            raise ValueError("a member of a group is placed by its group")
        _Placed.placement.fset(self, value)
        self._anchor_touched()

    @property
    def line(self) -> Border | None:
        """The outline (None: no line, or not a drawing)."""
        return hwpx_shape.outline(self.element)

    @property
    def fill(self) -> str | None:
        """Background colour (None: no colour fill)."""
        return hwpx_shape.fill_color(self.element)

    @property
    def children(self) -> list[HwpxShape]:
        """Members of a group (empty for other shapes)."""
        return [HwpxShape(self.doc, c) for c in hwpx_shape.members(self.element, HWPX_KINDS)]

    # -- text box --------------------------------------------------------------

    def _draw_text(self) -> Element | None:
        return child(self.element, "drawText")

    def _sub_list(self) -> Element:
        return child(self._draw_text(), "subList")

    @property
    def is_text_box(self) -> bool:
        dt = self._draw_text()
        return dt is not None and child(dt, "subList") is not None

    @property
    def paragraphs(self) -> list[HwpxParagraph]:
        return super().paragraphs if self.is_text_box else []

    @property
    def text(self) -> str:
        """Text of a text box ("" for other shapes)."""
        return super().text if self.is_text_box else ""

    @text.setter
    def text(self, value: str) -> None:
        if not self.is_text_box:
            raise ValueError(f"a {self.kind} has no text")
        _SubList.text.fset(self, value)

    def _text_room(self) -> tuple[int, int]:
        m = hwpx_shape.text_margins(self.element)
        return max(self.width - m[0] - m[1], 0), m[2] + m[3]

    def set_size(self, width: int, height: int) -> None:
        """Resize a line, rectangle or text box that is not scaled or rotated."""
        if (
            self.kind not in ("rect", "line")
            or child(self.element, "pos") is None
            or not hwpx_shape.is_unscaled(self.element)
        ):
            raise ValueError("only unscaled top-level lines, rectangles and text boxes resize")
        hwpx_shape.set_size(self.element, width, height)
        self._anchor_touched()

    def _anchor_touched(self) -> None:
        p = next((a for a in self.element.iterancestors() if localname(a.tag) == "p"), None)
        if p is not None:
            HwpxParagraph(self.doc, p)._touched()
