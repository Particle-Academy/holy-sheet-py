"""Drops the stored result of every formula a list of ops made wrong, or may have.

Mirrors PHP `Ops\\StoredResults`.

The workbook before the list is compared with the one after it, cell by cell at
the same address, so it does not matter which op did what or in which order: a
row insert that moves an input away is a change like any other. What reads a
changed cell, directly or through other formulas, loses its result. No result is
ever computed here.

`SheetReducer` says what happened to whole sheets, which a comparison cannot
tell, and which results came with the ops. Those stay. There is one limit to
that: a result that came inside a whole sheet belongs to that sheet as it came,
so it goes when a later op changes that sheet under it.

When what a formula reads cannot be told (`_formula_inputs.py`), it counts as
reading whatever changed: a missing result is calculated again when the file is
opened, a wrong one is believed.
"""

from __future__ import annotations

from typing import Any, Callable, Iterable, Iterator, NamedTuple, Optional

from ._dependents import OFF_GRID, SOMEWHERE, Dependents, position
from ._formula_inputs import HIDDEN, LAST_COLUMN, LAST_ROW, LOOK, PLACE, UNKNOWN, formula_inputs, reads_looks
from ._php_array import ascii_upper, canon, get, identical, is_array, parse_address, php_string_cast, php_trim, values, without
from ._sheet_references import retarget

#: Keys of a sheet that put cells at addresses of their own.
_AUTHORED = ("columns", "rows", "totals", "insert")

#: A dropped result: the sheet's index, and the address, or None for a cell of its `rows`.
Dropped = tuple[int, Optional[str]]


class _Formula(NamedTuple):
    """A formula cell: its key in `cells` (`row` None), or its row and key in `rows`."""

    key: Any
    row: Any
    cell: Any
    text: str


class _Change:
    """What a change consists of."""

    def __init__(self) -> None:
        self.any = False
        self.hidden = False
        self.sheets: set[int] = set()
        self.cells: dict[int, list[int]] = {}


