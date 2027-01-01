"""An op that changes an input takes the stored result of every formula that reads
it, and a diff brings the results `b` has.

The cases are in ``fixtures/formula-result-cases.json``, one file with one content
for the PHP, Node and Python packages. Its expected results are worked out by hand.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
import time
from pathlib import Path
from typing import Any

import pytest

from holy_sheet import read, to_bytes
from holy_sheet.ops.sheet_diff import SheetDiff
from holy_sheet.ops.sheet_reducer import SheetReducer

_BYTES = (Path(__file__).parent / "fixtures/formula-result-cases.json").read_bytes()
FIXTURE = json.loads(_BYTES)


def _results(workbook: dict[str, Any]) -> dict[str, Any]:
    """Every formula's stored result, as the writer takes it."""
    out: dict[str, Any] = {}
    for sheet in workbook["sheets"]:
        cells = list(sheet.get("cells", {}).items())
        for r, row in enumerate(sheet.get("rows", [])):
            cells += [(f"rows.{r}.{c}", cell) for c, cell in enumerate(row)]
        for address, cell in cells:
            if isinstance(cell, str) and cell.startswith("="):
                out[f"{sheet['name']}!{address}"] = None
            elif isinstance(cell, dict) and "formula" in cell:
                stored = cell.get("computedValue")
                out[f"{sheet['name']}!{address}"] = cell.get("value") if stored is None else stored
    return out


