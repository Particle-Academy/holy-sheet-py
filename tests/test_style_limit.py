"""How many styles a workbook may define (``maxStyles``), counted before one is built.

The cases are in ``styleLimits`` of the PHP repo's
``tests/fixtures/read-options/cases.json``, which the ports of Holy Sheet share;
each says how many styles its parts hold, so each is refused one below that and
read at it.
"""

from __future__ import annotations

import copy
import io
import json
import time
import zipfile
from pathlib import Path
from typing import Any, Callable

import pytest

from holy_sheet import DEFAULT_READ_LIMITS, ArchiveRefused, ReadLimitExceeded, convert_template, describe, read
from tests import _oracle

_SRC = _oracle.php_src_root()
if _SRC is None:
    raise RuntimeError("the PHP holy-sheet repo's fixtures were not found; check it out beside this one or set HOLY_SHEET_PHP_SRC.")
_FILES = _SRC.parent / "tests" / "fixtures" / "read-options"
SHARED: dict[str, Any] = json.loads((_FILES / "cases.json").read_text(encoding="utf-8"))["styleLimits"]
MOST = 50000


def file_of(file: str, parts: dict[str, list[Any]]) -> bytes:
    """A shared file with other parts, each its pieces as often as said."""
    out = io.BytesIO()
    with zipfile.ZipFile(_FILES / file) as source, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as target:
        assert set(parts) <= set(source.namelist())
        for member in source.namelist():
            pieces = parts.get(member)
            content = source.read(member) if pieces is None else "".join(text * times for text, times in pieces).encode()
            target.writestr(member, content, zipfile.ZIP_STORED if member == "mimetype" else zipfile.ZIP_DEFLATED)
    return out.getvalue()


def formats(count: int) -> bytes:
    """An .xlsx with that many cell formats."""
    return file_of("every-part.xlsx", {"xl/styles.xml": [
        ['<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><cellXfs>', 1],
        ['<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>', count],
        ["</cellXfs></styleSheet>", 1],
    ]})


def answer(work: Callable[[], Any]) -> tuple[Any, ...] | str:
    """What refused it, or "read"."""
    try:
        work()
    except ArchiveRefused as e:
        return (type(e), e.reason, e.limit, e.max, e.actual)
    return "read"


def over(most: int, actual: int) -> tuple[Any, ...]:
    return (ReadLimitExceeded, "read_limit", "maxStyles", most, actual)


@pytest.mark.parametrize("case", SHARED["cases"], ids=[c["name"] for c in SHARED["cases"]])
def test_counts_the_styles_of_a_workbook_over_all_its_lists_and_parts(case: dict[str, Any]) -> None:
    data, n = file_of(case["file"], case["parts"]), case["styles"]
    assert answer(lambda: read(data, limits={"maxStyles": n - 1})) == over(n - 1, n)
    assert answer(lambda: read(data, limits={"maxStyles": n})) == "read"


def test_says_so_in_the_words_the_ports_share() -> None:
    with pytest.raises(ReadLimitExceeded) as caught:
        read(formats(3), limits={"maxStyles": 1})
    assert str(caught.value) == SHARED["message"]


def test_refuses_more_than_the_default_before_it_builds_one_and_reads_that_many() -> None:
    assert DEFAULT_READ_LIMITS["maxStyles"] == MOST
    many = formats(5 * MOST)
    start = time.perf_counter()
    assert answer(lambda: read(many)) == over(MOST, 5 * MOST)
    assert time.perf_counter() - start < 5
    assert answer(lambda: read(formats(MOST + 1))) == over(MOST, MOST + 1)
    assert answer(lambda: read(formats(MOST))) == "read"


def test_counts_them_for_a_file_read_from_a_path_too(tmp_path: Path) -> None:
    path = tmp_path / "a.xlsx"
    path.write_bytes(formats(MOST + 1))
    assert answer(lambda: describe(str(path))) == over(MOST, MOST + 1)
    assert answer(lambda: describe(str(path), limits={"maxStyles": MOST + 1})) == "read"


@pytest.mark.parametrize("count", [MOST, MOST + 1])
def test_counts_them_when_a_template_is_converted_which_parses_the_styles_of_an_ots(count: int) -> None:
    parts = copy.deepcopy(SHARED["template"]["parts"])
    parts["content.xml"][1][1] = count
    data = file_of(SHARED["template"]["file"], parts)
    assert answer(lambda: convert_template(data)) == ("read" if count == MOST else over(MOST, count))
