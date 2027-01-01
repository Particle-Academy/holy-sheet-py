"""What one formula reads: the cells, ranges and names in its text. Nothing is
evaluated. Mirrors PHP `Ops\\FormulaInputs`.

Anything that cannot be told from the text alone is ``UNKNOWN``: a function that
is not in ``_FUNCTIONS`` (INDIRECT, OFFSET, NOW, RAND, an add-in's), a table or
external reference, `One:Three!A1`, a spilled range, a range that ends in a
function, and text that is not a formula.
"""

from __future__ import annotations

import re
from typing import NamedTuple, Optional

from ..schema.formula_linter import formula_tokens
from ._php_array import ascii_upper, php_trim

#: What it reads cannot be told.
UNKNOWN = 1
#: It also reads which rows are hidden.
HIDDEN = 2
#: It also reads how cells look (CELL).
LOOK = 4
#: Its result depends on the cell it is in.
PLACE = 8
#: Not every reference in it is absolute and names its sheet, so as a defined
#: name it means something else in each cell.
RELATIVE = 16

LAST_ROW = 1048576
LAST_COLUMN = 16384

#: The sheet that `#REF!A1` names, as the tokenizer reads it.
LOST_SHEET = "#ref?"

#: The longest formula a spreadsheet takes.
_MAX_LENGTH = 8192

