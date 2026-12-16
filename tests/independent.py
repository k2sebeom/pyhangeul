"""Open our output with olefile, our CFB checker and zipfile, and with Hancom Office when it
is installed (tests/hancom.py): Hancom must open it, and saved again in either format it must
still hold what pyhangeul wrote."""

import io
import tempfile
import zipfile
from pathlib import Path

import olefile
from lxml import etree

from pyhangeul.hwp5.cfb_check import check_compound_file

from .hancom import assert_hancom_keeps, installed


def independent_open(fmt: str, data: bytes, *, ignore: tuple[str, ...] = ()) -> None:
    """``ignore``: keys of ``hancom.summary`` that Hancom may change in this document."""
    if fmt in ("hwp", "hwp5"):
        fmt = "hwp"
        assert check_compound_file(data) == []
        olefile.OleFileIO(io.BytesIO(data))
    else:
        z = zipfile.ZipFile(io.BytesIO(data))
        assert z.infolist()[0].filename == "mimetype"
        assert z.testzip() is None
        for name in z.namelist():
            if name.endswith((".xml", ".hpf", ".rdf")):
                etree.fromstring(z.read(name))
    if installed():
        with tempfile.TemporaryDirectory(prefix="pyhangeul-check-") as tmp:
            path = Path(tmp) / f"doc.{fmt}"
            path.write_bytes(data)
            assert_hancom_keeps(path, Path(tmp), ignore=ignore)
