"""Every place in a schema that names a sheet: formulas, chart ranges, the source
of a dropdown, defined names and `activeSheet`.

A sheet is known by its name alone, so a rename that leaves these behind makes
each of them read nothing, and later read whichever sheet gets the old name
next. Mirrors PHP `Ops\\SheetReferences`.

Only these fields change. A text, a title or a comment that mentions the sheet
stays as it is, and so does text inside a formula's quotes.

Nothing is mutated; what does not change is shared with the input.
"""

from __future__ import annotations

import re
from typing import Any, Callable

from ._php_array import get, is_array, php_trim, writable

#: A name a formula can hold without quotes. ASCII, as the formula linter reads it.
_PLAIN = re.compile(r"[A-Za-z_][A-Za-z0-9_.]*")

#: A plain name that is also a cell (`Q1`, `R1C1`) or a value, so it needs quotes.
_AMBIGUOUS = re.compile(r"[a-z]{1,3}[0-9]+|r[0-9]*(?:c[0-9]*)?|c[0-9]*|true|false", re.IGNORECASE | re.ASCII)

#: One run of an unquoted sheet name, `One:Three` included.
_NAME_RUN = re.compile("[A-Za-z0-9_.:\u0080-\U0010ffff]+")

#: An address and the ":" of a range, so `Two!A1:Two!B2` names Two twice.
_ADDRESS = re.compile(r"[A-Za-z0-9$]*:?")


def retarget(schema: dict[Any, Any], at: int, to: str | None) -> dict[Any, Any]:
    """The schema with every reference to the sheet at ``at`` naming ``to``
    instead, or saying ``#REF!`` for None. The sheet itself is not renamed or
    removed here. ``schema["sheets"]`` is a list."""
    sheets: list[Any] = schema["sheets"]
    exact = get(sheets[at], "name")
    if not isinstance(exact, str) or exact in ("", to) or to == "":
        return schema

    refs = _References(exact.lower(), to)

    # Of two sheets with one name, a formula reads the first.
    for sheet in sheets[:at]:
        name = get(sheet, "name")
        if isinstance(name, str) and refs.names(name):
            return schema

    out = dict(schema)
    out["sheets"] = [refs.sheet(sheet) if is_array(sheet) else sheet for sheet in sheets]

    defined_names = get(schema, "definedNames")
    if is_array(defined_names):
        out["definedNames"] = _mapped(defined_names, refs.defined_name)

    active = get(schema, "activeSheet")
    name = get(active, "name") if is_array(active) else active
    if isinstance(name, str) and name == exact:
        if to is None:
            del out["activeSheet"]
        else:
            out["activeSheet"] = _changed(active, "name", to) if is_array(active) else to

    return out


def _mapped(value: Any, change: Callable[[Any], Any]) -> Any:
    """A list or a dict with every item replaced."""
    if isinstance(value, dict):
        return {key: change(item) for key, item in value.items()}
    return [change(item) for item in value]


def _changed(holder: Any, key: str, value: Any) -> Any:
    out = writable(holder)
    out[key] = value
    return out


