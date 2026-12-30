"""A date cell keeps the whole value the file has.

The time of day of a number formatted as a date was lost on reading and again on
writing, and text in a date-formatted cell was written as day zero.

Driven by the PHP repo's tests/fixtures/date-time/cases.json, which all three
engines run. Missing is an error, never a skip.
"""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path
from typing import Any

import pytest

from holy_sheet import read, to_bytes, validate
from tests import _oracle


def _fixture() -> dict[str, Any]:
    src = _oracle.php_src_root()
    path = src.parent / "tests" / "fixtures" / "date-time" / "cases.json" if src is not None else Path("missing")
    if not path.is_file():
        raise RuntimeError(
            "date-time cases not found. They live in the PHP holy-sheet repo at "
            "tests/fixtures/date-time; check it out beside this one or set HOLY_SHEET_PHP_SRC."
        )
    return json.loads(path.read_text(encoding="utf-8"))


FIXTURE = _fixture()
CASES: list[dict[str, Any]] = FIXTURE["cases"]


def _write(cell: dict[str, Any]) -> bytes:
    return to_bytes({"sheets": [{"name": "S", "cells": {"A1": cell}}]})


def _a1(schema: dict[str, Any]) -> dict[str, Any]:
    return schema["sheets"][0]["cells"]["A1"]


def test_has_the_shared_cases() -> None:
    assert len(CASES) > 15


@pytest.mark.parametrize("case", CASES, ids=lambda c: c["what"])
def test_keeps_the_value_read_and_written_again(case: dict[str, Any]) -> None:
    schema = read(_write({"value": case["write"], "format": {"formatCode": case["code"]}}))
    assert _a1(schema) == {"value": case["read"], "format": {"displayFormat": case["displayFormat"]}}
    assert validate(schema) == []

    again = to_bytes(schema)
    assert read(again)["sheets"] == schema["sheets"]
    if case["serial"] is not None:
        with zipfile.ZipFile(io.BytesIO(again)) as archive:
            assert f"<v>{case['serial']}</v>" in archive.read("xl/worksheets/sheet1.xml").decode("utf-8")


@pytest.mark.parametrize("case", CASES, ids=lambda c: c["what"])
def test_keeps_the_stored_result_of_a_formula(case: dict[str, Any]) -> None:
    schema = read(
        _write({"value": None, "formula": "B1", "computedValue": case["write"], "format": {"formatCode": case["code"]}})
    )
    assert _a1(schema)["computedValue"] == case["read"]
    assert read(to_bytes(schema))["sheets"] == schema["sheets"]


@pytest.mark.parametrize("result", FIXTURE["results"], ids=lambda r: ascii(r["value"]))
def test_writes_a_stored_formula_result_with_its_type(result: dict[str, Any]) -> None:
    data = _write({"value": None, "formula": "B1", "computedValue": result["value"]})
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        xml = archive.read("xl/worksheets/sheet1.xml").decode("utf-8")
    kind = result["type"]
    assert f'<c r="A1"{f" t={chr(34)}{kind}{chr(34)}" if kind else ""}><f>' in xml
    back = _a1(read(data))["computedValue"]
    assert back == result["value"] and type(back) is type(result["value"])
