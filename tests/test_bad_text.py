"""Text a document cannot hold is refused before anything changes (#90).

A lone surrogate (``"\\udc80"``, as ``errors="surrogateescape"`` decodes a stray byte) can
be stored neither in UTF-16 (HWP 5) nor in UTF-8 (HWPX). Every API that takes text checks
it first: ValueError, the document as it was, and it still saves."""

import pytest

import pyhangeul

from .fixtures import fixture
from .independent import independent_open

FORMATS = ["hwp", "hwpx"]
BAD = "bad \udc80 x"


def _state(doc):
    return (
        [p.text for p in doc.iter_paragraphs()],
        len(doc.tables),
        len(doc.headers),
        len(doc.footers),
        len(list(doc.iter_shapes())),
        [f.value for f in doc.fields],
    )


EDITS = {
    "add_paragraph": lambda d: d.add_paragraph(BAD),
    "add_paragraph_fmt": lambda d: d.add_paragraph(BAD, bold=True, align="center"),
    "insert_paragraph_before": lambda d: d.paragraphs[0].insert_paragraph_before(BAD),
    "insert_paragraph_after": lambda d: d.paragraphs[0].insert_paragraph_after(BAD),
    "section_add_paragraph": lambda d: d.sections[0].add_paragraph(BAD),
    "paragraph_text": lambda d: setattr(d.paragraphs[0], "text", BAD),
    "run_text": lambda d: setattr(d.paragraphs[0].runs[0], "text", BAD),
    "add_run": lambda d: d.paragraphs[0].add_run(BAD),
    "add_run_fmt": lambda d: d.paragraphs[0].add_run(BAD, italic=True),
    "cell_text": lambda d: setattr(d.tables[0].cell(0, 0), "text", BAD),
    "cell_add_paragraph": lambda d: d.tables[0].cell(0, 0).add_paragraph(BAD),
    "replace": lambda d: d.replace(d.paragraphs[0].text[:2], BAD),
    "paragraph_replace": lambda d: d.paragraphs[0].replace(d.paragraphs[0].text[:2], BAD),
    "edit_text": lambda d: d.paragraphs[0].edit_text([(0, 1, BAD)]),
    "add_header": lambda d: d.add_header(BAD),
    "add_footer": lambda d: d.add_footer(BAD),
    "add_textbox": lambda d: d.add_textbox(BAD),
    "paragraph_add_textbox": lambda d: d.paragraphs[0].add_textbox(BAD),
    "bullet": lambda d: d.add_paragraph("x", bullet="\udc80"),
    "bullet_setter": lambda d: setattr(d.paragraphs[0], "bullet", "\udc80"),
    "form_cell": lambda d: d.form().__setitem__(d.tables[0].cell(0, 0).text.strip(), BAD),
}


@pytest.mark.parametrize("fmt", FORMATS)
@pytest.mark.parametrize("edit", list(EDITS))
def test_lone_surrogate_leaves_document_as_it_was(fmt, edit):
    doc = pyhangeul.open(fixture("edit_base", fmt))
    before = _state(doc)
    with pytest.raises(ValueError, match=r"lone surrogate U\+DC80 at \d"):
        EDITS[edit](doc)
    assert _state(doc) == before
    data = doc.to_bytes()  # saving still works
    independent_open(fmt, data)
    assert pyhangeul.open(data).validate() == []


@pytest.mark.parametrize("fmt", FORMATS)
def test_lone_surrogate_in_field_value(fmt):
    doc = pyhangeul.open(fixture("fields", fmt))
    before = _state(doc)
    with pytest.raises(ValueError, match="lone surrogate"):
        doc.fields["빈칸"].value = BAD
    with pytest.raises(ValueError, match="lone surrogate"):
        doc.form()["빈칸"] = BAD
    assert _state(doc) == before
    independent_open(fmt, doc.to_bytes())


@pytest.mark.parametrize("fmt", FORMATS)
def test_text_box_text(fmt):
    doc = pyhangeul.open(fixture("edit_base", fmt))
    box = doc.add_textbox("box")
    before = _state(doc)
    with pytest.raises(ValueError, match="lone surrogate"):
        box.text = BAD
    assert _state(doc) == before
    independent_open(fmt, doc.to_bytes())


@pytest.mark.parametrize("fmt", FORMATS)
def test_text_that_is_not_a_str(fmt):
    doc = pyhangeul.open(fixture("edit_base", fmt))
    before = _state(doc)
    with pytest.raises(TypeError, match="text must be a str, not int"):
        doc.add_paragraph(123)
    with pytest.raises(TypeError, match="text must be a str, not bytes"):
        doc.paragraphs[0].text = b"x"
    assert _state(doc) == before


@pytest.mark.parametrize("fmt", FORMATS)
def test_good_text_still_goes_in(fmt):
    """Characters outside the BMP (a real pair in UTF-16) are fine."""
    doc = pyhangeul.open(fixture("edit_base", fmt))
    doc.add_paragraph("emoji \U0001f600 ok")
    back = pyhangeul.open(doc.to_bytes())
    assert back.paragraphs[-1].text == "emoji \U0001f600 ok"