#: The functions whose result is decided by what is between their brackets, each
#: with the arguments that take a range whole, as bits (argument 0 is bit 0, -1
#: is all of them). A range anywhere else gives the formula the one cell of it in
#: line with the formula.
_FUNCTIONS = {
    "SUM": -1, "AVERAGE": -1, "AVG": -1, "AVERAGEA": -1, "COUNT": -1, "COUNTA": -1, "COUNTBLANK": -1,
    "MIN": -1, "MAX": -1, "MINA": -1, "MAXA": -1, "PRODUCT": -1, "MEDIAN": -1, "MODE": -1, "MODE.SNGL": -1,
    "STDEV": -1, "STDEV.S": -1, "STDEV.P": -1, "STDEVP": -1, "STDEVA": -1, "STDEVPA": -1,
    "VAR": -1, "VAR.S": -1, "VAR.P": -1, "VARP": -1, "VARA": -1, "VARPA": -1,
    "SUMSQ": -1, "SUMPRODUCT": -1, "AND": -1, "OR": -1, "XOR": -1, "GEOMEAN": -1, "HARMEAN": -1,
    "AVEDEV": -1, "DEVSQ": -1, "GCD": -1, "LCM": -1, "CONCAT": -1, "CORREL": -1, "PEARSON": -1,
    "SLOPE": -1, "INTERCEPT": -1, "RSQ": -1, "SUMX2MY2": -1, "SUMX2PY2": -1, "SUMXMY2": -1, "ROWS": -1, "COLUMNS": -1,
    "TEXTJOIN": -4, "NPV": -2, "SUBTOTAL": -2, "AGGREGATE": -4,
    "IRR": 1, "MIRR": 1, "XIRR": 3, "XNPV": 6, "LARGE": 1, "SMALL": 1, "TRIMMEAN": 1,
    "PERCENTILE": 1, "PERCENTILE.INC": 1, "PERCENTILE.EXC": 1, "PERCENTRANK": 1,
    "QUARTILE": 1, "QUARTILE.INC": 1, "QUARTILE.EXC": 1, "RANK": 2, "RANK.EQ": 2, "RANK.AVG": 2,
    "SUMIF": 5, "AVERAGEIF": 5, "COUNTIF": 1,
    "SUMIFS": 0x2AAAAAAB, "AVERAGEIFS": 0x2AAAAAAB, "MAXIFS": 0x2AAAAAAB, "MINIFS": 0x2AAAAAAB, "COUNTIFS": 0x15555555,
    "VLOOKUP": 2, "HLOOKUP": 2, "LOOKUP": 6, "XLOOKUP": 6, "MATCH": 2, "XMATCH": 2, "INDEX": 1,
    "IF": 0, "IFERROR": 0, "IFNA": 0, "IFS": 0, "SWITCH": 0, "CHOOSE": 0, "NOT": 0, "TRUE": 0, "FALSE": 0, "NA": 0,
    "ABS": 0, "SIGN": 0, "SQRT": 0, "EXP": 0, "LN": 0, "LOG": 0, "LOG10": 0, "POWER": 0, "MOD": 0, "INT": 0, "TRUNC": 0,
    "ROUND": 0, "ROUNDUP": 0, "ROUNDDOWN": 0, "MROUND": 0, "CEILING": 0, "CEILING.MATH": 0, "FLOOR": 0, "FLOOR.MATH": 0,
    "EVEN": 0, "ODD": 0, "FACT": 0, "COMBIN": 0, "PERMUT": 0, "QUOTIENT": 0, "PI": 0, "DEGREES": 0, "RADIANS": 0,
    "SIN": 0, "COS": 0, "TAN": 0, "ASIN": 0, "ACOS": 0, "ATAN": 0, "ATAN2": 0, "SINH": 0, "COSH": 0, "TANH": 0,
    "LEN": 0, "LEFT": 0, "RIGHT": 0, "MID": 0, "UPPER": 0, "LOWER": 0, "PROPER": 0, "TRIM": 0, "CLEAN": 0,
    "SUBSTITUTE": 0, "REPLACE": 0, "FIND": 0, "SEARCH": 0, "REPT": 0, "TEXT": 0, "VALUE": 0, "NUMBERVALUE": 0, "EXACT": 0,
    "CHAR": 0, "CODE": 0, "UNICHAR": 0, "UNICODE": 0, "FIXED": 0, "DOLLAR": 0, "T": 0, "N": 0, "CONCATENATE": 0, "HYPERLINK": 0,
    "DATE": 0, "TIME": 0, "DATEVALUE": 0, "TIMEVALUE": 0, "YEAR": 0, "MONTH": 0, "DAY": 0, "HOUR": 0, "MINUTE": 0, "SECOND": 0,
    "WEEKDAY": 0, "WEEKNUM": 0, "ISOWEEKNUM": 0, "EDATE": 0, "EOMONTH": 0, "DAYS": 0, "DAYS360": 0, "DATEDIF": 0, "YEARFRAC": 0,
    "NETWORKDAYS": 4, "WORKDAY": 4, "NETWORKDAYS.INTL": 8, "WORKDAY.INTL": 8,
    "ISBLANK": 0, "ISNUMBER": 0, "ISTEXT": 0, "ISNONTEXT": 0, "ISLOGICAL": 0, "ISERROR": 0, "ISERR": 0, "ISNA": 0,
    "ISEVEN": 0, "ISODD": 0, "ERROR.TYPE": 0, "TYPE": 0, "ROW": 0, "COLUMN": 0,
    "PMT": 0, "IPMT": 0, "PPMT": 0, "PV": 0, "FV": 0, "RATE": 0, "NPER": 0, "SLN": 0, "SYD": 0, "DB": 0, "DDB": 0,
    "EFFECT": 0, "NOMINAL": 0,
}

_PREFIX = re.compile(r"(?:_XLFN\.)?(?:_XLWS\.)?")
_LOOKS = re.compile(r"CELL[ ]*[(]", re.IGNORECASE | re.ASCII)
_EXPONENT = re.compile(r"[Ee][0-9]*")
_END = re.compile(r"(\$?)([A-Za-z]{0,3})(\$?)([0-9]{0,7})")
_UNQUOTED = re.compile("\"[^\"]*\"|'[^']*'|([A-Za-z0-9_.\u0080-\U0010ffff]+)!")

