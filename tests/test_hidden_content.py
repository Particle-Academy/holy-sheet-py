import base64
import json
from pathlib import Path
import io
import zipfile

import pytest
import holy_sheet as agent
from holy_sheet.schema.normalizer import Normalizer
from holy_sheet.reader.xml import parse_worksheet_or_none, find, find_all, attr
from tests._tool_schema_check import schema_errors
import copy

FIXTURE = json.loads((Path(__file__).parent / 'fixtures/hidden-content.json').read_text(encoding='utf-8'))

def test_chart_attachment_preserves_visibility():
    value = copy.deepcopy(FIXTURE['valid'][0]['schema'])
    value['sheets'][0].update(cells={'A1': 3}, hiddenRows=[1], hiddenColumns=[0], charts=[
        {'type': 'column', 'categories': 'A1:A1', 'series': [{'values': 'A1:A1'}], 'position': {'from': 'C1', 'to': 'F4'}},
    ])
    sheet = agent.read(agent.to_bytes(value))['sheets'][0]
    assert [sheet['state'], sheet['hiddenRows'], sheet['hiddenColumns'], len(sheet['charts'])] == ['hidden', [1], [0], 1]

@pytest.mark.parametrize('case', FIXTURE['activeRead'], ids=lambda c: c['id'])
def test_read_selects_visible_active_sheet(case):
    read = agent.read(base64.b64decode(case['bytes']))
    assert read['activeSheet'] == case['active']
    if case['writable']:
        assert agent.validate(read) == []
        assert agent.read(agent.to_bytes(read))['activeSheet'] == case['active']
    else:
        with pytest.raises(agent.SchemaException):
            agent.to_bytes(read)

def test_read_is_accepted_by_tool_schema_and_each_field_is_checked():
    value = copy.deepcopy(FIXTURE['valid'][0]['schema'])
    read = agent.read(agent.to_bytes(value))
    tool = agent.tool_definition()
    assert schema_errors(read, tool) == []
    for field in ('state', 'hiddenRows', 'hiddenColumns'):
        broken = copy.deepcopy(tool)
        del broken['definitions']['Sheet']['properties'][field]
        assert schema_errors(read, broken)

def test_streamed_reader_keeps_hidden_row_without_height():
    cells = []
    xml = parse_worksheet_or_none('<worksheet><sheetData><row r="2" hidden="true"><c r="A2"><v>1</v></c></row></sheetData></worksheet>', cells.append)
    assert len(cells) == 1
    assert [(attr(r, 'r'), attr(r, 'hidden')) for r in find_all(find(xml, 'sheetData'), 'row')] == [('2', 'true')]

def view(schema):
    return {'activeSheet': schema.get('activeSheet'), 'sheets': [{
        'name': s['name'], 'state': s.get('state', 'visible'), 'hiddenRows': s.get('hiddenRows', []),
        'hiddenColumns': s.get('hiddenColumns', []),
        'columnWidths': {str(k): v for k, v in s.get('columnWidths', {}).items()},
        'cellAddresses': list(s.get('cells', {})),
    } for s in schema['sheets']]}

@pytest.mark.parametrize('case', FIXTURE['valid'], ids=lambda c: c['id'])
def test_read_preserves_visibility(case):
    read = agent.read(base64.b64decode(case['xlsx']))
    assert view(read) == case['expected']
    assert view(agent.read(agent.to_bytes(read))) == case['afterWrite']
    assert agent.equivalent(case['schema'], read)
    assert agent.diff(case['schema'], read) == []

@pytest.mark.parametrize('case', FIXTURE['valid'], ids=lambda c: c['id'])
def test_write_matches_reference_parts(case):
    with zipfile.ZipFile(io.BytesIO(agent.to_bytes(case['schema']))) as archive:
        for name, expected in case['parts'].items():
            assert archive.read(name).decode() == expected

@pytest.mark.parametrize('case', FIXTURE['invalid'], ids=lambda c: c['id'])
def test_invalid_visibility_is_not_repaired_into_visible_content(case):
    assert agent.validate(case['schema']) == case['errors']
    assert agent.validate_and_repair(case['schema']) == case['repaired']

@pytest.mark.parametrize('case', FIXTURE['normalize'], ids=lambda c: c['id'])
def test_normalization_matches_reference(case):
    s = Normalizer().normalize({'sheets': [case['sheet']]}).sheets[0]
    assert {'state': s.state, 'hiddenRows': s.hidden_rows, 'hiddenColumns': s.hidden_columns} == case['expected']

def test_ods_visibility_and_bounded_ranges():
    read = agent.read(base64.b64decode(FIXTURE['ods']['bytes']))
    assert view(read) == FIXTURE['ods']['expected']
    assert view(agent.read(agent.to_bytes(read))) == FIXTURE['ods']['afterWrite']

@pytest.mark.parametrize('case', FIXTURE['valid'], ids=lambda c: c['id'])
def test_rows_remain_raw(case):
    read = agent.read(base64.b64decode(case['xlsx']))
    assert [agent.rows(s) for s in read['sheets']] == case['rows']
