"""A number format in a file is read back as what the file shows.

An amount whose currency the reader could not name used to come back as a
currency with no name, which every consumer shows as US dollars.

Driven by the PHP repo's tests/fixtures/num-fmt/cases.json, which all three
engines run. Missing is an error, never a skip.
"""

from __future__ import annotations

import html
import io
import json
import re
import time
import zipfile
from pathlib import Path
from typing import Any

import pytest

from holy_sheet import read, to_bytes, validate
from holy_sheet.reader.format.num_fmt_parser import NumFmtParser
from tests import _oracle
from tests.test_ods_reader import _package


def _cases() -> dict[str, Any]:
    src = _oracle.php_src_root()
    path = src.parent / "tests" / "fixtures" / "num-fmt" / "cases.json" if src is not None else Path("missing")
    if not path.is_file():
        raise RuntimeError(
            "num-fmt cases not found. They live in the PHP holy-sheet repo at "
            "tests/fixtures/num-fmt; check it out beside this one or set HOLY_SHEET_PHP_SRC."
        )
    return json.loads(path.read_text(encoding="utf-8"))


CASES = _cases()


def _write(fmt: dict[str, Any]) -> bytes:
    return to_bytes({"sheets": [{"name": "S", "cells": {"A1": {"value": -1234.5, "format": fmt}}}]})


def _codes(data: bytes) -> list[str]:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        styles = archive.read("xl/styles.xml").decode("utf-8")
    return [html.unescape(c) for c in re.findall(r'<numFmt numFmtId="\d+" formatCode="([^"]*)"', styles)]


def _a1(schema: dict[str, Any]) -> dict[str, Any]:
    return schema["sheets"][0]["cells"]["A1"]


def test_has_the_shared_cases() -> None:
    assert len(CASES["cases"]) > 110
    assert len(CASES["ods"]) > 10


@pytest.mark.parametrize("case", CASES["cases"], ids=lambda c: ascii(c["code"]))
def test_reads_what_the_file_shows_and_writes_it_back(case: dict[str, Any]) -> None:
    schema = read(_write({"formatCode": case["code"]}))
    assert _a1(schema)["format"] == case["format"]
    assert validate(schema) == []
    again = to_bytes(schema)
    assert _codes(again) == [case["rewrites"]]
    assert read(again)["sheets"] == schema["sheets"]


@pytest.mark.parametrize("case", CASES["ods"], ids=lambda c: c["what"])
def test_names_the_currency_of_an_ods_cell_only_when_the_file_does(case: dict[str, Any]) -> None:
    schema = read(
        _package(
            '<table:table table:name="S"><table:table-row><table:table-cell table:style-name="ce1" '
            + case["attrs"]
            + ' office:value="7.5"><text:p>x</text:p></table:table-cell></table:table-row></table:table>',
            case["style"] + '<style:style style:name="ce1" style:family="table-cell" style:data-style-name="N1"/>',
        )
    )
    assert _a1(schema) == {"value": 7.5, "format": case["format"]}
    assert validate(schema) == []
    assert _a1(read(to_bytes(schema)))["format"] == case["format"]


@pytest.mark.parametrize("decimals", [0, 2, 3])
@pytest.mark.parametrize(
    "currency", ["USD", "EUR", "GBP", "JPY", "CNY", "INR", "AUD", "CAD", "CHF", "KRW", "NZD", "SEK", "XAF", "BTC"]
)
def test_returns_every_currency_it_wrote(currency: str, decimals: int) -> None:
    fmt = {"displayFormat": "currency", "decimals": decimals, "currency": currency}
    assert _a1(read(_write(fmt)))["format"] == fmt


def test_leaves_out_a_code_longer_than_a_format_code_can_be() -> None:
    # The validator refuses to write one, so the file is made by hand.
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(_write({"formatCode": '0.0"LONG"'}))) as src, zipfile.ZipFile(out, "w") as dst:
        for name in src.namelist():
            data = src.read(name)
            dst.writestr(name, data.replace(b"LONG", b"k" * 300) if name == "xl/styles.xml" else data)
    schema = read(out.getvalue())
    assert _a1(schema) == {"value": -1234.5}
    assert validate(schema) == []


@pytest.mark.parametrize("code", ["", 12, None, "0" * 256, "€" * 86], ids=["empty", "number", "null", "long", "bytes"])
def test_refuses_to_write_a_format_code_that_is_not_one(code: Any) -> None:
    errors = validate({"sheets": [{"name": "S", "cells": {"A1": {"value": 1, "format": {"formatCode": code}}}}]})
    assert [e["path"] for e in errors] == ["sheets[0].cells.A1.format.formatCode"]


@pytest.mark.parametrize(
    "unit", ["[", '"', "\\", "[$", '"NZD ', "0.", "#,##0", "[$-", ";-", "\u00a0", '"$"', "[$]"], ids=ascii
)
def test_reads_a_hostile_code_in_linear_time(unit: str) -> None:
    code = unit * 100_000
    start = time.perf_counter()
    NumFmtParser.parse(code)
    NumFmtParser.currency_of(code)
    assert time.perf_counter() - start < 3.0
