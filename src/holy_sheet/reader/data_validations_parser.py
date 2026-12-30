"""A worksheet's data validations, in the normal form the writer takes.

A port of PHP ``Reader DataValidationsParser``, check for check. Both places a
file keeps them are read: ``<dataValidations>``, and the extension list Excel puts
a rule in when it names another sheet. A rule is returned only when the schema
can say the same thing; the types it has no name for (time, custom), a bound that
is a formula and a list that is computed are LEFT OUT, never approximated. This
is the place that would name them if a read ever reports what it left out.
"""

from __future__ import annotations

import math
import re
from collections.abc import Collection, Mapping
from typing import Any
from xml.etree.ElementTree import Element

from ..schema import data_validations as dv
from ..workbook.cell_address import CellAddress
from ..workbook.chart_range import ChartRange
from .format.date_inverter import DateInverter
from .read_limits import ReadLimits
from .xml import attr, find, find_all, text_of

_I = re.ASCII | re.IGNORECASE
_CELLS = re.compile(r"(\$?)([A-Z]{1,3})(\$?)([0-9]{1,7})(?::(\$?)([A-Z]{1,3})(\$?)([0-9]{1,7}))?", _I)
_COLUMNS = re.compile(r"(\$?)([A-Z]{1,3}):(\$?)([A-Z]{1,3})", _I)
_ROWS = re.compile(r"(\$?)([0-9]{1,7}):(\$?)([0-9]{1,7})", _I)
_NUMBER = re.compile(r"[+-]?(?:[0-9]{1,310}(?:\.[0-9]{0,40})?|\.[0-9]{1,40})(?:E[+-]?[0-9]{1,3})?", _I)
_TOKEN = re.compile(r"[^ \t\r\n]+")
_ESCAPE = re.compile(r"_x([0-9A-Fa-f]{4})_")
_SPACE = " \t\r\n"
_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")


def ascii_lower(text: str) -> str:
    """ASCII lower case, as PHP's strtolower."""
    return text.translate(_LOWER)


def parse_data_validations(
    worksheet: Element,
    own_sheet: str,
    sheet_names: Collection[str],
    defined_names: Mapping[str, str],
    date1904: bool,
    limits: ReadLimits | None,
) -> list[dict[str, Any]]:
    elements = find_all(find(worksheet, "dataValidations"), "dataValidation")
    for ext in find_all(find(worksheet, "extLst"), "ext"):
        elements += find_all(find(ext, "dataValidations"), "dataValidation")

    known = frozenset(sheet_names)
    out: list[dict[str, Any]] = []
    for element in elements:
        cells = attr(element, "sqref")
        if cells is None:
            cells = text_of(find(element, "sqref"))
        # One rule per range, counted before any is built.
        count = sum(1 for _ in _TOKEN.finditer(cells))
        if limits is not None:
            limits.data_validations(count)
        ranges = []
        for token in _TOKEN.finditer(cells):
            ref = dv.sqref(token.group()) if _CELLS.fullmatch(token.group()) else None
            if ref is not None:
                ranges.append(ref)
        if not ranges:
            continue
        rule = _rule(element, ranges[0] if count == 1 else None, own_sheet, defined_names, date1904)
        if rule is None:
            continue
        if dv.problems(dv.to_schema({"sqref": ranges[0], **rule}, own_sheet), own_sheet, known, False, 0):
            continue
        out.extend({"sqref": ref, **rule} for ref in ranges)
    return out


def _rule(
    element: Element, only: str | None, own_sheet: str, defined_names: Mapping[str, str], date1904: bool
) -> dict[str, Any] | None:
    """One element in normal form without its `sqref`, or None when the schema cannot say what it does."""
    kind = attr(element, "type") or ""
    if kind not in dv.TYPES:
        return None
    style = attr(element, "errorStyle")
    style = "stop" if style is None else style
    if style not in dv.STYLES:
        return None

    operator: str | None = None
    formula2: str | None = None
    if kind == "list":
        formula1 = _list_formula(_formula(element, "formula1"), only, own_sheet, defined_names)
    else:
        operator = attr(element, "operator")
        operator = "between" if operator is None else operator
        if operator not in dv.OPERATORS:
            return None
        formula1 = _bound(_formula(element, "formula1"), kind, date1904)
        if operator in ("between", "notBetween"):
            formula2 = _bound(_formula(element, "formula2"), kind, date1904)
            if formula2 is None:
                return None
        if operator == "between":
            operator = None
    if formula1 is None:
        return None

    prompt = None
    if _flag(element, "showInputMessage"):
        prompt = {"title": _message(element, "promptTitle", 32), "text": _message(element, "prompt", 255)}
        if prompt["title"] == "" and prompt["text"] == "":
            prompt = None

    return {
        "type": kind,
        "operator": operator,
        "formula1": formula1,
        "formula2": formula2,
        "allowBlank": _flag(element, "allowBlank"),
        "hideDropdown": kind == "list" and _flag(element, "showDropDown"),
        "prompt": prompt,
        "error": {
            # Without showErrorMessage the program refuses nothing: the rule
            # offers its choices and lets any entry stand. `stop` would make it
            # stricter than the file, so it is the style that tells the person
            # and keeps the entry.
            "style": style if _flag(element, "showErrorMessage") else "information",
            "title": _message(element, "errorTitle", 32),
            "text": _message(element, "error", 225),
        },
    }


