from pathlib import Path
import copy
import json
import pytest
import holy_sheet
from holy_sheet.workbook.cell_address import CellAddress

FIXTURE = json.loads((Path(__file__).parent / 'fixtures/structural-parity.json').read_text(encoding='utf-8'))

@pytest.mark.parametrize('case', FIXTURE['positions'], ids=lambda case: case['id'])
def test_positional_metadata(case):
    original = copy.deepcopy(FIXTURE['schema'])
    out = holy_sheet.reduce(original, case['op'])
    sheet = out['sheets'][0]
    for field in ('hiddenRows', 'hiddenColumns', 'rowHeights', 'columnWidths'):
        # JSON object keys are text, including the PHP-compatible numeric maps.
        assert json.loads(json.dumps(sheet[field])) == case['expected'][field]
    assert sheet['charts'][0]['position'] == case['expected']['chart']
    assert sheet['mergedRegions'][0] == case['expected']['merge']
    assert [v['range'] for v in sheet['dataValidations']] == case['expected']['validationRanges']
    for field in ('categories', 'series'):
        assert sheet['charts'][0][field] == original['sheets'][0]['charts'][0][field]
    for field in ('tables', 'conditionalFormats', 'autoFilter', 'printArea', 'frozenRows', 'frozenCols'):
        assert sheet[field] == original['sheets'][0][field]
    assert out['definedNames'] == original['definedNames']
    assert out['sheets'][1]['charts'] == original['sheets'][1]['charts']
    assert out['sheets'][1]['dataValidations'] == original['sheets'][1]['dataValidations']
    assert out['sheets'][1]['cells']['A1']['formula'] == 'Data!B3'
    assert holy_sheet.reduce(original, holy_sheet.diff(original, out)) == out
    assert original == FIXTURE['schema']

@pytest.mark.parametrize('key', FIXTURE['numericKeys'])
def test_numeric_key(key):
    result = holy_sheet.read(holy_sheet.to_bytes({'sheets': [{'name': 'Data', 'cells': {key: 'ignored', 'A1': 4}}]}))
    assert list(result['sheets'][0]['cells']) == ['A1']
    assert result['sheets'][0]['cells']['A1']['value'] == 4

@pytest.mark.parametrize('case', FIXTURE['addresses'])
def test_bounded_address(case):
    actual = CellAddress.parse(case['value'])
    assert (list(actual) if actual is not None else None) == case['expected']

@pytest.mark.parametrize('case', FIXTURE['lint'], ids=lambda case: case['id'])
def test_valid_formula(case):
    assert holy_sheet.lint({'sheets': [{'name': case['name'], 'cells': {'A1': 2}},
                                      {'name': 'Calc', 'cells': {'A1': {'formula': case['formula']}}}]}) == []

@pytest.mark.parametrize('case', FIXTURE['edges'], ids=lambda case: case['id'])
def test_positional_edges(case):
    result = holy_sheet.reduce(case['schema'], case['op'])
    assert json.loads(json.dumps(result)) == case['expected']
    assert holy_sheet.reduce(case['schema'], holy_sheet.diff(case['schema'], result)) == result

def test_mixed_edits_replay_exactly():
    seed = FIXTURE['property']['seed']
    for i in range(FIXTURE['property']['edits']):
        seed = (seed * 1664525 + 1013904223) & 0xffffffff
        op = {**FIXTURE['positions'][i % 4]['op'], 'at': 2 + seed % 6, 'count': 1 + seed % 3}
        result = holy_sheet.reduce(FIXTURE['schema'], [op, {'type': 'set_cell', 'sheet': 'Data', 'address': 'A1', 'value': 1000 + i}])
        assert holy_sheet.reduce(FIXTURE['schema'], holy_sheet.diff(FIXTURE['schema'], result)) == result

@pytest.mark.parametrize('case', FIXTURE['invalidLint'])
def test_invalid_expression_stays_refused(case):
    result = holy_sheet.lint({'sheets': [{'name': 'Data', 'cells': {'A1': {'formula': case['formula']}}}]})
    assert [issue['error'] for issue in result] == case['errors']

def test_same_written_workbook_exception_on_empty_hidden_row():
    case = FIXTURE['equivalence']
    b = holy_sheet.reduce(case['schema'], case['op'])
    diff = holy_sheet.diff(case['schema'], b)
    assert b['sheets'][0]['hiddenRows'] == case['expectedHiddenRows']
    assert diff == case['expectedDiff']
    replayed = holy_sheet.reduce(case['schema'], diff)
    assert holy_sheet.reduce(replayed, case['reveal'])['sheets'][0]['hiddenRows'] == [3]
    assert holy_sheet.reduce(b, case['reveal'])['sheets'][0]['hiddenRows'] == [4]
