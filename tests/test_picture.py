import struct
import zlib

import pytest

import pyhangeul
from pyhangeul.errors import UnsupportedFileError
from pyhangeul.hwp5.picture import BinEntry, bin_stream_name
from pyhangeul.hwp5.structs import parse_line_segs
from pyhangeul.hwp5.tags import Tag
from pyhangeul.image import fit_size, probe
from pyhangeul.units import mm

from .fixtures import fixture
from .hancom import assert_hancom_keeps, needs_hancom
from .independent import independent_open

FORMATS = ["hwp", "hwpx"]


def png(w: int, h: int, rgb=(255, 0, 0)) -> bytes:
    raw = b"".join(b"\x00" + bytes(rgb) * w for _ in range(h))

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def jpeg_header(w: int, h: int) -> bytes:
    app0 = b"\xff\xe0" + struct.pack(">H", 16) + b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    sof0 = b"\xff\xc0" + struct.pack(">HBHHB", 11, 8, h, w, 1) + b"\x01\x11\x00"
    return b"\xff\xd8" + app0 + sof0 + b"\xff\xd9"


def bmp(w: int, h: int) -> bytes:
    row = (w * 3 + 3) & ~3
    pixels = bytes(row * h)
    info = struct.pack("<IiiHHIIiiII", 40, w, -h, 1, 24, 0, len(pixels), 2835, 2835, 0, 0)
    head = b"BM" + struct.pack("<IHHI", 14 + len(info) + len(pixels), 0, 0, 14 + len(info))
    return head + info + pixels


GIF = b"GIF89a" + struct.pack("<HH", 7, 3) + b"\x00\x00\x00" + b"\x3b"


def test_probe_formats():
    assert probe(png(40, 20)).size == (3000, 1500)  # 96 dpi
    j = probe(jpeg_header(640, 480))
    assert (j.ext, j.width, j.height, j.compressed) == ("jpg", 640, 480, True)
    g = probe(GIF)
    assert (g.ext, g.width, g.height) == ("gif", 7, 3)
    b = probe(bmp(5, 4))
    assert (b.ext, b.width, b.height, b.compressed) == ("bmp", 5, 4, False)
    with pytest.raises(UnsupportedFileError):
        probe(b"not an image")


def test_fit_size():
    info = probe(png(40, 20))
    assert fit_size(info, None, None, 42520) == (3000, 1500)
    assert fit_size(info, None, None, 1000) == (1000, 500)  # shrunk to the line
    assert fit_size(info, 6000, None, 1000) == (6000, 3000)  # explicit width wins
    assert fit_size(info, None, 750, 1000) == (1500, 750)
    assert fit_size(info, 100, 200, 1000) == (100, 200)


def _build(fmt):
    d = pyhangeul.new(fmt)
    d.paragraphs[0].text = "그림 앞"
    d.add_picture(png(40, 20))
    d.paragraphs[0].add_picture(png(2000, 100, (0, 0, 255)))  # wider than the column
    d.add_picture(bmp(8, 8), width=mm(20))
    d.add_paragraph("그림 뒤")
    return d


@pytest.mark.parametrize("fmt", FORMATS)
def test_add_picture_reread(fmt):
    data = _build(fmt).to_bytes()
    independent_open(fmt, data)
    d = pyhangeul.open(data)
    assert d.validate() == []
    assert d.text == "그림 앞\n\n\n그림 뒤"
    pics = d.pictures
    assert [(p.ext, p.data) for p in pics] == [
        ("png", png(2000, 100, (0, 0, 255))),
        ("png", png(40, 20)),
        ("bmp", bmp(8, 8)),
    ]
    wide, small, square = pics
    assert (small.width, small.height) == (3000, 1500)
    assert wide.width == d.sections[0].text_width
    assert wide.height == round(7500 * wide.width / 150000)
    assert square.width == square.height == mm(20)


def test_both_formats_build_the_same_pictures():
    a, b = (pyhangeul.open(_build(f).to_bytes()) for f in FORMATS)
    assert [(p.width, p.height, p.data) for p in a.pictures] == [
        (p.width, p.height, p.data) for p in b.pictures
    ]


def test_hwp5_picture_line_is_as_tall_as_the_picture():
    d = pyhangeul.new("hwp")
    d.paragraphs[0].text = "글"
    p = d.paragraphs[0]
    pic = p.add_picture(png(40, 80))
    [seg] = parse_line_segs(p.record.child(Tag.PARA_LINE_SEG).payload)
    assert seg.vert_size == seg.text_height == pic.height
    assert seg.baseline == round(pic.height * 0.85)


