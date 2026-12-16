"""Locate sample documents shipped inside the reference submodules.

The files are *not* copied into this repository (their licenses follow the
submodule they come from). Tests that need them are skipped when the
submodules have not been fetched (`git submodule update --init --depth 1`).
"""

from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
REFERENCES = ROOT / "references"

# Directories with known-broken inputs (used by negative tests only).
_ERROR_DIRS = ("hwpxlib/testFile/error", "hwp2hwpx/test/오류")


def _collect(suffix: str, *, broken: bool) -> list[Path]:
    if not REFERENCES.is_dir():
        return []
    found = []
    for path in sorted(REFERENCES.rglob(f"*{suffix}")):
        if not path.is_file() or path.suffix.lower() != suffix:
            continue
        rel = path.relative_to(REFERENCES).as_posix()
        is_broken = rel.startswith(_ERROR_DIRS) or "error__" in path.name
        if is_broken == broken:
            found.append(path)
    return found


def hwp_files(*, broken: bool = False) -> list[Path]:
    return _collect(".hwp", broken=broken)


def hwpx_files(*, broken: bool = False) -> list[Path]:
    return _collect(".hwpx", broken=broken)


def params(paths: list[Path]) -> list:
    """Turn paths into pytest params with readable ids."""
    if not paths:
        return [pytest.param(None, marks=pytest.mark.skip(reason="corpus not fetched"))]
    return [pytest.param(p, id=p.relative_to(REFERENCES).as_posix()) for p in paths]


def needs(*paths: Path):
    """Mark a test that reads these corpus files: ``corpus``, and skipped without them."""

    def mark(test):
        missing = not all(p.exists() for p in paths)
        test = pytest.mark.skipif(missing, reason="corpus not fetched")(test)
        return pytest.mark.corpus(test)

    return mark


def skip_read_only(doc) -> None:
    """Skip a test that saves ``doc`` (a document or an ``Hwp5File``) when it is a
    distribution document: pyhangeul reads those but does not write them (#56)."""
    f = getattr(doc, "file", doc)
    if getattr(getattr(f, "header", None), "distribution", False):
        pytest.skip("distribution document (read-only)")