def _list_formula(formula: str, only: str | None, own_sheet: str, defined_names: Mapping[str, str]) -> str | None:
    """A list's choices as the writer's own formula: the quoted choices, or an
    absolute range. None for anything computed."""
    if len(formula) >= 2 and formula[0] == '"' and formula[-1] == '"':
        inside = formula[1:-1]
        # A quote that is not doubled ends the text: this is an expression.
        if '"' in inside.replace('""', ""):
            return None
        choices = [choice for choice in inside.split(",") if choice != ""]
        return '"' + ",".join(choices) + '"' if choices else None
    source = _range(formula, only, own_sheet)
    if source is None:
        # A name for a fixed range of cells is that range. It has to name its
        # sheet and be absolute; a name for a formula is not a range.
        means = defined_names.get(ascii_lower(formula), "")
        source = _range(means, None, own_sheet) if "!" in means else None
    return None if source is None else dv.source_formula(source, own_sheet)


def _range(formula: str, only: str | None, own_sheet: str) -> ChartRange | None:
    """A reference to one block of cells. A relative one (`A1:A5`) moves with
    each cell the rule covers, so it is a fixed range only where the rule covers
    a single column (for the letters) or a single row (for the numbers)."""
    sheet = own_sheet
    bang = formula.rfind("!")
    if bang >= 0:
        sheet, formula = formula[:bang], formula[bang + 1 :]
        if len(sheet) >= 2 and sheet[0] == "'" and sheet[-1] == "'":
            sheet = sheet[1:-1].replace("''", "'")
        if sheet == "":
            return None

    if m := _CELLS.fullmatch(formula):
        letters = [m[2], m[6] or m[2]]
        numbers = [int(m[4]), int(m[8] or m[4])]
        fixed_columns, fixed_rows = m[1] != "" and m[5] != "", m[3] != "" and m[7] != ""
    elif m := _COLUMNS.fullmatch(formula):
        letters, numbers = [m[2], m[4]], [1, 1048576]
        fixed_columns, fixed_rows = m[1] != "" and m[3] != "", True
    elif m := _ROWS.fullmatch(formula):
        letters, numbers = ["A", "XFD"], [int(m[2]), int(m[4])]
        fixed_columns, fixed_rows = True, m[1] != "" and m[3] != ""
    else:
        return None
    covers = None if only is None else ChartRange.parse(only, "")
    if not fixed_columns and (covers is None or covers.c1 != covers.c2):
        return None
    if not fixed_rows and (covers is None or covers.r1 != covers.r2):
        return None
    columns = [CellAddress.index(part) for part in letters]
    if min(numbers) < 1 or max(numbers) > 1048576 or max(columns) > 16383:
        return None
    return ChartRange(sheet, min(columns), min(numbers), max(columns), max(numbers))


def _bound(formula: str, kind: str, date1904: bool) -> str | None:
    """A bound as the writer writes it, or None when it is not a plain number of that type."""
    if _NUMBER.fullmatch(formula) is None:
        return None
    n = float(formula)
    if not math.isfinite(n):
        return None
    if kind == "date":
        iso = DateInverter.value_of(n, False, date1904) if 0 <= n < 2958466 and n.is_integer() else None
        return None if iso is None else dv.operand(iso, "date")
    text = dv.operand(n, kind)
    # The writer has fourteen decimals: a bound it would change is left out.
    if text is None or abs(float(text) - n) > abs(n) * 1e-12:
        return None
    return "0" if text == "-0" else text


def _formula(element: Element, name: str) -> str:
    """A formula's text: ``<formula1>``, or the ``<xm:f>`` inside it in the extension."""
    formula = find(element, name)
    inner = find(formula, "f")
    return text_of(formula if inner is None else inner).strip(_SPACE)


def _message(element: Element, name: str, maximum: int) -> str:
    """A message, or "" when it is longer than the program itself allows."""

    def character(m: re.Match[str]) -> str:
        # A character an attribute cannot hold is written _xHHHH_ (a line break is _x000a_).
        code = int(m[1], 16)
        kept = code in (9, 10, 13) or 0x20 <= code < 0xD800 or 0xE000 <= code < 0xFFFE
        return chr(code) if kept else m[0]

    text = _ESCAPE.sub(character, attr(element, name) or "")
    return "" if len(text) > maximum else text


def _flag(element: Element, name: str) -> bool:
    return attr(element, name) in ("1", "true")