#: A sheet name (lower case; None for the formula's own sheet), then first
#: column, first row, last column, last row, all from 1.
Range = tuple[Optional[str], int, int, int, int]

#: Column and row from 1, None for the one that is not there (`A` in A:C, `2` in
#: 2:5), and whether it is absolute.
_End = tuple[Optional[int], Optional[int], bool]


class Inputs(NamedTuple):
    flags: int
    ranges: list[Range]
    #: Names it uses, in lower case.
    names: list[str]


def formula_inputs(formula: str) -> Inputs:
    formula = formula.lstrip("=")
    look = LOOK if reads_looks(formula) else 0
    # Empty is what a follower of a shared formula reads as.
    tokens = None
    if php_trim(formula) != "" and len(formula) <= _MAX_LENGTH:
        tokens = formula_tokens(_quote_names(formula))
    reader = _Reader(tokens or [])
    if tokens is not None and reader.scan():
        return Inputs(reader.flags | look, reader.ranges, reader.names)
    return Inputs(reader.flags | look | UNKNOWN, [], [])


def reads_looks(formula: str) -> bool:
    """Whether it reads how cells look, which CELL does."""
    return _LOOKS.search(formula) is not None


def _quote_names(formula: str) -> str:
    """`Übersicht!A1` as `'Übersicht'!A1`: the tokenizer takes letters outside
    ASCII in quotes only."""
    if formula.isascii():
        return formula
    return _UNQUOTED.sub(lambda m: m.group() if m.group(1) is None else f"'{m.group(1)}'!", formula)


class _Open:
    """A bracket around a token."""

    __slots__ = ("name", "mask", "arg", "shapes")

    def __init__(self, name: str | None, mask: int) -> None:
        self.name = name
        self.mask = mask
        self.arg = 0
        self.shapes: dict[int, tuple[int, int]] = {}


