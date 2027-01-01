"""Apply sheet ops to a Holy Sheet schema, returning a new schema.

Mirrors PHP `Ops\\SheetReducer` (holy-sheet 2.3.3), which is normative: the same
op on the same schema gives the same schema in both runtimes, and
`tests/test_sheet_ops_parity_php.py` checks it against PHP.

Pure: the input schema and the ops are never modified, and the result shares
no mutable structure with either. Internally every level an op changes is
copied on the way down (PHP's copy-on-write, by hand) and the public entry
points deep-copy the result once.

An op naming a sheet or cell that is not there is skipped, as fancy-sheets'
`reduceWorkbook` skips an unknown sheet, so a replayed history degrades rather
than throws.

`set_cell`, `set_range` and `set_workbook` keep fancy-sheets' shapes and
semantics -- a `set_cell` without `formula` clears the formula and keeps the
format and comment; a null write to an absent cell does nothing -- so the same
ops can drive a live `useSheetSync` session. Everything else is holy-sheet's:
the structure fancy-sheets has no op for (sheets, rows, columns, merges, widths,
panes, meta) and the cell parts it does not carry (`computedValue`, `format`,
`comment`).

Row/column ops move cells (comments included), merges, widths, hidden indexes,
row heights, explicit chart anchors and validation targets. Frozen panes and
unknown fields stay unchanged. Formula text, chart sources, validation sources,
defined names and table refs are not rewritten.

A sheet is only known by its name, so `rename_sheet` and `remove_sheet` do
change what names it: see `_sheet_references.py`.

A formula's stored result goes when the ops changed something it depends on,
unless they brought its new one: see `_stored_results.py`. That is decided once,
after the whole list, because a diff may carry a result before the input it was
computed from.

## `columnWidths` keys

JSON object keys arrive as strings (`{"0": 120}`); PHP's `json_decode` makes
them integers and Python's does not. `insert_columns` / `delete_columns` do what
PHP does, `(int) $key`, and write the moved widths back with INTEGER keys in
ascending order -- the same keys `describe()` returns. A key that is not a
column index (not an int key, and not a string of digits) is dropped, as in PHP
2.3.2: `"abc"` and `"1.5"` go, `"007"` is column 7. `set_column_widths` stores
the op's map as given, string keys and all. Comparisons (`SheetDiff.same`) treat
`"0"` and `0` as one key, as a PHP array does.

## Positions and counts

`index`, `toIndex`, `rows`, `cols`, `at` and `count` are read with
:func:`php_integer` (PHP 2.3.3): an int or a string of digits. A PRESENT value
that is neither, null included, skips the op; an absent one keeps its default.
"""

from __future__ import annotations

import copy
from typing import Any, Callable

from ..workbook.cell_address import CellAddress
from ..workbook.chart_range import ChartRange
from ._php_array import (
    ascii_upper,
    get,
    has,
    is_array,
    is_index_key,
    php_int_cast,
    php_integer,
    php_key,
    php_pairs,
    php_string_cast,
    php_trim,
    parse_address,
    values,
    writable,
)
from ._sheet_references import retarget
from ._stored_results import Dropped, StoredResults
from .sheet_op_schema import SheetOpSchema

#: Sheet keys the granular ops address. A sheet with any other key is authored form.
CELL_FORM_KEYS = ("name", "cells", "mergedRegions", "columnWidths", "frozenRows", "frozenCols")

#: Op fields that hold a position or a count (PHP 2.3.3's guard, in its order).
_POSITION_FIELDS = ("index", "toIndex", "rows", "cols", "at", "count")