class StoredResults:
    def __init__(self, schema: Any) -> None:
        self.start(schema)

    def start(self, schema: Any) -> None:
        """A new workbook, which brings its own results."""
        sheets = _list(get(schema, "sheets"))
        # The sheets before, renamed as the ops renamed them. One that was
        # removed is not in it.
        self._before: dict[int, Any] = dict(enumerate(sheets))
        # By sheet: which of `_before` it is, the addresses whose result an op
        # brought (True) or a rename dropped (False), and the sheet as it came,
        # when an op brought it whole.
        self._origin: list[int | None] = list(range(len(sheets)))
        self._given: list[dict[str, Any]] = [{} for _ in sheets]
        self._came: list[Any] = [None] * len(sheets)
        # A sheet was added, removed, renamed or moved.
        self._rearranged = False
        # Names were ambiguous on the way, so no reference can be followed.
        self._ambiguous = False
        self._touched = False

    def touch(self) -> None:
        self._touched = True

    def added(self, at: int, sheet: Any) -> None:
        self._origin.insert(at, None)
        self._given.insert(at, {})
        self._came.insert(at, sheet)
        self._rearranged = self._touched = True

    def removed(self, at: int) -> None:
        origin = self._origin[at]
        if origin is not None:
            del self._before[origin]
        for each in (self._origin, self._given, self._came):
            del each[at]
        self._rearranged = True

    def moved(self, at: int, to: int) -> None:
        each: list[Any]
        for each in (self._origin, self._given, self._came):
            each.insert(to, each.pop(at))
        self._rearranged = True

    def replaced(self, at: int, sheet: Any) -> None:
        self._given[at] = {}
        self._came[at] = sheet

    def wrote(self, at: int, writes: list[Any]) -> None:
        """`writes` are `set_cell` ops."""
        given = self._given[at]
        for op in writes:
            address = ascii_upper(php_trim(php_string_cast(get(op, "address", ""))))
            if _result(op) is not None:
                given[address] = True
            else:
                given.pop(address, None)

    def shifted(self, at: int, shift: Callable[[Any], Any]) -> None:
        self._given[at] = shift({"cells": self._given[at]})["cells"]

    def renamed(self, sheets: list[Any], at: int, name: str) -> list[Any]:
        """Before a sheet is renamed. A rename takes the references to the sheet
        along, so the sheets before get it too and nothing looks changed. What
        already named the new name read nothing until now: its result goes."""
        self._rearranged = True
        source = php_string_cast(sheets[at]["name"]).lower()
        to = name.lower()

        if name == "":
            self._ambiguous = True
        for i, sheet in enumerate(sheets):
            other = get(sheet, "name")
            if i != at and isinstance(other, str) and other.lower() in (source, to):
                self._ambiguous = True

        if source != to and not self._ambiguous:
            wrong = [
                (i, formula)
                for i, sheet in enumerate(sheets)
                for formula in _formulas(sheet)
                if "!" in formula.text
                and self._is_stored(i, formula)
                and any(r[0] == to for r in formula_inputs(formula.text).ranges)
            ]
            for i, formula in wrong:
                if formula.row is None:
                    self._given[i][formula.key] = False
            sheets = _without_results(sheets, wrong)

        origin = self._origin[at]
        if origin is not None:
            keys = list(self._before)
            index = keys.index(origin)
            before = list(retarget({"sheets": list(self._before.values())}, index, name)["sheets"])
            before[index] = {**before[index], "name": name}
            self._before = dict(zip(keys, before))

        return sheets

    def settle(self, schema: Any) -> tuple[Any, list[Dropped]]:
        """The workbook without the results the ops made wrong, and where those were."""
        out, dropped = self._compared(schema)
        for i, given in enumerate(self._given):
            for address, brought in given.items():
                if not brought and _formula_of(get(get(out["sheets"][i], "cells"), address)) is not None:
                    dropped.append((i, php_string_cast(address)))
        return out, dropped

    def _compared(self, schema: Any) -> tuple[Any, list[Dropped]]:
        if not self._touched or not is_array(get(schema, "sheets")):
            return schema, []

        sheets = values(get(schema, "sheets"))
        formulas = [list(_formulas(sheet)) for sheet in sheets]
        if not any(self._is_stored(i, formula) for i, own in enumerate(formulas) for formula in own):
            return schema, []
        looks = any(reads_looks(formula.text) for own in formulas for formula in own)

        slots = self._slots(enumerate(sheets))
        change, sheet_count = self._change(sheets, slots)
        later = _Change()
        for i, came in enumerate(self._came):
            if came is not None:
                _compare(came, sheets[i], i, later)
        if not looks and not self._ambiguous and not change.any and not change.hidden and not later.any:
            return schema, []

        graph = Dependents(slots, sheet_count, _defined_names(schema), 200_000 + 16 * sum(map(len, formulas)))
        results: list[tuple[int, int, _Formula]] = []
        moved: list[int] = []

        for i, sheet in enumerate(sheets):
            for formula in formulas[i]:
                where = SOMEWHERE
                if formula.row is None:
                    at = parse_address(php_string_cast(formula.key))
                    where = position(at[0] + 1, at[1]) if at is not None and _on_grid(at) else OFF_GRID
                node = graph.add(i, where, formula.text)
                if graph.flags(node) & PLACE and formula.row is None and not self._in_place(i, formula):
                    moved.append(node)
                if self._is_stored(i, formula):
                    results.append((node, i, formula))
            if _list(get(sheet, "totals")):
                graph.add_whole_sheet(i)

        flags = (UNKNOWN if change.any else 0) | (HIDDEN if change.hidden else 0) | LOOK
        wrong = graph.of(flags, moved, change.sheets, change.cells)
        wrong_later = graph.of(UNKNOWN, moved, later.sheets, later.cells) if later.any else None

        dropped: list[tuple[int, _Formula]] = []
        for node, i, formula in results:
            if self._came[i] is None:
                reached = self._ambiguous or wrong[node]
            else:
                reached = wrong_later is not None and (self._ambiguous or wrong_later[node])
            if reached:
                dropped.append((i, formula))
        if not dropped:
            return schema, []

        out = dict(schema)
        out["sheets"] = _without_results(sheets, dropped)
        return out, [(i, php_string_cast(f.key) if f.row is None else None) for i, f in dropped]

    def _is_stored(self, sheet: int, formula: _Formula) -> bool:
        """Whether the formula has a result that no op brought by itself."""
        return _result(formula.cell) is not None and not (formula.row is None and formula.key in self._given[sheet])

    def _slots(self, sheets: Iterable[tuple[int, Any]]) -> dict[str, int]:
        """The number of each sheet by its name in lower case. Of two with one
        name a formula reads the first, and nothing is certain."""
        slots: dict[str, int] = {}
        for i, sheet in sheets:
            name = get(sheet, "name")
            if not isinstance(name, str):
                continue
            if name.lower() in slots:
                self._ambiguous = True
            else:
                slots[name.lower()] = i
        return slots

    def _change(self, sheets: list[Any], slots: dict[str, int]) -> tuple[_Change, int]:
        """What is not as it was before the ops. Gives every sheet that is gone a
        number in `slots`, and returns how many numbers there are."""
        before = self._slots(self._before.items())
        change = _Change()
        change.any = self._rearranged

        for i, sheet in enumerate(sheets):
            origin = self._origin[i]
            name = get(sheet, "name")
            if origin is None or (isinstance(name, str) and before.get(name.lower()) != origin):
                change.any = True
                change.sheets.add(i)
            else:
                _compare(self._before[origin], sheet, i, change)

        following = len(sheets)
        for name in before:
            if name not in slots:
                change.any = True
                change.sheets.add(following)
                slots[name] = following
                following += 1

        return change, following

    def _in_place(self, sheet: int, formula: _Formula) -> bool:
        """Whether a formula at this address, with this result, was there before the ops."""
        was = self._came[sheet]
        origin = self._origin[sheet]
        if was is None and origin is not None:
            was = self._before.get(origin)
        return _equal(get(get(was, "cells"), formula.key), formula.cell)


