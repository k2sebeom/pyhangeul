"""``to_html`` against Hancom's own PDF, pixel by pixel (#48).

Each case of ``tests/render/cases.py`` is built, rendered with ``to_html`` (the pinned Nanum
fonts as ``@font-face``), printed by headless Chromium and compared with the PDF the Hancom
viewer printed of the same file (``tests/render/expected``, made by
``scripts/render-fixtures.py``). The Hancom viewer is not needed here.

- The page count must match.
- The scores must not get worse than ``tests/render/baselines.json`` (a ratchet): set
  ``PYHANGEUL_UPDATE_BASELINES=1`` to record better ones (or the first ones).
- A reference made from different bytes than the case builds now is stale: skipped with a
  note to print it again.

Overlays of the differences are written to ``.render-test/``.
"""

from __future__ import annotations

import hashlib
import os

import pytest

from .render import pixels
from .render.cases import CASES, FORMATS, build

pytest.importorskip("playwright")
pytest.importorskip("pypdfium2")

SLACK = 0.002  # page score noise between runs
UPDATE = os.environ.get("PYHANGEUL_UPDATE_BASELINES") == "1"
KEYS = [f"{name}.{fmt}" for name in CASES for fmt in FORMATS]


@pytest.fixture(scope="module")
def chromium():
    try:
        browser = pixels.Chromium()
    except Exception as e:  # Chromium not installed (playwright install chromium)
        pytest.skip(f"no Chromium: {str(e).splitlines()[0]}")
    yield browser
    browser.close()


@pytest.fixture(scope="module")
def fonts():
    return pixels.font_set()


@pytest.fixture(scope="module")
def baselines():
    data = pixels.baselines()
    yield data
    if UPDATE:
        pixels.save_baselines(data)


@pytest.mark.parametrize("key", KEYS)
def test_html_looks_like_hancom(key, chromium, fonts, baselines):
    import pyhangeul

    name, fmt = key.rsplit(".", 1)
    data = build(name, fmt)
    ref = pixels.manifest().get(key)
    expected = pixels.EXPECTED / f"{key}.pdf"
    if ref is None or not expected.exists():
        pytest.skip("no reference PDF: run scripts/render-fixtures.py")
    if ref["sha256"] != hashlib.sha256(data).hexdigest():
        pytest.skip(f"stale reference: run scripts/render-fixtures.py {name}")
    html = pyhangeul.open(data).to_html(fonts=fonts)
    actual = chromium.pdf(html, pixels.OUT / f"{key}.pdf")
    got = pixels.compare(expected, actual, pixels.OUT / "diff")
    pages = (got.pages_actual, got.pages_expected)
    assert pages[0] == pages[1], f"{pages[0]} pages, Hancom has {pages[1]}"
    base = baselines.get(key)
    if base is None:
        assert UPDATE, "no baseline: run with PYHANGEUL_UPDATE_BASELINES=1"
        baselines[key] = {"score": got.score, "tiles": got.tiles}
        return
    assert got.score <= base["score"] + SLACK, f"page score {got.score} > baseline {base['score']}"
    assert got.tiles <= base["tiles"], f"{got.tiles} differing tiles > baseline {base['tiles']}"
    if UPDATE:  # the ratchet: keep the better of each
        baselines[key] = {"score": min(got.score, base["score"]), "tiles": got.tiles}


def test_cases_are_reproducible():
    for key in KEYS:
        name, fmt = key.rsplit(".", 1)
        assert build(name, fmt) == build(name, fmt), key


def test_embedded_fonts_draw_like_linked_ones(chromium, fonts):
    """``embed_fonts`` makes each file's faces by script, once per file (#99): the page
    must look as with the files linked by ``@font-face`` rules."""
    import pyhangeul

    d = pyhangeul.open(build("characters", "hwp"))
    linked = chromium.pdf(d.to_html(fonts=fonts), pixels.OUT / "embed.linked.pdf")
    html = d.to_html(fonts=fonts, embed_fonts=True)
    assert "file:" not in html
    embedded = chromium.pdf(html, pixels.OUT / "embed.embedded.pdf")
    got = pixels.compare(linked, embedded)
    assert got.pages_actual == got.pages_expected and got.score == 0
