"""OpenDocument Spreadsheet (.ods) reader: bytes -> Holy Sheet schema, the same
schema the xlsx reader returns.

Mirrors PHP `Reader\\OdsReader`, where what is and is not mapped is documented.
Takes BYTES, like `XlsxReader`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
from xml.etree.ElementTree import Element

from ..archive.office_template import source_kind
from ..archive.source_archive import SourceArchive, open_for_reading
from ..helpers.php import php_round
from ..workbook.cell import Cell
from ..workbook.cell_address import CellAddress
from ..workbook.cell_comment import CellComment
from ..workbook.merged_region import MergedRegion
from ..workbook.sheet import Sheet
from ..workbook.workbook import Workbook
from .ods import ns
from .ods.ods_formula import ods_formula_to_a1
from .ods.ods_styles import OdsStyles
from .ods.ods_text import paragraphs
from ..exceptions import SheetNotFoundException
from .read_limits import ReadLimits, text_bytes
from .workbook_schema import WorkbookSchema, visible_active_sheet
from .xml import parse_xml_or_none

#: Sheet bounds. A repeat past them is padding, and is not followed.
MAX_ROWS = 1048576
MAX_COLUMNS = 16384

#: Days from the spreadsheet epoch (1899-12-30) to the Unix epoch.
UNIX_EPOCH_SERIAL = 25569

_UNIX_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
_INTEGER = re.compile(r"-?[0-9]+", re.ASCII)
_DATE = re.compile(
    r"(-?[0-9]{4,})-([0-9]{2})-([0-9]{2})(?:T([0-9]{2}):([0-9]{2})(?::([0-9]{2})(\.[0-9]+)?)?)?(Z|[+-][0-9]{2}:?[0-9]{2})?",
    re.ASCII,
)
_DURATION = re.compile(r"(-)?P(?:([0-9]+)D)?(?:T(?:([0-9]+)H)?(?:([0-9]+)M)?(?:([0-9]+(?:\.[0-9]+)?)S)?)?", re.ASCII)
_LITERAL_BOOLEAN = re.compile(r"[ \t\n\r\f\v]*(TRUE|FALSE)\(\)[ \t\n\r\f\v]*", re.IGNORECASE | re.ASCII)
_ZONED = re.compile(r".*(Z|[+-][0-9]{2}:?[0-9]{2})", re.ASCII | re.DOTALL)

_ROW_CONTAINERS = frozenset({"table-header-rows", "table-rows", "table-row-group"})
_COLUMN_CONTAINERS = frozenset({"table-columns", "table-header-columns", "table-column-group"})


@dataclass(frozen=True)
class _ReadCell:
    """Everything about a cell that does not depend on where it is."""

    value: Any
    formula: str | None
    cached: Any
    type: str | None
    currency: str | None
    date_has_time: bool
    comment: CellComment | None
    #: A date or time value as Unix seconds (UTC), until the format decides date or datetime.
    seconds: int | None


class OdsReader:
    def __init__(self) -> None:
        #: The running read limits for this read; set by read_workbook().
        self._limits: ReadLimits | None = None

    def describe(self, data: bytes | SourceArchive, only: str | None = None, limits: ReadLimits | None = None) -> dict[str, Any]:
        return WorkbookSchema.from_workbook(self.read_workbook(data, only, limits))

    def read_workbook(self, data: bytes | SourceArchive, only: str | None = None, limits: ReadLimits | None = None) -> Workbook:
        """`only` reads just the table of that name; an unknown name raises
        SheetNotFoundException listing every table."""
        counted = self._limits = (limits if limits is not None else ReadLimits.from_options()).for_ods()
        # An archive the sniffer already opened is read as is, not inflated twice.
        archive = data if isinstance(data, SourceArchive) else open_for_reading(data, None, self._limits.archive)
        kind = source_kind(archive, counted)

        def read(name: str, mixed: bool = False) -> bytes | None:
            """One part, counted before anything parses it."""
            data = parts[name]
            if data is not None:
                counted.part(name, data, mixed)
                counted.ods_part(name, data)
            return data

        with archive:
            parts = {name: _read(archive, name) for name in ("content.xml", "styles.xml", "settings.xml", "meta.xml")}
        content = read("content.xml", True)

        if content is None:
            raise RuntimeError("[holy-sheet] missing content.xml")
        # Its automatic styles and its structure, counted before the parse builds them.
        counted.styles_part("content.xml", content)
        content_root = parse_xml_or_none(content)
        if content_root is None:
            raise RuntimeError("[holy-sheet] failed to parse content.xml")

        styles = read("styles.xml", True)
        counted.styles_part("styles.xml", styles)
        style_index = OdsStyles(content_root, parse_xml_or_none(styles))

        sheets: list[Sheet] = []
        spreadsheet = ns.child(ns.child(content_root, ns.OFFICE, "body"), ns.OFFICE, "spreadsheet")
        tables = [t for t in ns.children_in(spreadsheet, ns.TABLE) if ns.local(t) == "table"]
        if only is not None:
            names = [ns.attr(t, ns.TABLE, "name") or "" for t in tables]
            if only not in names:
                raise SheetNotFoundException(only, names)
            tables = [t for t, name in zip(tables, names) if name == only]
        counted.sheets(len(tables))
        hidden_styles = _hidden_table_styles(content_root)
        for table in tables:
            sheet = self._read_sheet(table, style_index)
            if ns.attr(table, ns.TABLE, "style-name") in hidden_styles:
                sheet.state = "hidden"
            sheets.append(sheet)

        # A read narrowed to one table is not the workbook, so it names no active sheet.
        active: int | None = None
        if only is None and sheets:
            settings = read("settings.xml")
            name = _active_table(settings) if settings is not None else None
            names = [s.name for s in sheets]
            active = names.index(name) if name is not None and name in names else 0

        meta = read("meta.xml")
        return Workbook(
            sheets=sheets,
            meta=_read_meta(meta) if meta is not None else {},
            source_kind=kind,
            active_sheet=visible_active_sheet(sheets, active),
        )

    def _read_sheet(self, table: Element, styles: OdsStyles) -> Sheet:
        columns: list[tuple[int, int, str]] = []
        hidden_columns: list[tuple[int, int]] = []
        _collect_columns(table, columns, [0], hidden_columns)

        state = {"row": 0, "cells": {}, "merges": [], "hiddenRows": []}
        self._walk_rows(table, styles, columns, state)

        sheet = Sheet(
            name=ns.attr(table, ns.TABLE, "name") or "",
            cells=state["cells"],
            merged_regions=state["merges"],
        )
        max_row, max_col = sheet.extent()
        sheet.hidden_rows = _expand_ranges(state["hiddenRows"], 1, max_row, self._limits)
        sheet.hidden_columns = _expand_ranges(hidden_columns, 0, max_col, self._limits)
        return sheet

    def _walk_rows(self, container: Element, styles: OdsStyles, columns: list[tuple[int, int, str]], state: dict[str, Any]) -> None:
        for el in ns.children_in(container, ns.TABLE):
            if state["row"] >= MAX_ROWS:
                return
            name = ns.local(el)
            if name == "table-row":
                self._read_row(el, styles, columns, state)
            elif name in _ROW_CONTAINERS:
                self._walk_rows(el, styles, columns, state)

    def _read_row(self, row: Element, styles: OdsStyles, columns: list[tuple[int, int, str]], state: dict[str, Any]) -> None:
        repeat = max(1, ns.php_int(ns.attr(row, ns.TABLE, "number-rows-repeated") or "1"))
        row_style = ns.attr(row, ns.TABLE, "default-cell-style-name") or ""
        if _is_hidden_visibility(row):
            state["hiddenRows"].append((state["row"] + 1, state["row"] + repeat))

        # One pass over the cells, reading each one that holds anything ONCE,
        # however many columns and rows it repeats across.
        # (first column, columns, what was read, span, style name)
        runs: list[tuple[int, int, _ReadCell | None, tuple[int, int], str]] = []
        column = 0
        for cell in ns.children_in(row, ns.TABLE):
            name = ns.local(cell)
            if name not in ("table-cell", "covered-table-cell"):
                continue

            if name == "table-cell":
                span = (
                    max(1, ns.php_int(_attr_or(cell, ns.TABLE, "number-columns-spanned", "1"))),
                    max(1, ns.php_int(_attr_or(cell, ns.TABLE, "number-rows-spanned", "1"))),
                )
            else:
                span = (1, 1)
            read = _read_cell(cell, self._limits)

            count = max(1, ns.php_int(_attr_or(cell, ns.TABLE, "number-columns-repeated", "1")))
            if read is not None or span != (1, 1):
                style = ns.attr(cell, ns.TABLE, "style-name") or ""
                runs.append((column, min(count, MAX_COLUMNS - column), read, span, style))

            column += count
            if column >= MAX_COLUMNS:
                break

        if not runs:
            state["row"] += repeat
            return

        # The whole repeat block is counted before any of it is expanded: one
        # cell repeated across a sheet is billions of cells from one element, and
        # so is an empty one that spans its neighbours, as a merged region for each.
        rows_here = min(repeat, MAX_ROWS - state["row"])
        if self._limits is not None:
            width = values = stored = spans = 0
            for first, count, read, span, _style in runs:
                width = max(width, first + count)
                if span != (1, 1):
                    spans += count
                if read is not None:
                    values += count
                    stored += 1
            self._limits.sheet(state["row"] + rows_here, width, values * rows_here)
            self._limits.repeated_cells(values * rows_here - stored)
            self._limits.merged_regions(spans * rows_here)
            self._limits.repeated_text(
                sum(
                    (count * rows_here - 1) * _text_bytes(read)
                    for _first, count, read, _span, _style in runs
                    if read is not None and count * rows_here > 1
                )
            )

        # What is the same in every row the block repeats is worked out once.
        entries: list[tuple[str, str | None, int, _ReadCell | None, Any, Any]] = []
        for first, count, read, span, style in runs:
            for col in range(first, first + count):
                until = None if span == (1, 1) else CellAddress.letter(min(col + span[0], MAX_COLUMNS) - 1)
                fmt = None
                value = None
                if read is not None:
                    style_name = style if style != "" else (row_style if row_style != "" else _column_style(columns, col) or "Default")
                    fmt = styles.cell_format(style_name, read.type, read.currency, read.date_has_time)
                    value = read.value
                    if read.seconds is not None:
                        # A date or time value always has a date or datetime format by now.
                        value = _iso_from_seconds(
                            read.seconds, fmt is None or fmt.display_format != "date" or read.seconds % 86400 != 0
                        )
                entries.append((CellAddress.letter(col), until, span[1] - 1, read, fmt, value))

        for _ in range(rows_here):
            row_number = state["row"] + 1
            for letter, until, down, read, fmt, value in entries:
                address = letter + str(row_number)

                if until is not None:
                    state["merges"].append(MergedRegion(address, until + str(min(row_number + down, MAX_ROWS))))
                if read is None:
                    continue

                state["cells"][address] = Cell(
                    address=address,
                    value=value,
                    formula=read.formula,
                    format=fmt,
                    comment=read.comment,
                    cached_value=read.cached,
                )
            state["row"] += 1


def _expand_ranges(ranges: list[tuple[int, int]], minimum: int, maximum: int, limits: ReadLimits | None) -> list[int]:
    """Expand hidden repeats only through the occupied extent, like PHP."""
    clamped = [(max(first, minimum), min(last, maximum)) for first, last in ranges]
    if limits is not None:
        limits.expanded_indexes(clamped)
    out: set[int] = set()
    for first, last in clamped:
        out.update(range(first, last + 1))
    return sorted(out)


def _is_hidden_visibility(element: Element) -> bool:
    return ns.attr(element, ns.TABLE, "visibility") in ("collapse", "filter")


def _hidden_table_styles(content: Element) -> set[str]:
    out: set[str] = set()
    automatic = ns.child(content, ns.OFFICE, "automatic-styles")
    for style in ns.children_in(automatic, ns.STYLE):
        if ns.local(style) != "style" or ns.attr(style, ns.STYLE, "family") != "table":
            continue
        properties = ns.child(style, ns.STYLE, "table-properties")
        if properties is not None and ns.attr(properties, ns.TABLE, "display") == "false":
            out.add(ns.attr(style, ns.STYLE, "name") or "")
    return out


def _attr_or(element: Element, namespace: str, name: str, default: str) -> str:
    value = ns.attr(element, namespace, name)
    return default if value is None else value


def _collect_columns(container: Element, columns: list[tuple[int, int, str]], cursor: list[int], hidden: list[tuple[int, int]]) -> None:
    """Store column default styles as disjoint runs, without expanding padding."""
    for el in ns.children_in(container, ns.TABLE):
        name = ns.local(el)
        if name == "table-column":
            repeat = max(1, ns.php_int(_attr_or(el, ns.TABLE, "number-columns-repeated", "1")))
            style = ns.attr(el, ns.TABLE, "default-cell-style-name") or ""
            if style != "":
                columns.append((cursor[0], min(cursor[0] + repeat, MAX_COLUMNS) - 1, style))
            if _is_hidden_visibility(el):
                hidden.append((cursor[0], cursor[0] + repeat - 1))
            cursor[0] += repeat
        elif name in _COLUMN_CONTAINERS:
            _collect_columns(el, columns, cursor, hidden)
        if cursor[0] >= MAX_COLUMNS:
            return


def _column_style(columns: list[tuple[int, int, str]], column: int) -> str | None:
    """Find a column style without materializing its repeated range."""
    low, high = 0, len(columns) - 1
    while low <= high:
        mid = (low + high) // 2
        first, last, style = columns[mid]
        if column < first:
            high = mid - 1
        elif column > last:
            low = mid + 1
        else:
            return style
    return None


def _text_bytes(read: _ReadCell) -> int:
    comment = read.comment
    return text_bytes(
        read.value, read.formula, read.cached, comment.text if comment else None, comment.author if comment else None
    )


def _read_cell(cell: Element, limits: ReadLimits | None) -> _ReadCell | None:
    """What a cell holds, or None when it holds nothing: no value type, formula,
    comment or text. A cell with only a style is formatting over nothing."""
    value_type = ns.attr(cell, ns.OFFICE, "value-type")
    formula_attr = ns.attr(cell, ns.TABLE, "formula")
    annotation = ns.child(cell, ns.OFFICE, "annotation")
    text = paragraphs(cell, limits)
    if value_type is None and formula_attr is None and annotation is None and (text or "") == "":
        return None

    value: Any = None
    seconds: int | None = None
    date_has_time = False
    if value_type in ("float", "percentage", "currency"):
        value = _to_number(_attr_or(cell, ns.OFFICE, "value", ""))
    elif value_type == "boolean":
        value = ns.ascii_lower(ns.php_trim(_attr_or(cell, ns.OFFICE, "boolean-value", ""))) in ("true", "1")
    elif value_type == "date":
        raw = ns.php_trim(_attr_or(cell, ns.OFFICE, "date-value", ""))
        seconds = _date_seconds(raw)
        date_has_time = "T" in raw
    elif value_type == "time":
        duration = _duration_seconds(_attr_or(cell, ns.OFFICE, "time-value", ""))
        seconds = None if duration is None else duration - UNIX_EPOCH_SERIAL * 86400
    elif value_type == "string":
        error = ns.attr(cell, ns.CALCEXT, "value-type") == "error"
        stored = ns.attr(cell, ns.OFFICE, "string-value")
        value = stored if stored is not None and not error else (text if text is not None else "")
    else:
        value = text if text is not None and text != "" else None

    formula: str | None = None
    cached: Any = None
    if formula_attr is not None:
        translated = ods_formula_to_a1(formula_attr)
        literal_boolean = value_type == "boolean" and _LITERAL_BOOLEAN.fullmatch(translated) is not None
        if not literal_boolean:
            formula = translated
            cached = _serial(seconds) if seconds is not None else value
            value = None
            seconds = None

    comment: CellComment | None = None
    if annotation is not None:
        creator = ns.child(annotation, ns.DC, "creator")
        author = ns.php_trim(ns.own_text(creator)) if creator is not None else ""
        comment = CellComment(paragraphs(annotation, limits) or "", author if author != "" else None)

    currency = ns.attr(cell, ns.OFFICE, "currency")
    return _ReadCell(
        value=value,
        formula=formula,
        cached=cached,
        type=value_type,
        currency=ns.php_trim(currency) if currency is not None else None,
        date_has_time=date_has_time,
        comment=comment,
        seconds=seconds,
    )


def _to_number(raw: str) -> int | float | None:
    """`office:value` as the xlsx reader coerces `<v>`: an integer when it is one."""
    text = ns.php_trim(raw)
    if text == "":
        return None
    if _INTEGER.fullmatch(text):
        return int(text)
    return float(text) if ns.php_is_numeric(text) else None


def _date_seconds(raw: str) -> int | None:
    """`office:date-value` -> whole seconds since the Unix epoch, in UTC."""
    m = _DATE.fullmatch(raw)
    if m is None:
        return None

    days = _days_from_civil(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    seconds = (
        days * 86400
        + ns.php_int(m.group(4) or "0") * 3600
        + ns.php_int(m.group(5) or "0") * 60
        + ns.php_int(m.group(6) or "0")
    )
    fraction = float("0" + m.group(7)) if m.group(7) else 0.0

    zone = m.group(8) or ""
    if zone not in ("", "Z"):
        digits = zone[1:].replace(":", "")
        offset = ns.php_int(digits[0:2]) * 3600 + ns.php_int(digits[2:4]) * 60
        seconds -= -offset if zone[0] == "-" else offset

    return seconds + int(php_round(fraction))


def _duration_seconds(raw: str) -> int | None:
    """`office:time-value` (`PT10H30M00S`, `P1DT2H`, `-PT1H`) -> whole seconds."""
    m = _DURATION.fullmatch(ns.php_trim(raw))
    if m is None:
        return None
    total = (
        ns.php_int(m.group(2) or "0") * 86400
        + ns.php_int(m.group(3) or "0") * 3600
        + ns.php_int(m.group(4) or "0") * 60
        + (float(m.group(5)) if m.group(5) else 0)
    )
    seconds = int(php_round(float(total)))
    return -seconds if m.group(1) == "-" else seconds


def _intdiv(a: int, b: int) -> int:
    """PHP `intdiv`: truncates toward zero, where `//` floors."""
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b > 0) else -q


def _days_from_civil(year: int, month: int, day: int) -> int:
    """Days since 1970-01-01 in the proleptic Gregorian calendar (Hinnant's algorithm)."""
    year -= 1 if month <= 2 else 0
    era = _intdiv(year if year >= 0 else year - 399, 400)
    yoe = year - era * 400
    doy = _intdiv(153 * (month + (-3 if month > 2 else 9)) + 2, 5) + day - 1
    doe = yoe * 365 + _intdiv(yoe, 4) - _intdiv(yoe, 100) + doy
    return era * 146097 + doe - 719468


def _serial(seconds: int) -> int | float:
    """Unix seconds -> spreadsheet serial, an integer when it is a whole day."""
    total = seconds + UNIX_EPOCH_SERIAL * 86400
    return total // 86400 if total % 86400 == 0 else total / 86400


def _iso_from_seconds(seconds: int, with_time: bool) -> str:
    """PHP `gmdate('Y-m-d')` / `gmdate('Y-m-d\\TH:i:s\\Z')`."""
    try:
        moment = _UNIX_EPOCH + timedelta(seconds=seconds)
    except OverflowError:
        # Outside years 1-9999, which `datetime` cannot hold. No spreadsheet
        # stores one; say nothing rather than raise on a hostile file.
        return ""
    date = f"{moment.year:04d}-{moment.month:02d}-{moment.day:02d}"
    if not with_time:
        return date
    return f"{date}T{moment.hour:02d}:{moment.minute:02d}:{moment.second:02d}Z"


def _read_meta(xml: bytes) -> dict[str, Any]:
    root = parse_xml_or_none(xml)
    meta = ns.child(root, ns.OFFICE, "meta")
    if meta is None:
        return {}

    out: dict[str, Any] = {}
    creator = ns.child(meta, ns.META, "initial-creator")
    if creator is None:
        creator = ns.child(meta, ns.DC, "creator")
    if creator is not None and ns.php_trim(ns.own_text(creator)) != "":
        out["creator"] = ns.php_trim(ns.own_text(creator))
    created = ns.child(meta, ns.META, "creation-date")
    if created is not None and ns.php_trim(ns.own_text(created)) != "":
        value = ns.php_trim(ns.own_text(created))
        # ODF dates carry no zone unless one is written; the schema's are UTC.
        out["created"] = value if _ZONED.fullmatch(value) else value + "Z"
    return out


def _active_table(xml: bytes) -> str | None:
    """The table the document opens on, by name: the `ActiveTable` item of the
    first entry of the `Views` map in settings.xml's `ooo:view-settings`, as
    LibreOffice writes it. None when the part does not say. Mirrors PHP
    `OdsReader::activeTable`. CC-fancy-0050."""
    root = parse_xml_or_none(xml)
    settings = ns.child(root, ns.OFFICE, "settings")
    view = _config_named(settings, "config-item-set", "ooo:view-settings")
    views = _config_named(view, "config-item-map-indexed", "Views")
    entry = ns.child(views, ns.CONFIG, "config-item-map-entry")
    item = _config_named(entry, "config-item", "ActiveTable")
    return None if item is None else ns.own_text(item)


def _config_named(parent: Element | None, element: str, name: str) -> Element | None:
    """The first `config:<element>` child of `parent` whose `config:name` is `name`."""
    for child in ns.children_in(parent, ns.CONFIG):
        if ns.local(child) == element and ns.attr(child, ns.CONFIG, "name") == name:
            return child
    return None


def _read(archive: SourceArchive, name: str) -> bytes | None:
    return archive.read(name)