class SheetReducer:
    """Namespace class, mirroring PHP's static `SheetReducer`."""

    CELL_FORM_KEYS = CELL_FORM_KEYS

    @staticmethod
    def integer(value: Any) -> int | None:
        """PHP `SheetReducer::integer()`: an int, or a string of digits; anything else is None."""
        return php_integer(value)

    @staticmethod
    def apply_all(schema: Any, ops: Any) -> Any:
        """Apply every op in order; returns a new schema."""
        _require_array(schema, "schema")
        _require_array(ops, "ops")
        return copy.deepcopy(settled(schema, values(ops))[0])

    @staticmethod
    def apply(schema: Any, op: Any) -> Any:
        """Apply one op; returns a new schema."""
        _require_array(schema, "schema")
        return copy.deepcopy(settled(schema, [op])[0])


def settled(schema: Any, ops: list[Any]) -> tuple[Any, list[Dropped]]:
    """`applyAll`, and which stored results it dropped. The result may share
    structure with the inputs; never mutate it."""
    results = StoredResults(schema)
    return results.settle(replay(schema, ops, results))


def replay(schema: Any, ops: list[Any], results: StoredResults | None = None) -> Any:
    """The ops alone, every stored result left as it is. Shares structure, as
    :func:`settled` does. For the diff, which replays ops many times."""
    i = 0
    while i < len(ops):
        end = i + 1

        # Consecutive writes to one sheet share one copy of its cells. A copy for
        # each write made a long diff quadratic.
        if _writes_to(ops[i]) is not None:
            while end < len(ops) and _writes_to(ops[end]) == _writes_to(ops[i]):
                end += 1

        schema = _step(schema, ops[i], results, ops[i:end])
        i = end
    return schema


def _writes_to(op: Any) -> str | None:
    """The sheet a `set_cell` names, when it names one by a string."""
    sheet = get(op, "sheet")
    return sheet if _strict(get(op, "type"), "set_cell") and isinstance(sheet, str) else None


def _step(schema: Any, op: Any, results: StoredResults | None, run: list[Any]) -> Any:
    """`run` is `op` and the `set_cell`s on its sheet right after it."""
    _require_array(op, "op")
    op_type = get(op, "type")

    # A string, compared strictly (PHP 2.3.2). PHP's `switch` compared loosely,
    # so `type: true` matched the first case and REMOVED a sheet.
    if not isinstance(op_type, str) or op_type not in SheetOpSchema.TYPES:
        return schema

    if _strict(op_type, "set_workbook"):
        data = get(op, "data")
        if not is_array(data):
            return schema
        if results is not None:
            results.start(data)
        return data

    if _strict(op_type, "set_meta"):
        out = writable(schema)
        meta = get(op, "meta")
        if meta is None:
            out.pop("meta", None)
        else:
            out["meta"] = meta
        return out

    raw_sheets = get(schema, "sheets")
    sheets = values(raw_sheets) if is_array(raw_sheets) else []

    if _strict(op_type, "add_sheet"):
        sheet = get(op, "sheet")
        if not is_array(sheet):
            return schema
        index = php_integer(op["index"]) if has(op, "index") else len(sheets)
        if index is None:
            return schema
        index = max(0, min(len(sheets), index))
        sheets.insert(index, sheet)
        if results is not None:
            results.added(index, sheet)
        out = writable(schema)
        out["sheets"] = sheets
        return out

    at = _find(sheets, php_string_cast(get(op, "sheet", "")))
    if at is None:
        return schema

    # Positions and counts are ints or digit strings (PHP 2.3.3). A present value
    # that is neither skips the op: `(int)` read junk as 0, which moved a sheet to
    # the front, inserted one there, or unfroze panes.
    run = [op for op in run if all(not has(op, field) or php_integer(op[field]) is not None for field in _POSITION_FIELDS)]
    if not run:
        return schema

    case = op_type

    if case == "remove_sheet":
        schema = retarget({**writable(schema), "sheets": sheets}, at, None)
        sheets = list(schema["sheets"])
        del sheets[at]
        if results is not None:
            results.removed(at)
    elif case == "rename_sheet":
        name = php_string_cast(get(op, "name", sheets[at]["name"]))
        if results is not None:
            sheets = results.renamed(sheets, at, name)
        schema = retarget({**writable(schema), "sheets": sheets}, at, name)
        sheets = list(schema["sheets"])
        sheets[at] = {**sheets[at], "name": name}
    elif case == "move_sheet":
        moved = sheets.pop(at)
        to = max(0, min(len(sheets), _position(op, "toIndex", at)))
        sheets.insert(to, moved)
        if results is not None:
            results.moved(at, to)
    elif case == "replace_sheet":
        data = get(op, "data")
        if is_array(data):
            sheets[at] = data
            if results is not None:
                results.replaced(at, data)
    elif case == "set_merged_regions":
        sheets[at] = _set_or_unset_array(sheets[at], "mergedRegions", get(op, "mergedRegions", []))
    elif case == "set_column_widths":
        sheets[at] = _set_or_unset_array(sheets[at], "columnWidths", get(op, "columnWidths", []))
    elif case == "set_frozen":
        sheets[at] = _set_or_unset_int(sheets[at], "frozenRows", _position(op, "rows", 0))
        sheets[at] = _set_or_unset_int(sheets[at], "frozenCols", _position(op, "cols", 0))
    elif case in ("set_cell", "set_range"):
        writes = run if case == "set_cell" else _range_writes(op)
        sheets[at] = _set_cells(sheets[at], writes)
        if results is not None:
            results.wrote(at, writes)
    elif case == "clear_cell":
        sheets[at] = _clear_cell(sheets[at], op)
    elif case in ("insert_rows", "delete_rows", "insert_columns", "delete_columns"):
        start = _position(op, "at", 0)
        count = max(0, _position(op, "count", 0))
        delta = count if case.startswith("insert") else -count
        shift = _shift_rows if case.endswith("rows") else _shift_columns
        sheets[at] = shift(sheets[at], start, delta)
        if results is not None:
            results.shifted(at, lambda sheet: shift(sheet, start, delta))
    else:
        return schema

    if results is not None:
        results.touch()
    out = writable(schema)
    out["sheets"] = sheets
    return out


