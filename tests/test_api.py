import pytest

import pyhangeul
from pyhangeul import Format, InvalidFileError, UnsupportedFileError


def test_detect_by_content():
    assert pyhangeul.detect_format(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 8) is Format.HWP5
    assert pyhangeul.detect_format(b"PK\x03\x04rest") is Format.HWPX


def test_out_of_scope_formats():
    with pytest.raises(UnsupportedFileError):
        pyhangeul.detect_format(b"HWP Document File V3.00 \x1a\x01\x02\x03\x04\x05")
    with pytest.raises(UnsupportedFileError):
        pyhangeul.detect_format(b'<?xml version="1.0"?><HWPML/>')
    with pytest.raises(InvalidFileError):
        pyhangeul.detect_format(b"hello")
