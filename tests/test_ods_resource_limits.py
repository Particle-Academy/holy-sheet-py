import io
import zipfile

import pytest

import holy_sheet
from holy_sheet import ReadLimitExceeded
from holy_sheet.reader.read_limits import ReadLimits


def _content(body="spreadsheet"):
    return f'<o:document-content xmlns:o="urn:oasis:names:tc:opendocument:xmlns:office:1.0" xmlns:t="urn:oasis:names:tc:opendocument:xmlns:table:1.0" xmlns:x="urn:oasis:names:tc:opendocument:xmlns:text:1.0"><o:body><o:{body}><t:table t:name="Data"><t:table-row><t:table-cell o:value-type="float" o:value="7"/></t:table-row></t:table></o:{body}></o:body></o:document-content>'


def _bytes(extra=None, template=False, body="spreadsheet"):
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("mimetype", "application/vnd.oasis.opendocument.spreadsheet" + ("-template" if template else ""))
        archive.writestr("content.xml", _content(body))
        for name, text in (extra or {}).items():
            archive.writestr(name, text)
    return output.getvalue()


@pytest.mark.parametrize("limit", ["maxOdsElements", "maxOdsAttributes"])
def test_refuses_first_excess_before_the_content_tree(limit):
    with pytest.raises(ReadLimitExceeded) as got:
        holy_sheet.read(_bytes(), limits={limit: 5})
    assert (got.value.limit, got.value.max, got.value.actual) == (limit, 5, 6)


def test_accepts_exact_budget_and_override():
    result = holy_sheet.read(_bytes(), limits={"maxOdsElements": 6, "maxOdsAttributes": 6})
    assert result["sheets"][0]["cells"]["A1"]["value"] == 7


@pytest.mark.parametrize("limit,extra,maximum", [
    ("maxOdsElements", {"meta.xml": "<m><p/></m>"}, 7),
    ("maxOdsAttributes", {"meta.xml": '<m a="1"/>'}, 6),
    ("maxOdsElements", {"styles.xml": "<s/>"}, 6),
])
def test_adds_other_parsed_parts(limit, extra, maximum):
    with pytest.raises(ReadLimitExceeded, match=limit):
        holy_sheet.read(_bytes(extra), limits={limit: maximum})


def test_templates_are_checked_before_first_tree_and_content_counts_once():
    with pytest.raises(ReadLimitExceeded, match="maxOdsElements"):
        holy_sheet.read(_bytes(template=True, body="text"), limits={"maxOdsElements": 1})
    assert holy_sheet.read(_bytes(template=True), limits={"maxOdsElements": 6, "maxOdsAttributes": 6})["sourceKind"] == "template"


def test_xlsx_and_defaults_stay_independent():
    data = holy_sheet.to_bytes({"sheets": [{"name": "Data", "cells": {"A1": 7}}]})
    assert len(holy_sheet.read(data, limits={"maxOdsElements": 1, "maxOdsAttributes": 1})["sheets"]) == 1
    assert ReadLimits.from_options().max("maxElements") == 8388608
    assert ReadLimits.from_options().max("maxOdsElements") == 2500000
    assert ReadLimits.from_options().max("maxOdsAttributes") == 4000000
