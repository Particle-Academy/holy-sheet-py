"""One `xl/worksheets/sheetN.xml` -> a `Sheet`."""

from __future__ import annotations

import re
from collections.abc import Callable, Collection, Mapping
from typing import Any
from xml.etree.ElementTree import Element

from ..helpers.php import php_round
from ..workbook.cell import Cell
from ..workbook.cell_comment import CellComment
from ..workbook.cell_format import CellFormat
from ..workbook.merged_region import MergedRegion
from ..workbook.sheet import Sheet
from .data_validations_parser import parse_data_validations
from .read_limits import ReadLimits, text_bytes
from .shared_strings_parser import render_si
from .xml import attr, find, find_all, parse_xml_or_none, parse_worksheet_or_none, text_of
from .ods.ns import php_int

_INTEGER_TEXT = re.compile(r"^-?\d+$")


class WorksheetParser:
    @staticmethod
    def parse(
        worksheet_xml: bytes | str | None,
        name: str,
        styles_index: list[CellFormat | None],
        comments: dict[str, CellComment] | None = None,
        shared_strings: list[str] | None = None,
        limits: ReadLimits | None = None,
        # Every sheet being read, and what each name means here: what a list may point at.
        sheet_names: Collection[str] | None = None,
        defined_names: Mapping[str, str] | None = None,
        date1904: bool = False,
        # Whether another sheet was read from this same part, so that these cells are copies.
        again: bool = False,
    ) -> Sheet:
        # Counted while streaming, BEFORE the parse builds the tree: a limit
        # checked on the parsed part would come after the memory was spent.
        if limits is not None:
            limits.worksheet_part(worksheet_xml, again)
        large = worksheet_xml is not None and len(worksheet_xml) > 16 * 1024 * 1024
        streamed_cells: dict[str, Cell] = {}
        if large:
            sizes: dict[int, int] = {}
            comment_index = comments or {}
            strings = shared_strings or []

            def collect(element: Element) -> None:
                cell = _parse_cell(element, styles_index, comment_index, strings, limits, sizes)
                if cell is not None:
                    streamed_cells[cell.address] = cell

            root = parse_worksheet_or_none(worksheet_xml, collect)
        else:
            root = parse_xml_or_none(worksheet_xml)
        if root is None:
            return Sheet(name=name)

        metadata_limits = limits if limits is not None else ReadLimits.from_options()
        sheet = Sheet(
            name=name,
            cells=streamed_cells if large else _parse_cells(root, styles_index, comments or {}, shared_strings or [], limits),
            merged_regions=_parse_merges(root),
            column_widths=_parse_column_widths(root, metadata_limits),
            **_parse_frozen(root),
            row_heights=_parse_row_heights(root, metadata_limits, again),
            print_setup=_parse_print(root),
            data_validations=parse_data_validations(root, name, sheet_names or [name], defined_names or {}, date1904, limits),
        )
        max_row, max_col = sheet.extent()
        hidden_rows = set()
        for row in find_all(find(root, 'sheetData'), 'row'):
            r = php_int(attr(row, 'r') or '0')
            if attr(row, 'hidden') in ('1', 'true') and 0 < r <= max_row:
                if again and r not in hidden_rows:
                    metadata_limits.repeated_cells(1)
                hidden_rows.add(r)
        sheet.hidden_rows = sorted(hidden_rows)
        ranges = []
        for col in find_all(find(root, "cols"), "col"):
            if attr(col, "hidden") not in ("1", "true"):
                continue
            first = max(1, php_int(attr(col, "min") or "0"))
            last = min(max_col + 1, php_int(attr(col, "max") or "0"))
            if first <= last:
                ranges.append((first, last))
        next_column = 1
        metadata_limits.expanded_indexes(ranges)
        for first, last in sorted(ranges):
            sheet.hidden_columns.extend(range(max(first, next_column) - 1, last))
            next_column = max(next_column, last + 1)
        return sheet