def _require_array(value: Any, name: str) -> None:
    # PHP's signatures are `array $schema` / `array $op`: anything else is a TypeError there too.
    if not is_array(value):
        raise TypeError(f"[holy-sheet] {name} must be an array (dict or list), got {type(value).__name__}")


def _strict(value: Any, expected: str) -> bool:
    """`$value === 'string'`."""
    return isinstance(value, str) and value == expected


def _position(op: Any, key: str, default: int) -> int:
    """`self::integer($op[$key] ?? $default) ?? $default`, for a field the guard has checked."""
    integer = php_integer(get(op, key, default))
    return default if integer is None else integer


def _find(sheets: list[Any], name: str) -> int | None:
    for index, sheet in enumerate(sheets):
        if _strict(get(sheet, "name"), name):
            return index
    return None


def _set_or_unset_array(sheet: Any, key: str, value: Any) -> dict[Any, Any]:
    """`setOrUnset($sheet, $key, $value, [])`: an empty array or null removes the key."""
    out = writable(sheet)
    if value is None or (is_array(value) and len(value) == 0):
        out.pop(key, None)
    else:
        out[key] = value
    return out


def _set_or_unset_int(sheet: Any, key: str, value: int) -> dict[Any, Any]:
    """`setOrUnset($sheet, $key, (int) ..., 0)`."""
    out = writable(sheet)
    if value == 0:
        out.pop(key, None)
    else:
        out[key] = value
    return out


def _set_cells(sheet: Any, writes: list[Any]) -> Any:
    """Each of `writes` is a `set_cell`."""
    raw_cells = get(sheet, "cells")
    cells = writable(raw_cells if is_array(raw_cells) else [])
    wrote = False
    for op in writes:
        _require_array(op, "op")
        wrote = _write_cell(cells, op) or wrote
    if not wrote:
        return sheet
    out = writable(sheet)
    out["cells"] = cells
    return out


