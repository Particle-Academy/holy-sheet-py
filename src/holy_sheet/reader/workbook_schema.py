"""A read `Workbook` -> the Holy Sheet schema `describe()` returns.

Mirrors PHP `Reader\\WorkbookSchema`. Shared by every reader (xlsx, ods) so the
output shape cannot drift between formats: key order, which empty things are
dropped, and how a date-formatted serial becomes an ISO string are decided here
and only here.
"""

from __future__ import annotations

from typing import Any

from ..schema import data_validations, merged_regions
from ..workbook.cell import Cell
from ..workbook.cell_address import CellAddress
from ..workbook.cell_comment import CellComment
from ..workbook.cell_format import CellFormat
from ..workbook.sheet import Sheet
from ..workbook.workbook import Workbook
from .format.date_inverter import DateInverter


class WorkbookSchema:
    @staticmethod
    def from_workbook(workbook: Workbook) -> dict[str, Any]:
        schema: dict[str, Any] = {
            "sheets": [_sheet_to_schema(sheet, workbook.date1904) for sheet in workbook.sheets]
        }
        # The sheet that opens, as an index into `sheets` and its name, so a
        # caller never has to assume it is the first. Write takes the name back.
        active = workbook.active_sheet
        if active is not None and 0 <= active < len(workbook.sheets):
            schema["activeSheet"] = {"index": active, "name": workbook.sheets[active].name}
        if workbook.meta:
            schema["meta"] = workbook.meta
        # Only templates say so; a document read is unchanged.
        if workbook.source_kind == "template":
            schema["sourceKind"] = "template"
        return schema


def visible_active_sheet(sheets: list[Sheet], active: int | None) -> int | None:
    """Read fallback only; explicit app-provided hidden active sheets still refuse."""
    if active is None or not 0 <= active < len(sheets) or sheets[active].state == "visible":
        return active
    return next((i for i, sheet in enumerate(sheets) if sheet.state == "visible"), active)


def _sheet_to_schema(sheet: Sheet, date1904: bool = False) -> dict[str, Any]:
    cells: dict[str, Any] = {}
    for address, cell in sheet.cells.items():
        cell_schema = _cell_to_schema(cell, date1904)
        if cell_schema is None:  # wholly-empty cell: absent means the same thing
            continue
        cells[address] = cell_schema

    out: dict[str, Any] = {"name": sheet.name, "cells": cells}
    # A file may carry malformed refs. Return only merges the schema can write.
    merges = [m for m in sheet.merged_regions if merged_regions.is_address(m.start) and merged_regions.is_address(m.end)]
    if merges:
        out["mergedRegions"] = [{"start": m.start, "end": m.end} for m in merges]
    if sheet.column_widths:
        out["columnWidths"] = dict(sheet.column_widths)
    if sheet.frozen_rows > 0:
        out["frozenRows"] = sheet.frozen_rows
    if sheet.frozen_cols > 0:
        out["frozenCols"] = sheet.frozen_cols
    if sheet.row_heights:
        # Whole pixels come back as integers, as PHP returns them.
        out["rowHeights"] = {k: int(v) if float(v).is_integer() else v for k, v in sheet.row_heights.items()}
    if sheet.print_setup is not None:
        print_out: dict[str, Any] = {}
        if sheet.print_setup["orientation"] is not None:
            print_out["orientation"] = sheet.print_setup["orientation"]
        if sheet.print_setup["fitToWidth"]:
            print_out["fitToWidth"] = True
        if sheet.print_setup["fitToPage"]:
            print_out["fitToPage"] = True
        if sheet.print_setup["footer"] is not None:
            print_out["footer"] = {k: v for k, v in sheet.print_setup["footer"].items() if v != ""}
        out["print"] = print_out
    if sheet.charts:
        out["charts"] = [_chart_to_schema(chart, sheet.name) for chart in sheet.charts]
    if sheet.data_validations:
        out["dataValidations"] = [data_validations.to_schema(rule, sheet.name) for rule in sheet.data_validations]
    if sheet.state != "visible":
        out["state"] = sheet.state
    if sheet.hidden_rows:
        out["hiddenRows"] = sheet.hidden_rows
    if sheet.hidden_columns:
        out["hiddenColumns"] = sheet.hidden_columns
    return out


