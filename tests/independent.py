"""Open our output with independent implementations (olefile, python-hwpx) and our CFB checker."""

import importlib.util
import io
import sys
import zipfile

import olefile

from pyhangeul.hwp5.cfb_check import check_compound_file

from .corpus import REFERENCES


def independent_open(fmt: str, data: bytes) -> None:
    if fmt in ("hwp", "hwp5"):
        assert check_compound_file(data) == []
        olefile.OleFileIO(io.BytesIO(data))
        return
    z = zipfile.ZipFile(io.BytesIO(data))
    assert z.infolist()[0].filename == "mimetype"
    assert z.testzip() is None
    src = REFERENCES / "python-hwpx" / "src"
    if src.is_dir() and importlib.util.find_spec("lxml"):
        sys.path.insert(0, str(src))
        from hwpx import HwpxDocument

        HwpxDocument.open(io.BytesIO(data))
