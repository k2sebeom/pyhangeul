"""Every validator rule is calibrated so that Hancom-written corpus files pass."""

import pytest

import pyhangeul
from pyhangeul.errors import PyHangeulError

from .corpus import hwp_files, hwpx_files, params


@pytest.mark.parametrize("path", params(hwp_files() + hwpx_files()))
def test_corpus_file_passes_the_validator(path):
    try:
        doc = pyhangeul.open(path)
        problems = doc.validate()
    except PyHangeulError:
        pytest.skip("unsupported")
    assert problems == []