def _parse_row_heights(root: Element, limits: ReadLimits, again: bool) -> dict[int, float]:
    """Rows with a CUSTOM height, in pixels (points / 0.75). Mirrors PHP."""
    out: dict[int, float] = {}
    for row in find_all(find(root, "sheetData"), "row"):
        r = int(attr(row, "r") or 0)
        ht = attr(row, "ht")
        if r > 0 and ht is not None and attr(row, "customHeight") in ("1", "true"):
            if again and r not in out:
                limits.repeated_cells(1)
            out[r] = php_round(float(ht) / 0.75, 2)
    return out


def _parse_print(root: Element) -> dict[str, Any] | None:
    """Print setup: orientation, fit-to-one-page-wide, the odd-page footer. Mirrors PHP."""
    fit_to_page = attr(find(find(root, "sheetPr"), "pageSetUpPr"), "fitToPage") in ("1", "true")
    setup = find(root, "pageSetup")
    orientation = attr(setup, "orientation")
    orientation = orientation if orientation in ("portrait", "landscape") else None
    fit = (
        fit_to_page
        and setup is not None
        and attr(setup, "fitToWidth") == "1"
        and (attr(setup, "fitToHeight") or "") in ("0", "")
    )
    page = (
        fit_to_page
        and setup is not None
        and attr(setup, "fitToWidth") == "1"
        and attr(setup, "fitToHeight") == "1"
    )
    odd_footer = find(find(root, "headerFooter"), "oddFooter")
    footer = parse_footer_codes(text_of(odd_footer)) if odd_footer is not None else None
    if orientation is None and not fit and not page and footer is None:
        return None
    return {"orientation": orientation, "fitToWidth": fit, "fitToPage": page, "footer": footer}


def parse_footer_codes(codes: str) -> dict[str, str] | None:
    """Excel header/footer codes back to three slots. Mirrors PHP, code for code."""
    slots = {"left": "", "center": "", "right": ""}
    current = "center"
    length = len(codes)
    i = 0
    while i < length:
        ch = codes[i]
        if ch != "&" or i + 1 >= length:
            slots[current] += ch
            i += 1
            continue
        i += 1
        nxt = codes[i]
        if nxt == "&":
            slots[current] += "&"
        elif nxt in ("L", "C", "R"):
            current = {"L": "left", "C": "center", "R": "right"}[nxt]
        elif nxt == "P":
            slots[current] += "{page}"
        elif nxt == "N":
            slots[current] += "{pages}"
        elif nxt == '"':
            close = codes.find('"', i + 1)
            i = length if close == -1 else close
        elif "0" <= nxt <= "9":
            while i + 1 < length and "0" <= codes[i + 1] <= "9":
                i += 1
        elif nxt == "K":
            i = min(length - 1, i + 6)
        i += 1
    if slots["left"] == "" and slots["center"] == "" and slots["right"] == "":
        return None
    return slots


def _parse_cells(
    root: Element,
    styles_index: list[CellFormat | None],
    comments: dict[str, CellComment],
    shared_strings: list[str],
    limits: ReadLimits | None,
) -> dict[str, Cell]:
    cells: dict[str, Cell] = {}
    sizes: dict[int, int] = {}
    sheet_data = find(root, "sheetData")
    if sheet_data is None:
        return cells

    for row in find_all(sheet_data, "row"):
        for c in find_all(row, "c"):
            cell = _parse_cell(c, styles_index, comments, shared_strings, limits, sizes)
            if cell is not None:
                cells[cell.address] = cell
    return cells