def _write_cell(cells: dict[Any, Any], op: Any) -> bool:
    """fancy-sheets' `set_cell`, plus the parts of a cell it does not carry.

    - `value` is written; `formula` and `computedValue` are REPLACED -- absent
      in the op means absent in the cell, as fancy-sheets clears `formula`.
    - `format` and `comment` are KEPT when the op omits them, replaced when it
      carries one, and removed when it carries null.
    - A null write to an absent cell, carrying nothing else, does nothing.
    - An op without `value` writes a cell without `value`, and a cell left with
      no keys at all is removed.

    The address is trimmed (PHP `trim()`'s set) and upper-cased before it is
    validated and used as the key, as in PHP 2.3.2: `" a1 "` is A1.

    `cells` is the caller's own copy. False when the op does nothing.
    """
    address = ascii_upper(php_trim(php_string_cast(get(op, "address", ""))))

    if parse_address(address) is None:
        return False

    existing = get(cells, address)
    value = get(op, "value")

    def carries(key: str) -> bool:
        return has(op, key) and op[key] is not None

    if (
        existing is None
        and value is None
        and not carries("formula")
        and not carries("computedValue")
        and not carries("format")
        and not carries("comment")
    ):
        return False

    # `value` is optional in a CellData ({"formula": "SUM(A1:A3)"} is a whole
    # cell), so an op without one writes a cell without one.
    cell: dict[str, Any] = {"value": value} if has(op, "value") else {}

    for key in ("formula", "computedValue"):
        if carries(key):
            cell[key] = op[key]

    for key in ("format", "comment"):
        if has(op, key):
            if op[key] is not None:
                cell[key] = op[key]
        elif is_array(existing) and has(existing, key):
            cell[key] = existing[key]

    if not cell:
        cells.pop(address, None)
    else:
        cells[address] = cell
    return True


def _range_writes(op: Any) -> list[dict[str, Any]]:
    """fancy-sheets' `set_range`: values row-major from `start`, each written as a
    `set_cell` with no formula. `end` is accepted and, as there, not read."""
    start = parse_address(php_string_cast(get(op, "start", "")))
    rows = get(op, "values")

    if start is None or not is_array(rows):
        return []

    col0, row0 = start

    return [
        {"address": CellAddress.letter(col0 + c) + str(row0 + r), "value": value}
        for r, row in enumerate(values(rows))
        for c, value in enumerate(values(row) if is_array(row) else [])
    ]


def _clear_cell(sheet: Any, op: Any) -> Any:
    """`unset($sheet['cells'][strtoupper(trim((string) $op['address']))])`.

    No address validation, as in PHP. PHP's `unset` does not create a missing
    `cells`, is silent on a null one, and throws on a scalar one; so does this.
    """
    if not isinstance(sheet, dict) or "cells" not in sheet:
        return sheet

    cells = sheet["cells"]
    key = php_key(ascii_upper(php_trim(php_string_cast(get(op, "address", "")))))

    if cells is None:
        return sheet
    if isinstance(cells, str):
        raise TypeError("Cannot unset string offsets")
    if not is_array(cells):
        raise TypeError("Cannot unset offset in a non-array variable")

    # Keys compare as PHP stores them: "7" and 7 are one key. The caller's own
    # spelling of every other key is kept.
    remaining = {
        original: cell for original, cell in (cells.items() if isinstance(cells, dict) else enumerate(cells))
        if php_key(original) != key
    }
    if len(remaining) == len(cells):
        return sheet

    out = writable(sheet)
    out["cells"] = remaining
    return out


def _shift_rows(sheet: Any, at: int, delta: int) -> Any:
    """Insert (`delta` > 0) or delete (`delta` < 0) rows at 1-based row `at`."""
    if at < 1 or delta == 0:
        return sheet

    def move(col: int, row: int) -> tuple[int, int] | None:
        if row < at:
            return col, row
        if delta < 0 and row < at - delta:
            return None
        return col, row + delta

    sheet = _remap_cells(sheet, move)

    return _remap_merges(_remap_positions(sheet, "row", at, delta), "row", at, delta)


