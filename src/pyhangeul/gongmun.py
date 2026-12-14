"""Helpers for Korean public documents (공문서): item symbols, 붙임 and the "끝" mark.

The rules come from 「행정업무의 운영 및 혁신에 관한 규정 시행규칙」 (행정안전부령 제408호,
2023. 6. 28.) and the practice of the 행정업무운영 편람 (see ``docs/gongmun.md``):

* 제2조①: items are marked, from the top level down, 1. 가. 1) 가) (1) (가) ① ㉮; special
  symbols such as □ ○ - ㆍ may be used instead (개조식 보고서: ``symbols="report"``);
* 편람: the first level starts at the left edge, each lower level 2타 (one Hangul character)
  further right, one 타 (a half-width space) between the symbol and the text, wrapped lines
  aligned with the first letter of the text, and a level with a single item gets no symbol;
* 제4조④: attachments go on the line after the body: "붙임" and their names and counts,
  itemized when there are two or more;
* 제4조⑤: the body (or the attachment list) ends with one character's space and "끝."; below
  a table that ends the body, on the next line at the left edge.

Symbols are written as text, as in Hancom's own 공문서 templates. Widths are estimated from
the font size (Hangul and full-width symbols one em, other characters half an em), so
wrapped lines line up within a few hundredths of a millimetre in proportional fonts.

    from pyhangeul import gongmun

    gongmun.items(doc, [
        "관련: 기록정책과-88(2026. 10. 30.)",
        ("점검 내용", ["점검 기간: …", ("점검 대상: …", ["전자기록물"])]),
    ])
    gongmun.attachments(doc, ["시범 운영 세부 결과 1부.", "설문 결과 1부."])  # … 1부.  끝.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Sequence

HANGUL_ORDER = "가나다라마바사아자차카타파하"
# After 하 the sequence goes on with the next vowel (거 너 … 허, 고 노 … 호), as 공문서 do.
_HANGUL_MORE = ("거너더러머버서어저처커터퍼허", "고노도로모보소오조초코토포호")
CIRCLED_HANGUL = "㉮㉯㉰㉱㉲㉳㉴㉵㉶㉷㉸㉹㉺㉻"
GONGMUN_LEVELS = ("{n}.", "{h}.", "{n})", "{h})", "({n})", "({h})", "{c}", "{ch}")
REPORT_SYMBOLS = ("□", "○", "-", "ㆍ")
SPACE = " "  # 1타
END_MARK = "끝."
ATTACHMENT = "붙임"


def _circled_number(n: int) -> str:
    if 1 <= n <= 20:
        return chr(0x2460 + n - 1)
    if 21 <= n <= 35:
        return chr(0x3251 + n - 21)
    if 36 <= n <= 50:
        return chr(0x32B1 + n - 36)
    raise ValueError(f"circled numbers go up to ㊿ (50), not {n}")


def _hangul(n: int) -> str:
    seq = HANGUL_ORDER + "".join(_HANGUL_MORE)
    if not 1 <= n <= len(seq):
        raise ValueError(f"Hangul item symbols go up to {seq[-1]} ({len(seq)}), not {n}")
    return seq[n - 1]


def item_symbol(level: int, n: int, symbols: str | Sequence[str] = "gongmun") -> str:
    """The symbol of the ``n``-th item (from 1) at ``level`` (0 = 1., 1 = 가. …, 7 = ㉮).

    ``symbols="report"`` gives the 개조식 symbols □ ○ - ㆍ; a sequence of strings gives
    one fixed symbol per level.
    """
    if n < 1:
        raise ValueError(f"items are counted from 1, not {n}")
    if symbols == "report":
        symbols = REPORT_SYMBOLS
    if symbols != "gongmun":
        seq = list(symbols)
        if not 0 <= level < len(seq):
            raise ValueError(f"no symbol for level {level} (there are {len(seq)})")
        return seq[level]
    if not 0 <= level < len(GONGMUN_LEVELS):
        raise ValueError(f"공문서 items have 8 levels (0-7), not {level}")
    pattern = GONGMUN_LEVELS[level]
    if "{ch}" in pattern:
        if n > len(CIRCLED_HANGUL):
            raise ValueError(f"circled Hangul symbols go up to ㉻ (14), not {n}")
        return CIRCLED_HANGUL[n - 1]
    if "{c}" in pattern:
        return _circled_number(n)
    if "{h}" in pattern:
        return pattern.format(h=_hangul(n))
    return pattern.format(n=n)


def text_width(text: str, size: int) -> int:
    """Estimated width in HWPUNIT of ``text`` at font ``size`` (HWPUNIT): full-width and
    Hangul characters (and East Asian ambiguous ones such as ① ○ □, which Korean fonts draw
    full width) one em, others half an em."""
    em = 0.0
    for ch in text:
        em += 1.0 if unicodedata.east_asian_width(ch) in ("W", "F", "A") else 0.5
    return round(em * size)


def _size_of(p) -> int:
    runs = p.runs
    return runs[0].size if runs else p.doc._char_format_of(p.style._char_ref()).size


Entry = str | tuple  # "text" or ("text", [children…])


def items(
    target,
    entries: Sequence[Entry],
    *,
    level: int = 0,
    symbols: str | Sequence[str] = "gongmun",
    step: int | None = None,
    mark_single: bool = False,
    **fmt,
) -> list:
    """Add ``entries`` as 공문서 items to ``target`` (a document, section or cell).

    An entry is its text or ``(text, children)``. Each item is a paragraph "<symbol> <text>"
    with a left margin of ``level`` × ``step`` (default 2타: one Hangul character at the
    paragraph's font size) and a hanging indent so wrapped lines start under the text.
    ``fmt`` is passed to ``add_paragraph`` (``size=pt(15)``, ``style="본문"`` …; a ``left``
    margin shifts every level). A level with a single item gets no symbol unless
    ``mark_single`` (편람). Returns the paragraphs, in order.
    """
    base_left = int(fmt.pop("left", 0))
    fmt.pop("indent", None)
    out: list = []
    _items(target, list(entries), level, symbols, step, mark_single, base_left, fmt, out)
    return out


def _items(target, entries, level, symbols, step, mark_single, base_left, fmt, out) -> None:
    single = len(entries) == 1 and not mark_single
    for n, entry in enumerate(entries, 1):
        text, kids = (entry, []) if isinstance(entry, str) else entry
        symbol = "" if single else item_symbol(level, n, symbols)
        head = symbol + SPACE if symbol else ""
        p = target.add_paragraph(head + str(text), **fmt)
        size = _size_of(p)
        unit = size if step is None else int(step)
        p.set_para_format(left=base_left + level * unit, indent=-text_width(head, size))
        out.append(p)
        if kids:
            _items(target, list(kids), level + 1, symbols, step, mark_single, base_left, fmt, out)


def end_mark(target, *, new_line: bool = False, **fmt):
    """Put "끝." one character (2타) after the last text of ``target``'s body (제4조⑤).

    Trailing empty paragraphs are skipped. When the body ends with a table, the mark goes on
    the line below it at the left edge (in the empty paragraph kept after the table).
    Whether the text reaches the right margin depends on Hancom's line breaking and is not
    checked: ``new_line=True`` puts the mark on its own line then. Returns the paragraph.
    """
    mark = SPACE * 2 + END_MARK
    paras = target.paragraphs
    last = next(
        (i for i in range(len(paras) - 1, -1, -1) if paras[i].text or paras[i].tables), None
    )
    if last is None:
        return target.add_paragraph(mark, **fmt)
    p = paras[last]
    if p.tables and not p.text.strip():
        if last + 1 < len(paras) and not paras[last + 1].tables:
            nxt = paras[last + 1]
            nxt.text = mark
            if fmt:
                for r in nxt.runs:
                    r.set_format(**fmt)
            return nxt
        return p.insert_paragraph_after(mark, **fmt)
    if new_line:
        return p.insert_paragraph_after(mark, **fmt)
    p.add_run(mark, **fmt)
    return p


def attachments(target, names: Sequence[str], *, end: bool = True, **fmt) -> list:
    """Add the attachment list (붙임) after the body (제4조④) and, with ``end``, the "끝."
    mark after it. One attachment: "붙임  <name>"; several: "붙임  1. <name>" and the next
    ones "2. …" aligned under the first. Returns the paragraphs."""
    names = [str(n) for n in names]
    if not names:
        raise ValueError("no attachments")
    fmt.pop("indent", None)
    base_left = int(fmt.pop("left", 0))
    lead = ATTACHMENT + SPACE * 2
    out = []
    for i, name in enumerate(names):
        symbol = item_symbol(0, i + 1) + SPACE if len(names) > 1 else ""
        text = (lead if i == 0 else "") + symbol + name
        p = target.add_paragraph(text, **fmt)
        size = _size_of(p)
        lead_w = text_width(lead, size)
        if i == 0:
            p.set_para_format(left=base_left, indent=-(lead_w + text_width(symbol, size)))
        else:
            p.set_para_format(left=base_left + lead_w, indent=-text_width(symbol, size))
        out.append(p)
    if end:
        out[-1].add_run(SPACE * 2 + END_MARK)
    return out
