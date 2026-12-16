import struct

import pytest

from pyhangeul.errors import InvalidFileError
from pyhangeul.hwp5.cfb import CompoundFile
from pyhangeul.hwp5.fileheader import Version
from pyhangeul.hwp5.records import Record, build_tree, flatten, parse_records, serialize_records
from pyhangeul.hwp5.tags import Tag, ctrl_id_str, make_ctrl_id
from pyhangeul.hwp5.text import Kind, decode_para_text, plain_text


def rec(tag, level, payload=b""):
    return Record(tag, level, payload)


def test_record_roundtrip_small_and_extended():
    recs = [rec(Tag.PARA_HEADER, 0, b"x" * 10), rec(Tag.PARA_TEXT, 1, b"y" * 5000)]
    data = serialize_records(recs)
    # small record: 4-byte header; large record: 4 + 4
    assert len(data) == 4 + 10 + 8 + 5000
    back = parse_records(data)
    assert [(r.tag, r.level, r.payload) for r in back] == [
        (r.tag, r.level, r.payload) for r in recs
    ]
    assert serialize_records(back) == data


def test_forced_extended_size_is_preserved():
    h = Tag.PARA_TEXT | (0 << 10) | (0xFFF << 20)
    data = struct.pack("<II", h, 3) + b"abc"
    (r,) = parse_records(data)
    assert r.force_ext_size
    assert serialize_records([r]) == data


def test_truncated_record_raises():
    data = serialize_records([rec(Tag.PARA_TEXT, 0, b"abcdef")])[:-2]
    with pytest.raises(InvalidFileError):
        parse_records(data)


def test_build_tree_by_level():
    recs = [rec(66, 0), rec(67, 1), rec(71, 1), rec(72, 2), rec(66, 2), rec(66, 0)]
    roots = build_tree(recs)
    assert [r.tag for r in roots] == [66, 66]
    assert [c.tag for c in roots[0].children] == [67, 71]
    assert [c.tag for c in roots[0].children[1].children] == [72, 66]
    assert list(flatten(roots)) == recs


def test_ctrl_id():
    assert make_ctrl_id("secd") == 0x73656364
    assert ctrl_id_str(0x73656364) == "secd"
    # stored little-endian: bytes on disk look reversed
    assert struct.pack("<I", make_ctrl_id("secd")) == b"dces"


def _wchars(*parts):
    out = b""
    for p in parts:
        out += p.encode("utf-16-le") if isinstance(p, str) else p
    return out


def test_decode_para_text_controls():
    ctrl = struct.pack("<H", 11) + struct.pack("<I", make_ctrl_id("tbl ")) + b"\0" * 8
    ctrl += struct.pack("<H", 11)
    tab = struct.pack("<H", 9) + b"\0" * 12 + struct.pack("<H", 9)
    payload = _wchars("가나", tab, "다", ctrl, struct.pack("<H", 10), "😀", struct.pack("<H", 13))
    segs = decode_para_text(payload)
    kinds = [s.kind for s in segs]
    assert kinds == [
        Kind.TEXT,
        Kind.INLINE,
        Kind.TEXT,
        Kind.EXTENDED,
        Kind.CHAR,
        Kind.TEXT,
        Kind.CHAR,
    ]
    assert segs[3].ctrl_id == make_ctrl_id("tbl ")
    assert [s.pos for s in segs] == [0, 2, 10, 11, 19, 20, 22]  # surrogate pair = 2 WCHARs
    assert plain_text(segs) == "가나\t다\n😀"


def test_version_order():
    v = Version.from_int(0x05000302)
    assert str(v) == "5.0.3.2" and v.to_int() == 0x05000302
    assert v > Version(5, 0, 3, 1)


@pytest.mark.parametrize(
    "data", [b"", b"PK\x03\x04", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 504]
)
def test_cfb_rejects_garbage(data):
    with pytest.raises(InvalidFileError):
        CompoundFile(data)


def test_hyphen_control_is_a_soft_hyphen():
    """Char 24 (하이픈) prints as nothing mid-line in Hancom: a soft hyphen (#63)."""
    segs = decode_para_text(_wchars("Word", struct.pack("<H", 24), "processor"))
    assert plain_text(segs) == "Word\u00adprocessor"
