"""How many attributes one XML element of a file may have, and how much work its namespaces may be.

The cases are in ``attribute-limit-cases.json``, one file for the PHP, Node and Python
engines of Last Word, Dark Slide and Holy Sheet. What a whole file is held to is in ``tagLimits``
of the PHP repo's ``tests/fixtures/read-options/cases.json``, which the ports of Holy Sheet share.
"""

from __future__ import annotations

import io
import json
import re
import time
import zipfile
from pathlib import Path
from typing import Any, Callable

import pytest

from holy_sheet import ArchiveRefused, ReadLimitExceeded, UnsupportedFormatException, convert_template, read
from holy_sheet.archive import tag_limit
from holy_sheet.reader.xml import prolog_declares_doctype
from tests import _oracle

_DATA = Path(__file__).resolve().parent / "data"
FIXTURE = json.loads((_DATA / "attribute-limit-cases.json").read_text(encoding="utf-8"))
NO_LIMIT = 1 << 60
ENCODING = ("encoding", None, None, None)
OVER = ("read_limit", "maxAttributes", 256, 257)
ANSWERS = {"ok": None, "limit": OVER, "encoding": ENCODING}


def part(case: dict[str, Any], count: int) -> bytes:
    attributes = "".join(case["attribute"].replace("#", str(i)) for i in range(1, count + 1))
    xml = case["before"] + (case["open"] + attributes + case["close"]) * case["elements"] + case["after"]
    mark = b"" if not case["encoding"].startswith("utf-16") else "\ufeff".encode(case["encoding"])
    return mark + xml.encode(case["encoding"])


def answer(work: Callable[[], Any]) -> tuple[Any, ...] | None:
    try:
        work()
    except ArchiveRefused as refused:
        return (refused.reason, refused.limit, refused.max, refused.actual)
    except UnsupportedFormatException:
        return ENCODING
    return None


@pytest.mark.parametrize("case", FIXTURE["cases"], ids=[c["name"] for c in FIXTURE["cases"]])
def test_counts_the_attributes_of_one_element_as_they_are_written(case: dict[str, Any]) -> None:
    assert answer(lambda: tag_limit.check(part(case, 256), 256, NO_LIMIT)) == ANSWERS[case["at256"]]
    assert answer(lambda: tag_limit.check(part(case, 257), 256, NO_LIMIT)) == ANSWERS[case["at257"]]
    if case["at257"] == "limit":
        assert answer(lambda: tag_limit.check(part(case, 257), 257, NO_LIMIT)) is None


def test_says_which_limit_its_value_and_what_the_file_needs() -> None:
    with pytest.raises(ReadLimitExceeded) as caught:
        tag_limit.check(b"<a" + b' a="1"' * 1500 + b"/>", 1000, NO_LIMIT)
    assert str(caught.value) == (
        "Spreadsheet refused: one XML element has 1,500 attributes, over the limit of 1,000 attributes (maxAttributes) by 500."
    )


LONG = {
    "attributes": lambda: b"<a" + b' a="1"' * 1000000 + b"/>",
    "tags in a comment": lambda: b"<r><!--" + (b"<a" + b' a="1"' * 300 + b"/>") * 3000 + b"--></r>",
    "tags in CDATA sections": lambda: b"<r>" + (b"<![CDATA[<a" + b' a="1"' * 300 + b"/>]]>") * 3000 + b"</r>",
    "blanks": lambda: b"<a" + b" " * 5000000 + b"/>",
    "a name": lambda: b"<a " + b"a" * 5000000 + b"/>",
    "an open quote": lambda: b"<a" + b' a="1"' * 200 + b' a="' + b" " * 5000000,
    "signs": lambda: b"<" * 5000000,
}


@pytest.mark.parametrize("name", LONG)
def test_checks_a_long_part_in_the_time_its_length_takes(name: str) -> None:
    data = LONG[name]()
    start = time.perf_counter()
    answer(lambda: tag_limit.check(data, 256, NO_LIMIT))
    assert time.perf_counter() - start < 3


def pieces(listed: list[Any], encoding: str = "utf-8") -> bytes:
    xml = "".join("".join(text.replace("#", str(i + 1)) for i in range(times)) for text, times in listed)
    return (b"" if encoding == "utf-8" else b"\xff\xfe") + xml.encode(encoding)


