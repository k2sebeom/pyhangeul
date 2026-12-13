"""The plain-text preview Hancom stores next to a document (HWPX ``Preview/PrvText.txt``,
HWP 5 ``PrvText``), shared by both formats.

Format (measured on the Hancom-saved corpus): every paragraph ends with CRLF; an object with
paragraphs (table, text box …) is written where it is anchored, each table cell as
``<text>`` (its paragraphs joined by spaces), a line break before every cell in the first
column; tabs become spaces and line breaks vanish; only the first 1022 characters are kept,
cells cut off at the end closed with ``>``.
"""

from __future__ import annotations

LIMIT = 1022  # characters, closing ">" included (1022 in 206 of 225 cut-off HWPX previews)
CRLF = "\r\n"
# Cell delimiters are kept apart from text so truncation knows which cells are open.
OPEN, CLOSE = object(), object()


def finish(pieces: list, limit: int = LIMIT) -> str:
    """Join text pieces and OPEN/CLOSE markers, cutting at ``limit`` characters."""
    text: list[str] = []
    size = depth = 0
    for piece in pieces:
        if piece is OPEN:
            piece, depth = "<", depth + 1
        elif piece is CLOSE:
            piece, depth = ">", depth - 1
        if size + len(piece) + depth > limit:  # cut here; close the cells left open
            text.append(piece[: max(limit - size - depth, 0)] + ">" * depth)
            break
        text.append(piece)
        size += len(piece)
    return "".join(text)
