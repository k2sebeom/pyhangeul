"""HWP 5 → HWPX conversion: Hancom pairs, the whole corpus, independent readers, the API."""

import difflib
import io
import random
import struct
import zipfile
from collections import Counter

import pytest
from lxml import etree

import pyhangeul
from pyhangeul import PageNumber, Placement
from pyhangeul.conversion import Conversion, convert, hwp5_to_hwpx
from pyhangeul.conversion._util import BORDER_TYPES, color
from pyhangeul.conversion.controls import _compose_text
from pyhangeul.conversion.shapes import f32
from pyhangeul.errors import PyHangeulError, UnsupportedFileError
from pyhangeul.hwp5.file import Hwp5File
from pyhangeul.hwp5.tags import Tag

from .corpus import REFERENCES, hwp_files, params
from .independent import independent_open
from .oracles import java_available, java_read_results
from .test_corpus_edit import _edit
from .test_picture import png

HP = "{http://www.hancom.co.kr/hwpml/2011/paragraph}"
PAIRS = REFERENCES / "hwp2hwpx" / "test"
_SINGLE = frozenset((0, 10, 13, 24, 25, 26, 27, 28, 29, 30, 31))


def _hwp5_chars(f: Hwp5File) -> Counter:
    """Every text code unit of every paragraph (body, cells, boxes, notes, master pages)."""
    out = Counter()
    for roots in f.sections():
        for r in roots:
            for rec in r.walk():
                if rec.tag != Tag.PARA_TEXT:
                    continue
                d = rec.payload
                units = struct.unpack(f"<{len(d) // 2}H", d[: len(d) // 2 * 2])
                i = 0
                while i < len(units):
                    u = units[i]
                    if u >= 32:
                        out[u] += 1
                    i += 1 if u >= 32 or u in _SINGLE else 8
    return out


def _part_texts(data: bytes) -> dict[str, str]:
    """``hp:t`` text of each section and master page part."""
    z = zipfile.ZipFile(io.BytesIO(data))
    out = {}
    for name in z.namelist():
        if name.startswith(("Contents/section", "Contents/masterpage")):
            root = etree.fromstring(z.read(name))
            out[name] = "".join(
                (t.text or "") + "".join(c.tail or "" for c in t) for t in root.iter(HP + "t")
            )
    return out


def _hwpx_chars(data: bytes) -> Counter:
    out = Counter()
    for s in _part_texts(data).values():
        b = s.encode("utf-16-le", "surrogatepass")
        out.update(struct.unpack(f"<{len(b) // 2}H", b))
    return out


def _convertible(path) -> Hwp5File | None:
    try:
        f = Hwp5File(path.read_bytes())
    except PyHangeulError:
        return None
    return None if f.header.distribution else f  # read-only (#56)


# -- the Hancom pairs ---------------------------------------------------------------


def _local(tag: str) -> str:
    return tag.split("}")[-1]


def _default_branch(root):
    """Replace each hp:switch by its HwpUnitChar case (the pairs are xml 1.4, no switches)."""
    for sw in list(root.iter("{*}switch")):
        parent, case = sw.getparent(), sw.find("{*}case")
        i = parent.index(sw)
        parent.remove(sw)
        for k, child in enumerate(list(case) if case is not None else []):
            parent.insert(i + k, child)
    return root


def _score(a, b, tot: list[int]) -> None:
    for k in set(a.attrib) | set(b.attrib):
        tot[1] += 1
        tot[0] += a.get(k) == b.get(k)
    ca, cb = list(a), list(b)
    sm = difflib.SequenceMatcher(
        None, [_local(c.tag) for c in ca], [_local(c.tag) for c in cb], autojunk=False
    )
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            for x, y in zip(ca[i1:i2], cb[j1:j2], strict=True):
                _score(x, y, tot)
        else:
            tot[1] += (i2 - i1) + (j2 - j1)


def _pairs() -> list:
    if not PAIRS.is_dir():
        return []
    return sorted(
        p for p in PAIRS.iterdir() if (p / "from.hwp").exists() and (p / "from.hwpx").exists()
    )


@pytest.mark.parametrize("pair", params(_pairs()))
def test_hancom_pair(pair):
    """Same text as Hancom's own HWPX in every part; attributes close to Hancom's."""
    got = convert(pair / "from.hwp")
    assert got.warnings == []
    expected = (pair / "from.hwpx").read_bytes()
    assert _part_texts(got.data) == _part_texts(expected)
    exp_zip, got_zip = zipfile.ZipFile(io.BytesIO(expected)), zipfile.ZipFile(io.BytesIO(got.data))
    # The pairs were saved by Hancom 2014 (xml 1.4); we write the 2022+ form (secPr in its
    # own run, ten numbering levels, textDir), so a few attributes differ by design.
    for part, floor in (("Contents/header.xml", 0.9), ("Contents/section0.xml", 0.8)):
        tot = [0, 0]
        _score(
            _default_branch(etree.fromstring(exp_zip.read(part))),
            _default_branch(etree.fromstring(got_zip.read(part))),
            tot,
        )
        assert tot[0] / tot[1] >= floor, (part, tot)


def test_hancom_pairs_overall_attribute_match():
    pairs = _pairs()
    if not pairs:
        pytest.skip("corpus not fetched")
    tot = [0, 0]
    for pair in pairs:
        exp = zipfile.ZipFile(pair / "from.hwpx")
        got = zipfile.ZipFile(io.BytesIO(convert(pair / "from.hwp").data))
        for name in exp.namelist():
            if name.startswith("Contents/") and name.endswith(".xml") and name in got.namelist():
                _score(
                    _default_branch(etree.fromstring(exp.read(name))),
                    _default_branch(etree.fromstring(got.read(name))),
                    tot,
                )
    assert tot[0] / tot[1] >= 0.98, tot


def test_text_art_and_picture_effects_as_hancom_writes_them():
    if not PAIRS.is_dir():
        pytest.skip("corpus not fetched")

    def element(data: bytes, tag: str) -> list[bytes]:
        root = etree.fromstring(zipfile.ZipFile(io.BytesIO(data)).read("Contents/section0.xml"))
        return [etree.tostring(e) for e in root.iter(HP + tag)]

    # whole pictures (colour inversion, border, child order) and the shear-shadowed
    # rectangle's outer margin (#41)
    for name, tag in (("textart", "textart"), ("picture", "pic"), ("rectangle", "rect")):
        exp = element((PAIRS / name / "from.hwpx").read_bytes(), tag)
        assert exp and element(convert(PAIRS / name / "from.hwp").data, tag) == exp


# -- the whole corpus ---------------------------------------------------------------


@pytest.mark.corpus
@pytest.mark.parametrize("path", params(hwp_files()))
def test_corpus_converts_without_loss(path):
    f = _convertible(path)
    if f is None:
        pytest.skip("unsupported")
    result = convert(path.read_bytes())  # validates
    assert result.warnings == []
    largest = max(i.file_size for i in zipfile.ZipFile(io.BytesIO(result.data)).infolist())
    if largest < 64 * 2**20:  # python-hwpx refuses bigger XML parts (a security limit)
        independent_open("hwpx", result.data)
    missing = _hwp5_chars(f) - _hwpx_chars(result.data)
    assert not missing, "".join(chr(c) for c in list(missing)[:40])
    if path.stat().st_size > 2_000_000:
        return  # editing big_file.hwp takes too long here
    doc = pyhangeul.open(result.data)
    expected = _edit(doc, random.Random(path.name))
    again = pyhangeul.open(doc.to_bytes())  # validates
    for t in expected:
        assert t.replace("\r", "") in again.text


@pytest.mark.corpus
@pytest.mark.skipif(not java_available(), reason="oracles not built (scripts/build-oracles.sh)")
def test_java_oracle_reads_converted_corpus_alike(tmp_path):
    """hwpxlib's view of each converted file matches hwplib's view of the original."""
    pairs = []
    for i, path in enumerate(hwp_files()):
        if _convertible(path) is None:
            continue
        out = tmp_path / f"{i}.hwpx"
        out.write_bytes(convert(path.read_bytes()).data)
        pairs.append((path, out))
    res = java_read_results([p for p, _ in pairs] + [o for _, o in pairs])

    def tables(r):  # hwpxlib knows no border types past SLIM_THICK_SLIM (3D, wave …)
        return [
            (
                t.depth,
                t.rows,
                t.cols,
                t.width,
                t.cells,
                [[b if 0 <= b <= 11 else -1 for b, *_ in c.borders] for c in t.formats],
            )
            for t in r.tables
        ]

    def pages(r):  # the page number position/format use each library's own names
        return [(p.width, p.height, p.landscape, p.margins, p.start_page) for p in r.pages]

    bad = []
    for src, out in pairs:
        a, b = res.get(str(src)), res.get(str(out))
        if a is None or not a.ok:
            continue  # hwplib cannot read the original
        name = str(src.relative_to(REFERENCES))
        if b is None or not b.ok:
            bad.append((name, b.text[:200] if b else "no answer"))
            continue
        checks = {
            "pictures": ([p[1:] for p in a.pictures], [p[1:] for p in b.pictures]),
            "headers/footers": (a.headers_footers, b.headers_footers),
            "tables": (tables(a), tables(b)),
            "pages": (pages(a), pages(b)),
            "breaks": (a.breaks, b.breaks),
            "placement": (a.places, b.places),
            "chars": (a.chars, b.chars),
        }
        if Hwp5File(src.read_bytes()).header.version.to_int() >= 0x05000205:
            # older files keep the line spacing kind in attr1, which hwplib does not read
            checks["paras"] = (a.paras, b.paras)
        bad += [(name, what) for what, (x, y) in checks.items() if x != y]
    assert not bad, bad[:10]


# -- the API -------------------------------------------------------------------------


def _press_release_hwp5():
    """A small 보도자료-like document built from scratch in HWP 5."""
    doc = pyhangeul.new("hwp")
    doc.paragraphs[0].text = "보도자료"
    doc.paragraphs[0].set_para_format(align="center")
    t = doc.add_table(2, 2)
    t.cell(0, 0).text = "보도일시"
    t.cell(0, 1).text = "2026. 12. 14.(월) 조간"
    t.cell(1, 0).text = "담당부서"
    t.cell(1, 1).text = "디지털정부과"
    p = doc.add_paragraph("□ 정부는 HWPX 전환을 지원한다.")
    p.add_run(" (굵게)", bold=True)
    doc.add_paragraph("○ 기존 HWP 문서를 그대로 옮긴다.")
    doc.add_picture(png(4, 3), placement=Placement(wrap="square"))
    doc.add_header("머리말")
    doc.add_footer("꼬리말")
    doc.sections[0].page_number = PageNumber()
    return doc


def test_save_as_hwpx_keeps_content(tmp_path):
    doc = _press_release_hwp5()
    warnings = doc.save_as(tmp_path / "out.hwpx")
    assert warnings == []
    out = pyhangeul.open(tmp_path / "out.hwpx")
    assert out.format == "hwpx" and out.validate() == []
    independent_open("hwpx", (tmp_path / "out.hwpx").read_bytes())
    assert out.paragraphs[0].text == "보도자료"
    assert out.paragraphs[0].para_format.align == doc.paragraphs[0].para_format.align
    t = out.tables[0]
    assert (t.cell(0, 1).text, t.cell(1, 1).text) == ("2026. 12. 14.(월) 조간", "디지털정부과")
    assert any(r.text == " (굵게)" and r.char_format.bold for p in out.paragraphs for r in p.runs)
    assert out.pictures[0].data == png(4, 3)
    assert out.pictures[0].placement.wrap == "square"
    assert [h.text for h in out.headers] == ["머리말"]
    assert [f.text for f in out.footers] == ["꼬리말"]
    assert out.sections[0].page_number == PageNumber()
    assert out.sections[0].page_size == doc.sections[0].page_size
    assert out.sections[0].margins == doc.sections[0].margins
    # the converted document can be edited and saved like any HWPX document
    out.paragraphs[0].text = "보도자료(수정)"
    out.add_paragraph("추가 문단")
    again = pyhangeul.open(out.to_bytes())
    assert again.paragraphs[0].text == "보도자료(수정)"


def test_save_as_by_suffix(tmp_path):
    doc = _press_release_hwp5()
    assert doc.save_as(tmp_path / "same.hwp") == []
    assert pyhangeul.open(tmp_path / "same.hwp").format == "hwp5"
    with pytest.raises(ValueError):
        doc.save_as(tmp_path / "x.docx")
    hwpx = doc.to_hwpx()
    assert hwpx.conversion_warnings == []
    assert hwpx.save_as(tmp_path / "again.hwpx") == []
    with pytest.raises(UnsupportedFileError):
        hwpx.save_as(tmp_path / "back.hwp")


def test_convert_function(tmp_path):
    src = tmp_path / "in.hwp"
    _press_release_hwp5().save(src)
    result = pyhangeul.convert(src, tmp_path / "out.hwpx")
    assert isinstance(result, Conversion) and result.lossless
    assert (tmp_path / "out.hwpx").read_bytes() == result.data
    assert pyhangeul.convert(src.read_bytes()).data == result.data  # deterministic
    with pytest.raises(UnsupportedFileError):
        pyhangeul.convert(result.data)  # already HWPX


def test_unconvertible_controls_are_reported():
    from pyhangeul.hwp5.records import Record

    f = Hwp5File(pyhangeul.new("hwp").to_bytes())
    stream = f.section_streams[0]
    roots = f.sections()[0]
    para = roots[0]
    # an extended control the converter does not know, holding a paragraph with text
    ctrl = Record(Tag.CTRL_HEADER, para.level + 1, b"zzzz"[::-1] + bytes(8))
    ctrl.children = [Record(Tag.PARA_TEXT, para.level + 2, "숨은글\r".encode("utf-16-le"))]
    first = next(i for i, r in enumerate(para.children) if r.tag == Tag.CTRL_HEADER)
    para.children.insert(first, ctrl)
    marker = struct.pack("<H", 16) + b"zzzz"[::-1] + bytes(8) + struct.pack("<H", 16)
    text = next(r for r in para.children if r.tag == Tag.PARA_TEXT)
    text.payload = marker + text.payload
    f.set_records(stream, roots)
    result = hwp5_to_hwpx(f)
    assert result.warnings == ["control 'zzzz': 1 not converted, 1 with text that is lost"]
    assert not result.lossless
    assert pyhangeul.open(result.data).validate() == []


def test_value_helpers():
    assert color(0x00563412) == "#123456"
    assert color(0xFFFFFFFF) == "none"
    assert color(0xFF000000) == "#FF000000"
    assert [f32(v) for v in (0.5, 600.0, -0.25, 0.997, 1.75, 0.0)] == [
        "0.5", "600", "-0.25", "0.997", "1.75", "0",
    ]  # fmt: skip
    assert _compose_text("◯원", 1) == "원"
    assert _compose_text("　abc", 0) == "abc"
    assert _compose_text("ABC", 0) == "ABC"
    assert _compose_text("◯①", 1) == "1"


def test_border_type_names_are_hancoms():
    """Border/line type names past SLIM_THICK_SLIM: the OWPML schema's (WAVE, DOUBLEWAVE)
    and those Hancom writes for the 3D kinds (seen in Hancom-saved corpus files)."""
    assert BORDER_TYPES[12:] == ("WAVE", "DOUBLEWAVE", "THICK3D", "THICKREV3D", "3D", "REV3D")
    xsd = REFERENCES / "python-hwpx" / "src" / "hwpx" / "tools" / "_schemas" / "owpml-core.xsd"
    if xsd.exists():
        text = xsd.read_text("utf-8")
        for name in BORDER_TYPES[:14]:
            assert f'value="{name}"' in text


@pytest.mark.skipif(not java_available(), reason="oracles not built (scripts/build-oracles.sh)")
def test_java_oracle_reads_converted_document(tmp_path):
    doc = _press_release_hwp5()
    src, out = tmp_path / "in.hwp", tmp_path / "out.hwpx"
    doc.save(src)
    pyhangeul.convert(src, out)
    res = java_read_results([src, out])
    a, b = res[str(src)], res[str(out)]
    assert a.ok and b.ok, b.text
    assert "보도자료" in b.text and "디지털정부과" in b.text
    assert [p[1:] for p in a.pictures] == [p[1:] for p in b.pictures]
    assert [t[:5] for t in a.tables] == [t[:5] for t in b.tables]
    assert a.paras == b.paras and a.chars == b.chars
    assert [hf[2] for hf in a.headers_footers] == [hf[2] for hf in b.headers_footers]


def test_odd_negative_margin_in_char_units():
    """An odd margin converts to CHAR units, case value floored as Hancom writes it (a
    default of -399 is case -200): truncating made -945 fail validation (#61)."""
    d = pyhangeul.new("hwp")
    p = d.add_paragraph("내어쓰기", indent=-1000)
    rec = d.docinfo._para_shape_records()[p.para_shape_id]
    payload = bytearray(rec.payload)
    struct.pack_into("<i", payload, 12, -945)  # an odd raw value, as Hancom may store it
    rec.payload = bytes(payload)
    d.docinfo.__dict__.pop("_pf_cache", None)
    src = d.to_bytes(validate=False)
    out = pyhangeul.open(convert(src).data)
    assert out.validate() == []
    want = pyhangeul.open(src).paragraphs[-1].para_format.indent
    assert out.paragraphs[-1].para_format.indent == want == -473  # -945 / 2, floored


def test_cell_without_border_fill():
    """Hancom 5.0.1.6 writes cells with border fill 0 (none; the viewer draws no border or
    fill of their own): such a file validates, saves and converts (#66)."""
    d = pyhangeul.new("hwp")
    t = d.add_table(2, 2)
    c = t.cell(0, 1)
    props = c.props
    props.border_fill_id = 0
    c._write(props)
    d = pyhangeul.open(d.to_bytes())
    assert d.validate() == [] and d.tables[0].cell(0, 1).props.border_fill_id == 0
    out = pyhangeul.open(convert(d.to_bytes()).data)
    assert out.validate() == []
    assert out.tables[0].cell(0, 1).element.get("borderFillIDRef") == "1"  # the empty one
