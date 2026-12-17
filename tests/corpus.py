"""The sample corpus: every Hancom-written fixture in tests/fixtures/hancom/.

Tests marked ``corpus`` run over all of them (``hwp_files()``, ``hwpx_files()``); they are
part of the repository (scripts/make-fixtures.py), so nothing is skipped for want of them.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from .fixtures import all_files

ROOT = Path(__file__).resolve().parent.parent


def hwp_files() -> list[Path]:
    return [p for p in all_files() if p.suffix == ".hwp"]


def hwpx_files() -> list[Path]:
    return [p for p in all_files() if p.suffix == ".hwpx"]


# what Hancom changes when it opens and saves a fixture again (``summary`` keys for
# ``independent_open``), with why
HANCOM_CHANGES: dict[str, tuple[str, ...]] = {
    # pyhangeul reads the chart in Hancom's HWP save as an OLE object (#76)
    "chart": ("shapes",),
    # Hancom writes the guide of the emptied field '비움' as its text (untouched again, #74)
    "fields_emptied": ("text", "paragraphs"),
}


def hancom_changes(path: Path) -> tuple[str, ...]:
    return HANCOM_CHANGES.get(path.stem, ())


def params(paths: list[Path]) -> list:
    """Turn paths into pytest params with readable ids."""
    return [pytest.param(p, id=p.name) for p in paths]


def skip_read_only(doc) -> None:
    """Skip a test that saves ``doc`` (a document or an ``Hwp5File``) when it is a
    distribution document: pyhangeul reads those but does not write them (#56)."""
    f = getattr(doc, "file", doc)
    if getattr(getattr(f, "header", None), "distribution", False):
        pytest.skip("distribution document (read-only)")
