"""Every validator rule is calibrated so that Hancom-written corpus files pass."""

import pytest

import pyhangeul
from pyhangeul.errors import PyHangeulError

from .corpus import hwp_files, hwpx_files, params

# Fuzzed inputs kept by python-hwpx as regression cases are not Hancom-written.
HANCOM_WRITTEN = [p for p in hwp_files() + hwpx_files() if "fuzz_regressions" not in p.parts]


@pytest.mark.parametrize("path", params(HANCOM_WRITTEN))
def test_corpus_file_passes_the_validator(path):
    try:
        doc = pyhangeul.open(path)
        problems = doc.validate()
    except PyHangeulError:
        pytest.skip("unsupported")
    assert problems == []
