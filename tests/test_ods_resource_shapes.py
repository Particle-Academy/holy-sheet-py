"""All malformed shapes stay linear, including truncated closing names."""

from __future__ import annotations

import json
from pathlib import Path
import time

import pytest

from holy_sheet.archive.ods_budget import OdsBudget
from holy_sheet.exceptions import ReadLimitExceeded

SHAPES = json.loads(
    (Path(__file__).parent / "fixtures/reader-ods-shapes.json").read_text()
)
LIMITS = {"maxOdsElements": 10000000, "maxOdsAttributes": 10000000}


def test_all_32_supplied_malformed_shapes_are_present():
    assert len(SHAPES) == 32


@pytest.mark.parametrize("name", list(SHAPES))
@pytest.mark.parametrize(
    "encoding,bom",
    [("utf8", b""), ("utf-16le", b"\xff\xfe"), ("utf-16be", b"\xfe\xff")],
)
def test_resource_shapes_grow_linearly(name, encoding, bom):
    unit, prefix = SHAPES[name]

    def elapsed(size):
        data = bom + ("<w:document>" + prefix + unit * size).encode(encoding)
        samples = []
        for _ in range(2):
            budget = OdsBudget(LIMITS)
            start = time.process_time()
            budget.check(data, "part.xml")
            samples.append(time.process_time() - start)
        return min(samples)

    small = elapsed(5000)
    large = elapsed(20000)
    assert large < max(0.15, small * 8), (name, encoding, small, large)


def test_element_after_broken_closing_tags_is_counted():
    budget = OdsBudget({**LIMITS, "maxOdsElements": 1})
    with pytest.raises(ReadLimitExceeded) as got:
        budget.check(b"<root>" + b"</a" * 21 + b"<p/>", "part.xml")
    assert (got.value.limit, got.value.actual) == ("maxOdsElements", 2)


def test_only_markup_counts_and_one_part_is_deduplicated():
    budget = OdsBudget({"maxOdsElements": 2, "maxOdsAttributes": 1})
    xml = b'<r><!-- <a b="2"/> --><![CDATA[<a b="2"/>]]><a b="x=y"/></r>'
    budget.check(xml, "content.xml")
    budget.check(xml, "content.xml")
    with pytest.raises(ReadLimitExceeded, match="maxOdsElements"):
        budget.check(b"<a/>", "meta.xml")


def test_attributes_in_declarations_and_after_malformed_markup_count_across_parts():
    budget = OdsBudget({"maxOdsElements": 100, "maxOdsAttributes": 2})
    budget.check(b'<r xmlns="urn:test"/>', "content.xml")
    with pytest.raises(ReadLimitExceeded) as got:
        budget.check(b'<r a="1" bad b="2"/>', "meta.xml")
    assert (got.value.limit, got.value.actual) == ("maxOdsAttributes", 3)
