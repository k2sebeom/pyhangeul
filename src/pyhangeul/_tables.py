"""Table and cell formatting logic shared by both backends.

Backends supply storage primitives (``_border_fill`` / ``_set_border_fill``, ``_size`` /
``_set_size`` …); the mixins turn them into one API.
"""

from __future__ import annotations

from dataclasses import replace
from itertools import pairwise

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

    def _blank_extent(self, rows: bool) -> int:
        """Height of an empty row copied from this cell: one line at its first paragraph's
        font size plus the top/bottom inner margins (Hancom: 1000 + 141 + 141 = 1282 for a
        10 pt cell stored 282 high). 0 across (column widths are taken as stored)."""
        if not rows:
            return 0
        p = self.paragraphs[0]
        size = p.runs[0].size if p.runs else self.doc._char_format_of(p.style._char_ref()).size
        m = self.margin
        return size + m.top + m.bottom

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

    def _layout_edges(self) -> list[int]:
        """The column edges Hancom draws this table with (``layout_edges``)."""
        cells = [(c.col, c.col_span, c.width, c.margin.left + c.margin.right) for c in self.cells]
        return layout_edges(self.cols, cells)

    def _grid_widths(self) -> list[int]:
        """Width of each column as Hancom draws it: what splitting and inserting/deleting
        columns size the cells by, so that the rows keep their column edges in one place."""
        x = self._layout_edges()
        return [b - a for a, b in pairwise(x)]

    def _fit_width(self) -> None:
        """Store the width Hancom lays the table out to (it recomputes it on opening, #98):
        after cells changed, a cell narrower than its margins + 1 mm widens its column."""
        width = self._layout_edges()[-1]
        if width != self.width:
            self._set_size(width, self.height)

    @col_widths.setter
    def col_widths(self, widths: list[int]) -> None:
        widths = [int(w) for w in widths]
        if len(widths) != self.cols or min(widths) <= 0:
            raise ValueError(f"give {self.cols} positive column widths, not {widths!r}")
        for c in self.cells:
            c._set_size(sum(widths[c.col : c.col + c.col_span]), c.height)
        self._set_size(sum(widths), self.height)
        self._fit_width()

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
        self._fit_width()
        return self.cell(r1, c1)

    def split(self, row: int, col: int, rows: int | None = None, cols: int | None = None) -> list:
        """Split the merged cell covering (``row``, ``col``) into ``rows`` × ``cols`` cells
        along the table grid (default: one per covered slot) and return them, reading order.

        As Hancom does: the content stays in the first cell, the new cells are empty with
        the same borders, fill and margins, sized from the column widths / row heights.
        The table keeps its width unless a new cell is narrower than its inner margins +
        1 mm: Hancom draws that cell's column wider and saves the wider table, so pyhangeul
        stores that width too (a sliver column between two near edges, #98).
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
        widths = _fit(self._grid_widths()[cell.col : cell.col + cs], cell.width)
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
        self._fit_width()
        return [self.cell(r, c) for r, c, _, _ in pieces]

    # -- inserting and deleting rows and columns --------------------------------

    def insert_rows(self, at: int, count: int = 1, *, copy_from: int | None = None) -> list:
        """Insert ``count`` empty rows so that the first one is row ``at`` (``at=rows``
        appends) and return their new cells.

        As Hancom does (python-hwpx ``hancom_saved/table_insert_row_*``): the new rows copy
        the cells of row ``copy_from`` (default: the row above, or row 0 when inserting at
        the top) — their column spans (merged cells), borders, fill, margins, height and
        paragraph and character shapes, without text. A merged cell that crosses the
        insertion line gets taller by the new rows instead (its stored height is kept); one
        that only touches it does not. The table grows by the new rows' height. New rows
        inside the leading title rows (``cell.header``) are title rows too.
        """
        return self._insert(True, at, count, copy_from)

    def insert_cols(self, at: int, count: int = 1, *, copy_from: int | None = None) -> list:
        """Insert ``count`` empty columns so that the first one is column ``at`` and return
        their new cells: like ``insert_rows`` across (copies column ``copy_from``, default
        the one to the left; python-hwpx ``hancom_saved/table_insert_column_*``). The table
        gets wider by the copied column's width, as in Hancom: it may then be wider than
        the page; set ``col_widths`` to fit it again."""
        return self._insert(False, at, count, copy_from)

    def delete_rows(self, first: int, last: int | None = None) -> None:
        """Delete rows ``first``–``last`` (inclusive; default just ``first``).

        Cells lying in them go with their content. A merged cell reaching outside them
        stays with its content, spanning fewer rows (moved up to ``first`` when it started
        in a deleted row) and lower by the deleted rows' height. The table gets lower by
        their height. Deleting every row raises ValueError (delete the table's paragraph).
        """
        self._delete(True, first, last)

    def delete_cols(self, first: int, last: int | None = None) -> None:
        """Delete columns ``first``–``last`` (inclusive): like ``delete_rows`` across; the
        table gets narrower by their width."""
        self._delete(False, first, last)

    def _axis(self, rows: bool):
        """Accessors along rows (True) or columns (False): count, the cell's position and
        span on this axis and the other one, the line sizes, and setters."""
        if rows:
            return (
                self.rows, lambda c: c.row, lambda c: c.row_span,
                lambda c: c.col, lambda c: c.col_span, self.row_heights,
            )  # fmt: skip
        return (
            self.cols, lambda c: c.col, lambda c: c.col_span,
            lambda c: c.row, lambda c: c.row_span, self._grid_widths(),
        )  # fmt: skip

    def _insert(self, rows: bool, at: int, count: int, copy_from: int | None) -> list:
        n, pos, span, opos, ospan, sizes = self._axis(rows)
        at, count = int(at), int(count)
        if not 0 <= at <= n:
            raise IndexError(f"{'row' if rows else 'column'} {at} is outside 0–{n}")
        if count < 1:
            raise ValueError(f"insert at least one {'row' if rows else 'column'}, not {count}")
        src = (at - 1 if at > 0 else 0) if copy_from is None else int(copy_from)
        if not 0 <= src < n:
            raise IndexError(f"no {'row' if rows else 'column'} {src} to copy")
        other = self.cols if rows else self.rows
        other_sizes = self._grid_widths() if rows else self.row_heights
        cells = self.cells
        crossing = [c for c in cells if pos(c) < at < pos(c) + span(c)]
        covered = {k for c in crossing for k in range(opos(c), opos(c) + ospan(c))}
        slots = []  # (other position, other span, template cell, other length)
        k = 0
        while k < other:
            t = self.cell(src, k) if rows else self.cell(k, src)
            o, os_ = opos(t), ospan(t)
            free = [j for j in range(o, o + os_) if j not in covered]
            if len(free) == os_:
                slots.append((o, os_, t, t.width if rows else t.height))
            else:  # part of it is taken by a crossing merged cell: single cells for the rest
                slots += [(j, 1, t, other_sizes[j]) for j in free]
            k = o + os_
        if not slots:
            raise ValueError(
                f"every {'column' if rows else 'row'} is covered by a merged cell crossing "
                f"{'row' if rows else 'column'} {at}: split it first"
            )
        line = sizes[src]
        grow = max(max(line, t._blank_extent(rows)) for _, _, t, _ in slots)
        header_rows = self._header_rows() if rows else 0
        for c in cells:
            if pos(c) >= at:
                if rows:
                    c._set_addr(c.row + count, c.col)
                else:
                    c._set_addr(c.row, c.col + count)
        for c in crossing:
            if rows:
                c._set_span(c.row_span + count, c.col_span)
            else:
                c._set_span(c.row_span, c.col_span + count)
        made = []
        for i in range(count):
            for o, os_, t, length in slots:
                if rows:
                    t._clone_blank(at + i, o, 1, os_, length, line)
                    made.append((at + i, o))
                else:
                    t._clone_blank(o, at + i, os_, 1, line, length)
                    made.append((o, at + i))

        def fix(start: int, end: int) -> tuple[int, int]:
            if start >= at:
                return start + count, end + count
            return start, end + count if end >= at else end

        if rows:
            self._reshape(self.rows + count, self.cols, fix, _keep)
        else:
            self._reshape(self.rows, self.cols + count, _keep, fix)
        new = [self.cell(r, c) for r, c in made]
        if rows:  # columns keep the title flag of the cells they copy
            for c in new:
                c.header = at < header_rows
        if rows:
            self._set_size(self.width, self.height + grow * count)
        self._fit_width()  # columns: wider by the copied column's width
        return new

    def _delete(self, rows: bool, first: int, last: int | None) -> None:
        n, pos, span, _, _, sizes = self._axis(rows)
        first = int(first)
        last = first if last is None else int(last)
        if first > last:
            first, last = last, first
        if first < 0 or last >= n:
            raise IndexError(f"{'rows' if rows else 'columns'} {first}–{last} outside 0–{n - 1}")
        gone = last - first + 1
        if gone == n:
            raise ValueError(
                f"cannot delete every {'row' if rows else 'column'}; delete the table instead"
            )
        shrink = sum(self._extent(i) for i in range(first, last + 1)) if rows else 0
        for c in self.cells:
            p, s = pos(c), span(c)
            end = p + s - 1
            overlap = max(0, min(end, last) - max(p, first) + 1)
            if overlap == s:
                c._remove()
                continue
            new_p = p if p < first else first if p <= last else p - gone
            if overlap:
                cut = sum(sizes[max(p, first) : min(end, last) + 1])
                if rows:
                    c._set_span(s - overlap, c.col_span)
                    c._set_size(c.width, max(c.height - cut, 1))
                else:
                    c._set_span(c.row_span, s - overlap)
                    c._set_size(max(c.width - cut, 1), c.height)
            if new_p != p:
                if rows:
                    c._set_addr(new_p, c.col)
                else:
                    c._set_addr(c.row, new_p)
        dropped = list(range(first, last + 1))

        def fix(start: int, end: int) -> tuple[int, int]:
            return _shrink_range(start, end, dropped)

        if rows:
            self._reshape(self.rows - gone, self.cols, fix, _keep)
            self._set_size(self.width, max(self.height - shrink, 1))
        else:
            self._reshape(self.rows, self.cols - gone, _keep, fix)
        # cells spanning past the deleted ones may leave a row that no cell starts in: fold
        # it into them, as after a merge (Hancom never saves one, #62). Such columns Hancom
        # does save (kordoc textbox-nested): they stay.
        self._fold(range(1, self.rows), range(0))
        self._fit_width()

    def _extent(self, i: int) -> int:
        """Drawn height of row ``i``: as tall as its tallest single-row cell or that cell's
        cached lines (Hancom's stored cell heights can be smaller)."""
        tallest = self.row_heights[i]
        for c in self.cells:
            if c.row == i and c.row_span == 1:
                tallest = max(tallest, c.height, c._content_height() or 0)
        return tallest

    def _header_rows(self) -> int:
        """How many rows at the top are title rows (every cell starting there a header)."""
        n = 0
        cells = self.cells
        while n < self.rows:
            row = [c for c in cells if c.row == n]
            if not row or not all(c.header for c in row):
                break
            n += 1
        return n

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


def _keep(start: int, end: int) -> tuple[int, int]:
    return start, end


def _shrink_range(start: int, end: int, dropped: list[int]) -> tuple[int, int]:
    """Inclusive index range ``start``–``end`` after removing the indices ``dropped``."""
    start -= sum(1 for i in dropped if i < start)
    end -= sum(1 for i in dropped if i <= end)
    return start, max(start, end)


# Hancom lays a table out by its cells and stores the width it gets (all 380 tables of the
# fixtures and the benchmark set, #98): a column is at least 100 wide, a cell at least its
# left + right inner margins + 283 (1 mm of text), whatever width it stores.
MIN_COLUMN = 100
MIN_CELL_TEXT = 283


def layout_edges(cols: int, cells: list[tuple[int, int, int, int]]) -> list[int]:
    """Where Hancom puts the ``cols + 1`` column edges of a table with cells ``(col,
    col_span, width, left + right margin)``: each edge as far left as every cell ending
    there allows (a cell is at least ``margins + MIN_CELL_TEXT`` wide, a column at least
    ``MIN_COLUMN``). Where the cells' widths disagree the longer way wins; a cell stores a
    lower bound, not its drawn width. The last edge is the table width Hancom saves."""
    ends: dict[int, list[tuple[int, int]]] = {}
    for col, span, width, margins in cells:
        if 0 <= col < col + span <= cols:
            ends.setdefault(col + span, []).append((col, max(width, margins + MIN_CELL_TEXT)))
    x = [0] * (cols + 1)
    for b in range(1, cols + 1):
        x[b] = max([x[b - 1] + MIN_COLUMN] + [x[a] + w for a, w in ends.get(b, ())])
    return x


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
