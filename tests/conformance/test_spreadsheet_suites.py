"""The `spreadsheet/*` suites of fancy-conformance.

What a file says is what read() returns, and what is written again. PHP and Node
run the same rows. The pinned version is asserted in test_shared_suites.py.
"""

from __future__ import annotations

import html
import io
import re
import zipfile
from typing import Any

import fancy_conformance as loader
import pytest

from holy_sheet import from_csv, read, to_bytes, validate

SUITES = {
    "spreadsheet/number-format": 53,
    "spreadsheet/date-value": 32,
    "spreadsheet/formula-result": 11,
    "spreadsheet/round-trip": 49,
    "spreadsheet/from-csv": 31,
    "spreadsheet/open-csv": 27,
}


def _write(cell: dict[str, Any]) -> bytes:
    return to_bytes({"sheets": [{"name": "S", "cells": {"A1": cell}}]})


def _part(data: bytes, name: str) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return archive.read(name).decode("utf-8")


def _a1(data: bytes) -> dict[str, Any]:
    """A1 as read, and valid."""
    schema = read(data)
    assert validate(schema) == []
    return schema["sheets"][0]["cells"]["A1"]


def _run(case: dict[str, Any]) -> Any:
    given = case["input"]
    fn = case["fn"]
    if fn == "readFormat":
        cell = _a1(_write({"value": -1234.5, "format": {"formatCode": given["code"]}}))
        styles = _part(_write(cell), "xl/styles.xml")
        codes = re.findall(r'<numFmt numFmtId="\d+" formatCode="([^"]*)"', styles)
        return {"format": cell.get("format"), "rewrites": html.unescape("|".join(codes))}
    if fn == "readDate":
        return _a1(_write({"value": given["value"], "format": {"formatCode": given["code"]}}))
    if fn == "writeDate":
        found = re.search(r"<v>([^<]*)</v>", _part(_write(given), "xl/worksheets/sheet1.xml"))
        return found and found.group(1)
    if fn == "storeResult":
        data = _write({"value": None, "formula": "B1", "computedValue": given["value"]})
        found = re.search(r'<c r="A1"(?: t="([^"]*)")?>', _part(data, "xl/worksheets/sheet1.xml"))
        assert found is not None
        return {"type": found.group(1) or "", "value": _a1(data).get("computedValue")}
    if fn == "roundTrip":
        cell = _a1(_write(given["cell"]))
        if cell.get("format", {}).get("displayFormat") == "auto":
            del cell["format"]["displayFormat"]
            if not cell["format"]:
                del cell["format"]
        return cell
    if fn == "fromCsv":
        sheet = from_csv(given["csv"], given.get("options") or {})["sheets"][0]
        return {"columns": sheet["columns"], "rows": sheet["rows"]}
    if fn == "openCsv":
        cells = read(to_bytes(from_csv(given["csv"])))["sheets"][0]["cells"]
        return {a: c["value"] for a, c in cells.items() if c.get("value") not in (None, "")}
    raise AssertionError(f"no runner for {fn}")


def test_every_spreadsheet_suite_that_names_this_package_runs() -> None:
    named = {
        suite
        for suite in loader.list_suites()
        if suite.startswith("spreadsheet/")
        and any(
            i["language"] == "python" and i["package"] == "holy-sheet"
            for i in loader.manifest(suite)["contract"]["implementations"]
        )
    }
    assert named == set(SUITES)


@pytest.mark.parametrize("suite", SUITES)
def test_agrees_with_the_shared_rows(suite: str, capsys: pytest.CaptureFixture[str]) -> None:
    summary = loader.run_table(suite, _run)
    with capsys.disabled():
        print("\n" + loader.format_summary(summary))

    assert summary["ok"], loader.format_summary(summary)
    # Every row RAN: "ok" over zero rows would also be true.
    assert (summary["passed"], summary["skipped"]) == (SUITES[suite], 0)
