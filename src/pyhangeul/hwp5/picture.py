"""Building inline pictures in HWP 5 documents.

Field values follow pictures inserted by Hancom Office 2018+ (5.1.x, e.g. hwplib
``big_file.hwp``) and rhwp's Hancom-verified picture notes:

* BIN_DATA — embedded; JPEG/PNG/GIF stored as-is ("don't compress"), others
  follow the document's compression; stream ``BinData/BIN%04X.<ext>``
* CTRL_HEADER 'gso ' — 46 bytes of common object attributes (treat as char,
  absolute size, figure numbering), no outer margins, empty description
* SHAPE_COMPONENT — '$pic' twice (top-level object), original size = current
  size, identity translation/scale/rotation matrices (196 bytes)
* SHAPE_COMPONENT_PICTURE — rectangle, crop = image size at 96 dpi, bin id,
  instance id, image dimensions (90 bytes)
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

from .records import Record
from .tags import Tag, make_ctrl_id

CTRL_GSO = make_ctrl_id("gso ")
CTRL_PIC = make_ctrl_id("$pic")
PICTURE_ATTR = 0x040A6311  # treat as char, absolute size, numbered as a figure
SHAPE_ATTR = 0x24080000  # as Hancom writes it for an untransformed picture
BIN_EMBEDDED = 0x0001
BIN_NO_COMPRESSION = 0x0020
_IDENTITY = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0)


@dataclass(frozen=True)
class BinEntry:
    attr: int
    storage_id: int | None  # None for linked files
    ext: str | None

    @property
    def embedded(self) -> bool:
        return self.attr & 0xF == BIN_EMBEDDED and self.storage_id is not None

    @classmethod
    def parse(cls, payload: bytes) -> BinEntry:
        attr = struct.unpack_from("<H", payload)[0] if len(payload) >= 2 else 0
        kind = attr & 0xF
        if kind == BIN_EMBEDDED and len(payload) >= 6:
            storage, n = struct.unpack_from("<HH", payload, 2)
            return cls(attr, storage, payload[6 : 6 + 2 * n].decode("utf-16-le", "replace"))
        if kind == 2 and len(payload) >= 4:  # OLE storage: id only
            return cls(attr, struct.unpack_from("<H", payload, 2)[0], None)
        return cls(attr, None, None)  # linked file


def bin_data_payload(bin_id: int, ext: str, *, compress: bool) -> bytes:
    attr = BIN_EMBEDDED | (0 if compress else BIN_NO_COMPRESSION)
    return struct.pack("<HHH", attr, bin_id, len(ext)) + ext.encode("utf-16-le")


def bin_stream_name(bin_id: int, ext: str) -> str:
    # an item without an extension has a stream without one (seen in Hancom files, #55)
    return f"BinData/BIN{bin_id:04X}" + (f".{ext}" if ext else "")


def ctrl_header(level: int, width: int, height: int, inst: int) -> Record:
    payload = struct.pack(
        "<IIiiIIi4HIIH",
        CTRL_GSO,
        PICTURE_ATTR,
        0,  # vertical offset
        0,  # horizontal offset
        width,
        height,
        0,  # z-order
        0, 0, 0, 0,  # outer margins
        inst,
        0,  # page-split prevention
        0,  # description length
    )  # fmt: skip
    assert len(payload) == 46
    return Record(Tag.CTRL_HEADER, level, payload)


def shape_component(level: int, width: int, height: int) -> Record:
    payload = struct.pack(
        "<IIiiHHIIIIIhii",
        CTRL_PIC,
        CTRL_PIC,
        0,  # x offset in the group
        0,  # y offset
        0,  # group level
        1,  # local file version
        width,  # original size
        height,
        width,  # current size
        height,
        SHAPE_ATTR,
        0,  # rotation angle
        width // 2,  # rotation center
        height // 2,
    )
    payload += struct.pack("<H", 1) + struct.pack("<18d", *(_IDENTITY * 3))
    assert len(payload) == 196
    return Record(Tag.SHAPE_COMPONENT, level, payload)


def picture_record(
    level: int, width: int, height: int, dim: tuple[int, int], bin_id: int, inst: int
) -> Record:
    payload = struct.pack(
        "<IiI8i4i4hbbBHBIIII",
        0, 0, 0,  # border color, thickness, attributes
        0, 0, width, 0, width, height, 0, height,  # image rectangle
        0, 0, dim[0], dim[1],  # crop (none)
        0, 0, 0, 0,  # inner margins
        0, 0, 0,  # brightness, contrast, effect
        bin_id,
        0,  # border transparency
        inst,
        0,  # picture effects
        dim[0],
        dim[1],
    )  # fmt: skip
    assert len(payload) == 90
    return Record(Tag.SHAPE_COMPONENT_PICTURE, level, payload)


def build(level: int, width: int, height: int, dim, bin_id: int, inst: int) -> Record:
    ctrl = ctrl_header(level, width, height, inst)
    sc = shape_component(level + 1, width, height)
    sc.children = [picture_record(level + 2, width, height, dim, bin_id, (inst + 1) & 0x7FFFFFFF)]
    ctrl.children = [sc]
    return ctrl


def picture_bin_id(ctrl: Record) -> int | None:
    """Bin id of a 'gso ' control that is a picture, else None."""
    sc = ctrl.child(Tag.SHAPE_COMPONENT)
    pic = sc.child(Tag.SHAPE_COMPONENT_PICTURE) if sc is not None else None
    if pic is None or len(pic.payload) < 73:
        return None
    return struct.unpack_from("<H", pic.payload, 71)[0]
