import pytest

from pyhangeul.model import CharFormat, color_from_colorref, colorref_from_color, parse_color
from pyhangeul.units import mm, pt, to_pt


def test_units():
    assert pt(10) == 1000
    assert mm(210) == 59528  # A4 width as Hancom stores it
    assert to_pt(1250) == 12.5


def test_colors():
    assert color_from_colorref(0x00FF8000) == "#0080FF"
    assert colorref_from_color("#0080ff") == 0x00FF8000
    assert color_from_colorref(0xFFFFFFFF) is None
    assert parse_color("abc") == "#AABBCC"
    with pytest.raises(ValueError):
        parse_color("#12345")


def test_char_format_is_a_value():
    assert CharFormat(bold=True) == CharFormat(bold=True)
    assert CharFormat(size=1200).size_pt == 12
