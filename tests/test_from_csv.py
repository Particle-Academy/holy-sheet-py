"""What a .csv field becomes: a number only when writing it gives the field back.

Driven by the PHP repo's tests/fixtures/from-csv/cases.json, which all three
engines run. Missing is an error, never a skip.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import pytest

from holy_sheet import from_csv, read, to_bytes, validate
from tests import _oracle


def _cases() -> list[dict[str, Any]]:
    src = _oracle.php_src_root()
    path = src.parent / "tests" / "fixtures" / "from-csv" / "cases.json" if src is not None else Path("missing")
    if not path.is_file():
        raise RuntimeError(
            "from-csv cases not found. They live in the PHP holy-sheet repo at "
            "tests/fixtures/from-csv; check it out beside this one or set HOLY_SHEET_PHP_SRC."
        )
    return json.loads(path.read_text(encoding="utf-8"))["cases"]


@pytest.mark.parametrize("case", _cases(), ids=lambda c: c["what"])
def test_reads_the_fields_of_a_csv(case: dict[str, Any]) -> None:
    schema = from_csv(case["csv"], case.get("options"))
    assert schema["sheets"][0]["columns"] == case["columns"]
    assert schema["sheets"][0]["rows"] == case["rows"]
    assert validate(schema) == []

    cells = read(to_bytes(schema))["sheets"][0]["cells"]
    for address, value in case.get("cells", {}).items():
        assert cells[address]["value"] == value
        assert "formula" not in cells[address]


def test_reads_a_long_hostile_field_quickly() -> None:
    start = time.perf_counter()
    for unit in ("1", "0", ".", "-", "1.0"):
        try:
            from_csv("v\n" + unit * 30_000 + "x")
        except Exception as error:  # the csv module has a field limit of its own
            assert "field larger than field limit" in str(error)
    assert time.perf_counter() - start < 2
