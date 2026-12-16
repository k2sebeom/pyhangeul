import pytest

import pyhangeul
from pyhangeul.units import pt

from .corpus import REFERENCES
from .independent import independent_open
from .oracles import java_available, java_read_results

FORMATS = ["hwp", "hwpx"]
TEMPLATE_STYLES = ["바탕글", "본문", "개요 1", "개요 2", "개요 3", "개요 4", "개요 5", "개요 6"]


@pytest.mark.parametrize("fmt", FORMATS)
def test_template_styles(fmt):
    doc = pyhangeul.new(fmt)
    styles = doc.styles
    assert styles.names[:8] == TEMPLATE_STYLES
    assert styles["Body"] is not None and styles["Body"].name == "본문"
    assert styles["쪽 번호"].kind == "char" and styles["본문"].kind == "para"
    assert styles[0].name == "바탕글" and "개요 1" in styles and "없는 스타일" not in styles
    assert doc.paragraphs[0].style.name == "바탕글"
    with pytest.raises(KeyError):
        styles["없는 스타일"]


def test_both_templates_have_the_same_styles():
    a, b = pyhangeul.new("hwp").styles, pyhangeul.new("hwpx").styles
    assert a.names == b.names
    for x, y in zip(a, b, strict=True):
        if x.kind == "para":
            assert x.para_format == y.para_format, x.name
        assert x.char_format == y.char_format, x.name


@pytest.mark.parametrize("fmt", FORMATS)
def test_apply_style(fmt):
    doc = pyhangeul.new(fmt)
    p = doc.add_paragraph("관련 문서", style="개요 1", bold=True)
    assert p.style.name == "개요 1"
    assert p.para_format == doc.styles["개요 1"].para_format
    assert p.runs[0].bold  # direct format on top of the style's
    assert p.list_marker.kind == "outline"
    q = doc.add_paragraph("직접 서식", size=pt(20))
    q.style = "본문"
    assert q.style.name == "본문" and q.runs[0].size == doc.styles["본문"].size
    assert q.para_format.left == doc.styles["본문"].left
    with pytest.raises(ValueError):
        q.style = "쪽 번호"  # a character style
    back = pyhangeul.open(doc.to_bytes())
    assert [x.style.name for x in back.paragraphs[1:]] == ["개요 1", "본문"]


@pytest.mark.parametrize("fmt", FORMATS)
def test_edit_style_moves_its_paragraphs(fmt):
    doc = pyhangeul.new(fmt)
    plain = doc.add_paragraph("본문 그대로", style="본문")
    direct = doc.add_paragraph("직접 줄 간격", style="본문", line_spacing=130)
    other = doc.add_paragraph("바탕글 문단", style="바탕글")
    run = plain.add_run(" 굵게", bold=True)
    body = doc.styles["본문"]
    body.line_spacing = 200
    body.size = pt(12)
    assert body.line_spacing.value == 200 and body.char_format.size == 1200
    assert plain.line_spacing.value == 200 and plain.runs[0].size == 1200
    assert run.size == 1000  # a run with direct formatting keeps its shape
    assert direct.line_spacing.value == 130  # direct paragraph format kept
    assert direct.runs[0].size == 1200  # its text still used the style's char shape
    # 본문 shared its char shape with 바탕글; 바탕글 is not changed
    assert doc.styles["바탕글"].size == 1000 and other.runs[0].size == 1000
    back = pyhangeul.open(doc.to_bytes())
    assert back.styles["본문"].line_spacing.value == 200
    assert back.paragraphs[1].runs[0].size == 1200


@pytest.mark.parametrize("fmt", FORMATS)
def test_add_style(fmt):
    doc = pyhangeul.new(fmt)
    st = doc.add_style(
        "보도자료 본문", base="바탕글", font="함초롬바탕", size=pt(14), indent=pt(14)
    )
    assert st.name == "보도자료 본문" and st.kind == "para" and st.id == len(doc.styles) - 1
    assert (st.size, st.font, st.indent) == (1400, "함초롬바탕", 1400)
    assert doc.styles["바탕글"].size == 1000
    p = doc.add_paragraph("보도", style=st)
    assert (p.runs[0].size, p.indent) == (1400, 1400)
    with pytest.raises(ValueError):
        doc.add_style("본문")
    with pytest.raises(ValueError):
        doc.add_style("x", base="쪽 번호")
    with pytest.raises(TypeError):
        doc.add_style("y", colour="#FF0000")
    data = doc.to_bytes()
    independent_open(fmt, data)
    back = pyhangeul.open(data)
    assert back.styles["보도자료 본문"].para_format == st.para_format
    assert back.paragraphs[-1].style.name == "보도자료 본문"


def test_hwp5_line_cache_follows_a_style():
    from pyhangeul.hwp5.document import _segs

    doc = pyhangeul.new("hwp")
    doc.add_style("큰 글", size=pt(20), left=pt(10))
    p = doc.add_paragraph("", style="큰 글")
    seg = _segs(p.record)[0]
    assert (seg.vert_size, seg.horz_pos) == (2000, 1000)


