"""Large worksheet reads retain metadata and bounded cell/row fragments only."""
from __future__ import annotations

from typing import Any

import pytest

from holy_sheet.reader import worksheet_parser as reader
from holy_sheet.reader import xml
from holy_sheet.reader.read_limits import ReadLimits
from holy_sheet.reader.workbook_schema import WorkbookSchema
from holy_sheet.workbook.workbook import Workbook
from holy_sheet.exceptions import ReadLimitExceeded, UnsupportedFormatException


def worksheet(body: str, large: bool = False) -> bytes:
    padding = ('<!--' + ' ' * 65529 + '-->') * 257 if large else ''
    return ('<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">' + body + padding + '</worksheet>').encode()


def read(body: str, large: bool = False) -> dict[str, Any]:
    return WorkbookSchema.from_workbook(Workbook([reader.WorksheetParser.parse(worksheet(body, large), 'Data', [], shared_strings=['Shared'])]))


def test_large_sheet_does_not_build_the_full_tree(monkeypatch: pytest.MonkeyPatch) -> None:
    source = worksheet('<sheetData><row><c r="A1"><v>2</v></c></row></sheetData>', True)
    original = reader.parse_xml_or_none
    seen = []
    def counted(data: Any) -> Any:
        if data is source:
            seen.append(data)
        return original(data)
    monkeypatch.setattr(reader, 'parse_xml_or_none', counted)
    assert reader.WorksheetParser.parse(source, 'Data', []).cells['A1'].value == 2
    assert not seen


@pytest.mark.parametrize('body', [
    '<sheetData><row r="1" ht="24" customHeight="1"><c r="A1"><v>2</v></c><c r="A1"><v>8</v></c><c r="B1"><f>A1+1</f><v>9</v></c></row></sheetData>',
    '<sheetData><row><c r="A1" t="inlineStr"><is><r><t>Rich </t></r><r><t>text</t></r></is></c><c r="B1" t="s"><v>0</v></c></row></sheetData>',
    '<sheetData/><sheetData><row><c r="A1"><v>99</v></c></row></sheetData>',
    '<sheetData><row/><row><c r="A1"><v>2</v></c></row><row/></sheetData>',
    '<sheetPr><pageSetUpPr fitToPage="1"/></sheetPr><sheetViews><sheetView><pane xSplit="1" ySplit="2"/></sheetView></sheetViews><cols><col min="1" max="2" width="12" customWidth="1"/></cols><sheetData><row><c r="A1"><v>2</v></c></row></sheetData><mergeCells><mergeCell ref="A2:B2"/></mergeCells><pageSetup orientation="landscape" fitToWidth="1" fitToHeight="0"/><headerFooter><oddFooter>&amp;R&amp;P</oddFooter></headerFooter>',
    '<extLst><ext><x:dataValidations xmlns:x="urn:fixture"><x:dataValidation type="whole" sqref="B2" allowBlank="1" showErrorMessage="1"><x:formula1>1</x:formula1><x:formula2>5</x:formula2></x:dataValidation></x:dataValidations></ext></extLst>',
    '<sheetData><row><c r="A1" t="inlineStr"><is><t>' + 'x' * 100000 + '</t></is></c></row></sheetData>',
    '<sheetData><row><c r="A1"><v>2',
], ids=['duplicates', 'rich-shared', 'first-data', 'empty-rows', 'metadata', 'extensions', 'wide-cell', 'malformed'])
def test_same_cells_metadata_and_malformed_results(body: str) -> None:
    assert read(body, True) == read(body)


def test_cells_are_independently_writable() -> None:
    schema = read('<sheetData><row><c r="A1"><v>2</v></c><c r="A2"><v>2</v></c></row></sheetData>', True)
    cells = schema['sheets'][0]['cells']
    assert cells['A1'] is not cells['A2']
    cells['A1']['value'] = 9
    assert cells['A2']['value'] == 2


