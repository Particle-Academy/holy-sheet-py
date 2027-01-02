"""Shared, contract-written CSV expectations; no runtime supplies the answers."""

import json
from pathlib import Path

import pytest

from holy_sheet import to_csv

CASES = json.loads((Path(__file__).parent / "fixtures/csv/tables.json").read_text())["guardCases"]


def test_runs_the_complete_shared_csv_guard_inventory() -> None:
    assert len(CASES) == 197


@pytest.mark.parametrize("row", CASES, ids=[row["name"] for row in CASES])
def test_keeps_the_contract_bytes_and_report(row) -> None:
    assert to_csv(row["table"], row["options"]) == row["expected"]
