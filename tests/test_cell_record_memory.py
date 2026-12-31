"""Internal cell records stay compact without restricting the public objects."""
from __future__ import annotations

from dataclasses import asdict, dataclass, replace
import pickle
import tracemalloc
from typing import Any

import holy_sheet
from holy_sheet.workbook.cell import Cell
from holy_sheet.workbook.cell_format import CellFormat


@dataclass(frozen=True)
class _UnslottedCell:
    address: str
    value: Any = None
    formula: str | None = None
    format: Any = None
    comment: Any = None
    cached_value: Any = None


def test_internal_cell_records_use_less_memory_than_instance_dictionaries() -> None:
    addresses = [f'A{index}' for index in range(10000)]

    def retained_bytes(record: Any) -> int:
        # Warm the shared dataclass dictionary keys before measuring either one.
        record('A0', 1)
        tracemalloc.start()
        try:
            before = tracemalloc.get_traced_memory()[0]
            cells = [record(address, 1) for address in addresses]
            retained = tracemalloc.get_traced_memory()[0] - before
            assert len(cells) == len(addresses)
            return retained
        finally:
            tracemalloc.stop()

    ordinary = retained_bytes(_UnslottedCell)
    compact = retained_bytes(Cell)
    assert compact < ordinary * 0.8, (compact, ordinary)


def test_internal_record_keeps_value_operations_and_serialisation() -> None:
    cell = Cell('A1', 2, '==B1+1', cached_value=3)
    formatted = cell.with_format(CellFormat())
    assert cell.formula == 'B1+1'
    assert formatted.with_value(7).value == 7
    assert formatted.value == 2
    assert replace(cell, address='A2').address == 'A2'
    assert pickle.loads(pickle.dumps(cell)) == cell
    assert asdict(cell) == {
        'address': 'A1', 'value': 2, 'formula': 'B1+1',
        'format': None, 'comment': None, 'cached_value': 3,
    }


def test_public_classes_still_accept_app_attributes() -> None:
    assert 'Cell' not in holy_sheet.__all__
    for name in holy_sheet.__all__:
        public = getattr(holy_sheet, name)
        if isinstance(public, type):
            instance = public.__new__(public)
            instance.app_extension = 'kept'
            assert instance.app_extension == 'kept', name


def test_read_cell_dictionaries_remain_independently_extensible() -> None:
    schema = {'sheets': [{'name': 'Data', 'cells': {'A1': 2, 'A2': 2}}]}
    result = holy_sheet.read(holy_sheet.to_bytes(schema))
    cells = result['sheets'][0]['cells']
    cells['A1']['value'] = 9
    cells['A1']['app_extension'] = 'kept'
    assert cells['A2']['value'] == 2
    assert 'app_extension' not in cells['A2']
