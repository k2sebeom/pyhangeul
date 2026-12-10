"""Run the HWPX reader over every sample in references/."""

import contextlib
import re
from collections import Counter

import pytest

import pyhangeul
from pyhangeul.errors import PyHangeulError, UnsupportedFileError
from pyhangeul.hwpx.package import HwpxPackage

from .corpus import hwpx_files, params

pytestmark = pytest.mark.corpus


def _chars(s):
    return Counter(re.findall(r"[가-힣A-Za-z0-9]", s))


@pytest.mark.parametrize("path", params(hwpx_files()))
def test_text_covers_preview(path):
    try:
        pkg = HwpxPackage.open(path)
    except UnsupportedFileError:
        if "password" in str(path):
            pytest.skip("unsupported by design")
        raise
    assert pkg.section_names
    text = pyhangeul.extract_text(path)
    preview = pkg.preview_text
    if not preview or not _chars(preview):
        pytest.skip("no preview text")
    want = _chars(preview)
    covered = sum((want & _chars(text)).values()) / sum(want.values())
    assert covered >= 0.99


@pytest.mark.parametrize("path", params(hwpx_files(broken=True)))
def test_broken_inputs_fail_cleanly(path):
    """Known-broken samples must either read or raise a pyhangeul error — never crash."""
    with contextlib.suppress(PyHangeulError):
        pyhangeul.extract_text(path)
