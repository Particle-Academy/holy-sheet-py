"""Data validations come back from read() in the shape the writer takes.

Driven by the PHP repo's tests/fixtures/data-validations/cases.json, which all
three engines run. Missing is an error, never a skip.
"""

from __future__ import annotations

import io
import json
import time
import zipfile
from pathlib import Path
from typing import Any

import pytest

from holy_sheet import read, to_bytes, validate
from holy_sheet.exceptions import ReadLimitExceeded
from tests import _oracle


def _fixture() -> dict[str, Any]:
    src = _oracle.php_src_root()
    path = src.parent / "tests" / "fixtures" / "data-validations" / "cases.json" if src is not None else Path("missing")
    if not path.is_file():
        raise RuntimeError(
            "data-validations cases not found. They live in the PHP holy-sheet repo at "
            "tests/fixtures/data-validations; check it out beside this one or set HOLY_SHEET_PHP_SRC."
        )
    return json.loads(path.read_text(encoding="utf-8"))


CASES = _fixture()


def _file(case: dict[str, Any]) -> bytes:
    plain = to_bytes({"sheets": [{"name": "My sheet", "cells": {"A1": "Kind"}}, {"name": "Lists", "cells": {"A1": "x"}}]})
    rules = case.get("validations", [])
    xml = f'<dataValidations count="{len(rules)}">{"".join(rules)}</dataValidations>' if rules else ""
    xml += case.get("ext", "")
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(plain)) as src, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for name in src.namelist():
            text = src.read(name)
            if name == "xl/worksheets/sheet1.xml":
                assert text.count(b"</worksheet>") == 1
                text = text.replace(b"</worksheet>", xml.encode("utf-8") + b"</worksheet>")
            if name == "xl/workbook.xml":
                if "definedNames" in case:
                    text = text.replace(b"</sheets>", b"</sheets><definedNames>" + case["definedNames"].encode("utf-8") + b"</definedNames>")
                if case.get("date1904"):
                    text = text.replace(b"<sheets>", b'<workbookPr date1904="1"/><sheets>')
            dst.writestr(name, text)
    return out.getvalue()


def _same(actual: Any, expected: Any) -> None:
    """Equal, and equal in type: 1 is not 1.0 and not True."""
    assert json.dumps(actual) == json.dumps(expected)


@pytest.mark.parametrize("case", CASES["cases"], ids=lambda c: c["what"])
def test_reads_data_validations(case: dict[str, Any]) -> None:
    schema = read(_file(case))
    sheet = schema["sheets"][0]
    _same(sheet.get("dataValidations", []), case["reads"])
    assert ("dataValidations" in sheet) == bool(case["reads"])
    assert "dataValidations" not in schema["sheets"][1]
    assert validate(schema) == []
    if not case.get("once"):
        _same(read(to_bytes(schema))["sheets"][0].get("dataValidations", []), case["reads"])


@pytest.mark.parametrize("case", CASES["limits"], ids=lambda c: c["what"])
def test_bounds_how_many_it_reads(case: dict[str, Any]) -> None:
    data = _file(case)
    if "refused" not in case:
        _same(read(data, limits=case["limits"])["sheets"][0]["dataValidations"], case["reads"])
        return
    with pytest.raises(ReadLimitExceeded) as caught:
        read(data, limits=case["limits"])
    e = caught.value
    assert {"reason": e.reason, "limit": e.limit, "max": e.max, "actual": e.actual, "message": str(e)} == case["refused"]


def test_leaves_out_a_list_on_a_sheet_that_is_not_being_read() -> None:
    def rule(cells: str, formula: str) -> str:
        return f'<dataValidation type="list" sqref="{cells}" showErrorMessage="1"><formula1>{formula}</formula1></dataValidation>'

    schema = read(_file({"validations": [rule("A2", "Lists!$A$1:$A$3"), rule("A3", "$C$1")]}), sheet="My sheet")
    assert [r["range"] for r in schema["sheets"][0]["dataValidations"]] == ["A3"]
    assert validate(schema) == []


def test_keeps_a_line_break_in_a_message_it_writes() -> None:
    rule = {"range": "A2", "type": "list", "values": ["x"], "prompt": {"text": "One\nTwo _x000a_\tThree"}}
    schema = read(to_bytes({"sheets": [{"name": "S", "cells": {"A1": "x"}, "dataValidations": [rule]}]}))
    assert schema["sheets"][0]["dataValidations"] == [rule]


@pytest.mark.parametrize(
    ("attributes", "formula"),
    [
        pytest.param('sqref="' + "A1 " * 500000 + '"', '"x"', id="cells"),
        pytest.param('sqref="' + "A" * 1000000 + '1"', '"x"', id="one long cell"),
        pytest.param('sqref="' + " " * 1000000 + '"', '"x"', id="spaces"),
        pytest.param('sqref="A1"', '"' + "a," * 300000 + '"', id="choices"),
        pytest.param('sqref="A1"', '"' * 1000001, id="quotes"),
        pytest.param('sqref="A1"', "9" * 1000000, id="digits"),
        pytest.param('sqref="A1"', "$A$1:" * 300000, id="marks"),
        pytest.param('sqref="A1" error="' + "_x000" * 300000 + '"', "NOPE()", id="message"),
    ],
)
def test_is_not_slowed_by_a_hostile_rule(attributes: str, formula: str) -> None:
    data = _file({"validations": [f'<dataValidation type="list" {attributes}><formula1>{formula}</formula1></dataValidation>']})
    started = time.perf_counter()
    try:
        assert "dataValidations" not in read(data, limits={"maxCompressionRatio": 100000})["sheets"][0]
    except ReadLimitExceeded as e:
        assert e.limit == "maxDataValidations"
    assert time.perf_counter() - started < 5
