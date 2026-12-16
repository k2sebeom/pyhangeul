"""The Hancom-made fixtures themselves: complete, and without personal data."""

import re
import zipfile

import olefile
import pytest

from .fixtures import DIR, MANIFEST, pair_params


def test_every_fixture_has_both_files():
    assert MANIFEST
    for name, entry in MANIFEST.items():
        assert (DIR / f"{name}.hwp").is_file() and (DIR / f"{name}.hwpx").is_file(), name
        assert entry["about"] and entry["hancom"]
    files = {p.stem for p in DIR.iterdir() if p.suffix in (".hwp", ".hwpx")}
    assert files == set(MANIFEST)


@pytest.mark.parametrize("pair", pair_params())
def test_no_author_or_dates(pair):
    """scripts/make-fixtures.py empties the author, last saver and dates Hancom writes."""
    _, hwp, hwpx = pair
    hpf = zipfile.ZipFile(hwpx).read("Contents/content.hpf").decode("utf-8")
    filled = re.findall(
        r'<opf:meta name="(creator|lastsaveby|CreatedDate|ModifiedDate|date)"[^>]*>[^<]+<', hpf
    )
    assert filled == []
    ole = olefile.OleFileIO(str(hwp))
    if ole.exists("\x05HwpSummaryInformation"):
        props = ole.getproperties("\x05HwpSummaryInformation")
        author = props.get(4)  # PIDSI_AUTHOR
        assert not author or set(str(author).split("\x00")[0]) <= {"x"}


@pytest.mark.parametrize("pair", pair_params())
def test_hancom_laid_the_document_out(pair):
    """Every body paragraph of the HWP has the lines Hancom laid out: the hidden Hancom lays
    text out lazily, and make-fixtures.py waits for it (Hancom.layout)."""
    from pyhangeul.hwp5.file import Hwp5File
    from pyhangeul.hwp5.tags import Tag

    _, hwp, _ = pair
    body = [r for roots in Hwp5File(hwp.read_bytes()).sections() for r in roots]
    assert all(r.child(Tag.PARA_LINE_SEG) is not None for r in body if r.tag == Tag.PARA_HEADER)
