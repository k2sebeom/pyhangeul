import io

import olefile
import pytest

from pyhangeul.hwp5.cfb import CompoundFile
from pyhangeul.hwp5.cfb_check import check_compound_file
from pyhangeul.hwp5.cfb_writer import Storage, Stream, name_key, write_compound_file


def roundtrip(root: Storage) -> CompoundFile:
    data = write_compound_file(root)
    assert check_compound_file(data) == []
    ole = olefile.OleFileIO(io.BytesIO(data))  # independent reader
    cf = CompoundFile(data)
    for path in cf.streams():
        assert ole.openstream(path).read() == cf.read(path)
    return cf


def test_mini_big_and_empty_streams():
    root = Storage(
        "Root Entry",
        [
            Stream("small", b"a" * 100),
            Stream("edge", b"b" * 4095),
            Stream("big", b"c" * 4096),
            Stream("empty", b""),
            Storage("dir", [Stream("x", b"x"), Storage("deeper", [Stream("y", b"y" * 9000)])]),
        ],
    )
    cf = roundtrip(root)
    assert cf.read("small") == b"a" * 100
    assert cf.read("edge") == b"b" * 4095
    assert cf.read("big") == b"c" * 4096
    assert cf.read("empty") == b""
    assert cf.read("dir/deeper/y") == b"y" * 9000


@pytest.mark.parametrize("count", [1, 2, 3, 7, 8, 50])
def test_many_siblings_form_valid_tree(count):
    root = Storage("Root Entry", [Stream(f"S{i}", bytes([i])) for i in range(count)])
    cf = roundtrip(root)
    assert sorted(cf.streams()) == sorted(f"S{i}" for i in range(count))


def test_large_file_uses_difat():
    # > 109 FAT sectors (109 * 128 * 512 bytes ~ 7.1 MB) forces DIFAT sectors.
    blob = bytes(range(256)) * (8 * 1024 * 1024 // 256)
    cf = roundtrip(Storage("Root Entry", [Stream("blob", blob)]))
    assert cf._first_difat != 0xFFFFFFFE
    assert cf.read("blob") == blob


def test_name_order():
    names = ["BodyText", "DocInfo", "FileHeader", "\x05HwpSummaryInformation", "PrvText", "a"]
    assert sorted(names, key=name_key) == [
        "a",
        "DocInfo",
        "PrvText",
        "BodyText",
        "FileHeader",
        "\x05HwpSummaryInformation",
    ]


def test_rejects_duplicates_and_bad_names():
    with pytest.raises(ValueError):
        write_compound_file(Storage("R", [Stream("a", b""), Stream("A", b"")]))
    with pytest.raises(ValueError):
        write_compound_file(Storage("R", [Stream("x" * 32, b"")]))
