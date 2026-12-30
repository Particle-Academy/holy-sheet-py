"""What the writer writes, the reader reads: every cell field and format, and
every sheet field.

Driven by the PHP repo's tests/fixtures/round-trip/cases.json, which all three
engines run and which says why for each thing that does not come back. Missing is
an error, never a skip.
"""

from __future__ import annotations

import copy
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
    path = src.parent / "tests" / "fixtures" / "round-trip" / "cases.json" if src is not None else Path("missing")
    if not path.is_file():
        raise RuntimeError(
            "round-trip cases not found. They live in the PHP holy-sheet repo at "
            "tests/fixtures/round-trip; check it out beside this one or set HOLY_SHEET_PHP_SRC."
        )
    return json.loads(path.read_text(encoding="utf-8"))


CASES = _fixture()


def _write(cell: dict[str, Any]) -> bytes:
    return to_bytes({"sheets": [{"name": "S", "cells": {"A1": cell}}]})


def _read_cell(data: bytes) -> dict[str, Any]:
    schema = read(data)
    assert validate(schema) == []
    # A second pass changes nothing.
    assert read(to_bytes(schema))["sheets"] == schema["sheets"]
    cell = copy.deepcopy(schema["sheets"][0]["cells"]["A1"])
    if cell.get("format", {}).get("displayFormat") == "auto":
        del cell["format"]["displayFormat"]
        if not cell["format"]:
            del cell["format"]
    return cell


@pytest.mark.parametrize("case", CASES["cells"], ids=lambda c: c["what"])
def test_reads_a_cell_back(case: dict[str, Any]) -> None:
    assert _read_cell(_write(case["cell"])) == case["reads"]


@pytest.mark.parametrize("case", CASES["sheets"], ids=lambda c: c["what"])
def test_reads_a_sheet_field_back(case: dict[str, Any]) -> None:
    cells = {"A1": {"value": "h"}, "A2": {"value": 1}, "B2": {"value": 2}}
    schema = read(to_bytes({"sheets": [{"name": "S", "cells": cells, **case["sheet"]}]}))
    rest = {k: v for k, v in schema["sheets"][0].items() if k not in ("name", "cells")}
    assert json.loads(json.dumps(rest)) == case["reads"]
    assert validate(schema) == []


@pytest.mark.parametrize("case", CASES["builtin"], ids=lambda c: str(c["id"]))
def test_reads_a_built_in_number_format(case: dict[str, Any]) -> None:
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(_write({"value": 1234.5, "format": {"formatCode": '0.0"x"'}}))) as src, zipfile.ZipFile(out, "w") as dst:
        for name in src.namelist():
            data = src.read(name)
            if name == "xl/styles.xml":
                assert data.count(b'<xf numFmtId="164"') == 1
                data = data.replace(b'<xf numFmtId="164"', b'<xf numFmtId="%d"' % case["id"])
            dst.writestr(name, data)
    assert _read_cell(out.getvalue()) == {"value": case.get("value", 1234.5), "format": case["format"]}


def test_does_not_take_an_unbounded_number_of_decimal_places_from_an_ods() -> None:
    schema = read(
        _package(
            '<table:table table:name="S"><table:table-row><table:table-cell table:style-name="ce1" office:value-type="float" '
            'office:value="7.5"><text:p>x</text:p></table:table-cell></table:table-row></table:table>',
            '<number:number-style style:name="N1"><number:number number:decimal-places="2000000000"/></number:number-style>'
            '<style:style style:name="ce1" style:family="table-cell" style:data-style-name="N1"/>',
        )
    )
    assert schema["sheets"][0]["cells"]["A1"]["format"] == {"formatCode": "0.0000000000"}