@pytest.mark.parametrize("case", FIXTURE["namespaces"], ids=[c["name"] for c in FIXTURE["namespaces"]])
def test_adds_up_the_namespace_declarations_in_scope(case: dict[str, Any]) -> None:
    data, lookups = pieces(case["pieces"], case["encoding"]), case["lookups"]
    assert tag_limit.check(data, 256, lookups) == lookups
    assert tag_limit.check(data, 256, lookups + 5, 5) == lookups + 5
    assert answer(lambda: tag_limit.check(data, 256, lookups - 1)) == ("read_limit", "maxNamespaceLookups", lookups - 1, lookups)


_SRC = _oracle.php_src_root()
if _SRC is None:
    raise RuntimeError("the PHP holy-sheet repo's fixtures were not found; check it out beside this one or set HOLY_SHEET_PHP_SRC.")
_FILES = _SRC.parent / "tests" / "fixtures" / "read-options"
SHARED = json.loads((_FILES / "cases.json").read_text(encoding="utf-8"))["tagLimits"]
HOSTILE = pieces(FIXTURE["hostile"]["pieces"])


def replaced(file: str, name: str, change: Callable[[bytes], bytes]) -> bytes:
    """The file with other bytes for one part."""
    out = io.BytesIO()
    with zipfile.ZipFile(_FILES / file) as source, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as target:
        assert name in source.namelist()
        for member in source.namelist():
            content = source.read(member)
            method = zipfile.ZIP_STORED if member == "mimetype" else zipfile.ZIP_DEFLATED
            target.writestr(member, change(content) if member == name else content, method)
    return out.getvalue()


def widen(file: str, name: str, count: int) -> bytes:
    """The file with `count` attributes on the first element of one part, its own included."""

    def change(content: bytes) -> bytes:
        tag = re.search(rb"<[A-Za-z][^>]*?(?=/?>)", content)
        assert tag is not None
        more = b"".join(b' more%d="1"' % i for i in range(count - tag.group().count(b"=")))
        return content[: tag.end()] + more + content[tag.end() :]

    return replaced(file, name, change)


@pytest.mark.parametrize(("file", "name"), [(file, name) for file, names in SHARED["parts"].items() for name in names])
def test_holds_every_part_it_reads_to_both_limits_and_reads_past_them_when_told(file: str, name: str) -> None:
    whole = read((_FILES / file).read_bytes())
    past = widen(file, name, 257)
    assert read(widen(file, name, 256)) == whole
    assert answer(lambda: read(past)) == OVER
    assert read(past, limits={"maxAttributes": 257}) == whole
    refused = answer(lambda: read(replaced(file, name, lambda _: HOSTILE)))
    assert refused is not None and refused[:3] == ("read_limit", "maxNamespaceLookups", 268435456)


@pytest.mark.parametrize(("file", "name"), SHARED["converted"])
def test_holds_a_conversion_to_both_limits(file: str, name: str) -> None:
    assert answer(lambda: convert_template(widen(file, name, 257))) == OVER
    assert answer(lambda: convert_template(widen(file, name, 256))) is None
    refused = answer(lambda: convert_template(replaced(file, name, lambda _: HOSTILE)))
    assert refused is not None and refused[1] == "maxNamespaceLookups"


@pytest.mark.parametrize("case", SHARED["hidden"], ids=[c["name"] for c in SHARED["hidden"]])
def test_finds_a_wide_element_whatever_is_before_it(case: dict[str, Any]) -> None:
    data = replaced("every-part.xlsx", "xl/worksheets/sheet1.xml", lambda _: pieces(case["pieces"], case.get("encoding", "utf-8")))
    assert answer(lambda: read(data)) == (ENCODING if case["refused"] == "encoding" else ("read_limit", "maxAttributes", 256, 300))


def test_says_that_a_part_is_in_an_encoding_it_cannot_count() -> None:
    data = replaced("every-part.xlsx", "xl/styles.xml", lambda _: b'<?xml version="1.0" encoding="UTF-7"?><r>' + b" " * 2000 + b"</r>")
    with pytest.raises(UnsupportedFormatException, match="one of its XML parts is in an encoding that spreadsheet files do not use"):
        read(data)


def test_ends_a_comment_that_begins_with_its_end_where_the_php_parser_does() -> None:
    assert prolog_declares_doctype(b'<!--><r a="--><!DOCTYPE r><r/>')
    assert not prolog_declares_doctype(b"<!--><!DOCTYPE r> --><r/>")
