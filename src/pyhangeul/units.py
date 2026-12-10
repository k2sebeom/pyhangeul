"""Length units. Both formats use HWPUNIT = 1/7200 inch (1 pt = 100)."""

from __future__ import annotations

HWPUNIT_PER_INCH = 7200


def pt(value: float) -> int:
    """Points → HWPUNIT."""
    return round(value * 100)


def mm(value: float) -> int:
    """Millimetres → HWPUNIT."""
    return round(value * HWPUNIT_PER_INCH / 25.4)


def cm(value: float) -> int:
    return mm(value * 10)


def inch(value: float) -> int:
    return round(value * HWPUNIT_PER_INCH)


def to_pt(hwpunit: int) -> float:
    return hwpunit / 100
