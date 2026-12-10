import importlib.util
import io
import random
import sys
import zipfile

import olefile
import pytest

import pyhangeul
from pyhangeul.hwp5.cfb_check import check_compound_file

from .corpus import REFERENCES
from .oracles import java_available, java_read

FORMATS = ["hwp", "hwpx"]


def _build(fmt, rows=3, cols=4):
    d = pyhangeul.new(fmt)
    d.paragraphs[0].text = "표 앞 문단"
    t = d.add_table(rows, cols)
    for r in range(rows):
        for c in range(cols):
            t.cell(r, c).text = f"{r}-{c}"
    d.add_paragraph("표 뒤 문단")
    return d


def _independent_open(fmt, data):
    if fmt == "hwp":
        assert check_compound_file(data) == []
        olefile.OleFileIO(io.BytesIO(data))
        return
    z = zipfile.ZipFile(io.BytesIO(data))
    assert z.infolist()[0].filename == "mimetype"
    src = REFERENCES / "python-hwpx" / "src"
    if src.is_dir() and importlib.util.find_spec("lxml"):
        sys.path.insert(0, str(src))
        from hwpx import HwpxDocument

        HwpxDocument.open(io.BytesIO(data))


@pytest.mark.parametrize("fmt", FORMATS)
def test_add_table_reread(fmt):
    data = _build(fmt).to_bytes()
    _independent_open(fmt, data)
    d = pyhangeul.open(data)
    assert d.validate() == []
    [t] = d.tables
    assert (t.rows, t.cols) == (3, 4)
    assert [[t.cell(r, c).text for c in range(4)] for r in range(3)] == [
        [f"{r}-{c}" for c in range(4)] for r in range(3)
    ]
    assert d.paragraphs[0].text == "표 앞 문단"
    assert d.paragraphs[-1].text == "표 뒤 문단"


def test_both_formats_build_the_same_table():
    a, b = (pyhangeul.open(_build(f).to_bytes()) for f in FORMATS)
    assert a.text == b.text
    ta, tb = a.tables[0], b.tables[0]
    assert (ta.rows, ta.cols) == (tb.rows, tb.cols)
    assert [c.text for c in ta.cells] == [c.text for c in tb.cells]


@pytest.mark.parametrize("fmt", FORMATS)
def test_table_as_last_paragraph_gets_trailing_paragraph(fmt):
    d = pyhangeul.new(fmt)
    n = len(d.paragraphs)
    d.add_table(1, 1)
    d = pyhangeul.open(d.to_bytes())
    # anchor paragraph + the empty paragraph Hancom expects below a table
    assert len(d.paragraphs) == n + 2
    assert d.paragraphs[-1].text == ""


@pytest.mark.parametrize("fmt", FORMATS)
def test_table_rejects_empty_shape(fmt):
    d = pyhangeul.new(fmt)
    with pytest.raises(ValueError):
        d.add_table(0, 2)


@pytest.mark.parametrize("fmt", FORMATS)
def test_random_tables(fmt):
    rng = random.Random(7)
    d = pyhangeul.new(fmt)
    shapes = []
    for _ in range(6):
        rows, cols = rng.randint(1, 6), rng.randint(1, 8)
        t = d.add_table(rows, cols)
        for c in t.cells:
            if rng.random() < 0.6:
                c.text = "\n".join("셀" * rng.randint(1, 5) for _ in range(rng.randint(1, 3)))
        shapes.append((rows, cols, [c.text for c in t.cells]))
        if rng.random() < 0.5:
            d.add_paragraph("사이 문단")
    data = d.to_bytes()
    _independent_open(fmt, data)
    d = pyhangeul.open(data)
    assert d.validate() == []
    assert [(t.rows, t.cols, [c.text for c in t.cells]) for t in d.tables] == shapes


@pytest.mark.skipif(not java_available(), reason="oracles not built (scripts/build-oracles.sh)")
def test_java_oracle_reads_tables(tmp_path):
    paths = []
    for fmt in FORMATS:
        p = tmp_path / f"table.{fmt}"
        _build(fmt).save(p)
        paths.append(p)
    res = java_read(paths)
    for p in paths:
        ok, text = res[str(p)]
        assert ok, text
        for r in range(3):
            for c in range(4):
                assert f"{r}-{c}" in text
