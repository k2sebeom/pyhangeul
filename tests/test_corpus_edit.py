"""Seeded random edits over the whole corpus; every result must validate and re-read."""

import io
import random

import pytest

import pyhangeul
from pyhangeul.errors import PyHangeulError
from pyhangeul.hwp5.cfb_check import check_compound_file

from .corpus import hwp_files, hwpx_files, params

pytestmark = pytest.mark.corpus

WORDS = ["가나다", "편집", "Hello", "표", "😀", "a\tb", "줄\n바꿈", "", " "]


def _edit(doc, rng: random.Random) -> list[str]:
    for t in doc.tables[:1]:
        rng.choice(t.cells).text = "셀\n편집"
    paras = list(doc.iter_paragraphs())
    expected = []
    for p in rng.sample(paras, min(3, len(paras))):
        text = rng.choice(WORDS) + rng.choice(WORDS)
        p.text = text
        expected.append(text)
    p = doc.add_paragraph(rng.choice(WORDS))
    p.add_run("굵게", bold=True, size=rng.choice([900, 1000, 1400]))
    p.add_run("색", color=rng.choice(["#FF0000", "#00AA00"]), italic=rng.random() < 0.5)
    return expected


@pytest.mark.parametrize("path", params(hwp_files() + hwpx_files()[::7]))
def test_random_edits_validate_and_reread(path):
    try:
        doc = pyhangeul.open(path)
        doc.text  # noqa: B018 - raises for unsupported content
    except PyHangeulError:
        pytest.skip("unsupported")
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
