"""The 보도자료 / 개조식 보고서 / 기안문 examples in scripts/examples (tracker #27): built with the
public API only, they pass both validators and independent readers in both formats."""

import importlib.util
import re

import pytest

import pyhangeul

from .corpus import ROOT
from .independent import independent_open
from .oracles import java_available, java_read_results

EXAMPLES = ROOT / "scripts" / "examples"
NAMES = {
    "press_release": ["보도자료", "핵심 요약", "시범 운영 결과", "담당 부서"],
    "report": [
        "시범 운영 결과 보고",
        "□ 추진 배경",
        "ㆍ 서식 채우기",
        "붙임  시범 기관별 결과",
        "끝.",
    ],
    "draft": [
        "수신  수신자 참조",
        "1. 관련:",
        "가. 대상:",
        "1) 기관별",
        "붙임  1.",
        "끝.",
        "결재권자",
    ],
}


def _load(name: str):
    spec = importlib.util.spec_from_file_location(f"example_{name}", EXAMPLES / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("name", NAMES)
def test_example_uses_only_the_public_api(name):
    src = (EXAMPLES / f"{name}.py").read_text(encoding="utf-8")
    assert not re.search(r"\.element\b|\.record\b|\.payload\b|etree|lxml|\._\w", src)


@pytest.mark.parametrize("fmt", ["hwp", "hwpx"])
@pytest.mark.parametrize("name", NAMES)
def test_example_builds_and_passes_the_checks(name, fmt, tmp_path):
    d = _load(name).build(fmt)
    assert d.validate() == []
    path = tmp_path / f"{name}.{fmt}"
    d.save(path)
    independent_open(fmt, path.read_bytes())
    text = pyhangeul.extract_text(path)
    for piece in NAMES[name]:
        assert piece in text, piece
    again = pyhangeul.open(path)
    assert again.validate() == []
    assert again.text == d.text


@pytest.mark.skipif(not java_available(), reason="oracles not built (scripts/build-oracles.sh)")
def test_java_oracle_reads_the_examples(tmp_path):
    paths = []
    for name in NAMES:
        for fmt in ("hwp", "hwpx"):
            p = tmp_path / f"{name}.{fmt}"
            _load(name).build(fmt).save(p)
            paths.append(p)
    res = java_read_results(paths)
    for p in paths:
        r = res[str(p)]
        assert r.ok, (p.name, r.text)
        flat = re.sub(r"\s", "", r.text)
        for piece in NAMES[p.stem]:
            assert re.sub(r"\s", "", piece) in flat, (p.name, piece)


@pytest.mark.parametrize("fmt", ["hwp", "hwpx"])
def test_draft_example_fills_a_form(fmt, tmp_path):
    draft = _load("draft")
    d = draft.form_like(fmt)
    body = draft.fill_form(d)
    cell = d.tables[0].cell(*draft.BODY_CELL)
    texts = [p.text for p in cell.paragraphs]
    assert texts[: len(body) + 1][0].startswith("1. 관련:")
    assert texts[len(body)] == "붙임  서식 현황 제출 양식 1부.  끝."
    assert [bool(p.tables) for p in cell.paragraphs].index(True) > len(body)  # above the seal
    assert "비고(이 난은" not in d.text and "백상지" not in d.text
    for term in ("직위(직급) 서명", "공개 구분", "행정기관명", "도로명주소"):
        assert term not in d.text, term
    assert "주무관 박○○" in d.text and "대국민공개" in d.text
    assert d.validate() == []
    path = tmp_path / f"draft_form.{fmt}"
    d.save(path)
    independent_open(fmt, path.read_bytes())
