"""A minimal TrueType font written in the test (no font file needed): the tables
``pyhangeul.fonts`` reads (head, hhea, hmtx, maxp, cmap format 4, name, OS/2), no outlines."""

from __future__ import annotations

import struct


def _name_table(family: str, subfamily: str) -> bytes:
    records, strings = [], b""
    for nid, text in ((1, family), (2, subfamily), (4, f"{family} {subfamily}")):
        raw = text.encode("utf-16-be")
        records.append(struct.pack(">6H", 3, 1, 0x409, nid, len(raw), len(strings)))
        strings += raw
    return struct.pack(">HHH", 0, len(records), 6 + 12 * len(records)) + b"".join(records) + strings


def _cmap_table(glyphs: dict[int, int]) -> bytes:
    """Format 4, one segment per code point (plus the closing 0xFFFF one)."""
    cps = sorted(glyphs)
    ends = [*cps, 0xFFFF]
    starts = [*cps, 0xFFFF]
    deltas = [(glyphs[c] - c) & 0xFFFF for c in cps] + [1]
    seg = len(ends)
    body = struct.pack(">4H", 2 * seg, 0, 0, 0)
    body += struct.pack(f">{seg}H", *ends) + b"\0\0" + struct.pack(f">{seg}H", *starts)
    body += struct.pack(f">{seg}H", *deltas) + struct.pack(f">{seg}H", *([0] * seg))
    sub = struct.pack(">HHH", 4, 6 + len(body), 0) + body
    return struct.pack(">HHHHI", 0, 1, 3, 1, 12) + sub


def make_font(
    family: str,
    widths: dict[str, int],
    *,
    bold: bool = False,
    units_per_em: int = 1000,
    missing: int = 500,
) -> bytes:
    """A font named ``family`` with an advance width (font units) per character."""
    chars = sorted(widths)
    glyphs = {ord(c): i + 1 for i, c in enumerate(chars)}
    advances = [missing, *(widths[c] for c in chars)]
    head = bytearray(54)
    struct.pack_into(">IIIIHH", head, 0, 0x10000, 0x10000, 0, 0x5F0F3CF5, 0, units_per_em)
    hhea = bytearray(36)
    struct.pack_into(">I", hhea, 0, 0x10000)
    struct.pack_into(">H", hhea, 34, len(advances))
    hmtx = b"".join(struct.pack(">Hh", a, 0) for a in advances)
    maxp = struct.pack(">IH", 0x5000, len(advances))
    os2 = bytearray(78)
    struct.pack_into(">H", os2, 4, 700 if bold else 400)
    struct.pack_into(">H", os2, 62, 0x20 if bold else 0x40)
    tables = {
        "OS/2": bytes(os2),
        "cmap": _cmap_table(glyphs),
        "head": bytes(head),
        "hhea": bytes(hhea),
        "hmtx": hmtx,
        "maxp": maxp,
        "name": _name_table(family, "Bold" if bold else "Regular"),
    }
    out = struct.pack(">IHHHH", 0x10000, len(tables), 0, 0, 0)
    offset = 12 + 16 * len(tables)
    directory, data = b"", b""
    for tag, body in tables.items():
        directory += struct.pack(">4sIII", tag.encode(), 0, offset + len(data), len(body))
        data += body + b"\0" * (-len(body) % 4)
    return out + directory + data