def _chart_to_schema(chart: dict[str, Any], sheet_name: str) -> dict[str, Any]:
    """A normalised chart in the schema's own form. Mirrors PHP WorkbookSchema::chartToSchema."""
    out: dict[str, Any] = {"type": chart["type"]}
    if chart["title"] is not None:
        out["title"] = chart["title"]
    if chart["categories"] is not None:
        out["categories"] = chart["categories"].to_schema(sheet_name)
    series_out = []
    for s in chart["series"]:
        series: dict[str, Any] = {}
        if s["name"] is not None:
            series["name"] = s["name"]
        series["values"] = s["values"].to_schema(sheet_name)
        if s["color"] is not None:
            series["color"] = "#" + s["color"]
        if s.get("points"):
            series["points"] = [{"index": p["index"], "color": "#" + p["color"]} for p in s["points"]]
        series_out.append(series)
    out["series"] = series_out
    out["position"] = {
        "from": CellAddress.letter(chart["from"][0]) + str(chart["from"][1] + 1),
        "to": CellAddress.letter(chart["to"][0]) + str(chart["to"][1] + 1),
    }
    if chart["dataLabels"]:
        out["dataLabels"] = True
    if chart["legend"] is not None:
        out["legend"] = chart["legend"]
    if chart["format"] is not None:
        out["format"] = chart["format"]
    return out


def _cell_to_schema(cell: Cell, date1904: bool = False) -> dict[str, Any] | None:
    fmt = cell.format

    # A date-formatted serial goes back out as the ISO string it came in as,
    # so the described schema can be written again without drifting a day
    # further from the epoch every round trip. A formula's cached value is
    # converted the same way: it is what the cell displays, and as a bare serial
    # it read as a number nobody had written. Mirrors PHP 2.11.5.
    value = _date_or_value(cell.value, fmt, date1904)
    cached = _date_or_value(cell.cached_value, fmt, date1904)

    out: dict[str, Any] = {"value": value}
    if cell.formula is not None:
        out["formula"] = cell.formula
    if cached is not None:
        out["computedValue"] = cached
    if fmt is not None and not fmt.is_empty():
        out["format"] = _format_to_dict(fmt)
    if cell.comment is not None:
        out["comment"] = _comment_to_dict(cell.comment)

    if out == {"value": None}:
        return None
    return out


def _date_or_value(value: Any, fmt: CellFormat | None, date1904: bool) -> Any:
    if (
        fmt is not None
        and fmt.display_format in ("date", "datetime")
        and isinstance(value, (int, float))
        and not isinstance(value, bool)
    ):
        iso = DateInverter.value_of(value, fmt.display_format == "datetime", date1904)
        return value if iso is None else iso
    return value


def _format_to_dict(fmt: CellFormat) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if fmt.bold:
        out["bold"] = True
    if fmt.italic:
        out["italic"] = True
    if fmt.text_align is not None:
        out["textAlign"] = fmt.text_align
    if fmt.display_format is not None:
        out["displayFormat"] = fmt.display_format
    if fmt.decimals is not None:
        out["decimals"] = fmt.decimals
    if fmt.color is not None:
        out["color"] = fmt.color
    if fmt.background_color is not None:
        out["backgroundColor"] = fmt.background_color
    if fmt.font_size is not None:
        out["fontSize"] = fmt.font_size
    # A thin side reads back as the bare colour it always did; another style as {style, color}.
    for key, colour, style in (
        ("borderTop", fmt.border_top, fmt.border_top_style),
        ("borderRight", fmt.border_right, fmt.border_right_style),
        ("borderBottom", fmt.border_bottom, fmt.border_bottom_style),
        ("borderLeft", fmt.border_left, fmt.border_left_style),
    ):
        if colour is not None:
            out[key] = colour if style is None else {"style": style, "color": colour}
    if fmt.currency is not None:
        out["currency"] = fmt.currency
    if fmt.format_code is not None:
        out["formatCode"] = fmt.format_code
    if fmt.builtin_format is not None:
        out["builtinFormat"] = fmt.builtin_format
    return out


def _comment_to_dict(comment: CellComment) -> dict[str, Any]:
    out: dict[str, Any] = {"text": comment.text}
    if comment.author is not None:
        out["author"] = comment.author
    if comment.color is not None:
        out["color"] = comment.color
    return out