def test_hwp5_stores_compressed_images_raw():
    d = pyhangeul.open(_build("hwp").to_bytes())
    entries = d.docinfo.bin_data()
    assert [(e.ext, bool(e.attr & 0x20)) for e in entries] == [
        ("png", True),
        ("png", True),
        ("bmp", False),  # BMP follows the document's compression
    ]
    png_stream = d.file.raw_stream(f"BinData/BIN{entries[0].storage_id:04X}.png")
    assert png_stream.startswith(b"\x89PNG")


def test_hwpx_stores_compressed_images_raw():
    import io
    import zipfile

    z = zipfile.ZipFile(io.BytesIO(_build("hwpx").to_bytes()))
    methods = {
        i.filename: i.compress_type for i in z.infolist() if i.filename.startswith("BinData")
    }
    assert methods == {
        "BinData/image1.png": zipfile.ZIP_STORED,
        "BinData/image2.png": zipfile.ZIP_STORED,
        "BinData/image3.bmp": zipfile.ZIP_DEFLATED,
    }


def _old_storage_ids():
    """Hancom's save of two pictures, renumbered as Hancom 5.0.1.7 files are: BIN_DATA storage
    ids (2, 3) that differ from the positions (1, 2) pictures refer to. (Hancom 2024 numbers
    them anew on every save.)"""
    d = pyhangeul.open(fixture("resaved_nested", "hwp"))
    entries = [r for root in d.docinfo.roots for r in root.walk() if r.tag == Tag.BIN_DATA]
    for rec in reversed(entries):  # BIN0002 -> BIN0003 first
        e = BinEntry.parse(rec.payload)
        old = bin_stream_name(e.storage_id, e.ext)
        d.file._changes[bin_stream_name(e.storage_id + 1, e.ext)] = d.file.raw_stream(old)
        d.file.delete_stream(old)
        payload = bytearray(rec.payload)
        struct.pack_into("<H", payload, 2, e.storage_id + 1)
        rec.payload = bytes(payload)
    d.docinfo.dirty = True
    return pyhangeul.open(d.to_bytes())


def test_bin_reference_is_a_position_not_a_storage_id():
    d = _old_storage_ids()
    assert [e.storage_id for e in d.docinfo.bin_data()] == [2, 3]
    before = [(p.bin_id, p.data) for p in d.pictures]
    assert [b for b, _ in before] == [1, 2] and all(data is not None for _, data in before)
    d.add_picture(png(4, 4))
    d = pyhangeul.open(d.to_bytes())
    assert d.validate() == []
    assert [(p.bin_id, p.data) for p in d.pictures][: len(before)] == before
    new = d.pictures[-1]
    assert new.data == png(4, 4)
    assert {e.storage_id for e in d.docinfo.bin_data()} == {2, 3, 4}


@needs_hancom
@pytest.mark.parametrize("fmt", FORMATS)
def test_hancom_sees_the_pictures(fmt, tmp_path):
    p = tmp_path / f"pics.{fmt}"
    _build(fmt).save(p)
    got = assert_hancom_keeps(p, tmp_path)
    ours = sorted((x.width, x.height, x.data) for x in pyhangeul.open(p).iter_pictures())
    assert ours
    for doc in (got.hwp, got.hwpx):
        assert sorted((x.width, x.height, x.data) for x in doc.iter_pictures()) == ours


def test_hwp5_item_without_an_extension():
    """Hancom can store an image item with no extension, its stream named ``BIN005D`` with
    no dot (a government press release, #55): it reads, saves and converts."""
    import io
    import zipfile

    from pyhangeul.hwp5.picture import BIN_EMBEDDED
    from pyhangeul.hwp5.tags import Tag

    d = pyhangeul.new("hwp")
    image = png(3, 2)
    d.add_picture(image)
    d = pyhangeul.open(d.to_bytes())
    (rec,) = [r for root in d.docinfo.roots for r in root.walk() if r.tag == Tag.BIN_DATA]
    (entry,) = d.docinfo.bin_data()
    old = f"BinData/BIN{entry.storage_id:04X}.png"
    data = d.file.raw_stream(old)
    rec.payload = struct.pack("<HHH", BIN_EMBEDDED | 0x20, entry.storage_id, 0)  # stored raw
    d.docinfo.dirty = True
    d.file.delete_stream(old)
    d.file.set_stream(old[:-4], data, compress=False)
    d = pyhangeul.open(d.to_bytes())
    assert d.docinfo.bin_data()[0].ext == ""
    assert d.validate() == []
    assert d.pictures[0].data == image and d.pictures[0].ext == "png"  # sniffed
    again = pyhangeul.open(d.to_bytes())
    assert again.validate() == [] and again.pictures[0].data == image
    hwpx = pyhangeul.convert(d.to_bytes()).data
    names = zipfile.ZipFile(io.BytesIO(hwpx)).namelist()
    assert "BinData/image1.png" in names
    assert pyhangeul.open(hwpx).pictures[0].data == image
