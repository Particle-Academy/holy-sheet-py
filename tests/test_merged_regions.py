"""Hand-written merged-region contract, shared with PHP and JavaScript."""
from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import pytest

from holy_sheet import SchemaException, read, to_bytes, validate, validate_and_repair, write
from tests import _oracle

source = _oracle.php_src_root()
fixture = source.parent / "tests/fixtures/merged-regions/cases.json" if source else Path("missing")
CASES = json.loads(fixture.read_text(encoding="utf-8"))["cases"]
assert len(CASES) == 40, "The shared merged-region inventory changed."


@pytest.mark.parametrize("case", CASES, ids=lambda c: c["what"])
def test_findings_and_conservative_repair(case):
    assert validate(case["schema"]) == case["errors"]
    assert validate_and_repair(case["schema"]) == {"schema": case["schema"], "repairs": [], "errors": case["errors"]}


@pytest.mark.parametrize("case", [c for c in CASES if c["errors"]], ids=lambda c: c["what"])
def test_write_gate_keeps_existing_file(case, tmp_path):
    path = tmp_path / "existing.xlsx"
    path.write_bytes(b"keep existing file")
    for call in (lambda: to_bytes(case["schema"]), lambda: write(case["schema"], str(path))):
        with pytest.raises(SchemaException) as caught:
            call()
        assert caught.value.get_errors() == case["errors"]
    assert path.read_bytes() == b"keep existing file"


@pytest.mark.parametrize("case", [c for c in CASES if not c["errors"]], ids=lambda c: c["what"])
def test_reader_round_trip(case):
    result = read(to_bytes(case["schema"]))
    expected = case["schema"]["sheets"][1].get("mergedRegions") or []
    assert validate(result) == []
    assert result["sheets"][1].get("mergedRegions", []) == expected
    again = read(to_bytes(result))
    assert validate(again) == []
    assert again["sheets"][1].get("mergedRegions", []) == expected


def test_reader_does_not_return_malformed_merge_addresses():
    plain = to_bytes({"sheets": [{"name": "S", "cells": {"A1": "Heading"}}]})
    out = io.BytesIO()
    merges = b'<mergeCells count="3"><mergeCell ref="A1:D1"/><mergeCell ref="zz:D2"/><mergeCell ref="A0:D3"/></mergeCells>'
    with zipfile.ZipFile(io.BytesIO(plain)) as src, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for name in src.namelist():
            data = src.read(name)
            if name == "xl/worksheets/sheet1.xml":
                data = data.replace(b"</worksheet>", merges + b"</worksheet>")
            dst.writestr(name, data)
    result = read(out.getvalue())
    assert result["sheets"][0]["mergedRegions"] == [{"start": "A1", "end": "D1"}]
    assert validate(result) == []
    assert validate(read(to_bytes(result))) == []