def _shift_columns(sheet: Any, at: int, delta: int) -> Any:
    """Insert or delete columns at 1-based column `at` (A = 1)."""
    if at < 1 or delta == 0:
        return sheet

    def move(col: int, row: int) -> tuple[int, int] | None:
        number = col + 1
        if number < at:
            return col, row
        if delta < 0 and number < at - delta:
            return None
        return col + delta, row

    sheet = _remap_cells(sheet, move)

    raw_widths = get(sheet, "columnWidths")
    if is_array(raw_widths):
        widths: dict[int, Any] = {}
        for index, width in php_pairs(raw_widths):
            # A key that is not a column index is dropped (PHP 2.3.2), not read as
            # column 0: `(int) "abc"` would overwrite column A's width.
            if not is_index_key(index):
                continue
            column = php_int_cast(index)
            number = column + 1
            if number < at:
                widths[column] = width
            elif delta > 0 or number >= at - delta:
                widths[column + delta] = width
        # ksort: integer keys, ascending.
        sheet = _set_or_unset_array(sheet, "columnWidths", dict(sorted(widths.items())))

    return _remap_merges(_remap_positions(sheet, "col", at, delta), "col", at, delta)


def _shift_span(start: int, end: int, at: int, delta: int) -> tuple[int, int] | None:
    """Move a 1-based span [start, end] for an insert or delete at `at`. None
    when a delete removes the whole span; a span the delete cuts into shrinks."""
    if delta > 0:
        return (start + delta if start >= at else start, end + delta if end >= at else end)

    last = at - delta - 1  # the last deleted index
    new_start = start if start < at else (start + delta if start > last else at)
    new_end = end if end < at else (end + delta if end > last else at - 1)

    return None if new_end < new_start else (new_start, new_end)


def _remap_cells(sheet: Any, move: Callable[[int, int], tuple[int, int] | None]) -> Any:
    raw_cells = get(sheet, "cells")
    if not is_array(raw_cells):
        return sheet

    placed: list[tuple[int, int, str, Any]] = []

    for address, cell in php_pairs(raw_cells):
        parsed = parse_address(php_string_cast(address))

        # A key that is not an address is dropped, as in PHP.
        if parsed is None:
            continue

        to = move(parsed[0], parsed[1])

        if to is not None:
            placed.append((to[1], to[0], CellAddress.letter(to[0]) + str(to[1]), cell))

    # Row-major, the order describe() reads cells in. Stable, like PHP 8's usort.
    placed.sort(key=lambda entry: (entry[0], entry[1]))

    cells: dict[str, Any] = {}
    for _, _, address, cell in placed:
        cells[address] = cell

    out = writable(sheet)
    out["cells"] = cells
    return out


def _shifted_index(number: int, at: int, delta: int) -> int | None:
    if number < at:
        return number
    return None if delta < 0 and number < at - delta else number + delta