def _parse_cell(
    c: Element,
    styles_index: list[CellFormat | None],
    comments: dict[str, CellComment],
    shared_strings: list[str],
    limits: ReadLimits | None,
    sizes: dict[int, int],
) -> Cell | None:
    address = attr(c, "r") or ""
    if address == "":
        return None

    cell_type = attr(c, "t") or "n"
    style_attr = attr(c, "s")
    style_idx = int(style_attr) if style_attr is not None else 0
    fmt = styles_index[style_idx] if style_idx < len(styles_index) else None

    formula_el = find(c, "f")
    value_el = find(c, "v")
    formula: str | None = None
    cached_value: Any = None
    value: Any = None

    if formula_el is not None:
        formula = text_of(formula_el)
        cached_value = (
            _coerce_value(text_of(value_el), cell_type)
            if value_el is not None
            else None
        )
    elif cell_type == "inlineStr":
        # A rich inline string holds runs, not one <t>; it read as None
        # until the runs were joined as a shared string's are (PHP 2.11.5).
        inline = find(c, "is")
        if inline is not None and (find(inline, "t") is not None or find(inline, "r") is not None):
            value = render_si(inline)
    elif cell_type == "s" and value_el is not None:
        idx = int(text_of(value_el) or 0)
        value = shared_strings[idx] if 0 <= idx < len(shared_strings) else ""
        # Text the file has once and every one of these cells has again.
        if value != "" and limits is not None:
            if idx not in sizes:
                sizes[idx] = text_bytes(value)
            limits.repeated_text(sizes[idx])
    elif value_el is not None:
        value = _coerce_value(text_of(value_el), cell_type)

    return Cell(
        address=address,
        value=value,
        formula=formula,
        format=fmt,
        comment=comments.get(address),
        cached_value=cached_value,
    )


def _coerce_value(raw: str, cell_type: str) -> Any:
    if cell_type == "b":
        return raw in ("1", "true", "TRUE")
    if cell_type in ("str", "inlineStr"):
        return raw
    if raw == "":
        return None
    if _INTEGER_TEXT.match(raw):
        return int(raw)
    try:
        return float(raw)
    except ValueError:
        return raw


def _parse_merges(root: Element) -> list[MergedRegion]:
    out: list[MergedRegion] = []
    for merge in find_all(find(root, "mergeCells"), "mergeCell"):
        ref = attr(merge, "ref") or ""
        if ":" in ref:
            start, end = ref.split(":", 1)
            out.append(MergedRegion(start, end))
    return out


def _parse_column_widths(root: Element, limits: ReadLimits) -> dict[int, float]:
    given: list[tuple[int, int, float]] = []
    for col in find_all(find(root, "cols"), "col"):
        if attr(col, "customWidth") is None:
            continue
        col_min = max(0, int(attr(col, "min") or 1))
        col_max = int(attr(col, "max") or col_min)
        excel_width = float(attr(col, "width") or 0)
        # Inverse of the writer's (px - 5) / 7. php_round, not the builtin --
        # a width landing on a .5 pixel would otherwise round to even and come
        # back one pixel narrower than it went in.
        px = php_round(excel_width * 7 + 5)
        if col_min <= col_max:
            given.append((col_min, col_max, px))

    limits.expanded_indexes(given)

    # Definitions may cover the same columns, and the last one counts. Each
    # column is still written once: a first pass puts the columns in the order
    # they are first named in, a second, from the end, gives each its width.
    out: dict[int, float] = {}

    def paint(column: int, width: float) -> None:
        out[column - 1] = width

    _each_once(given, paint)
    _each_once(given[::-1], paint)
    return out


def _each_once(ranges: list[tuple[int, int, float]], visit: Callable[[int, float], None]) -> None:
    """Each number the ranges cover, once, with the value of the first range that covers it."""
    # For a number already visited, one at or before the next that is not.
    after: dict[int, int] = {}
    for low, high, value in ranges:
        n = _unvisited(after, low)
        while n <= high:
            visit(n, value)
            after[n] = n + 1
            n = _unvisited(after, n)


def _unvisited(after: dict[int, int], start: int) -> int:
    n = start
    while n in after:
        n = after[n]
    # What was stepped over now points straight here.
    while start != n:
        after[start], start = n, after[start]
    return n


def _parse_frozen(root: Element) -> dict[str, int]:
    for view in find_all(find(root, "sheetViews"), "sheetView"):
        pane = find(view, "pane")
        if pane is None:
            continue
        return {
            "frozen_rows": int(attr(pane, "ySplit") or 0),
            "frozen_cols": int(attr(pane, "xSplit") or 0),
        }
    return {"frozen_rows": 0, "frozen_cols": 0}
