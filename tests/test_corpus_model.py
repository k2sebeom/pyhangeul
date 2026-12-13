"""Document model over the corpus: typed records round-trip, text consistency, and
HWP5/HWPX pairs of the same document agree."""

from pathlib import Path

import pytest

import pyhangeul
from pyhangeul.errors import PyHangeulError
from pyhangeul.hwp5.file import Hwp5File
from pyhangeul.hwp5.records import Record
from pyhangeul.hwp5.structs import (
    CellListHeader,
    CharShape,
    FaceName,
    IdMappings,
    ParaHeader,
    TableRecord,
    parse_char_shape_runs,
    parse_line_segs,
    serialize_char_shape_runs,
    serialize_line_segs,
)
from pyhangeul.hwp5.tags import Tag

from .corpus import REFERENCES, hwp_files, hwpx_files, params

pytestmark = pytest.mark.corpus

TYPED = {
    Tag.PARA_HEADER: lambda b: ParaHeader.parse(b).to_bytes(),
    Tag.CHAR_SHAPE: lambda b: CharShape.parse(b).to_bytes(),
    Tag.FACE_NAME: lambda b: FaceName.parse(b).to_bytes(),
    Tag.ID_MAPPINGS: lambda b: IdMappings.parse(b).to_bytes(),
    Tag.TABLE: lambda b: TableRecord.parse(b).to_bytes(),
    Tag.PARA_CHAR_SHAPE: lambda b: serialize_char_shape_runs(parse_char_shape_runs(b)),
}


def _open_hwp(path):
    try:
        f = Hwp5File.open(path)
        f.section_streams  # noqa: B018 - raises for distribution documents
        return f
    except PyHangeulError:
        pytest.skip("unsupported")


@pytest.mark.parametrize("path", params(hwp_files()))
def test_typed_records_roundtrip(path):
    f = _open_hwp(path)
    trees = [f.docinfo, *f.sections()]
    for roots in trees:
        for r in (x for root in roots for x in root.walk()):
            if r.tag in TYPED:
                assert TYPED[r.tag](r.payload) == r.payload, r
            elif r.tag == Tag.PARA_LINE_SEG and len(r.payload) % 36 == 0:
                assert serialize_line_segs(parse_line_segs(r.payload)) == r.payload
            elif r.tag == Tag.LIST_HEADER and len(r.payload) >= 34:
                assert CellListHeader.parse(r.payload).to_bytes() == r.payload


def _check_header_counts(r: Record):
    h = ParaHeader.parse(r.payload)
    cs = r.child(Tag.PARA_CHAR_SHAPE)
    ls = r.child(Tag.PARA_LINE_SEG)
    assert h.n_char_shapes == (len(cs.payload) // 8 if cs else 0)
    assert h.n_line_segs == (len(ls.payload) // 36 if ls else 0)


@pytest.mark.parametrize("path", params(hwp_files()))
def test_para_header_counts_match_children(path):
    """The invariants M4's writer must maintain hold in every Hancom-written file."""
    f = _open_hwp(path)
    for roots in f.sections():
        for r in (x for root in roots for x in root.walk()):
            if r.tag == Tag.PARA_HEADER:
                _check_header_counts(r)


def _open_doc(path):
    try:
        return pyhangeul.open(path)
    except PyHangeulError:
        pytest.skip("unsupported")


@pytest.mark.parametrize("path", params(hwp_files() + hwpx_files()))
def test_model_text_is_subsequence_of_extracted_text(path):
    doc = _open_doc(path)
    try:
        lines = doc.text.split("\n")
    except PyHangeulError:
        pytest.skip("unsupported")
    it = iter(pyhangeul.extract_text(path).split("\n"))
    assert all(line in it for line in lines)
    for p in doc.paragraphs:
        assert "".join(r.text for r in p.runs) == p.text
        for r in p.runs:
            r.char_format  # noqa: B018
    for t in doc.tables:
        for c in t.cells:
            assert 0 <= c.row < max(t.rows, 1) and 0 <= c.col < max(t.cols, 1)


def _pairs():
    base = REFERENCES / "hwp2hwpx" / "test"
    if not base.is_dir():
        return []
    return [p.parent for p in sorted(base.rglob("from.hwp")) if p.with_suffix(".hwpx").exists()]


def _merged_runs(doc):
    out = []
    for p in doc.iter_paragraphs():
        merged = []
        for r in p.runs:
            if not r.text:
                continue
            f = r.char_format
            if merged and merged[-1][1] == f:
                merged[-1] = (merged[-1][0] + r.text, f)
            else:
                merged.append((r.text, f))
        out.append(merged)
    return out


@pytest.mark.parametrize(
    "folder",
    [pytest.param(p, id=p.name) for p in _pairs()]
    or [pytest.param(None, marks=pytest.mark.skip(reason="corpus not fetched"))],
)
def test_hwp5_and_hwpx_versions_agree(folder: Path):
    a = pyhangeul.open(folder / "from.hwp")
    b = pyhangeul.open(folder / "from.hwpx")
    assert a.text == b.text
    assert _merged_runs(a) == _merged_runs(b)
    assert [(t.rows, t.cols) for t in a.tables] == [(t.rows, t.cols) for t in b.tables]
    for ta, tb in zip(a.tables, b.tables, strict=True):
        key = lambda c: (c.row, c.col)  # noqa: E731
        assert [(key(c), c.row_span, c.col_span, c.text) for c in sorted(ta.cells, key=key)] == [
            (key(c), c.row_span, c.col_span, c.text) for c in sorted(tb.cells, key=key)
        ]


@pytest.mark.parametrize(
    "folder",
    [pytest.param(p, id=p.name) for p in _pairs()]
    or [pytest.param(None, marks=pytest.mark.skip(reason="corpus not fetched"))],
)
def test_hwp5_and_hwpx_paragraph_formats_agree(folder: Path):
    """Hancom saved each pair from one document: the paragraph formats must read the same."""
    a = pyhangeul.open(folder / "from.hwp")
    b = pyhangeul.open(folder / "from.hwpx")
    fa = [p.para_format for p in a.iter_paragraphs()]
    fb = [p.para_format for p in b.iter_paragraphs()]
    assert fa == fb
