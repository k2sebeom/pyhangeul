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

    def set_border(self, side: str, border: Border | str | None) -> None:
        """Change one side: ``cell.set_border("bottom", Border("double", mm(0.5)))``."""
        if side not in ("left", "right", "top", "bottom"):
            raise ValueError(f"side must be left, right, top or bottom, not {side!r}")
        self.borders = replace(self.borders, **{side: border})


class TableFormatMixin:
    """``table.col_widths``, ``table.row_heights``, ``table.set_borders`` …"""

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