class _Reader:
    def __init__(self, tokens: list[tuple[str, str]]) -> None:
        self.flags = 0
        self.ranges: list[Range] = []
        self.names: list[str] = []
        self._tokens = tokens
        #: Columns and rows; None for a name, whose size is not known.
        self._shape: tuple[int, int] | None = None

    def scan(self) -> bool:
        """False when what the formula reads cannot be told."""
        tokens = self._tokens
        open_: list[_Open] = []
        i = 0

        while i < len(tokens):
            kind, value = tokens[i]

            if kind == "OP":
                if value in (":", "!"):
                    return False
                if value == "(":
                    open_.append(_Open(None, 0))
                elif value == ",":
                    if not open_:
                        return False
                    open_[-1].arg += 1
                elif value == ")":
                    if not open_:
                        return False
                    call = open_.pop()
                    # The cells these add up are as many as the cells they test,
                    # however many the third argument names.
                    if call.name in ("SUMIF", "AVERAGEIF") and call.arg > 1:
                        tested = call.shapes.get(0)
                        if tested is None or tested != call.shapes.get(2):
                            return False
                i += 1
                continue

            if kind == "STRING":
                i += 1
                continue

            if kind == "IDENT" and self._is_op(i + 1, "("):
                upper = ascii_upper(value)
                name = upper[_PREFIX.match(upper).end() :]  # type: ignore[union-attr]
                mask = _FUNCTIONS.get(name)
                if mask is None:
                    return False
                if name in ("ROW", "COLUMN"):
                    self.flags |= PLACE
                elif name in ("SUBTOTAL", "AGGREGATE"):
                    self.flags |= HIDDEN
                open_.append(_Open(name, mask))
                i += 2
                continue

            if kind == "NUMBER" and not self._is_op(i + 1, ":"):
                # 1E-3 is read as 1, E, -, 3.
                exponent = i + 1 < len(tokens) and tokens[i + 1][0] == "IDENT" and _EXPONENT.fullmatch(tokens[i + 1][1])
                i += 2 if exponent else 1
                continue

            end = self._operand(i)
            if end is None:
                return False
            shape = self._shape
            top = open_[-1] if open_ else None
            alone = (self._is_op(i - 1, "(") or self._is_op(i - 1, ",")) and (
                self._is_op(end, ")") or self._is_op(end, ",")
            )

            if shape != (1, 1):
                whole = (
                    alone
                    and top is not None
                    and top.name is not None
                    and (top.mask >> top.arg & 1 == 1 if top.arg < 30 else top.mask < 0)
                )
                if not whole:
                    self.flags |= PLACE
            if alone and top is not None and shape is not None:
                top.shapes[top.arg] = shape
            i = end

        return not open_

    def _operand(self, i: int) -> int | None:
        """One reference, name or logical value starting at token `i`. Returns
        the position after it, None for one that cannot be read, and leaves its
        shape in `_shape`."""
        self._shape = (1, 1)
        sheet: str | None = None
        if self._is_op(i + 1, "!"):
            sheet = self._sheet_name(i)
            if sheet is None:
                return None
            i += 2

        first = self._end(i)

        if self._is_op(i + 1, ":"):
            i += 2
            if self._is_op(i + 1, "!"):
                # Two!A1:Two!B2
                if sheet is None or self._sheet_name(i) != sheet:
                    return None
                i += 2
            second = self._end(i)
            if (
                first is None
                or second is None
                or (first[0] is None) != (second[0] is None)
                or (first[1] is None) != (second[1] is None)
            ):
                return None
            self._range(sheet, first, second)
            return i + 1

        if first is not None and first[0] is not None and first[1] is not None:
            self._range(sheet, first, first)
            return i + 1

        if sheet is not None or i >= len(self._tokens) or self._tokens[i][0] != "IDENT":
            return None
        name = self._tokens[i][1].lower()
        if name not in ("true", "false"):
            self.names.append(name)
            self._shape = None
        return i + 1

    def _range(self, sheet: str | None, a: _End, b: _End) -> None:
        c1, c2 = (1, LAST_COLUMN) if a[0] is None or b[0] is None else (min(a[0], b[0]), max(a[0], b[0]))
        r1, r2 = (1, LAST_ROW) if a[1] is None or b[1] is None else (min(a[1], b[1]), max(a[1], b[1]))
        self.ranges.append((sheet, c1, r1, c2, r2))
        self._shape = (c2 - c1 + 1, r2 - r1 + 1)
        if sheet is None or not a[2] or not b[2]:
            self.flags |= RELATIVE

    def _end(self, i: int) -> _End | None:
        if i >= len(self._tokens) or self._tokens[i][0] not in ("IDENT", "NUMBER"):
            return None
        match = _END.fullmatch(self._tokens[i][1])
        if match is None:
            return None
        d1, letters, d2, digits = match.groups()
        # `$5` puts its one $ in the first group, `A$` has one too many.
        if (digits == "" or d2 != "") if letters == "" else (digits == "" and d2 != ""):
            return None
        column: int | None = None
        row: int | None = None
        if letters != "":
            column = 0
            for letter in letters.upper():
                column = column * 26 + ord(letter) - 64
            if column > LAST_COLUMN:
                return None
        if digits != "":
            row = int(digits)
            if row < 1 or row > LAST_ROW:
                return None
        return column, row, d1 != "" and (letters == "" or digits == "" or d2 != "")

    def _sheet_name(self, i: int) -> str | None:
        """The sheet named by token `i`, in lower case. None for another file's, or several."""
        if i >= len(self._tokens) or self._tokens[i][0] not in ("SHEET", "IDENT"):
            return None
        name = self._tokens[i][1]
        if name.startswith("'"):
            name = name[1:-1].replace("''", "'")
        return None if "[" in name or ":" in name else name.lower()

    def _is_op(self, i: int, value: str) -> bool:
        return 0 <= i < len(self._tokens) and self._tokens[i] == ("OP", value)