@pytest.mark.parametrize("fmt", FORMATS)
def test_validator_flags_bad_styles(fmt):
    doc = pyhangeul.new(fmt)
    if fmt == "hwp":
        doc.docinfo.set_style_refs(1, para=9999)
        doc.docinfo.dirty = True
    else:
        doc.styles["본문"].element.set("charPrIDRef", "999")
    assert any("style" in p.lower() for p in doc.validate())


@pytest.mark.parametrize("fmt", FORMATS)
def test_corpus_pair_styles_agree(fmt):
    pair = REFERENCES / "hwp2hwpx" / "test" / "Multi_Run"
    if not pair.is_dir():
        pytest.skip("corpus not fetched")
    a, b = pyhangeul.open(pair / "from.hwp"), pyhangeul.open(pair / "from.hwpx")
    assert a.styles.names == b.styles.names
    assert [p.style.name for p in a.paragraphs] == [p.style.name for p in b.paragraphs]


@pytest.mark.skipif(not java_available(), reason="needs a JDK and scripts/build-oracles.sh")
def test_java_oracle_reads_styled_documents(tmp_path):
    paths = []
    for fmt in FORMATS:
        doc = pyhangeul.new(fmt)
        doc.add_style("보도자료 본문", size=pt(14), indent=pt(14), align="justify")
        doc.add_paragraph("스타일 문단", style="보도자료 본문")
        doc.styles["본문"].line_spacing = 180
        doc.add_paragraph("본문 문단", style="본문")
        path = tmp_path / f"styled.{fmt}"
        doc.save(path)
        paths.append(path)
    res = java_read_results(paths)
    for path in paths:
        r = res[str(path)]
        assert r.ok, r.text
        assert "스타일 문단" in r.text and "본문 문단" in r.text
        assert r.paras[1].indent == 1400 and r.paras[2].spacing_kind == "PERCENT"
        assert r.paras[2].spacing == 180


def _unnamed_styles(fmt: str) -> bytes:
    """A new document whose last two styles have no names (as some Hancom files have)."""
    doc = pyhangeul.new(fmt)
    if fmt == "hwp":
        import struct

        from pyhangeul.hwp5.structs import Style

        info = doc.docinfo
        for i in (-1, -2):
            rec = info.style_records[i]
            old = Style.parse(rec.payload)
            rec.payload = struct.pack("<HH", 0, 0) + old.rest
            info.styles[i] = Style.parse(rec.payload)
        info.dirty = True
        return doc.to_bytes()
    from .parts import rewrite_hwpx

    def unname(part: bytes) -> bytes:
        from lxml import etree

        root = etree.fromstring(part)
        styles = [e for e in root.iter() if str(e.tag).endswith("}style")]
        for e in styles[-2:]:
            e.set("name", "")
            e.set("engName", "")
        return etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)

    return rewrite_hwpx(doc.to_bytes(), "Contents/header.xml", unname)


@pytest.mark.parametrize("fmt", FORMATS)
def test_several_unnamed_styles_are_allowed(fmt):
    data = _unnamed_styles(fmt)
    doc = pyhangeul.open(data)
    assert doc.validate() == []
    assert doc.styles.names[-2:] == ["", ""] and "" not in doc.styles
    doc.paragraphs[0].text = "고친 글"
    again = pyhangeul.open(doc.to_bytes())
    assert again.validate() == [] and again.styles.names[-2:] == ["", ""]
    if fmt == "hwp":
        converted = pyhangeul.open(pyhangeul.convert(data).data)
        assert converted.validate() == [] and converted.styles.names[-2:] == ["", ""]


@pytest.mark.parametrize("fmt", FORMATS)
def test_named_styles_must_still_differ(fmt):
    doc = pyhangeul.new(fmt)
    with pytest.raises(ValueError):
        doc.add_style("본문")


@pytest.mark.parametrize("fmt", FORMATS)
def test_two_styles_with_one_name_are_allowed(fmt):
    """A government file Hancom wrote has two styles named "Title" (#53)."""
    data = _unnamed_styles(fmt)  # the last two styles unnamed …
    doc = pyhangeul.open(data)
    for s in doc.styles._items[-2:]:  # … then both named "Title"
        if fmt == "hwp":
            import struct

            from pyhangeul.hwp5.structs import Style

            info = doc.docinfo
            i = s.id
            rec = info.style_records[i]
            name = "Title".encode("utf-16-le")
            rec.payload = (
                struct.pack("<H", 5) + name + struct.pack("<H", 0) + Style.parse(rec.payload).rest
            )
            info.styles[i] = Style.parse(rec.payload)
            info.dirty = True
        else:
            s.element.set("name", "Title")
    assert doc.validate() == []
    assert pyhangeul.open(doc.to_bytes()).validate() == []