class _References:
    def __init__(self, source: str, to: str | None) -> None:
        self._from = source
        self._to = to

    def names(self, name: str) -> bool:
        return name.lower() == self._from

    def defined_name(self, name: Any) -> Any:
        ref = get(name, "ref")
        return _changed(name, "ref", self._formula(ref)) if isinstance(ref, str) else name

    def sheet(self, sheet: Any) -> Any:
        out = self._within(sheet, "cells", self._cell)
        out = self._within(out, "rows", lambda row: _mapped(row, self._cell) if is_array(row) else row)
        out = self._within(out, "columns", self._column)
        out = self._within(out, "dataValidations", lambda rule: self._range_at(rule, "source"))
        return self._within(out, "charts", self._chart)

    @staticmethod
    def _within(holder: Any, key: str, change: Callable[[Any], Any]) -> Any:
        value = get(holder, key)
        return _changed(holder, key, _mapped(value, change)) if is_array(value) else holder

    def _column(self, column: Any) -> Any:
        validation = get(column, "validation")
        return _changed(column, "validation", self._range_at(validation, "source")) if is_array(validation) else column

    def _chart(self, chart: Any) -> Any:
        if not is_array(chart):
            return chart
        return self._within(self._range_at(chart, "categories"), "series", lambda s: self._range_at(s, "values"))

    def _cell(self, cell: Any) -> Any:
        """A cell as `cells` and `rows` hold one: a bare "=..." is a formula,
        `{"value": "=..."}` is text."""
        if isinstance(cell, str):
            return self._formula(cell) if cell.startswith("=") else cell
        before = get(cell, "formula")
        if not isinstance(before, str):
            return cell
        formula = self._formula(before)
        if formula == before:
            return cell
        out = _changed(cell, "formula", formula)
        # A rename leaves the result as it was. Without the sheet there is none.
        if self._to is None:
            out.pop("computedValue", None)
        return out

    def _range_at(self, holder: Any, key: str) -> Any:
        value = get(holder, key)
        return _changed(holder, key, self._range(value)) if isinstance(value, str) else holder

    def _range(self, text: str) -> str:
        """One range, read as `ChartRange` does: the sheet is all before the last "!"."""
        bang = text.rfind("!")
        if bang < 0:
            return text
        name = php_trim(text[:bang])
        quoted = len(name) >= 2 and name[0] == "'" and name[-1] == "'"
        if quoted:
            name = name[1:-1].replace("''", "'")
        return self._prefix(self._to, quoted) + text[bang + 1 :] if self.names(name) else text

    def _formula(self, text: str) -> str:
        """One formula, in a single pass. A quote that never closes ends the
        pass: what follows it is not a formula."""
        if "!" not in text:
            return text

        out: list[str] = []
        done = 0
        i = 0
        length = len(text)

        while i < length:
            char = text[i]

            if char == '"':
                # A doubled quote inside the text closes it and opens it again.
                end = text.find('"', i + 1)
                if end < 0:
                    break
                i = end + 1
                continue

            if char == "#" and text[i : i + 5].upper() == "#REF!":
                i = _after_address(text, i + 5)
                continue

            start = i
            quoted = char == "'"
            if quoted:
                closed = _closing_quote(text, i + 1)
                if closed is None:
                    break
                i = closed
                name = text[start + 1 : i - 1].replace("''", "'")
            else:
                run = _NAME_RUN.match(text, i)
                if run is None:
                    i += 1
                    continue
                i = run.end()
                name = run.group()

            if i >= length or text[i] != "!":
                continue
            i += 1

            # `[Book.xlsx]Two!A1` is a sheet of another file.
            if start == 0 or text[start - 1] != "]":
                prefix = self._replacement(name, quoted)
                if prefix is not None:
                    out += (text[done:start], prefix)
                    done = i
            i = _after_address(text, i)

        return "".join(out) + text[done:]

    def _replacement(self, name: str, quoted: bool) -> str | None:
        """What stands in place of one sheet name and its "!"; None when it
        names another sheet."""
        if self.names(name):
            return self._prefix(self._to, quoted)
        # `One:Three!A1`, the same cell on several sheets.
        ends = name.split(":")
        if len(ends) != 2 or not any(self.names(end) for end in ends):
            return None
        to = self._to
        return self._prefix(None if to is None else ":".join(to if self.names(end) else end for end in ends), quoted)

    @staticmethod
    def _prefix(name: str | None, quoted: bool) -> str:
        if name is None:
            return "#REF!"
        if not quoted:
            quoted = any(_PLAIN.fullmatch(p) is None or _AMBIGUOUS.fullmatch(p) is not None for p in name.split(":"))
        return "'" + name.replace("'", "''") + "'!" if quoted else name + "!"


def _after_address(text: str, i: int) -> int:
    match = _ADDRESS.match(text, i)
    return i if match is None else match.end()


def _closing_quote(text: str, i: int) -> int | None:
    """The position after the quote that closes a sheet name; '' inside the
    name is one quote."""
    while (i := text.find("'", i)) >= 0:
        if text[i + 1 : i + 2] != "'":
            return i + 1
        i += 2
    return None
