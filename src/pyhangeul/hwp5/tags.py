"""Record tag IDs and control IDs (spec §4.1, §4.2, §4.3)."""

from __future__ import annotations

from enum import IntEnum

BEGIN = 0x10


class Tag(IntEnum):
    # DocInfo
    DOCUMENT_PROPERTIES = BEGIN
    ID_MAPPINGS = BEGIN + 1
    BIN_DATA = BEGIN + 2
    FACE_NAME = BEGIN + 3
    BORDER_FILL = BEGIN + 4
    CHAR_SHAPE = BEGIN + 5
    TAB_DEF = BEGIN + 6
    NUMBERING = BEGIN + 7
    BULLET = BEGIN + 8
    PARA_SHAPE = BEGIN + 9
    STYLE = BEGIN + 10
    DOC_DATA = BEGIN + 11
    DISTRIBUTE_DOC_DATA = BEGIN + 12
    COMPATIBLE_DOCUMENT = BEGIN + 14
    LAYOUT_COMPATIBILITY = BEGIN + 15
    TRACKCHANGE = BEGIN + 16
    MEMO_SHAPE = BEGIN + 76
    FORBIDDEN_CHAR = BEGIN + 78
    TRACK_CHANGE = BEGIN + 80
    TRACK_CHANGE_AUTHOR = BEGIN + 81
    # BodyText
    PARA_HEADER = BEGIN + 50
    PARA_TEXT = BEGIN + 51
    PARA_CHAR_SHAPE = BEGIN + 52
    PARA_LINE_SEG = BEGIN + 53
    PARA_RANGE_TAG = BEGIN + 54
    CTRL_HEADER = BEGIN + 55
    LIST_HEADER = BEGIN + 56
    PAGE_DEF = BEGIN + 57
    FOOTNOTE_SHAPE = BEGIN + 58
    PAGE_BORDER_FILL = BEGIN + 59
    SHAPE_COMPONENT = BEGIN + 60
    TABLE = BEGIN + 61
    SHAPE_COMPONENT_LINE = BEGIN + 62
    SHAPE_COMPONENT_RECTANGLE = BEGIN + 63
    SHAPE_COMPONENT_ELLIPSE = BEGIN + 64
    SHAPE_COMPONENT_ARC = BEGIN + 65
    SHAPE_COMPONENT_POLYGON = BEGIN + 66
    SHAPE_COMPONENT_CURVE = BEGIN + 67
    SHAPE_COMPONENT_OLE = BEGIN + 68
    SHAPE_COMPONENT_PICTURE = BEGIN + 69
    SHAPE_COMPONENT_CONTAINER = BEGIN + 70
    CTRL_DATA = BEGIN + 71
    EQEDIT = BEGIN + 72
    SHAPE_COMPONENT_TEXTART = BEGIN + 74
    FORM_OBJECT = BEGIN + 75
    MEMO_LIST = BEGIN + 77
    CHART_DATA = BEGIN + 79
    VIDEO_DATA = BEGIN + 82
    SHAPE_COMPONENT_UNKNOWN = BEGIN + 99


def tag_name(tag_id: int) -> str:
    try:
        return Tag(tag_id).name
    except ValueError:
        return f"TAG_{tag_id:#x}"


def make_ctrl_id(s: str) -> int:
    """``MAKE_4CHID``: 'secd' -> 0x73656364 (stored little-endian on disk)."""
    b = s.encode("ascii")
    if len(b) != 4:
        raise ValueError(f"control id must be 4 ASCII characters: {s!r}")
    return int.from_bytes(b, "big")


def ctrl_id_str(ctrl_id: int) -> str:
    return ctrl_id.to_bytes(4, "big").decode("latin-1")
