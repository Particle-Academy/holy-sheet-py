import base64
import io
import json
from pathlib import Path
import zipfile

import pytest
import holy_sheet as agent
from holy_sheet.reader.read_limits import ReadLimits

FIXTURE = json.loads((Path(__file__).parent / 'fixtures/hidden-content.json').read_text(encoding='utf-8'))

def refusal(data, maximum, limit='maxRepeatedCells'):
    with pytest.raises(agent.ReadLimitExceeded) as caught:
        agent.read(data, limits={limit: maximum})
    assert caught.value.limit == limit
    assert caught.value.max == maximum

def workbook():
    return agent.to_bytes({'sheets': [{'name': name, 'cells': {'B1': 1}, 'hiddenColumns': [0]} for name in ('One', 'Two', 'Three')]})

@pytest.mark.parametrize('kind', ['xlsx', 'ods'])
def test_metadata_uses_workbook_budget(kind):
    data = base64.b64decode(FIXTURE['valid'][0]['xlsx']) if kind == 'xlsx' else (Path(__file__).parent / 'fixtures/repeated-metadata.ods').read_bytes()
    refusal(data, 1, 'maxCells' if kind == 'xlsx' else 'maxRepeatedCells')

def test_ordinary_ods_at_exact_budget():
    data = base64.b64decode(FIXTURE['ods']['bytes'])
    assert agent.read(data, limits={'maxRepeatedCells': 1}) == agent.read(data)

def test_budget_is_shared_without_changing_sheet_selection():
    data = workbook()
    refusal(data, 3, 'maxCells')
    assert agent.read(data, sheet='Two', limits={'maxRepeatedCells': 1})['sheets'][0]['hiddenColumns'] == [0]

def test_reused_worksheet_is_counted_again():
    with zipfile.ZipFile(io.BytesIO(workbook())) as archive:
        parts = {name: archive.read(name) for name in archive.namelist()}
    name = 'xl/_rels/workbook.xml.rels'
    parts[name] = parts[name].replace(b'worksheets/sheet2.xml', b'worksheets/sheet1.xml').replace(b'worksheets/sheet3.xml', b'worksheets/sheet1.xml')
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as archive:
        for name, data in parts.items(): archive.writestr(name, data)
    refusal(output.getvalue(), 5, 'maxCells')

def test_materialized_column_widths_use_budget():
    data = agent.to_bytes({'sheets': [{'name': 'One', 'cells': {'C1': 1}, 'columnWidths': [100, 110, 120]}]})
    refusal(data, 3, 'maxCells')
    assert agent.read(data, limits={'maxCells': 4, 'maxRepeatedCells': 1})['sheets'][0]['columnWidths'] == {0: 100, 1: 110, 2: 120}

def test_stored_row_metadata_is_not_repetition():
    data = agent.to_bytes({'sheets': [{'name': 'One', 'cells': {'A1': 'Value', 'A2': 1, 'A3': 2, 'A4': 3}, 'hiddenRows': [2, 3, 4]}]})
    with zipfile.ZipFile(io.BytesIO(data)) as archive: parts = {name: archive.read(name) for name in archive.namelist()}
    name = 'xl/worksheets/sheet1.xml'
    parts[name] = parts[name].replace(b'</worksheet>', b'<autoFilter ref="A1:A4"/></worksheet>')
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as archive:
        for name, data in parts.items(): archive.writestr(name, data)
    assert agent.read(output.getvalue(), limits={'maxRepeatedCells': 1})['sheets'][0]['hiddenRows'] == [2, 3, 4]

def test_overlapping_ranges_charge_once_and_share_later_charges():
    limits = ReadLimits.from_options({'maxCells': 4})
    limits.expanded_indexes([(1, 3), (2, 4), (8, 7)])
    with pytest.raises(agent.ReadLimitExceeded):
        limits.expanded_indexes([(1, 1)])

def test_only_additional_ods_copies_are_charged_and_total_is_shared():
    limits = ReadLimits.from_options({'maxRepeatedCells': 1})
    limits.repeated_indexes([(2, 2), (3, 4)])
    with pytest.raises(agent.ReadLimitExceeded):
        limits.repeated_indexes([(1, 2)])

def test_independently_stored_widths_do_not_use_repeat_budget():
    sheets = [{'name': f'Sheet{i}', 'cells': {'A1': 1}, 'columnWidths': [100, 110, 120]} for i in range(20)]
    assert len(agent.read(agent.to_bytes({'sheets': sheets}), limits={'maxCells': 80, 'maxRepeatedCells': 1})['sheets']) == 20

def test_stored_ods_metadata_does_not_use_repeat_budget():
    data = (Path(__file__).parent / 'fixtures/stored-metadata.ods').read_bytes()
    sheet = agent.read(data, limits={'maxRepeatedCells': 1})['sheets'][0]
    assert [sheet['hiddenRows'], sheet['hiddenColumns']] == [[1, 2, 3], [0, 1, 2]]

@pytest.mark.parametrize('field', ['hiddenRows', 'rowHeights'])
def test_copied_row_metadata_is_charged_without_cells(field):
    sheets = [{'name': name, 'cells': {}, 'mergedRegions': [{'start': 'A1', 'end': 'A3'}], field: [1, 2, 3] if field == 'hiddenRows' else {1: 32, 2: 32, 3: 32}} for name in ('One', 'Two', 'Three')]
    assert len(agent.read(agent.to_bytes({'sheets': sheets}), limits={'maxRepeatedCells': 1})['sheets']) == 3
    for count in (2, 3):
        with zipfile.ZipFile(io.BytesIO(agent.to_bytes({'sheets': sheets[:count]}))) as archive:
            parts = {name: archive.read(name) for name in archive.namelist()}
        name = 'xl/_rels/workbook.xml.rels'
        parts[name] = parts[name].replace(b'worksheets/sheet2.xml', b'worksheets/sheet1.xml').replace(b'worksheets/sheet3.xml', b'worksheets/sheet1.xml')
        output = io.BytesIO()
        with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as archive:
            for name, data in parts.items(): archive.writestr(name, data)
        if count == 2:
            read = agent.read(output.getvalue(), limits={'maxRepeatedCells': 3})['sheets']
            assert len(read) == 2
            assert all(s[field] == sheets[0][field] for s in read)
        else: refusal(output.getvalue(), 3)
