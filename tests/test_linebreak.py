"""Estimated line breaking of edited HWP 5 paragraphs (#43): Hancom draws the cached lines of
some files as they are, so a long paragraph must be cached as several lines."""

import copy
import itertools

import pytest

import pyhangeul
from pyhangeul._linebreak import Metrics, Unit, soft_breaks
from pyhangeul.hwp5.document import _metrics
from pyhangeul.hwp5.edit import Wrap, read_tokens, write_tokens
from pyhangeul.hwp5.structs import parse_line_segs
from pyhangeul.hwp5.tags import Tag
from pyhangeul.units import mm, pt

from .corpus import hwp_files
from .independent import independent_open

TEN_PT = Metrics(1000)


def units(text: str, m: Metrics = TEN_PT) -> list[Unit]:
    return [Unit(i, ch, m) for i, ch in enumerate(text)]


def lines(text: str, width: int, **kw) -> list[str]:
    starts = [0, *soft_breaks(units(text), width, **kw), len(text)]
    return [text[a:b] for a, b in itertools.pairwise(starts)]


def test_short_text_stays_on_one_line():
    assert soft_breaks(units("한 줄이면 충분하다"), mm(150)) == []
    assert soft_breaks([], mm(150)) == []


def test_words_move_down_whole_and_spaces_hang():
    # two words of 5 Hangul at 10 pt (0.96 em each, a space 0.6 em) take 10 200 HWPUNIT
    text = "가나다라마 바사아자차 카타파하가"
    assert lines(text, 11000) == ["가나다라마 바사아자차 ", "카타파하가"]
    assert lines(text, 10000) == ["가나다라마 ", "바사아자차 ", "카타파하가"]
    # the space after a word that just fits does not push it down
    assert lines("가나다라마 바", 4900) == ["가나다라마 ", "바"]


def test_char_break_splits_hangul_words():
    assert lines("가나다라마바사아자차", 4900, word_break="char") == ["가나다라마", "바사아자차"]
    # a word longer than the line is broken where it overflows, also by word
    assert lines("가나다라마바사아자차", 4900) == ["가나다라마", "바사아자차"]


def test_latin_widths_are_narrower_and_ratio_spacing_count():
    assert soft_breaks(units("abcdefghij"), 4900) == []  # 10 × 0.49 em
    narrow = Metrics(1000, ratio=50)
    assert soft_breaks(units("가나다라마바사아자차", narrow), 4900, word_break="char") == []
    tight = Metrics(1000, spacing=-50)
    assert soft_breaks(units("가나다라마바사아자차", tight), 4900, word_break="char") == []


def test_indent_narrows_the_first_line_hanging_the_others():
    text = "가나다 라마바 사아자 차카타"
    assert lines(text, 7700) == ["가나다 라마바 ", "사아자 차카타"]
    assert lines(text, 7700, indent=2000) == ["가나다 ", "라마바 사아자 ", "차카타"]
    assert lines(text, 7700, indent=-2000) == ["가나다 라마바 ", "사아자 ", "차카타"]


def test_tabs_jump_to_the_next_stop():
    tab = [Unit(0, "\t", TEN_PT), *units("가나다")[0:3]]
    for i, u in enumerate(tab[1:], 1):
        u.pos = i
    # 4000 + 3 × 960 > 6000 at the third character: the word after the tab moves down
    assert soft_breaks(tab, 6000) == [1]
    assert soft_breaks(tab, 7000) == []


def _segs(p):
    return parse_line_segs(p.record.child(Tag.PARA_LINE_SEG).payload)


LONG = "줄 캐시를 그대로 그리는 파일에서도 긴 문단은 여러 줄로 나뉘어야 한다. " * 6


def test_long_hwp5_paragraph_is_cached_as_several_lines():
    d = pyhangeul.new("hwp")
    p = d.add_paragraph(LONG)
    after = d.add_paragraph("다음 문단")
    segs = _segs(p)
    assert len(segs) >= 4
    starts = [s.text_pos for s in segs]
    assert starts == sorted(set(starts)) and starts[0] == 0
    assert all(LONG[k - 1] == " " for k in starts[1:])  # 어절 단위 (the default)
    for a, b in itertools.pairwise(segs):
        assert b.vert_pos == a.vert_pos + a.vert_size + a.spacing
    last = segs[-1]
    assert _segs(after)[0].vert_pos == last.vert_pos + last.vert_size + last.spacing
    data = d.to_bytes()
    independent_open("hwp", data)
    again = pyhangeul.open(data)
    assert again.validate() == []
    assert again.paragraphs[1].text == LONG


def test_hard_breaks_and_wrapping_together():
    d = pyhangeul.new("hwp")
    p = d.add_paragraph("짧은 첫 줄\n" + LONG)
    segs = _segs(p)
    assert segs[1].text_pos == len("짧은 첫 줄\n")
    assert len(segs) >= 5


def test_format_changes_rewrap():
    d = pyhangeul.new("hwp")
    p = d.add_paragraph(LONG)
    n = len(_segs(p))
    p.set_para_format(left=mm(60))
    assert len(_segs(p)) > n
    p.set_para_format(left=0)
    assert len(_segs(p)) == n
    p.set_para_format(align="center")  # alignment does not move breaks
    assert len(_segs(p)) == n
    p.runs[0].set_format(size=pt(20))
    assert len(_segs(p)) > n


def _corpus_paragraphs():
    for path in hwp_files():
        try:
            d = pyhangeul.open(path)
            paras = list(d.iter_paragraphs())
        except pyhangeul.UnsupportedFileError:
            continue
        for p in paras:
            rec = p.record.child(Tag.PARA_LINE_SEG)
            segs = parse_line_segs(rec.payload) if rec else []
            if len(segs) < 2 or any(s.vert_pos < segs[0].vert_pos for s in segs):
                continue  # one line, or the paragraph runs onto the next page
            tokens = read_tokens(p.record)
            if any(t.ctrl is not None for t in tokens):
                continue
            yield d, p, tokens, segs


@pytest.mark.skipif(not hwp_files(), reason="corpus not fetched")
def test_estimate_is_close_to_hancoms_breaks():
    """Re-wrapping text paragraphs Hancom laid out: the line count is never more than one
    off (51 corpus paragraphs; government files: 54% of 6,248 paragraphs break exactly
    where Hancom did, 80% of the lines)."""
    total = near = 0
    for d, p, tokens, segs in _corpus_paragraphs():
        rec, fmt, info = copy.deepcopy(p.record), p.para_format, d.docinfo
        write_tokens(
            rec, tokens,
            size_of=lambda cs, info=info: info.char_format(cs).size,
            gap=fmt.line_spacing.gap,
            wrap=Wrap(_metrics(info), fmt.indent, fmt.word_break, fmt.latin_break),
        )  # fmt: skip
        mine = parse_line_segs(rec.child(Tag.PARA_LINE_SEG).payload)
        total += 1
        near += abs(len(mine) - len(segs)) <= 1
    assert total > 40
    assert near / total >= 0.95
