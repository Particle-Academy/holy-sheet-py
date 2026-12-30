"""A read sheet as rows. A port of PHP `Reader\\RowsView`.

A list of rows, each a list of values in column order, row 1 and column A at
index 0. A blank row in the middle is ``[]``, so ``rows[n - 1]`` is always row
n; trailing blank rows are not padded, and a row stops at its last value. A
formula gives its cached ``computedValue`` (None when the file cached none)
unless ``formulas="formula"``, which gives the formula with its leading ``=``.
A merged region's value is at its top-left cell only. The view is sized before
it is built and refuses past ``max_cells`` positions.
"""

from __future__ import annotations

from bisect import bisect_right
from typing import Any

from ..exceptions import ReadLimitExceeded
from .read_limits import MOST_CELLS, address

#: The most rows a sheet has in any spreadsheet program.
_SHEET_ROWS = 1048576


def rows_view(sheet: dict[str, Any], formulas: str = "computed", max_cells: int | None = None) -> list[list[Any]]:
    if formulas not in ("computed", "formula"):
        raise ValueError('[holy-sheet] rows option formulas must be "computed" or "formula"')
    if max_cells is None:
        max_cells = MOST_CELLS
    if isinstance(max_cells, bool) or not isinstance(max_cells, int) or max_cells < 1:
        raise ValueError("[holy-sheet] rows option max_cells must be a positive integer")

    values: dict[int, dict[int, Any]] = {}
    cells = sheet.get("cells")
    if isinstance(cells, dict):
        for key, cell in cells.items():
            at = address(str(key))
            if at is None:
                continue
            col, row = at
            if row < 1:
                continue
            value = _value(cell, formulas)
            if value is None:
                continue
            values.setdefault(row, {})[col] = value
    _drop_covered(values, _merged_areas(sheet.get("mergedRegions")))
    if not values:
        return []

    size = sum(max(by_col) + 1 for by_col in values.values())
    last = max(values)
    # A blank row costs little and counts for nothing, up to where sheets end.
    if last > _SHEET_ROWS:
        size = max(size, last)
    if size > max_cells:
        raise ReadLimitExceeded("maxCells", max_cells, size, "the rows view would hold")

    out: list[list[Any]] = []
    for r in range(1, last + 1):
        by_col = values.get(r)
        if by_col is None:
            out.append([])
            continue
        line: list[Any] = [None] * (max(by_col) + 1)
        for c, v in by_col.items():
            line[c] = v
        out.append(line)
    return out


def _value(cell: Any, mode: str) -> Any:
    if not isinstance(cell, dict):
        # A bare scalar; a bare "=..." string is a formula, as the writer reads it.
        if isinstance(cell, str) and len(cell) > 1 and cell[0] == "=":
            return cell if mode == "formula" else None
        return cell
    formula = cell.get("formula")
    if isinstance(formula, str) and formula != "":
        if mode == "formula":
            return formula if formula[0] == "=" else "=" + formula
        return cell.get("computedValue")
    return cell.get("value")


def _merged_areas(regions: Any) -> list[tuple[int, int, int, int]]:
    """(left, top, right, bottom) of each merged region."""
    out: list[tuple[int, int, int, int]] = []
    for m in regions if isinstance(regions, list) else []:
        a = address(m["start"]) if isinstance(m, dict) and isinstance(m.get("start"), str) else None
        b = address(m["end"]) if isinstance(m, dict) and isinstance(m.get("end"), str) else None
        if a is not None and b is not None:
            out.append((min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])))
    return out


def _drop_covered(values: dict[int, dict[int, Any]], areas: list[tuple[int, int, int, int]]) -> None:
    """Take out every value that lies in a merged region other than at its
    top-left cell. One pass down the rows that have values, keeping how many
    regions lie over each column (a Fenwick tree over the columns where one
    starts or ends): asking every region about every cell took cells x regions
    steps."""
    if not areas:
        return
    starts: dict[tuple[int, int], int] = {}
    edges: set[int] = set()
    for left, top, right, _bottom in areas:
        starts[(left, top)] = starts.get((left, top), 0) + 1
        edges.add(left)
        edges.add(right + 1)
    columns = sorted(edges)
    position = {column: i + 1 for i, column in enumerate(columns)}
    tree = [0] * (len(columns) + 1)

    def add(column: int, by: int) -> None:
        i = position[column]
        while i < len(tree):
            tree[i] += by
            i += i & -i

    opening = sorted(areas, key=lambda area: area[1])
    closing = sorted(areas, key=lambda area: area[3])
    opened = closed = 0
    for row in sorted(values):
        while opened < len(opening) and opening[opened][1] <= row:
            add(opening[opened][0], 1)
            add(opening[opened][2] + 1, -1)
            opened += 1
        while closed < len(closing) and closing[closed][3] < row:
            add(closing[closed][0], -1)
            add(closing[closed][2] + 1, 1)
            closed += 1
        by_col = values[row]
        for column in list(by_col):
            over = 0
            i = bisect_right(columns, column)
            while i > 0:
                over += tree[i]
                i -= i & -i
            if over > starts.get((column, row), 0):
                del by_col[column]
        if not by_col:
            del values[row]
