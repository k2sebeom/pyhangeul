"""Seeded random edits over the whole corpus; every result must validate and re-read."""

import contextlib
import io
import random

import pytest

import pyhangeul
from pyhangeul import Placement
from pyhangeul.errors import PyHangeulError
from pyhangeul.hwp5.cfb_check import check_compound_file
from pyhangeul.model import PageType

from .corpus import REFERENCES, hwp_files, hwpx_files, params, skip_read_only
from .oracles import java_available, java_read_results
from .test_picture import png

pytestmark = pytest.mark.corpus

PNG = png(3, 2)
FOOTER = "꼬리말편집"
WORDS = ["가나다", "편집", "Hello", "표", "😀", "a\tb", "줄\n바꿈", "", " "]


def _add_footer(doc, text: str) -> bool:
    """Add a footer for a page type the first paragraph does not define yet."""
    used = {f.page for f in doc.paragraphs[0].headers_footers if f.is_footer}
    free = [p for p in PageType if p not in used]
    if free:
        doc.add_footer(text, page=free[0])
    return bool(free)


def _merge_or_split(t, rng: random.Random) -> None:
    """Split a merged cell of a Hancom table, or merge two neighbours."""
    merged = [c for c in t.cells if c.row_span > 1 or c.col_span > 1]
    if merged and rng.random() < 0.5:
        rng.choice(merged).split()
        return
    for c in rng.sample(t.cells, len(t.cells)):
        down = rng.random() < 0.5
        try:
            if down:
                t.merge(c.row, c.col, c.row + c.row_span, c.col)
            else:
                t.merge(c.row, c.col, c.row, c.col + c.col_span)
            return
        except (ValueError, IndexError):
            continue


def _edit(doc, rng: random.Random) -> list[str]:
    for f in list(doc.fields)[:2]:  # fill Hancom's click-here fields
        with contextlib.suppress(ValueError):  # fields over several paragraphs can't be set
            f.value = "필드채움"
    for t in doc.tables[:1]:
        _merge_or_split(t, rng)
        rng.choice(t.cells).text = "셀\n편집"
    paras = list(doc.iter_paragraphs())
    expected = []
    for p in rng.sample(paras, min(3, len(paras))):
        text = rng.choice(WORDS) + rng.choice(WORDS)
        p.text = text
        expected.append(text)
    body = doc.paragraphs
    for p in rng.sample(body, min(2, len(body))):  # paragraph formats on Hancom's own shapes
        p.set_para_format(
            align=rng.choice(["left", "center", "right", "justify"]),
            indent=rng.choice([-1400, 0, 1400]),
            space_before=rng.choice([0, 600]),
            line_spacing=rng.choice([130, 160, 200]),
        )
    para_styles = [st for st in doc.styles if st.kind == "para"]
    if para_styles and body:  # styles: apply one, edit one, add one
        rng.choice(body).style = rng.choice(para_styles)
        para_styles[0].set_para_format(space_after=rng.choice([0, 300]))
        if "편집스타일" not in doc.styles and len(doc.styles) < 255:
            doc.add_style("편집스타일", base=para_styles[0], size=rng.choice([1100, 1300]))
            doc.add_paragraph("스타일 문단", style="편집스타일")
    for obj in [*doc.tables[:1], *doc.pictures[:1]]:
        obj.placement = rng.choice([Placement.inline(), Placement(wrap="square"), Placement()])
    if _add_footer(doc, FOOTER):
        expected.append(FOOTER)
    doc.add_picture(PNG)
    p = doc.add_paragraph(rng.choice(WORDS))
    p.add_run("굵게", bold=True, size=rng.choice([900, 1000, 1400]))
    narrow = {"spacing": rng.choice([-8, -3]), "ratio": rng.choice([90, 100])}
    p.add_run("좁게", shade_color="#FFFF00", **narrow)
    p.add_run("색", color=rng.choice(["#FF0000", "#00AA00"]), italic=rng.random() < 0.5)
    return expected


def _has_free_footer(path) -> bool:
    used = {f.page for f in pyhangeul.open(path).paragraphs[0].headers_footers if f.is_footer}
    return len(used) < len(PageType)


@pytest.mark.parametrize("path", params(hwp_files() + hwpx_files()[::7]))
def test_random_edits_validate_and_reread(path):
    try:
        doc = pyhangeul.open(path)
        doc.text  # noqa: B018 - raises for unsupported content
    except PyHangeulError:
        pytest.skip("unsupported")
    skip_read_only(doc)
    if doc.validate():
        pytest.skip("original already violates an invariant")
    try:
        expected = _edit(doc, random.Random(path.name))
    except PyHangeulError:
        pytest.skip("document lacks what the edit needs")
    data = doc.to_bytes()  # validates
    if doc.format == "hwp5":
        assert check_compound_file(data) == []
    again = pyhangeul.open(io.BytesIO(data).getvalue())
    assert again.validate() == []
    lines = again.text
    for t in expected:
        assert t.replace("\r", "") in lines
    assert again.paragraphs[-1].runs[-1].text == "색"
    assert again.paragraphs[-2].pictures[-1].data == PNG


@pytest.mark.skipif(not java_available(), reason="oracles not built (scripts/build-oracles.sh)")
def test_java_oracle_reads_edited_corpus(tmp_path):
    """hwplib / hwpxlib must read every edited file whose original they could read."""
    originals, outputs = [], []
    for i, path in enumerate(hwp_files() + hwpx_files()[::7]):
        try:
            doc = pyhangeul.open(path)
            doc.text  # noqa: B018
            if doc.validate():
                continue
            _edit(doc, random.Random(path.name))
            t = doc.add_table(2, 2)
            t.cell(1, 1).text = "오라클표"
            data = doc.to_bytes()
        except PyHangeulError:
            continue
        out = tmp_path / f"{i}{path.suffix.lower()}"
        out.write_bytes(data)
        originals.append(path)
        outputs.append(out)
    if not originals:
        pytest.skip("corpus not fetched")
    res = java_read_results(originals + outputs)
    bad = []
    for src, out in zip(originals, outputs, strict=True):
        if str(src) not in res or not res[str(src)].ok:
            continue  # the oracle cannot read the Hancom original either
        ok, text, pics, hfs, *_ = res.get(str(out), (False, "no answer", [], [], [], [], []))
        name = str(src.relative_to(REFERENCES))
        if not ok:
            bad.append((name, text[:200]))
        elif "오라클표" not in text or "굵게" not in text:
            bad.append((name, "edit text missing"))
        elif not any(n == len(PNG) for *_, n in pics):
            bad.append((name, f"new picture not found: {pics[-3:]}"))
        elif _has_free_footer(src) and not any(t == FOOTER for _, _, t in hfs):
            bad.append((name, f"new footer not found: {hfs}"))
    assert not bad, bad[:10]