def _compare(a: Any, b: Any, sheet: int, change: _Change) -> None:
    if a is b:
        return
    if not _alike(a, b, _AUTHORED):
        change.any = True
        change.sheets.add(sheet)
        return
    if not _alike(a, b, ("hiddenRows", "rowHeights")):
        change.hidden = True

    cells_a = get(a, "cells")
    cells_b = get(b, "cells")
    if cells_a is cells_b:
        return

    def changed(address: Any) -> None:
        at = parse_address(php_string_cast(address))
        if at is None:
            return
        change.any = True
        if _on_grid(at):
            change.cells.setdefault(sheet, []).append(position(at[0] + 1, at[1]))

    for address, cell in _items(cells_b):
        was = get(cells_a, address)
        if was is not cell and not _equal(was, cell):
            changed(address)
    for address, was in _items(cells_a):
        if get(cells_b, address) is None and not _equal(was, None):
            changed(address)


def _alike(a: Any, b: Any, keys: tuple[str, ...]) -> bool:
    for key in keys:
        x = get(a, key, [])
        y = get(b, key, [])
        try:
            if x is not y and canon(x) != canon(y):
                return False
        except ValueError:
            return False
    return True


def _equal(a: Any, b: Any) -> bool:
    """Whether two cells hold the same, as a formula sees them: their look does not count."""
    formula_a, value_a, kind_a = _seen(a)
    formula_b, value_b, kind_b = _seen(b)
    return (
        formula_a == formula_b
        and kind_a == kind_b
        and (identical(value_a, value_b) or (_is_number(value_a) and _is_number(value_b) and value_a == value_b))
    )


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _seen(cell: Any) -> tuple[str | None, Any, str]:
    """A cell's formula, its value (the stored result of a formula), and how text
    in it is read: a bare "007" is a number, a date format makes "2026-05-01" a
    day."""
    text = _formula_of(cell)
    formula = None if text is None else text.lstrip("=")
    if not is_array(cell):
        if formula is not None:
            return formula, None, ""
        return None, cell, "bare" if isinstance(cell, str) else ""
    value = get(cell, "value") if formula is None else _result(cell)
    form = get(get(cell, "format"), "displayFormat") if isinstance(value, str) else None
    return formula, value, "date" if isinstance(form, str) and form in ("date", "datetime") else ""


def _formula_of(cell: Any) -> str | None:
    """A cell's formula text. A bare "=..." is a formula; in an object cell only
    `formula` is."""
    if is_array(cell):
        text = get(cell, "formula")
        return text if isinstance(text, str) else None
    return cell if isinstance(cell, str) and len(cell) > 1 and cell[0] == "=" else None


def _result(cell: Any) -> Any:
    """What the writer stores as a formula's result: `computedValue`, or else `value`."""
    return get(cell, "computedValue", get(cell, "value")) if isinstance(get(cell, "formula"), str) else None


def _without_results(sheets: list[Any], formulas: list[tuple[int, _Formula]]) -> list[Any]:
    out = list(sheets)
    copied: set[int] = set()

    def writable(holder: Any, key: Any) -> Any:
        if id(holder[key]) not in copied:
            value = holder[key]
            holder[key] = dict(value) if isinstance(value, dict) else list(value)
            copied.add(id(holder[key]))
        return holder[key]

    for i, (key, row, cell, _) in formulas:
        sheet = writable(out, i)
        holder = writable(sheet, "cells") if row is None else writable(writable(sheet, "rows"), row)
        holder[key] = without(cell)
    return out


def _formulas(sheet: Any) -> Iterator[_Formula]:
    for key, cell in _items(get(sheet, "cells")):
        text = _formula_of(cell)
        if text is not None:
            yield _Formula(key, None, cell, text)
    for r, row in _items(get(sheet, "rows")):
        for key, cell in _items(row):
            text = _formula_of(cell)
            if text is not None:
                yield _Formula(key, r, cell, text)


def _items(value: Any) -> Iterable[tuple[Any, Any]]:
    """Keys as they are, so they can be written back."""
    if isinstance(value, dict):
        return value.items()
    return enumerate(value) if isinstance(value, (list, tuple)) else ()


def _list(value: Any) -> list[Any]:
    return values(value) if is_array(value) else []


def _on_grid(at: tuple[int, int]) -> bool:
    return at[0] < LAST_COLUMN and 1 <= at[1] <= LAST_ROW


def _defined_names(schema: Any) -> dict[str, str | None]:
    """What each defined name means, by its name in lower case. A name that is
    there twice belongs to one sheet or another, and the list does not say."""
    names: dict[str, str | None] = {}
    for entry in _list(get(schema, "definedNames")):
        name = get(entry, "name")
        if isinstance(name, str):
            # ASCII only, as the names in a formula are read.
            key = "".join(c.lower() if c.isascii() else c for c in name)
            ref = get(entry, "ref")
            names[key] = ref if isinstance(ref, str) and key not in names else None
    return names
