"""Styles (스타일): named paragraph/character formats both formats keep in their header.

A paragraph style names a paragraph shape and a character shape. Hancom gives a paragraph
the style's shapes when the style is applied; paragraphs that were formatted directly
afterwards point at other shapes. pyhangeul follows that:

* ``p.style = "개요 1"`` gives the paragraph the style's paragraph shape and every run (and
  the paragraph end) the style's character shape;
* editing a style (``doc.styles["본문"].line_spacing = 160``) makes a new shape for the
  style — shapes are shared, e.g. 바탕글, 본문 and 개요 1-7 use one character shape in the
  Hancom template — and moves the paragraphs of that style that still use the style's own
  shape to the new one; directly formatted paragraphs and runs keep their format;
* ``doc.add_style(name, base="바탕글", **fmt)`` copies a style and changes its format.

Each backend provides the hooks used here (``_para_ref``/``_char_ref``, ``_set_refs`` on a
style; ``_style_ref``, ``_para_ref``, ``_replace_para_ref``, ``_replace_char_refs`` on a
paragraph; ``_derive_para``/``_derive_char``/``_para_format_of``/``_char_format_of`` on
the document).
"""

from __future__ import annotations

from collections.abc import Iterator

from .model import (
    CHAR_FORMAT_FIELDS,
    PARA_FORMAT_FIELDS,
    CharFormat,
    ParaFormat,
    add_para_props,
    check_char_value,
    check_para_changes,
)
from .page import para_room


class StyleMixin:
    """Shared behaviour of a style (``doc``, ``id``, ``name``, ``eng_name``, ``kind``)."""

    @property
    def para_format(self) -> ParaFormat:
        return self.doc._para_format_of(self._para_ref())

    @property
    def char_format(self) -> CharFormat:
        return self.doc._char_format_of(self._char_ref())

    def _members(self):
        return [p for p in self.doc.iter_paragraphs() if p._style_ref == self.id]

    def set_para_format(self, **changes) -> None:
        """Change the style's paragraph format, and the paragraphs that use it as it is."""
        if self.kind != "para":
            raise ValueError(f"{self.name!r} is a character style; it has no paragraph format")
        changes = check_para_changes(changes, para_room(self.doc))
        if not changes:
            return
        old = self._para_ref()
        new = self.doc._derive_para(old, **changes)
        if new == old:
            return
        self._set_refs(para=new)
        self.doc._replace_para_refs([p for p in self._members() if p._para_ref == old], new)

    def set_format(self, **changes) -> None:
        """Change the style's character format, and the text of its paragraphs that uses it
        as it is (runs with direct formatting keep theirs)."""
        unknown = set(changes) - set(CHAR_FORMAT_FIELDS)
        if unknown:
            raise TypeError(f"unknown character format fields {sorted(unknown)}")
        changes = {k: check_char_value(k, v) for k, v in changes.items()}
        if not changes:
            return
        old = self._char_ref()
        new = self.doc._derive_char(old, **changes)
        if new == old:
            return
        self._set_refs(char=new)
        self.doc._replace_char_refs(self._members(), {old: new})

    def __eq__(self, other) -> bool:
        return type(other) is type(self) and other.doc is self.doc and other.id == self.id

    def __hash__(self) -> int:
        return hash((id(self.doc), self.id))

    def __repr__(self) -> str:
        return f"<Style {self.id} {self.name!r} ({self.kind})>"


def _add_char_props(cls):
    for name in CHAR_FORMAT_FIELDS:

        def getter(self, _n=name):
            return getattr(self.char_format, _n)

        def setter(self, value, _n=name):
            self.set_format(**{_n: value})

        setattr(cls, name, property(getter, setter, doc=f"Character format field {name!r}."))
    return cls


add_para_props(StyleMixin)
_add_char_props(StyleMixin)
assert not set(CHAR_FORMAT_FIELDS) & set(PARA_FORMAT_FIELDS)


class Styles:
    """The document's styles, by name (Korean or English) or by id."""

    def __init__(self, items: list):
        self._items = items

    def __iter__(self) -> Iterator:
        return iter(self._items)

    def __len__(self) -> int:
        return len(self._items)

    def __contains__(self, key) -> bool:
        return self.get(key) is not None

    def get(self, key, default=None):
        if isinstance(key, StyleMixin):
            return key if key in self._items else default
        if isinstance(key, int) and not isinstance(key, bool):
            return next((s for s in self._items if s.id == key), default)
        for s in self._items:
            if key and key in (s.name, s.eng_name):  # an unnamed style has no name to find
                return s
        return default

    def __getitem__(self, key):
        s = self.get(key)
        if s is None:
            raise KeyError(f"no style {key!r}; styles: {', '.join(self.names)}")
        return s

    @property
    def names(self) -> list[str]:
        return [s.name for s in self._items]

    def __repr__(self) -> str:
        return f"<Styles {self.names}>"


class StyleDocumentMixin:
    """``doc.styles`` and ``doc.add_style`` on top of the backend's ``_style_list`` and
    ``_create_style``."""

    @property
    def styles(self) -> Styles:
        return Styles(self._style_list())

    def _replace_para_refs(self, paragraphs, new) -> None:
        for p in paragraphs:
            p._replace_para_ref(new)

    def _replace_char_refs(self, paragraphs, mapping) -> None:
        for p in paragraphs:
            p._replace_char_refs(mapping)

    def add_style(self, name: str, *, base="바탕글", eng_name: str = "", **fmt):
        """A new paragraph style copied from ``base`` (a style or its name), with ``fmt``
        (character and paragraph format keywords) applied. Names must be new."""
        from .model import split_format

        name = str(name)
        if not name.strip():
            raise ValueError("a style needs a name")
        styles = self.styles
        if name in styles or (eng_name and eng_name in styles):
            raise ValueError(f"there is already a style named {name!r}")
        b = styles[base]
        if b.kind != "para":
            raise ValueError(f"base style {b.name!r} is not a paragraph style")
        char, para = split_format(fmt)
        unknown = set(char) - set(CHAR_FORMAT_FIELDS)
        if unknown:
            raise TypeError(f"unknown format fields {sorted(unknown)}")
        char = {k: check_char_value(k, v) for k, v in char.items()}
        para_ref = self._derive_para(b._para_ref(), **check_para_changes(para, para_room(self)))
        char_ref = self._derive_char(b._char_ref(), **char) if char else b._char_ref()
        return self._create_style(name, eng_name, b, para_ref, char_ref)


class StyleParagraphMixin:
    """``p.style`` on top of the backend's ``_style_ref`` and ``_apply_style``."""

    @property
    def style(self):
        """The paragraph's style (a ``Style``: ``.name``, ``.para_format`` …)."""
        return self.doc.styles.get(self._style_ref)

    @style.setter
    def style(self, value) -> None:
        s = self.doc.styles[value]
        if s.kind != "para":
            raise ValueError(f"{s.name!r} is a character style, not a paragraph style")
        self._apply_style(s)
