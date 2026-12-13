"""Table and cell formatting logic shared by both backends.

Backends supply storage primitives (``_border_fill`` / ``_set_border_fill``, ``_size`` /
``_set_size`` …); the mixins turn them into one API.
"""

from __future__ import annotations

from dataclasses import replace

from .borders import Border, BorderFill, Borders, Margins

V_ALIGNS = ("top", "center", "bottom")

_THIN = Border()  # Hancom's default cell line: solid 0.12 mm black


def split_widths(total: int, n: int) -> list[int]:
    """``n`` equal widths summing to ``total`` (the last one takes the remainder)."""
    widths = [total // n] * n
    widths[-1] += total - sum(widths)
    return widths


class CellFormatMixin:
    """``cell.borders``, ``cell.fill``, ``cell.margin``, ``cell.vertical_align`` …"""

    # backend primitives
    def _border_fill(self) -> BorderFill: ...
    def _set_border_fill(self, bf: BorderFill) -> None: ...

    @property
    def borders(self) -> Borders:
        return self._border_fill().borders

    @borders.setter
    def borders(self, value) -> None:
        self._set_border_fill(replace(self._border_fill(), borders=Borders.coerce(value)))

    @property
    def fill(self) -> str | None:
        """Background color ("#RRGGBB"), None for no fill."""
        return self._border_fill().fill

    @fill.setter
    def fill(self, value: str | None) -> None:
        from .model import parse_color

        color = None if value is None else parse_color(value)
        self._set_border_fill(replace(self._border_fill(), fill=color))

    def split(self, rows: int | None = None, cols: int | None = None) -> list:
        """Split this merged cell along the table grid (default: back into single cells).
        See ``table.split``."""
        return self.table.split(self.row, self.col, rows, cols)

    def set_border(self, side: str, border: Border | str | None) -> None:
        """Change one side: ``cell.set_border("bottom", Border("double", mm(0.5)))``."""
        if side not in ("left", "right", "top", "bottom"):
            raise ValueError(f"side must be left, right, top or bottom, not {side!r}")
        self.borders = replace(self.borders, **{side: border})


class TableFormatMixin:
    """``table.col_widths``, ``table.row_heights``, ``table.set_borders``, ``table.merge`` …"""

    # backend primitives (cells): _set_addr(row, col), _set_span(rows, cols), _set_size(w, h),
    # _is_blank(), _absorb(cells) (move their paragraphs to the end), _remove(),
    # _clone_blank(row, col, rows, cols, w, h) (an empty cell like this one, in place)
    # (table): _grid_changed(rows, cols) — cells were removed and these (old) rows/columns
    # dropped; bring the row/column counts and per-row bookkeeping up to date

    rows: int
    cols: int

    @property
    def col_widths(self) -> list[int]:
        """Width of each column, from the cells that span one column (HWPUNIT)."""
        widths: list[int | None] = [None] * self.cols
        for c in self.cells:
            if c.col_span == 1 and c.col < self.cols and widths[c.col] is None:
                widths[c.col] = c.width
        known = [w for w in widths if w is not None]
        rest = (self.width - sum(known)) // max(1, widths.count(None))
        return [w if w is not None else rest for w in widths]

    @col_widths.setter
    def col_widths(self, widths: list[int]) -> None:
        widths = [int(w) for w in widths]
        if len(widths) != self.cols or min(widths) <= 0:
            raise ValueError(f"give {self.cols} positive column widths, not {widths!r}")
        for c in self.cells:
            c._set_size(sum(widths[c.col : c.col + c.col_span]), c.height)
        self._set_size(sum(widths), self.height)

    @property
    def row_heights(self) -> list[int]:
        heights: list[int | None] = [None] * self.rows
        for c in self.cells:
            if c.row_span == 1 and c.row < self.rows and heights[c.row] is None:
                heights[c.row] = c.height
        known = [h for h in heights if h is not None]
        rest = (self.height - sum(known)) // max(1, heights.count(None))
        return [h if h is not None else rest for h in heights]

    @row_heights.setter
    def row_heights(self, heights: list[int]) -> None:
        heights = [int(h) for h in heights]
        if len(heights) != self.rows or min(heights) <= 0:
            raise ValueError(f"give {self.rows} positive row heights, not {heights!r}")
        for c in self.cells:
            c._set_size(c.width, sum(heights[c.row : c.row + c.row_span]))
        self._set_size(self.width, sum(heights))

    def set_row_height(self, row: int, height: int) -> None:
        heights = self.row_heights
        heights[row] = height
        self.row_heights = heights

    def set_col_width(self, col: int, width: int) -> None:
        widths = self.col_widths
        widths[col] = width
        self.col_widths = widths

    def set_borders(self, outer=_THIN, inner=_THIN) -> None:
        """Lines around the table (``outer``) and between cells (``inner``); None: no line."""
        for c in self.cells:
            last_row = c.row + c.row_span >= self.rows
            last_col = c.col + c.col_span >= self.cols
            c.borders = Borders(
                left=outer if c.col == 0 else inner,
                right=outer if last_col else inner,
                top=outer if c.row == 0 else inner,
                bottom=outer if last_row else inner,
            )

    def set_fill(self, color: str | None, *, rows=None, cols=None) -> None:
        """Fill the cells in ``rows`` × ``cols`` (default: all), e.g. a header row."""
        rows = range(self.rows) if rows is None else rows
        cols = range(self.cols) if cols is None else cols
        for c in self.cells:
            if c.row in rows and c.col in cols:
                c.fill = color

    def merge(self, r1: int, c1: int, r2: int, c2: int):
        """Merge the cells in rows ``r1``–``r2`` × columns ``c1``–``c2`` (inclusive) into the
        top-left one and return it.

        As Hancom does: the covered cells' paragraphs move to the end of the merged cell in
        reading order, the merged cell is as wide/tall as the area, and rows/columns of the
        area left without a cell starting in them are dropped (merging two whole rows leaves
        one row, a whole table one cell). Blank cells add no empty paragraphs. A merged cell
        sticking out of the area raises ValueError.
        """
        r1, r2 = sorted((r1, r2))
        c1, c2 = sorted((c1, c2))
        if r1 < 0 or c1 < 0 or r2 >= self.rows or c2 >= self.cols:
            size = f"{self.rows}x{self.cols}"
            raise IndexError(f"({r1},{c1})–({r2},{c2}) is outside the {size} table")
        inside = []
        for c in self.cells:
            last_r, last_c = c.row + c.row_span - 1, c.col + c.col_span - 1
            if c.row > r2 or last_r < r1 or c.col > c2 or last_c < c1:
                continue
            if c.row < r1 or last_r > r2 or c.col < c1 or last_c > c2:
                raise ValueError(
                    f"cell ({c.row},{c.col}) spanning {c.row_span}x{c.col_span} crosses the "
                    f"edge of ({r1},{c1})–({r2},{c2})"
                )
            inside.append(c)
        top = next(c for c in inside if (c.row, c.col) == (r1, c1))
        if len(inside) == 1:
            return top
        width = sum(c.width for c in inside if c.row == r1)
        height = sum(c.height for c in inside if c.col == c1)
        rest = sorted((c for c in inside if c != top), key=lambda c: (c.row, c.col))
        top._absorb([c for c in rest if not c._is_blank()])
        for c in rest:
            c._remove()
        top._set_span(r2 - r1 + 1, c2 - c1 + 1)
        top._set_size(width, height)
        self._fold(range(r1 + 1, r2 + 1), range(c1 + 1, c2 + 1))
        return self.cell(r1, c1)

    def split(self, row: int, col: int, rows: int | None = None, cols: int | None = None) -> list:
        """Split the merged cell covering (``row``, ``col``) into ``rows`` × ``cols`` cells
        along the table grid (default: one per covered slot) and return them, reading order.

        As Hancom does: the content stays in the first cell, the new cells are empty with
        the same borders, fill and margins, sized from the column widths / row heights.
        """
        cell = self.cell(row, col)
        rs, cs = cell.row_span, cell.col_span
        rows, cols = rows or rs, cols or cs
        if rs % rows or cs % cols:
            raise ValueError(
                f"a {rs}x{cs} cell splits along the grid only: rows must divide {rs}, "
                f"cols must divide {cs} (splitting a single cell adds grid lines, not supported)"
            )
        if rows == cols == 1:
            return [cell]
        pr, pc = rs // rows, cs // cols
        widths = _fit(self.col_widths[cell.col : cell.col + cs], cell.width)
        heights = _fit(self.row_heights[cell.row : cell.row + rs], cell.height)
        r0, c0 = cell.row, cell.col
        pieces = []
        for i in range(rows):
            for j in range(cols):
                w = sum(widths[j * pc : (j + 1) * pc])
                h = sum(heights[i * pr : (i + 1) * pr])
                pieces.append((r0 + i * pr, c0 + j * pc, w, h))
        _, _, w, h = pieces[0]
        cell._set_span(pr, pc)
        cell._set_size(w, h)
        for r, c, w, h in pieces[1:]:
            cell._clone_blank(r, c, pr, pc, w, h)
        self._grid_changed([], [])
        return [self.cell(r, c) for r, c, _, _ in pieces]

    def _fold(self, rows: range, cols: range) -> None:
        """Drop the rows in ``rows`` that no cell starts in and the columns in ``cols`` that
        no cell starts at, folding them into the cells spanning them. Hancom does this after
        a merge (a Hancom-saved merge of a whole 2x2 table is one 1x1 cell); it never saves
        a row without a cell starting in it (all 644 corpus tables with merged cells)."""
        cells = self.cells
        rows_out = sorted(set(rows) - {c.row for c in cells})
        cols_out = sorted(set(cols) - {c.col for c in cells})
        for c in cells:
            last_r, last_c = c.row + c.row_span - 1, c.col + c.col_span - 1
            in_r = sum(1 for r in rows_out if c.row < r <= last_r)
            in_c = sum(1 for k in cols_out if c.col < k <= last_c)
            if in_r or in_c:
                c._set_span(c.row_span - in_r, c.col_span - in_c)
            up = sum(1 for r in rows_out if r < c.row)
            left = sum(1 for k in cols_out if k < c.col)
            if up or left:
                c._set_addr(c.row - up, c.col - left)
        self._grid_changed(rows_out, cols_out)


def _fit(sizes: list[int], total: int) -> list[int]:
    """``sizes`` with the last one adjusted so they add up to ``total``."""
    sizes = list(sizes)
    sizes[-1] = max(1, sizes[-1] + total - sum(sizes))
    return sizes


def grid_problems(rows: int, cols: int, cells: list[tuple[int, int, int, int]]) -> list[str]:
    """Problems of a cell layout ``(row, col, row_span, col_span)``: overlapping cells,
    holes, rows without a cell starting in them (every Hancom-written corpus table is
    free of all three)."""
    seen: set[tuple[int, int]] = set()
    for r, c, rs, cs in cells:
        for rr in range(r, r + rs):
            for cc in range(c, c + cs):
                if (rr, cc) in seen:
                    return [f"cells overlap at ({rr},{cc})"]
                seen.add((rr, cc))
    out = []
    if len(seen) != rows * cols:
        hole = next((r, c) for r in range(rows) for c in range(cols) if (r, c) not in seen)
        out.append(f"no cell covers ({hole[0]},{hole[1]})")
    empty = sorted(set(range(rows)) - {r for r, *_ in cells})
    if empty:
        out.append(f"row {empty[0]} has no cell starting in it")
    return out


def check_v_align(value: str) -> str:
    v = str(value).lower()
    if v not in V_ALIGNS:
        raise ValueError(f"vertical_align must be one of {V_ALIGNS}, not {value!r}")
    return v


def coerce_margins(value) -> Margins:
    if isinstance(value, Margins):
        return value
    if isinstance(value, (int, float)):
        v = int(value)
        return Margins(v, v, v, v)
    raise TypeError(f"margin must be Margins or one length, not {value!r}")


def table_layout(
    rows: int,
    cols: int,
    available: int,
    width: int | None = None,
    row_height: int | None = None,
    col_widths: list[int] | None = None,
    row_heights: list[int] | None = None,
    default_row: int = 1000 + 141 + 141,
) -> tuple[list[int], list[int]]:
    """Column widths and row heights of a new table; ``available`` is the room in the
    column or cell (minus the table's outer margins)."""
    if rows < 1 or cols < 1:
        raise ValueError("a table needs at least one row and one column")
    if col_widths is not None:
        widths = [int(w) for w in col_widths]
        if len(widths) != cols or min(widths) <= 0:
            raise ValueError(f"give {cols} positive column widths, not {col_widths!r}")
        if width is not None and width != sum(widths):
            raise ValueError("width and col_widths disagree")
    else:
        total = width or available
        if total < cols:
            raise ValueError(f"a {total}-unit wide table cannot hold {cols} columns")
        widths = split_widths(total, cols)
    if sum(widths) > available:
        raise ValueError(
            f"the table is {sum(widths)} wide but only {available} fits (HWPUNIT; "
            "the page body or the cell, minus the table's outer margins)"
        )
    if row_heights is not None:
        heights = [int(h) for h in row_heights]
        if len(heights) != rows or min(heights) <= 0:
            raise ValueError(f"give {rows} positive row heights, not {row_heights!r}")
    else:
        heights = [row_height or default_row] * rows
    return widths, heights
