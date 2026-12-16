"""Hancom-made fixtures in tests/fixtures/hancom/ (written by scripts/make-fixtures.py).

Each fixture is one document Hancom Office built and saved in both formats, so
``fixture(name, "hwp")`` and ``fixture(name, "hwpx")`` hold the same content. They are part
of the repository: tests read them anywhere, without Hancom.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

DIR = Path(__file__).resolve().parent / "fixtures" / "hancom"
MANIFEST = json.loads((DIR / "manifest.json").read_text("utf-8"))


def fixture(name: str, fmt: str) -> Path:
    if name not in MANIFEST:
        raise KeyError(f"no Hancom fixture {name!r} (scripts/make-fixtures.py)")
    return DIR / f"{name}.{fmt}"


def all_files() -> list[Path]:
    return [DIR / f"{n}.{ext}" for n in MANIFEST for ext in ("hwp", "hwpx")]


def params(paths: list[Path] | None = None) -> list:
    """Fixture files as pytest params with readable ids."""
    return [pytest.param(p, id=p.name) for p in (all_files() if paths is None else paths)]


def pairs() -> list[tuple[str, Path, Path]]:
    """(name, .hwp, .hwpx) of every fixture: Hancom saved both from one document."""
    return [(n, DIR / f"{n}.hwp", DIR / f"{n}.hwpx") for n in MANIFEST]


def pair_params() -> list:
    return [pytest.param(p, id=p[0]) for p in pairs()]
