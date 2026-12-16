"""Every validator rule is calibrated so that Hancom-written files pass."""

import pytest

import pyhangeul
from pyhangeul.errors import PyHangeulError

from .corpus import hwp_files, hwpx_files, params

HANCOM_WRITTEN = hwp_files() + hwpx_files()


@pytest.mark.parametrize("path", params(HANCOM_WRITTEN))
def test_corpus_file_passes_the_validator(path):
    try:
        doc = pyhangeul.open(path)
        problems = doc.validate()
    except PyHangeulError:
        pytest.skip("unsupported")
    assert problems == []