def _remap_positions(sheet: Any, axis: str, at: int, delta: int) -> Any:
    """Positions only: referring fields are the app's responsibility."""
    sheet = writable(sheet)
    hidden = "hiddenRows" if axis == "row" else "hiddenColumns"
    base = 0 if axis == "row" else 1
    raw = get(sheet, hidden)
    if isinstance(raw, list):
        indexes = []
        for index in raw:
            if type(index) is not int:
                indexes.append(index)
            else:
                to = _shifted_index(index + base, at, delta)
                if to is not None:
                    indexes.append(to - base)
        sheet = _set_or_unset_array(sheet, hidden, indexes)
    raw_heights = get(sheet, "rowHeights")
    if axis == "row" and is_array(raw_heights):
        heights = {}
        for index, height in php_pairs(raw_heights):
            if not is_index_key(index):
                heights[index] = height
            else:
                to = _shifted_index(php_int_cast(index), at, delta)
                if to is not None:
                    heights[to] = height
        ordered = dict(sorted(heights.items(), key=lambda pair: (not isinstance(pair[0], int), pair[0])))
        sheet = _set_or_unset_array(sheet, "rowHeights", ordered)
    raw_charts = get(sheet, "charts")
    if is_array(raw_charts):
        charts = writable(raw_charts)
        for i, chart in php_pairs(raw_charts):
            position = get(chart, "position")
            if not is_array(position) or not isinstance(get(position, "from"), str) or not isinstance(get(position, "to"), str):
                continue
            start = parse_address(position["from"])
            end = parse_address(position["to"])
            if start is None or end is None or start[0] >= end[0] or start[1] >= end[1]:
                continue
            a = start[1] if axis == "row" else start[0] + 1
            b = end[1] if axis == "row" else end[0] + 1
            whole = delta < 0 and at <= a < at - delta and at <= b < at - delta
            if whole:
                limit = 1048576 if axis == "row" else 16384
                span = min(b - a, limit - 1)
                a = max(1, min(at, limit - span))
                b = a + span
            else:
                # Rectangle corners, not inclusive cell-range endpoints.
                new_start = _shifted_index(a, at, delta)
                new_end = _shifted_index(b, at, delta)
                a = at if new_start is None else new_start
                b = max(a + 1, at if new_end is None else new_end)
            new_position = writable(position)
            new_position["from"] = CellAddress.letter(start[0] if axis == "row" else a - 1) + str(a if axis == "row" else start[1])
            new_position["to"] = CellAddress.letter(end[0] if axis == "row" else b - 1) + str(b if axis == "row" else end[1])
            new_chart = writable(chart)
            new_chart["position"] = new_position
            charts[i] = new_chart
        sheet["charts"] = list(charts.values()) if isinstance(raw_charts, list) else charts
    raw_rules = get(sheet, "dataValidations")
    if isinstance(raw_rules, list):
        rules = []
        for rule in raw_rules:
            ref = get(rule, "range")
            cell_range = ChartRange.parse(ref, "") if isinstance(ref, str) and "!" not in ref else None
            if cell_range is None:
                rules.append(rule)
                continue
            span = (_shift_span(cell_range.r1, cell_range.r2, at, delta) if axis == "row"
                    else _shift_span(cell_range.c1 + 1, cell_range.c2 + 1, at, delta))
            if span is None:
                continue
            first = CellAddress.letter(span[0] - 1 if axis == "col" else cell_range.c1) + str(span[0] if axis == "row" else cell_range.r1)
            last = CellAddress.letter(span[1] - 1 if axis == "col" else cell_range.c2) + str(span[1] if axis == "row" else cell_range.r2)
            moved = writable(rule)
            moved["range"] = first if first == last else first + ":" + last
            rules.append(moved)
        sheet = _set_or_unset_array(sheet, "dataValidations", rules)
    return sheet


def _remap_merges(sheet: Any, axis: str, at: int, delta: int) -> Any:
    raw_regions = get(sheet, "mergedRegions")
    if not is_array(raw_regions):
        return sheet

    regions: list[Any] = []

    for region in values(raw_regions):
        start = parse_address(php_string_cast(get(region, "start", "")))
        end = parse_address(php_string_cast(get(region, "end", "")))

        if start is None or end is None:
            regions.append(region)
            continue

        if axis == "row":
            moved = _shift_span(start[1], end[1], at, delta)
            if moved is None:
                continue
            regions.append({
                "start": CellAddress.letter(start[0]) + str(moved[0]),
                "end": CellAddress.letter(end[0]) + str(moved[1]),
            })
        else:
            moved = _shift_span(start[0] + 1, end[0] + 1, at, delta)
            if moved is None:
                continue
            regions.append({
                "start": CellAddress.letter(moved[0] - 1) + str(start[1]),
                "end": CellAddress.letter(moved[1] - 1) + str(end[1]),
            })

    return _set_or_unset_array(sheet, "mergedRegions", regions)
