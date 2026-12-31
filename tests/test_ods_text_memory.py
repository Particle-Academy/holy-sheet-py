"""ODS text keeps chunks, rather than one reference for every character."""
from __future__ import annotations

import tracemalloc
from xml.etree.ElementTree import Element

import pytest

from holy_sheet.reader.ods.ods_text import paragraph
from holy_sheet.reader.xml import parse_xml


@pytest.mark.parametrize("pattern,expected_pattern", [("x", "x"), ("x \t y \r\n", "x y ")], ids=["one-run", "many-small-runs"])
def test_ods_text_buffer_does_not_grow_one_entry_per_character(pattern, expected_pattern):
    repeat = 1048576 // len(pattern)
    node = Element("p")
    node.text = pattern * repeat
    tracemalloc.start()
    try:
        value = paragraph(node)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert value == expected_pattern * repeat
    assert peak < 4 * 1048576, peak


@pytest.mark.parametrize("body,expected", [
    ("  alpha  <text:span>\nbeta </text:span>\t", "alpha beta "),
    ('x<text:s text:c="2"/> \ty', "x   y"),
    ("\u00a0 \tX\u00a0", "\u00a0 X\u00a0"),
    ("x" * 65535 + "🦊 \r\n y", "x" * 65535 + "🦊 y"),
    (" \t\r\n" * 20000, ""),
], ids=["mixed-spans", "explicit-spaces", "non-ascii-whitespace", "chunk-boundary", "only-whitespace"])
def test_chunked_ods_text_preserves_the_existing_whitespace_rule(body, expected):
    node = parse_xml('<text:p xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0">' + body + "</text:p>")
    assert paragraph(node) == expected
