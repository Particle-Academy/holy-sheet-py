"""A sheet is known by its name alone. `rename_sheet` and `remove_sheet` take
everything that names it along: a formula left on the old name reads nothing.

Driven by the PHP repo's tests/fixtures/sheet-references/cases.json, which all
three engines run. Missing is an error, never a skip.
"""

from __future__ import annotations

import copy
import json
import time
from pathlib import Path
from typing import Any

import pytest

from holy_sheet import diff, lint, read, reduce, to_bytes, validate
from tests import _oracle


def _fixture() -> dict[str, Any]:
    src = _oracle.php_src_root()
    path = src.parent / "tests" / "fixtures" / "sheet-references" / "cases.json" if src is not None else Path("missing")
    if not path.is_file():
        raise RuntimeError(
            "sheet-references cases not found. They live in the PHP holy-sheet repo at "
            "tests/fixtures/sheet-references; check it out beside this one or set HOLY_SHEET_PHP_SRC."
        )
    return json.loads(path.read_text(encoding="utf-8"))


CASES = _fixture()


def _op(case: dict[str, Any]) -> dict[str, Any]:
    if case["to"] is None:
        return {"type": "remove_sheet", "sheet": case["from"]}
    return {"type": "rename_sheet", "sheet": case["from"], "name": case["to"]}


@pytest.mark.parametrize("case", CASES["formulas"], ids=lambda c: f"{c['formula']} {c['from']} to {c['to']}")
def test_a_formula_that_names_the_sheet(case: dict[str, Any]) -> None:
    w = {"sheets": [{"name": "Here", "cells": {"A1": {"formula": case["formula"]}}}, {"name": case["from"]}]}
    before = copy.deepcopy(w)
    assert reduce(w, _op(case))["sheets"][0]["cells"]["A1"] == {"formula": case["result"]}
    assert w == before


@pytest.mark.parametrize("case", CASES["ranges"], ids=lambda c: f"{c['range']} {c['from']} to {c['to']}")
def test_a_chart_range_that_names_the_sheet(case: dict[str, Any]) -> None:
    w = {"sheets": [{"name": "Here", "charts": [{"series": [{"values": case["range"]}]}]}, {"name": case["from"]}]}
    assert reduce(w, _op(case))["sheets"][0]["charts"][0]["series"][0]["values"] == case["result"]


@pytest.mark.parametrize("case", CASES["workbooks"], ids=lambda c: c["name"])
def test_every_other_place_that_names_the_sheet(case: dict[str, Any]) -> None:
    before = copy.deepcopy(case["schema"])
    after = reduce(case["schema"], case["op"])
    assert after == case["result"]
    assert case["schema"] == before
    if case["valid"]:
        assert validate(after) == []
        assert reduce(case["schema"], diff(case["schema"], case["result"])) == case["result"]


def test_a_rename_is_one_op_though_other_sheets_change_with_it() -> None:
    case = CASES["workbooks"][0]
    assert diff(case["schema"], case["result"]) == [case["op"]]


def test_a_chart_whose_sheet_was_removed_is_written_and_read_back() -> None:
    case = CASES["workbooks"][1]
    schema = read(to_bytes(reduce(case["schema"], case["op"])))
    chart = schema["sheets"][0]["charts"][0]
    assert chart["categories"] == "#REF!A1:A3"
    assert chart["series"][0]["values"] == "#REF!B1:B3"
    assert schema["sheets"][0]["cells"]["A1"]["formula"] == "#REF!B1*2"
    assert validate(schema) == []


@pytest.mark.parametrize("case", CASES["lint"], ids=lambda c: c["formula"])
def test_ref_in_a_formula_is_the_error_it_is(case: dict[str, Any]) -> None:
    w = {"sheets": [{"name": "One", "cells": {"A1": {"value": 5}, "B1": {"formula": case["formula"]}}}, {"name": "Two"}]}
    errors = lint(w)
    assert (errors[0]["error"] if errors else None) == case["error"]
    if case["error"] == "#REF!":
        assert "have since been removed" in errors[0]["hint"]


@pytest.mark.parametrize(
    "unit",
    ["'", "''", "'a", "'!", '"', '"!', "a", "a!", "é", ":", ":!", "Two!", "#REF!", "#", "]a!", "'''!", "$", "Two!A1:"],
)
def test_a_long_hostile_formula_is_one_pass(unit: str) -> None:
    formula = unit * (400_000 // len(unit))
    start = time.perf_counter()
    reduce(
        {"sheets": [{"name": "Here", "cells": {"A1": {"formula": formula}}}, {"name": "Two"}]},
        {"type": "rename_sheet", "sheet": "Two", "name": "New"},
    )
    assert time.perf_counter() - start < 3.0
