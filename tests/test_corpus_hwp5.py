"""Run the HWP 5 reader over every sample in references/."""

import re
from collections import Counter

import pytest

import pyhangeul
from pyhangeul.errors import UnsupportedFileError
from pyhangeul.hwp5.file import Hwp5File
from pyhangeul.hwp5.records import flatten, parse_records, serialize_records

from .corpus import hwp_files, params

pytestmark = pytest.mark.corpus

# Samples that are intentionally out of scope.
UNSUPPORTED = ("distribution", "password", "HWP3")


def _open(path):
    try:
        pyhangeul.detect_format(path)
        return Hwp5File.open(path)
    except UnsupportedFileError:
        if any(k in str(path) for k in UNSUPPORTED) or "배포용" in str(path):
            pytest.skip("unsupported by design")
        raise


def _sections(f):
    try:
        return f.section_streams
    except UnsupportedFileError:
        pytest.skip("distribution document")


@pytest.mark.parametrize("path", params(hwp_files()))
def test_record_streams_roundtrip(path):
    f = _open(path)
    for name in ["DocInfo", *_sections(f)]:
        raw = f.stream(name)
        assert serialize_records(flatten(_tree(raw))) == raw, name


def _tree(raw):
    from pyhangeul.hwp5.records import build_tree

    return build_tree(parse_records(raw))


def _chars(s):
    return Counter(re.findall(r"[가-힣A-Za-z0-9]", s))


@pytest.mark.parametrize("path", params(hwp_files()))
def test_text_covers_preview(path):
    f = _open(path)
    _sections(f)
    text = pyhangeul.extract_text(path)
    preview = f.preview_text
    if not preview or not _chars(preview):
        pytest.skip("no preview text")
    want = _chars(preview)
    covered = sum((want & _chars(text)).values()) / sum(want.values())
    assert covered >= 0.99