def test_malformed_sheet_does_not_charge_repeated_text() -> None:
    body = '<sheetData><row><c r="A1" t="s"><v>0</v></c></row></sheetData><broken>'
    sheet = reader.WorksheetParser.parse(worksheet(body, True), 'Data', [], shared_strings=['Shared'], limits=ReadLimits.from_options({'maxRepeatedTextBytes': 1}))
    assert sheet.cells == {}


def test_identical_limit_messages() -> None:
    messages = []
    for large in (False, True):
        with pytest.raises(ReadLimitExceeded) as error:
            reader.WorksheetParser.parse(worksheet('<sheetData><row r="3"><c r="A3"><v>2</v></c></row></sheetData>', large),
                                         'Data', [], limits=ReadLimits.from_options({'maxRows': 2}))
        messages.append(str(error.value))
    assert messages[0] == messages[1]


def test_encoded_doctype_is_still_refused() -> None:
    source = ('<?xml version="1.0" encoding="UTF-16"?><!DOCTYPE worksheet [<!ENTITY x "blocked">]>'
              + worksheet('<sheetData><row><c r="A1"><v>&x;</v></c></row></sheetData>', True).decode()).encode('utf-16le')
    with pytest.raises(UnsupportedFormatException, match='DOCTYPE'):
        reader.WorksheetParser.parse(source, 'Data', [])


@pytest.mark.parametrize('depth', [251, 252, 253])
def test_same_depth_boundary(depth: int) -> None:
    body = '<sheetData><row><c r="A1"><v>' + '<nested>' * depth + '2' + '</nested>' * depth + '</v></c></row></sheetData>'
    assert read(body, True) == read(body)


def test_cell_conversion_errors_are_not_swallowed() -> None:
    messages = []
    for large in (False, True):
        with pytest.raises(ValueError) as error:
            reader.WorksheetParser.parse(worksheet('<sheetData><row><c r="A1" s="bad"><v>2</v></c></row></sheetData>', large), 'Data', [])
        messages.append(str(error.value))
    assert messages[0] == messages[1]


def test_closed_cells_are_detached_while_their_row_is_still_open(monkeypatch: pytest.MonkeyPatch) -> None:
    observed = []
    original = xml._WorksheetBuilder.end

    def checked(builder: Any, tag: str) -> Any:
        element = original(builder, tag)
        if xml.local_name(tag) == 'c' and len(builder.stack) == 3:
            observed.append(len(builder.stack[-1]))
        return element

    monkeypatch.setattr(xml._WorksheetBuilder, 'end', checked)
    body = '<sheetData><row r="1" ht="24" customHeight="1">' + ''.join(
        f'<c r="A{index}"><v>{index}</v></c>' for index in range(1, 4001)
    ) + '</row></sheetData>'
    values = []
    root = xml.parse_worksheet_or_none(worksheet(body), lambda element: values.append(xml.text_of(xml.find(element, 'v'))))
    assert root is not None
    assert len(values) == len(observed) == 4000
    assert max(observed) == 0
    assert values[0] == '1' and values[-1] == '4000'


def test_closed_plain_rows_are_discarded_but_height_metadata_stays(monkeypatch: pytest.MonkeyPatch) -> None:
    retained = []
    original = xml._WorksheetBuilder.end

    def checked(builder: Any, tag: str) -> Any:
        element = original(builder, tag)
        if xml.local_name(tag) == 'row' and len(builder.stack) == 2:
            retained.append(len(builder.first_data))
        return element

    monkeypatch.setattr(xml._WorksheetBuilder, 'end', checked)
    body = '<sheetData><row r="1" ht="24" customHeight="1"><c r="A1"><v>1</v></c></row>' + ''.join(
        f'<row r="{index}"><c r="A{index}"><v>{index}</v></c></row>' for index in range(2, 4001)
    ) + '</sheetData>'
    count = []
    root = xml.parse_worksheet_or_none(worksheet(body), lambda element: count.append(element.attrib['r']))
    assert root is not None
    rows = xml.find(root, 'sheetData')
    assert len(count) == 4000 and max(retained) == 1
    assert rows is not None and len(rows) == 1
    assert rows[0].attrib == {'r': '1', 'ht': '24', 'customHeight': '1'}
    assert len(rows[0]) == 0
