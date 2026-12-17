"""글자 겹치기 (composed characters): letters drawn as one, in a circle, a triangle … or
just overlapped.

    for c in paragraph.composes:
        print(c.chars, c.shape, c.text)   # "21" SHAPE_CIRCLE ㉑

Hancom documents use it for the circled numbers Unicode fonts lack past ⑳: either a circle
around the digits (HWPX ``composeText="21"``) or, typed from Hancom's character map, two of
Hancom's half-circle digits overlapped (Private Use Area: U+F0288 + d is the left half of a
circle holding digit d, U+F0292 + d its right half; U+F029C / U+F02A6 the same filled).
HWP 5 stores the digits of a circle as those halves too, and other letters of an enclosing
shape after the shape's glyph (``◯가``, ``△가``; a reversed circle around one digit as the
digit's own ``❸``); ``chars`` is in the HWPX form in both formats (Hancom's saves, fixture
``compose``, ``docs/hwp5/hancom-verified-rules.md``).
"""

from __future__ import annotations

from dataclasses import dataclass

# HWP 5 / HWPX circle types, by HWP 5 number
SHAPES = (
    "CHAR", "SHAPE_CIRCLE", "SHAPE_REVERSAL_CIRCLE", "SHAPE_RECTANGLE",
    "SHAPE_REVERSAL_RECTANGLE", "SHAPE_TRIANGLE", "SHAPE_REVERSAL_TIRANGLE", "SHAPE_LIGHT",
    "SHAPE_RHOMBUS", "SHAPE_REVERSAL_RHOMBUS", "SHAPE_ROUNDED_RECTANGLE",
    "SHAPE_EMPTY_CIRCULATE_TRIANGLE", "SHAPE_THIN_CIRCULATE_TRIANGLE",
    "SHAPE_THICK_CIRCULATE_TRIANGLE",
)  # fmt: skip

_HALVES = {  # first code point of ten halves (digits 0-9): (side, filled)
    0xF0288: ("left", False),
    0xF0292: ("right", False),
    0xF029C: ("left", True),
    0xF02A6: ("right", True),
}


def _half(c: str) -> tuple[str, bool, int] | None:
    """(side, filled, digit) of one of Hancom's half-circle digits."""
    code = ord(c)
    for first, (side, filled) in _HALVES.items():
        if first <= code < first + 10:
            return side, filled, code - first
    return None


def halves_number(chars: str) -> tuple[str, bool] | None:
    """(the number, filled) of a left and a right half-circle digit, or None."""
    if len(chars) != 2:
        return None
    a, b = _half(chars[0]), _half(chars[1])
    if a is None or b is None or a[0] == b[0] or a[1] != b[1]:
        return None
    left, right = (a, b) if a[0] == "left" else (b, a)
    return f"{left[2]}{right[2]}", a[1]


def _digit_of(c: str) -> str | None:
    """The number a circled or negative circled digit character stands for."""
    code = ord(c)
    if 0x2460 <= code <= 0x2473:
        return str(code - 0x245F)
    if code in (0x24EA, 0x24FF):
        return "0"
    if 0x2776 <= code <= 0x277F:
        return str(code - 0x2775)
    if 0x24EB <= code <= 0x24F4:
        return str(code - 0x24EB + 11)
    return None


def hwpx_chars(text: str, shape: int) -> str:
    """HWPX ``composeText`` of an HWP 5 compose's text: what Hancom writes for it."""
    if not shape:
        return text[1:] if text.startswith("　") else text
    found = halves_number(text)
    if found is not None:
        return found[0]
    if len(text) == 1 and (d := _digit_of(text)) is not None:
        return d
    if len(text) > 1 and ("■" <= text[0] <= "◿" or text[0] == "　"):
        text = text[1:]  # the enclosing shape's glyph
    digits = [_digit_of(c) for c in text]
    return "".join(digits) if text and all(digits) else text


_JAMO = "ㄱㄴㄷㄹㅁㅂㅅㅇㅈㅊㅋㅌㅍㅎ"
_SYLLABLES = "가나다라마바사아자차카타파하"


def _circled(chars: str) -> str | None:
    if chars.isdigit():
        n = int(chars)
        if n == 0:
            return "⓪"
        if 1 <= n <= 20:
            return chr(0x245F + n)
        if 21 <= n <= 35:
            return chr(0x3251 + n - 21)
        if 36 <= n <= 50:
            return chr(0x32B1 + n - 36)
        return None
    if len(chars) != 1:
        return None
    if "a" <= chars <= "z":
        return chr(0x24D0 + ord(chars) - ord("a"))
    if "A" <= chars <= "Z":
        return chr(0x24B6 + ord(chars) - ord("A"))
    if chars in _JAMO:
        return chr(0x3260 + _JAMO.index(chars))
    if chars in _SYLLABLES:
        return chr(0x326E + _SYLLABLES.index(chars))
    return None


def _negative_circled(chars: str) -> str | None:
    if not chars.isdigit():
        return None
    n = int(chars)
    if n == 0:
        return "⓿"
    if 1 <= n <= 10:
        return chr(0x2775 + n)
    if 11 <= n <= 20:
        return chr(0x24EB + n - 11)
    return None


def unicode_text(chars: str, shape: str) -> str:
    """The Unicode character that looks like this compose (㉑ for a circle around "21" or
    two half-circle digits), else its letters in order (half-circle digits as digits)."""
    found = halves_number(chars) if shape == "CHAR" else None
    if found is not None:
        chars, shape = found[0], "SHAPE_REVERSAL_CIRCLE" if found[1] else "SHAPE_CIRCLE"
    if shape == "SHAPE_CIRCLE" and (c := _circled(chars)) is not None:
        return c
    if shape == "SHAPE_REVERSAL_CIRCLE" and (c := _negative_circled(chars)) is not None:
        return c
    return "".join(str(h[2]) if (h := _half(c)) is not None else c for c in chars)


@dataclass(frozen=True)
class Compose:
    """One 글자 겹치기 where it sits: ``chars`` its letters (HWPX ``composeText``),
    ``shape`` the HWPX circle type (``"CHAR"``: no shape, the letters drawn over each other
    or side by side), ``overlap`` the letters drawn over each other (HWPX ``composeType``
    OVERLAP, else SPREAD), ``offset`` where it sits in its paragraph's ``text`` (which
    leaves it out)."""

    chars: str
    shape: str
    overlap: bool
    offset: int

    @property
    def text(self) -> str:
        """What it shows, as text: ``unicode_text``."""
        return unicode_text(self.chars, self.shape)