def _with_results(workbook: dict[str, Any], results: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(workbook)
    for name, result in results.items():
        sheet, address = name.split("!")
        cells = next(s for s in out["sheets"] if s["name"] == sheet)["cells"]
        cells[address] = {"value": None, "formula": cells[address]["formula"], "computedValue": result}
    return out


def test_the_fixture_is_the_one_the_other_packages_run() -> None:
    assert hashlib.sha256(_BYTES.replace(b"\r\n", b"\n")).hexdigest() == "d9a46b9690f89625aee7fe2fc4ad5d91901649097c9c435f0ac94144f05915c4"


@pytest.mark.parametrize("case", FIXTURE["reduce"], ids=lambda case: case["name"])
def test_reduce_keeps_only_results_that_are_still_right(case: dict[str, Any]) -> None:
    before = copy.deepcopy(case["workbook"])
    after = SheetReducer.apply_all(case["workbook"], case["ops"])

    assert _results(after) == case["results"]
    assert case["workbook"] == before
    assert (_results(before) == case["results"]) is case.get("control", False)
    assert SheetDiff.same(SheetReducer.apply_all(before, SheetDiff.diff(before, after)), after)


@pytest.mark.parametrize("case", FIXTURE["diff"], ids=lambda case: case["name"])
def test_diff_brings_the_results_the_reducer_would_drop(case: dict[str, Any]) -> None:
    ops = SheetDiff.diff(case["a"], case["b"])

    assert ops == case["ops"]
    assert SheetDiff.same(SheetReducer.apply_all(case["a"], ops), case["b"])


def test_the_written_file_has_no_old_number() -> None:
    workbook = {"sheets": [{"name": "One", "cells": {
        "A1": {"value": 1},
        "B1": {"value": None, "formula": "A1*2", "computedValue": 2},
        "C1": {"value": None, "formula": "C2+7", "computedValue": 7},
    }}]}
    after = SheetReducer.apply(workbook, {"type": "set_cell", "sheet": "One", "address": "A1", "value": 10})
    cells = read(to_bytes(after))["sheets"][0]["cells"]

    assert cells["B1"]["formula"] == "A1*2"
    assert cells["B1"].get("computedValue") is None
    assert cells["B1"].get("value") is None
    assert cells["C1"]["computedValue"] == 7


_FORMULA = re.compile(r"(One|Two)!([A-D]\d+)\+SUM\((One|Two)!([A-D])(\d+):([A-D])(\d+)\)")


class _Random:
    """The same numbers in the three packages."""

    def __init__(self, seed: int) -> None:
        self._state = seed

    def below(self, n: int) -> int:
        self._state = (self._state * 1103515245 + 12345) % 2147483648
        return self._state // 65536 % n


def _generated(random: _Random) -> dict[str, Any]:
    """Formulas read the rows above them only, so a pass from the top calculates all."""
    sheets = []
    for name in ("One", "Two"):
        cells: dict[str, Any] = {}
        for row in range(1, 11):
            for column in "ABCD":
                kind = random.below(10)
                if kind < 2:
                    continue
                cells[f"{column}{row}"] = {"value": random.below(50)} if row < 3 or kind < 5 else _formula(random, row)
        sheets.append({"name": name, "cells": cells})
    return _calculated({"sheets": sheets})


def _formula(random: _Random, row: int) -> dict[str, Any]:
    def sheet() -> str:
        return ("One", "Two")[random.below(2)]

    def address() -> str:
        return "ABCD"[random.below(4)] + str(1 + random.below(row - 1))

    text = f"{sheet()}!{address()}+SUM({sheet()}!{address()}:{address()})"
    return {"value": None, "formula": text}


def _calculated(workbook: dict[str, Any]) -> dict[str, Any]:
    values: dict[str, int] = {}
    results: dict[str, Any] = {}
    for row in range(1, 11):
        for sheet in workbook["sheets"]:
            for column in "ABCD":
                cell = sheet["cells"].get(f"{column}{row}")
                if cell is None:
                    continue
                key = f"{sheet['name']}!{column}{row}"
                if "formula" not in cell:
                    values[key] = cell["value"]
                    continue
                match = _FORMULA.fullmatch(cell["formula"])
                assert match is not None
                one, at, two, c1, r1, c2, r2 = match.groups()
                total = values.get(f"{one}!{at}", 0)
                for c in "ABCD":
                    for r in range(min(int(r1), int(r2)), max(int(r1), int(r2)) + 1):
                        if min(c1, c2) <= c <= max(c1, c2):
                            total += values.get(f"{two}!{c}{r}", 0)
                values[key] = results[key] = total
    return _with_results(workbook, results)


def test_generated_workbooks_keep_right_results_and_round_trip() -> None:
    random = _Random(20261231)
    kept = dropped = 0

    for _ in range(150):
        a = _generated(random)
        ops: list[dict[str, Any]] = []
        for _ in range(1 + random.below(3)):
            row = 1 + random.below(10)
            op: dict[str, Any] = {"type": "set_cell", "sheet": ("One", "Two")[random.below(2)], "address": "ABCD"[random.below(4)] + str(row)}
            kind = random.below(4)
            if kind == 0:
                op["type"] = "clear_cell"
            elif kind == 1 and row > 1:
                op |= _formula(random, row)
            else:
                op["value"] = random.below(50)
            ops.append(op)

        after = SheetReducer.apply_all(a, ops)
        b = _calculated(after)
        right = _results(b)
        for name, result in _results(after).items():
            if result is None:
                dropped += 1
            else:
                kept += 1
                assert result == right[name], name

        assert SheetDiff.same(SheetReducer.apply_all(a, SheetDiff.diff(a, b)), b)

    assert kept > 1000 and dropped > 300


def test_long_chains_circles_and_many_overlapping_ranges_end() -> None:
    n = 10_000
    cells: dict[str, Any] = {"A1": {"value": 1}, "D1": {"value": 1}}
    for i in range(2, n + 1):
        cells[f"A{i}"] = {"value": None, "formula": f"A{i - 1}+1", "computedValue": i}
        cells[f"B{i}"] = {"value": None, "formula": f"B{i - 1}", "computedValue": 0}
        cells[f"C{i}"] = {"value": None, "formula": f"SUM(D$1:D{i})", "computedValue": 1}
    cells["B2"] = {"value": None, "formula": f"B{n}+A1", "computedValue": 1}
    a = {"sheets": [{"name": "One", "cells": cells}]}
    edits = [{"type": "set_cell", "sheet": "One", "address": at, "value": 5} for at in ("A1", "D1")]

    start = time.perf_counter()
    after = SheetReducer.apply_all(a, edits)
    assert set(_results(after).values()) == {None}

    b = _with_results(after, dict.fromkeys(_results(after), 7))
    assert len(SheetDiff.diff(a, b)) == 3 * (n - 1) + 2
    assert time.perf_counter() - start < 60
