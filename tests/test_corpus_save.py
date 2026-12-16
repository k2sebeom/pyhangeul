"""Open → save → reopen over the whole corpus (tier-1 write verification)."""

import io
import sys
import zipfile

import olefile
import pytest

from pyhangeul.errors import PyHangeulError
from pyhangeul.hwp5.cfb_check import check_compound_file
from pyhangeul.hwp5.file import Hwp5File
from pyhangeul.hwpx.package import HwpxPackage

from .corpus import REFERENCES, hwp_files, hwpx_files, params, skip_read_only

pytestmark = pytest.mark.corpus


def _open(cls, path):
    try:
        f = cls.open(path)
    except PyHangeulError:
        pytest.skip("not readable (unsupported or broken)")
    skip_read_only(f)
    return f


@pytest.mark.parametrize("path", params(hwp_files()))
def test_hwp5_save_preserves_streams(path):
    f = _open(Hwp5File, path)
    out = f.to_bytes()
    assert check_compound_file(out) == []
    g = Hwp5File(out)
    ole = olefile.OleFileIO(io.BytesIO(out))
    assert sorted(g.streams()) == sorted(f.streams())
    for s in f.streams():
        assert g.raw_stream(s) == f.raw_stream(s), s
        assert ole.openstream(s).read() == f.raw_stream(s), s


@pytest.mark.parametrize("path", params(hwp_files()))
def test_hwp5_recompressed_records_roundtrip(path):
    f = _open(Hwp5File, path)
    try:
        names = ["DocInfo", *f.section_streams]
    except PyHangeulError:
        pytest.skip("distribution document")
    before = {n: f.stream(n) for n in names}
    f.set_records("DocInfo", f.docinfo)
    for i, n in enumerate(f.section_streams):
        f.set_records(n, f.section(i))
    g = Hwp5File(f.to_bytes())
    for n in names:
        assert g.stream(n) == before[n], n


@pytest.mark.parametrize("path", params(hwpx_files()))
def test_hwpx_save_preserves_parts(path):
    pkg = _open(HwpxPackage, path)
    out = pkg.to_bytes()
    z = zipfile.ZipFile(io.BytesIO(out))
    assert z.testzip() is None
    src = zipfile.ZipFile(path)
    if "mimetype" in src.namelist():
        first = z.infolist()[0]
        assert first.filename == "mimetype" and first.compress_type == zipfile.ZIP_STORED
    for name in dict.fromkeys(src.namelist()):
        assert z.read(name) == src.read(name), name


def _python_hwpx():
    pytest.importorskip("lxml")
    sys.path.insert(0, str(REFERENCES / "python-hwpx" / "src"))
    try:
        from hwpx import HwpxDocument
    except ImportError:
        pytest.skip("python-hwpx submodule not available")
    return HwpxDocument


@pytest.mark.parametrize("path", params(hwpx_files()[:200]))
def test_hwpx_saved_file_opens_in_python_hwpx(path):
    """Cross-check with an independent implementation (only if the original opens)."""
    doc_cls = _python_hwpx()
    pkg = _open(HwpxPackage, path)
    try:
        doc_cls.open(str(path))
    except Exception:
        pytest.skip("python-hwpx cannot open the original either")
    doc_cls.open(io.BytesIO(pkg.to_bytes()))
