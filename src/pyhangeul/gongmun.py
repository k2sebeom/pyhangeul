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

In a form (기안문 서식) the body cell already holds blank placeholder lines, the seal and
발신명의: fill the placeholders, or insert before/after a paragraph:

    body = gongmun.items(cell, [...], fill_placeholders=True)
    gongmun.attachments(body[-1], ["… 1부."])             # right after the items
"""

from __future__ import annotations

import unicodedata
from collections.abc import Sequence

from .model import CHAR_FORMAT_FIELDS

# 별지 제1호서식 비고: these terms are not shown; their content is written in their place.
DRAFT_TERMS = (
    "행정기관명", "발신명", "기안자", "검토자", "결재권자", "직위(직급) 서명",
    "처리과명-연도별 일련번호(시행일)", "도로명주소", "홈페이지 주소", "공무원의 전자우편주소",
    "공개 구분",
)  # fmt: skip
DRAFT_ROLES = ("기안자", "검토자", "결재권자")  # each followed by its 직위(직급) 서명
# Labels whose content goes in place of the form's text for them (first one found):
# the 비고 says "발신명", the form's cell says "발신명의"; 시행 and 접수 are followed by their
# number terms in the same cell or the next one. Keys are normalized (no white space).
DRAFT_LABELS = {
    "발신명": ("발신명의", "발신명"),
    "발신명의": ("발신명의", "발신명"),
    "시행": ("처리과명-연도별 일련번호(시행일)",),
    "접수": ("처리과명-연도별 일련번호(접수일)",),
}
# 전화번호(   ) and 팩스번호(   ) (older forms: 전송(   )) take the area code in the parentheses.
PHONES = {
    "전화번호": ("전화번호",),
    "팩스번호": ("팩스번호", "전송"),
    "전송": ("전송", "팩스번호"),
}
SIGN = "직위(직급) 서명"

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
WHERE = ("after", "before")
LEFTOVER = ("keep", "delete")


class _Cursor:
    """Where new paragraphs go: ``add_paragraph`` puts each one after the previous one,
    starting after (or before) an anchor paragraph."""

    def __init__(self, anchor, where: str):
        if where not in WHERE:
            raise ValueError(f"where must be 'after' or 'before', not {where!r}")
        self.anchor, self.where, self.last = anchor, where, None

    def add_paragraph(self, text: str = "", **fmt):
        if self.last is not None:
            self.last = self.last.insert_paragraph_after(text, **fmt)
        elif self.where == "before":
            self.last = self.anchor.insert_paragraph_before(text, **fmt)
        else:
            self.last = self.anchor.insert_paragraph_after(text, **fmt)
        return self.last


def _is_paragraph(target) -> bool:
    return hasattr(target, "insert_paragraph_after")


def placeholders(target) -> list:
    """The form's placeholder paragraphs (자리 문단) in ``target`` (a cell, section or
    document): the first stretch of consecutive blank paragraphs (no text, no table,
    picture or other control; see ``is_blank``). A blank paragraph anchoring an object
    such as a seal table (직인) is not one. Empty list when there is none."""
    out: list = []
    for p in target.paragraphs:
        if p.is_blank:
            out.append(p)
        elif out:
            break
    return out


def _writer(target, where, fill_placeholders):
    """(where add_paragraph goes, function to call once the paragraphs are written)."""
    if _is_paragraph(target):
        if fill_placeholders:
            raise ValueError("fill_placeholders needs a cell, section or document, not a paragraph")
        return _Cursor(target, where or "after"), None
    if where is not None:
        raise ValueError("where= needs a paragraph to insert before or after")
    if not fill_placeholders:
        return target, None
    slots = placeholders(target)
    if not slots:
        raise ValueError("no placeholder (blank) paragraph to fill")
    return _Cursor(slots[0], "before"), slots


def _settle(slots, used: int, leftover) -> None:
    """Drop the placeholders the new paragraphs took the place of, and the unused ones
    as ``leftover`` says: "keep" them, "delete" them, or keep at most that many."""
    if leftover not in LEFTOVER and (isinstance(leftover, bool) or not isinstance(leftover, int)):
        raise ValueError(f"leftover must be 'keep', 'delete' or a count, not {leftover!r}")
    used = min(used, len(slots))
    rest = slots[used:]
    if leftover == "delete":
        keep = 0
    elif leftover == "keep":
        keep = len(rest)
    else:
        keep = max(int(leftover), 0)
    for p in slots[:used] + rest[keep:]:
        p.delete()


def items(
    target,
    entries: Sequence[Entry],
    *,
    level: int = 0,
    symbols: str | Sequence[str] = "gongmun",
    step: int | None = None,
    mark_single: bool = False,
    where: str | None = None,
    fill_placeholders: bool = False,
    leftover: str | int = "keep",
    **fmt,
) -> list:
    """Add ``entries`` as 공문서 items to ``target``.

    ``target`` is a document, section or cell (the items go at its end), or a paragraph:
    the items go after it, or before it with ``where="before"``. With
    ``fill_placeholders=True`` a form's blank placeholder paragraphs (see ``placeholders``)
    take the items instead, from the first one on; when there are more items than
    placeholders, the rest go in at the same place (above a seal table or 발신명의 that
    follows). The placeholders left over are kept (``leftover="keep"``, the form keeps its
    height), deleted (``"delete"``) or kept up to a count (``leftover=2``).

    An entry is its text or ``(text, children)``. Each item is a paragraph "<symbol> <text>"
    with a left margin of ``level`` × ``step`` (default 2타: one Hangul character at the
    paragraph's font size) and a hanging indent so wrapped lines start under the text,
    justified (양쪽 정렬) unless ``fmt`` gives ``align``: a new paragraph otherwise keeps the
    alignment of the one before it, such as a centred title.
    ``fmt`` is passed to ``add_paragraph`` (``size=pt(15)``, ``style="본문"`` …; a ``left``
    margin shifts every level). A level with a single item gets no symbol unless
    ``mark_single`` (편람). Returns the paragraphs, in order.
    """
    base_left = int(fmt.pop("left", 0))
    fmt.pop("indent", None)
    fmt.setdefault("align", "justify")
    out: list = []
    writer, slots = _writer(target, where, fill_placeholders)
    _items(writer, list(entries), level, symbols, step, mark_single, base_left, fmt, out)
    if slots is not None:
        _settle(slots, len(out), leftover)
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

    ``target`` is a document, section or cell, or the paragraph that ends the body (in a
    form, whose cell goes on below the body with the seal and 발신명의). Trailing empty
    paragraphs are skipped. When the body ends with a table, the mark goes on the line
    below it at the left edge (in the empty paragraph kept after the table). Whether the
    text reaches the right margin depends on Hancom's line breaking and is not checked:
    ``new_line=True`` puts the mark on its own line then. Returns the paragraph.
    """
    mark = SPACE * 2 + END_MARK
    if _is_paragraph(target):
        if target.tables and not target.text.strip():
            return target.insert_paragraph_after(mark, **fmt)
        if new_line:
            return target.insert_paragraph_after(mark, **fmt)
        target.add_run(mark, **fmt)
        return target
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


def attachments(
    target,
    names: Sequence[str],
    *,
    end: bool = True,
    where: str | None = None,
    fill_placeholders: bool = False,
    leftover: str | int = "keep",
    **fmt,
) -> list:
    """Add the attachment list (붙임) after the body (제4조④) and, with ``end``, the "끝."
    mark after it. One attachment: "붙임  <name>"; several: "붙임  1. <name>" and the next
    ones "2. …" aligned under the first. ``target``, ``where``, ``fill_placeholders`` and
    ``leftover`` as for ``items`` (``attachments(body[-1], …)`` follows the items ``body``).
    Returns the paragraphs."""
    names = [str(n) for n in names]
    if not names:
        raise ValueError("no attachments")
    fmt.pop("indent", None)
    base_left = int(fmt.pop("left", 0))
    fmt.setdefault("align", "justify")
    lead = ATTACHMENT + SPACE * 2
    out = []
    writer, slots = _writer(target, where, fill_placeholders)
    for i, name in enumerate(names):
        symbol = item_symbol(0, i + 1) + SPACE if len(names) > 1 else ""
        text = (lead if i == 0 else "") + symbol + name
        p = writer.add_paragraph(text, **fmt)
        size = _size_of(p)
        lead_w = text_width(lead, size)
        if i == 0:
            p.set_para_format(left=base_left, indent=-(lead_w + text_width(symbol, size)))
        else:
            p.set_para_format(left=base_left + lead_w, indent=-text_width(symbol, size))
        out.append(p)
    if end:  # in the attachment's character format, not the paragraph end's
        out[-1].add_run(
            SPACE * 2 + END_MARK, **{k: v for k, v in fmt.items() if k in CHAR_FORMAT_FIELDS}
        )
    if slots is not None:
        _settle(slots, len(out), leftover)
    return out


def phone_in_form(form, label: str, value: str) -> bool:
    """``전화번호(   )`` / ``전송(   )`` in a 기안문 form: the area code goes in the
    parentheses and the rest after them ("044-000-0002" → "전화번호(044) 000-0002");
    a number without an area code goes after them. False when no cell holds the label
    with empty parentheses."""
    import re

    from .forms import _term_spans

    head = label + "("
    for cell in form._cells():
        for p, _start, b in _term_spans(cell, head):
            text = p.flat_text
            m = re.compile(r"[ \t]*\)").match(text, b)
            if not m:
                continue
            area, _, rest = value.partition("-")
            if not (rest and area.isdigit() and area.startswith("0")):
                area, rest = "", value
            p.edit_text([(b, m.end(), f"{area}) {rest}" if area else f"   ) {rest}")])
            return True
    return False
