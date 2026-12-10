import importlib.util
import io
import sys
import zipfile

import olefile
import pytest

import pyhangeul
from pyhangeul.hwp5.cfb_check import check_compound_file
from pyhangeul.units import pt

from .corpus import REFERENCES, ROOT


@pytest.mark.parametrize("fmt", ["hwp", "hwpx"])
def test_new_document_is_empty_and_valid(fmt):
    d = pyhangeul.new(fmt)
    assert d.text == ""
    assert len(d.paragraphs) == 1
    assert d.validate() == []


def test_unknown_format():
    with pytest.raises(ValueError):
        pyhangeul.new("docx")


def test_templates_share_defaults():
    a, b = pyhangeul.new("hwp"), pyhangeul.new("hwpx")
    fa = a.paragraphs[0].runs[0].char_format
    fb = b.paragraphs[0].runs[0].char_format
    assert fa == fb


def _build(fmt):
    d = pyhangeul.new(fmt)
    d.paragraphs[0].text = "보고서 제목"
    d.paragraphs[0].runs[0].set_format(bold=True, size=pt(20))
    p = d.add_paragraph("본문은 ")
    p.add_run("강조", italic=True, color="#C00000")
    p.add_run("와 함께 씁니다.\t탭 뒤\n줄바꿈 뒤")
    for i in range(3):
        d.add_paragraph(f"항목 {i + 1}")
    return d


@pytest.mark.parametrize("fmt", ["hwp", "hwpx"])
def test_build_from_blank_and_reread(fmt):
    data = _build(fmt).to_bytes()
    if fmt == "hwp":
        assert check_compound_file(data) == []
        olefile.OleFileIO(io.BytesIO(data))
    else:
        z = zipfile.ZipFile(io.BytesIO(data))
        assert z.infolist()[0].filename == "mimetype"
        src = REFERENCES / "python-hwpx" / "src"
        if src.is_dir() and importlib.util.find_spec("lxml"):
            sys.path.insert(0, str(src))
            from hwpx import HwpxDocument

            HwpxDocument.open(io.BytesIO(data))
    d = pyhangeul.open(data)
    assert d.validate() == []
    assert d.text.split("\n") == [
        "보고서 제목",
        "본문은 강조와 함께 씁니다.\t탭 뒤",
        "줄바꿈 뒤",
        "항목 1",
        "항목 2",
        "항목 3",
    ]
    title = d.paragraphs[0].runs[0].char_format
    assert title.bold and title.size == 2000


def test_both_formats_build_the_same_document():
    a, b = (pyhangeul.open(_build(f).to_bytes()) for f in ("hwp", "hwpx"))
    assert a.text == b.text
    for pa, pb in zip(a.paragraphs, b.paragraphs, strict=True):
        assert [(r.text, r.char_format) for r in pa.runs if r.text] == [
            (r.text, r.char_format) for r in pb.runs if r.text
        ]


@pytest.mark.skipif(not (REFERENCES / "hwp2hwpx" / "test").is_dir(), reason="corpus not fetched")
def test_templates_are_reproducible():
    sys.path.insert(0, str(ROOT / "scripts"))
    import make_templates

    tdir = ROOT / "src" / "pyhangeul" / "templates"
    assert make_templates.build_hwp() == (tdir / "blank.hwp").read_bytes()
    assert make_templates.build_hwpx() == (tdir / "blank.hwpx").read_bytes()
