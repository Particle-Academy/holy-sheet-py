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
from tests.test_ods_reader import _package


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
    assert _a1(schema) == {"value": case["read"], "format": case["format"]}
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


@pytest.mark.parametrize("row", FIXTURE["formulas"], ids=lambda r: ascii(r["formula"]))
def test_returns_the_result_of_a_formula_as_the_same_kind_of_value(row: dict[str, Any]) -> None:
    cells = {"A1": {"value": 7}, "B1": {"formula": row["formula"], "computedValue": row["value"]}}
    data = to_bytes({"sheets": [{"name": "S", "cells": cells}]})
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        xml = archive.read("xl/worksheets/sheet1.xml").decode("utf-8")
    assert f'<c r="B1" t="{row["type"]}"' in xml
    schema = read(data)
    cell = schema["sheets"][0]["cells"]["B1"]
    assert cell["formula"] == row["formula"]
    assert cell["computedValue"] == row["value"] and type(cell["computedValue"]) is type(row["value"])
    # And once more, as a file that is opened and saved.
    assert read(to_bytes(schema))["sheets"] == schema["sheets"]


@pytest.mark.parametrize("case", FIXTURE["ods"], ids=lambda c: c["what"])
def test_keeps_the_layout_of_a_date_in_an_ods_file(case: dict[str, Any]) -> None:
    schema = read(
        _package(
            '<table:table table:name="S"><table:table-row><table:table-cell table:style-name="ce1" '
            f'{case["attrs"]}><text:p>x</text:p></table:table-cell></table:table-row></table:table>',
            f'{case["style"]}<style:style style:name="ce1" style:family="table-cell" style:data-style-name="N1"/>',
        )
    )
    assert _a1(schema) == {"value": case["read"], "format": case["format"]}
    assert validate(schema) == []
    # Saved as xlsx it says the same thing.
    assert _a1(read(to_bytes(schema))) == _a1(schema)


def test_writes_a_date_in_the_readers_own_layout_as_excels_own_format() -> None:
    data = _write({"value": "2024-05-05", "format": {"displayFormat": "date", "builtinFormat": 14}})
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        styles = archive.read("xl/styles.xml").decode("utf-8")
    assert '<xf numFmtId="14"' in styles
    assert "<numFmt " not in styles


@pytest.mark.parametrize("builtin", [3, "14", None, True])
def test_refuses_another_builtin_format(builtin: Any) -> None:
    errors = validate({"sheets": [{"name": "S", "cells": {"A1": {"value": 1, "format": {"builtinFormat": builtin}}}}]})
    assert [e["path"] if isinstance(e, dict) else e.path for e in errors] == ["sheets[0].cells.A1.format.builtinFormat"]
