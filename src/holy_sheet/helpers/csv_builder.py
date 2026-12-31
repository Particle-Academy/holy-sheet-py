"""CSV string OR file path -> a Holy Sheet schema.

    schema = holy_sheet.from_csv("Name,Age\\nAlice,30\\nBob,42")
    schema = holy_sheet.from_csv("/tmp/users.csv")

The first row is always the header row. Parsing goes through the standard
library's `csv` module, so quoting, embedded newlines and commas-in-fields
round-trip correctly with no third-party CSV dependency.

A field is a number only when that number is written the same way. Anything else
is text, and text a writer would turn into a number or a formula ("007", "=A1")
is an object cell, `{"value": "007"}`, which it leaves alone.

**Accepting a PATH as well as content is a deliberate choice, not an accident.**
The two reference engines disagree here: PHP's `CsvBuilder` sniffs between the
two, Node's takes content only and tells you to read files yourself (it targets
browsers, where there is no filesystem to read). PHP is the reference and the
superset, so this follows PHP -- and the sniff rule is spelled out in
`_resolve_content` so it reads as a decision rather than a guess.
"""

from __future__ import annotations

import csv
import io
import os
import re
from typing import Any

from .array_builder import ArrayBuilder
from .php import is_numeric_string

_NUMBER = re.compile(r"-?(0|[1-9][0-9]*)(?:\.([0-9]+))?")


class CsvBuilder:
    @staticmethod
    def build(csv_or_path: str, options: dict[str, Any] | None = None) -> dict[str, Any]:
        options = options or {}
        # A byte order mark is no part of the first header.
        content = _resolve_content(csv_or_path, options).removeprefix("\ufeff")
        options = dict(options)
        options.pop("source", None)

        delimiter = options.get("delimiter", ",")
        enclosure = options.get("enclosure", '"')
        sheet_name = options.get("sheetName", "Sheet 1")

        rows = _parse_rows(content, delimiter, enclosure)

        if not rows:
            return {"sheets": [{"name": sheet_name, "columns": [], "rows": []}]}

        headers = [str(value) for value in rows[0]]
        data_rows: list[list[Any]] = [list(row) for row in rows[1:]]

        # The decimal places each number was written with: "3.00" is 3 with two.
        places: dict[int, dict[int, int]] = {}
        for r, row in enumerate(data_rows):
            for i, cell in enumerate(row):
                number = _number_of(cell)
                if number is not None:
                    row[i], places.setdefault(i, {})[r] = number
                elif is_numeric_string(cell) or cell.startswith("="):
                    row[i] = {"value": cell}

        schema = ArrayBuilder.build(data_rows, headers, sheet_name, options)
        for i, column in enumerate(schema["sheets"][0]["columns"]):
            most = max(places.get(i, {}).values(), default=0)
            if most == 0:
                continue
            if column["type"] in ("integer", "number", "currency"):
                if most > (column.get("decimals") or 0):
                    if column["type"] == "integer":
                        column["type"] = "number"
                    column["decimals"] = min(10, most)
            elif column["type"] == "auto":
                for r, count in places[i].items():
                    if count > 0:
                        data_rows[r][i] = {"value": data_rows[r][i], "format": {"decimals": min(10, count)}}
        return schema


def _number_of(field: str) -> tuple[int | float, int] | None:
    """The number a field is and the decimal places it is written with, or None
    when writing that number would not give the field back: "007", "+5", "1e5",
    " 12", more than the 15 digits or 14 decimal places a file holds."""
    match = _NUMBER.fullmatch(field)
    if match is None:
        return None
    whole, places = match.group(1), match.group(2) or ""
    fraction = places.rstrip("0")
    digits = (whole + fraction).lstrip("0")
    if digits == "" and field.startswith("-"):
        return None  # -0
    if len(digits) > 15 or len(whole) > 15 or len(fraction) > 14:
        return None
    if len(places) > 10 and places != fraction:
        return None  # zeros no format can show
    return (float(field) if places else int(field)), len(places)


def _resolve_content(csv_or_path: str, options: dict[str, Any] | None = None) -> str:
    """Path or content?

    Treated as a PATH only when all three hold: no newline anywhere, under 4096
    characters, and a readable file exists at that name. Anything else is
    content. The three conditions together are what stop a one-line CSV like
    "a,b" from being probed as a filename on every call.
    """
    options = options or {}
    mode = options.get("source")
    if "source" in options and mode not in ("bytes", "path"):
        raise ValueError('source must be "bytes" or "path".')
    if mode == "bytes":
        return csv_or_path
    if re.match(r"^[A-Za-z][A-Za-z0-9+.-]*://", csv_or_path) or "\0" in csv_or_path:
        if mode == "path":
            raise RuntimeError("The source path is not a readable local file.")
        return csv_or_path
    looks_like_path = mode == "path" or ("\n" not in csv_or_path and len(csv_or_path) < 4096)
    if looks_like_path:
        try:
            if os.path.isfile(csv_or_path) and os.access(csv_or_path, os.R_OK):
                with open(csv_or_path, "r", encoding="utf-8", newline="") as handle:
                    return handle.read()
        except OSError as error:  # pragma: no cover - filesystem-dependent
            raise RuntimeError(f"[holy-sheet] failed to read CSV at {csv_or_path}") from error
    if mode == "path":
        raise RuntimeError("The source path is not a readable local file.")
    return csv_or_path


def _parse_rows(content: str, delimiter: str, enclosure: str) -> list[list[str]]:
    reader = csv.reader(
        io.StringIO(content, newline=""), delimiter=delimiter, quotechar=enclosure
    )
    # Blank lines produce an empty row; skip them, as `fgetcsv` returning
    # `[null]` is skipped on the PHP side.
    return [row for row in reader if row and row != [""]]
