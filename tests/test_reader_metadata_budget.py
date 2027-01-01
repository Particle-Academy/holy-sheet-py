import base64
import io
import json
from pathlib import Path
import zipfile

import pytest
import holy_sheet as agent
from holy_sheet.reader.read_limits import ReadLimits

FIXTURE = json.loads((Path(__file__).parent / 'fixtures/hidden-content.json').read_text(encoding='utf-8'))

def refusal(data, maximum):
    with pytest.raises(agent.ReadLimitExceeded) as caught:
        agent.read(data, limits={'maxRepeatedCells': maximum})
    assert caught.value.limit == 'maxRepeatedCells'
    assert caught.value.max == maximum

def workbook():
    return agent.to_bytes({'sheets': [{'name': name, 'cells': {'B1': 1}, 'hiddenColumns': [0]} for name in ('One', 'Two', 'Three')]})

@pytest.mark.parametrize('kind', ['xlsx', 'ods'])
def test_metadata_uses_workbook_budget(kind):
    refusal(base64.b64decode(FIXTURE['valid'][0]['xlsx'] if kind == 'xlsx' else FIXTURE['ods']['bytes']), 1)

def test_ordinary_ods_at_exact_budget():
    data = base64.b64decode(FIXTURE['ods']['bytes'])
    assert agent.read(data, limits={'maxRepeatedCells': 4}) == agent.read(data)

def test_budget_is_shared_without_changing_sheet_selection():
    data = workbook()
    refusal(data, 2)
    assert agent.read(data, sheet='Two', limits={'maxRepeatedCells': 1})['sheets'][0]['hiddenColumns'] == [0]

def test_reused_worksheet_is_counted_again():
    with zipfile.ZipFile(io.BytesIO(workbook())) as archive:
        parts = {name: archive.read(name) for name in archive.namelist()}
    name = 'xl/_rels/workbook.xml.rels'
    parts[name] = parts[name].replace(b'worksheets/sheet2.xml', b'worksheets/sheet1.xml').replace(b'worksheets/sheet3.xml', b'worksheets/sheet1.xml')
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as archive:
        for name, data in parts.items(): archive.writestr(name, data)
    refusal(output.getvalue(), 4)

def test_materialized_column_widths_use_budget():
    data = agent.to_bytes({'sheets': [{'name': 'One', 'cells': {'C1': 1}, 'columnWidths': [100, 110, 120]}]})
    refusal(data, 2)
    assert agent.read(data, limits={'maxRepeatedCells': 3})['sheets'][0]['columnWidths'] == {0: 100, 1: 110, 2: 120}

def test_row_metadata_is_counted_before_adding_each_index():
    data = agent.to_bytes({'sheets': [{'name': 'One', 'cells': {'A3': 1}, 'hiddenRows': [1, 2, 3]}]})
    refusal(data, 2)
    assert agent.read(data, limits={'maxRepeatedCells': 3})['sheets'][0]['hiddenRows'] == [1, 2, 3]

def test_overlapping_ranges_charge_once_and_share_later_charges():
    limits = ReadLimits.from_options({'maxRepeatedCells': 4})
    limits.expanded_indexes([(1, 3), (2, 4), (8, 7)])
    with pytest.raises(agent.ReadLimitExceeded):
        limits.expanded_indexes([(1, 1)])
