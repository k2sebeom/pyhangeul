"""HWPX save determinism and the PrvText preview (#14)."""

import io
import zipfile

import pytest

import pyhangeul
from pyhangeul.hwpx.preview import preview_text

from .corpus import hwp_files, hwpx_files
from .independent import independent_open
from .test_picture import png


def _build():
    d = pyhangeul.new("hwpx")
    d.paragraphs[0].text = "보도자료"
    d.add_paragraph("탭\t뒤")
    t = d.add_table(2, 2)
    t.cell(0, 0).text = "보도 시점"
    t.cell(0, 1).text = "2026. 11. 26.(목)\n11:00"
    d.add_picture(png(16, 16))
    d.add_paragraph("끝")
    return d


def test_same_script_same_bytes():
    assert _build().to_bytes() == _build().to_bytes()


def test_new_entries_use_the_package_timestamp():
    z = zipfile.ZipFile(io.BytesIO(_build().to_bytes()))
    assert {i.date_time for i in z.infolist()} == {(1980, 1, 1, 0, 0, 0)}
    assert any(n.startswith("BinData/") for n in z.namelist())


def test_preview_text_follows_the_body():
    data = _build().to_bytes()
    independent_open("hwpx", data)
    z = zipfile.ZipFile(io.BytesIO(data))
    assert z.read("Preview/PrvText.txt").decode("utf-8") == (
        "보도자료\r\n탭 뒤\r\n<보도 시점><2026. 11. 26.(목) 11:00>\r\n<><>\r\n\r\n\r\n끝\r\n"
    )
    # the template's preview image would show an empty page: it is dropped
    assert "Preview/PrvImage.png" not in z.namelist()
    assert pyhangeul.open(data).validate() == []


def test_unedited_document_keeps_its_previews():
    blank = pyhangeul.new("hwpx")
    before = {n: blank.pkg.read(n) for n in blank.pkg.names()}
    d = pyhangeul.open(blank.to_bytes())
    assert {n: d.pkg.read(n) for n in d.pkg.names()} == before


@pytest.mark.parametrize("fmt", ["hwp", "hwpx"])
def test_preview_is_cut_and_closes_open_cells(fmt):
    d = pyhangeul.new(fmt)
    d.paragraphs[0].text = "가" * 1000
    d.add_table(1, 1).cell(0, 0).text = "나" * 100
    text = d.preview_text
    assert len(text) == 1022
    assert text.endswith("나>")
    assert text.count("<") == text.count(">") == 1


@pytest.mark.parametrize("fmt", ["hwp", "hwpx"])
def test_preview_rows_start_at_the_first_column(fmt):
    d = pyhangeul.new(fmt)
    d.paragraphs[0].text = ""
    t = d.add_table(2, 3)
    for c in t.cells:
        c.text = f"{c.row}{c.col}"
    assert d.preview_text.startswith("\r\n<00><01><02>\r\n<10><11><12>\r\n")


def test_hwp5_preview_follows_the_body():
    d = pyhangeul.new("hwp")
    d.paragraphs[0].text = "보도자료"
    d.add_table(1, 2).cell(0, 1).text = "가\n나"
    data = d.to_bytes()
    independent_open("hwp", data)
    d = pyhangeul.open(data)
    assert d.file.preview_text == "보도자료\r\n<><가 나>\r\n\r\n"
    assert d.file.exists("PrvImage")


def test_both_formats_write_the_same_preview():
    a, b = (_build_in(f) for f in ("hwp", "hwpx"))
    assert a.preview_text == b.preview_text


def _build_in(fmt):
    d = pyhangeul.new(fmt)
    d.paragraphs[0].text = "제목\t탭"
    t = d.add_table(2, 2)
    t.cell(1, 0).text = "셀\n둘째 문단"
    t.cell(0, 1).paragraphs[0].insert_table_after(1, 2).cell(0, 1).text = "안"
    d.add_paragraph("끝")
    return pyhangeul.open(d.to_bytes())


_CORPUS = hwpx_files()


@pytest.mark.skipif(not _CORPUS, reason="corpus not fetched")
def test_preview_matches_hancom_on_the_corpus():
    """Calibration: our preview equals the one Hancom saved for most corpus files (91% when
    written; the rest differ in how Hancom drops some empty paragraphs)."""
    same = total = 0
    for path in _CORPUS:
        try:
            saved = zipfile.ZipFile(path).read("Preview/PrvText.txt").decode("utf-8")
            d = pyhangeul.open(path)
            mine = preview_text([s.root for s in d.sections])
        except Exception:
            continue
        total += 1
        same += mine == saved
    assert total > 1000
    assert same / total > 0.88


@pytest.mark.skipif(not hwp_files(), reason="corpus not fetched")
def test_hwp5_preview_matches_hancom_on_the_corpus():
    """Calibration for HWP 5 (92% exact when written)."""
    from pyhangeul.hwp5.preview import preview_text as hwp5_preview

    same = total = 0
    for path in hwp_files():
        try:
            d = pyhangeul.open(path)
            saved = d.file.preview_text
            mine = hwp5_preview([s.roots for s in d.sections])
        except Exception:
            continue
        if saved is None:
            continue
        total += 1
        same += mine == saved
    assert total > 100
    assert same / total > 0.88


@pytest.mark.parametrize("fmt", ["hwp", "hwpx"])
def test_new_object_ids_are_reproducible(fmt):
    def build():
        d = pyhangeul.new(fmt)
        d.add_table(1, 2)
        d.add_picture(png(4, 4))
        d.add_table(2, 1)
        return d.to_bytes()

    assert build() == build()
