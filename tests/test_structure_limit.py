"""How many XML elements a workbook may have besides its cells, strings and styles
(``maxStructureElements``), counted before the part that holds them is built.

The cases are in ``structureLimits`` of the PHP repo's
``tests/fixtures/read-options/cases.json``, which the ports of Holy Sheet share;
each says how many its file has, so each is refused one below that and read at it.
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
SHARED: dict[str, Any] = json.loads((_FILES / "cases.json").read_text(encoding="utf-8"))["structureLimits"]
MOST = 500000


def file_of(file: str, parts: dict[str, list[Any]]) -> bytes:
    """A shared file with other parts, each its pieces as often as said; a part it does not have is added."""
    out = io.BytesIO()
    with zipfile.ZipFile(_FILES / file) as source, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as target:
        for member in dict.fromkeys([*source.namelist(), *parts]):
            pieces = parts.get(member)
            content = source.read(member) if pieces is None else "".join(text * times for text, times in pieces).encode()
            target.writestr(member, content, zipfile.ZIP_STORED if member == "mimetype" else zipfile.ZIP_DEFLATED)
    return out.getvalue()


def file_with(which: str, elements: int) -> bytes:
    """A shared file whose second piece makes that many such elements in all."""
    parts = copy.deepcopy(SHARED[which]["parts"])
    next(iter(parts.values()))[1][1] = elements - SHARED[which]["besides"]
    return file_of(SHARED[which]["file"], parts)


def answer(work: Callable[[], Any]) -> tuple[Any, ...] | str:
    """What refused it, or "read"."""
    try:
        work()
    except ArchiveRefused as e:
        return (type(e), e.reason, e.limit, e.max, e.actual)
    return "read"


def over(most: int) -> tuple[Any, ...]:
    return (ReadLimitExceeded, "read_limit", "maxStructureElements", most, most + 1)


@pytest.mark.parametrize("case", SHARED["cases"], ids=[c["name"] for c in SHARED["cases"]])
def test_counts_what_is_no_cell_no_string_and_no_style(case: dict[str, Any]) -> None:
    data, n = file_of(case["file"], case["parts"]), case["elements"]
    assert answer(lambda: read(data, limits={"maxStructureElements": n - 1})) == over(n - 1)
    assert answer(lambda: read(data, limits={"maxStructureElements": n})) == "read"


def test_says_so_in_the_words_the_ports_share() -> None:
    with pytest.raises(ReadLimitExceeded) as caught:
        read(file_with("names", 100), limits={"maxStructureElements": 1})
    assert str(caught.value) == SHARED["message"]


def test_refuses_more_than_the_default_before_it_builds_one_and_reads_that_many() -> None:
    assert DEFAULT_READ_LIMITS["maxStructureElements"] == MOST
    many = file_with("names", 3 * MOST)
    start = time.perf_counter()
    assert answer(lambda: read(many)) == over(MOST)
    assert time.perf_counter() - start < 5
    assert answer(lambda: read(file_with("names", MOST + 1))) == over(MOST)
    assert answer(lambda: read(file_with("names", MOST))) == "read"


def test_holds_a_file_read_from_a_path_to_it(tmp_path: Path) -> None:
    path = tmp_path / "a.xlsx"
    path.write_bytes(file_with("names", MOST + 1))
    assert answer(lambda: describe(str(path))) == over(MOST)
    assert answer(lambda: describe(str(path), limits={"maxStructureElements": MOST + 1})) == "read"


def test_holds_a_template_conversion_to_it_which_parses_the_content_of_an_ots() -> None:
    assert answer(lambda: convert_template(file_with("template", MOST))) == "read"
    assert answer(lambda: convert_template(file_with("template", MOST + 1))) == over(MOST)


def test_reads_a_large_workbook_that_has_all_of_it_as_it_did() -> None:
    # 50 sheets, 5,000 comments, 10,000 hyperlinks and 20 charts of 5,000 points,
    # each with its values and its labels kept as Excel keeps them: 463,000 elements.
    m = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    r = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
    c = 'xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart"'

    def rel(i: str, kind: str, to: str, more: str = "") -> str:
        return f'<Relationship Id="{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/{kind}" Target="{to}"{more}/>'

    def rels(every: str) -> list[Any]:
        return [[f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{every}</Relationships>', 1]]

    points = "".join(f'<c:pt idx="{i}"><c:v>{i}</c:v></c:pt>' for i in range(5000))
    chart = (
        f'<c:chartSpace {c}><c:chart><c:plotArea><c:lineChart><c:grouping val="standard"/><c:ser><c:idx val="0"/><c:order val="0"/>'
        f'<c:cat><c:strRef><c:f>S1!$A$1:$A$5000</c:f><c:strCache><c:ptCount val="5000"/>{points}</c:strCache></c:strRef></c:cat>'
        f"<c:val><c:numRef><c:f>S1!$B$1:$B$5000</c:f><c:numCache><c:formatCode>General</c:formatCode>"
        f'<c:ptCount val="5000"/>{points}</c:numCache></c:numRef></c:val></c:ser></c:lineChart></c:plotArea></c:chart></c:chartSpace>'
    )
    drawing = (
        '<xdr:wsDr xmlns:xdr="http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing"><xdr:twoCellAnchor>'
        "<xdr:from><xdr:col>3</xdr:col><xdr:row>1</xdr:row></xdr:from><xdr:to><xdr:col>11</xdr:col><xdr:row>17</xdr:row></xdr:to>"
        f'<c:chart {c} {r} r:id="k"/></xdr:twoCellAnchor></xdr:wsDr>'
    )
    listed = "".join(f'<sheet name="S{n}" sheetId="{n}" r:id="s{n}"/>' for n in range(1, 51))
    parts: dict[str, list[Any]] = {
        "xl/workbook.xml": [[f"<workbook {m} {r}><sheets>{listed}</sheets></workbook>", 1]],
        "xl/_rels/workbook.xml.rels": rels("".join(rel(f"s{n}", "worksheet", f"worksheets/big{n}.xml") for n in range(1, 51))),
    }
    rows = "".join(f'<row r="{i}"><c r="A{i}"><v>{i}</v></c></row>' for i in range(1, 201))
    links = "".join(f'<hyperlink ref="A{i}" r:id="l{i}"/>' for i in range(1, 201))
    targets = "".join(rel(f"l{i}", "hyperlink", f"https://example.com/{i}", ' TargetMode="External"') for i in range(1, 201))
    comments = "".join(
        f'<comment ref="A{i}" authorId="0"><text><r><rPr><b/><sz val="9"/><color indexed="81"/><rFont val="Tahoma"/>'
        f'<family val="2"/></rPr><t>Note {i}</t></r></text></comment>'
        for i in range(1, 101)
    )
    for n in range(1, 51):
        parts[f"xl/worksheets/big{n}.xml"] = [[f"<worksheet {m} {r}><sheetData>{rows}</sheetData><hyperlinks>{links}</hyperlinks></worksheet>", 1]]
        own = rel("c", "comments", f"../bigComments{n}.xml") + (rel("d", "drawing", f"../drawings/big{n}.xml") if n <= 20 else "")
        parts[f"xl/worksheets/_rels/big{n}.xml.rels"] = rels(own + targets)
        parts[f"xl/bigComments{n}.xml"] = [[f"<comments {m}><authors><author>Ann</author></authors><commentList>{comments}</commentList></comments>", 1]]
        if n <= 20:
            parts[f"xl/drawings/big{n}.xml"] = [[drawing, 1]]
            parts[f"xl/drawings/_rels/big{n}.xml.rels"] = rels(rel("k", "chart", f"../charts/big{n}.xml"))
            parts[f"xl/charts/big{n}.xml"] = [[chart, 1]]

    data = file_of("every-part.xlsx", parts)
    sheets = read(data)["sheets"]
    assert [s["name"] for s in sheets] == [f"S{n}" for n in range(1, 51)]
    assert sum(len(s["cells"]) for s in sheets) == 10000
    assert sum("comment" in cell for s in sheets for cell in s["cells"].values()) == 5000
    assert sum(len(s.get("charts", [])) for s in sheets) == 20
    # It is a big part of the default, so that a lower one would refuse it.
    assert answer(lambda: read(data, limits={"maxStructureElements": 460000})) == over(460000)
