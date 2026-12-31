"""How big a spreadsheet a read will expand, beyond the archive's byte limits.

A port of PHP `Reader\\ReadLimits`. The archive guard bounds the bytes of each
part; these bound what those bytes turn into, which is where a read spends its
memory: a 64 MiB part can hold millions of `<c>` elements, and one ODS cell can
repeat across a whole sheet.

- ``maxRows``, ``maxColumns``: per sheet, the highest row and column it uses (a
  cell, or a `<row>` / `<col>` element). Default: Excel's own sheet limits.
- ``maxCells``: the whole workbook, counted sheet by sheet.
- ``maxSharedStrings``: entries in xl/sharedStrings.xml.
- ``maxDataValidations``: the whole workbook, every range a data validation covers.
- ``maxRepeatedCells``: the whole workbook, the cells a file repeats instead of
  storing: ODS repeat counts, and a sheet part a second `<sheet>` names too.
- ``maxRepeatedTextBytes``: the whole workbook, the bytes (UTF-8) of text cells
  share or repeat, once for every cell that has it: shared strings, the text of
  repeated ODS cells, and the spaces an ODS `text:s` stands for.
- ``maxMergedRegions``: the whole workbook, a repeated ODS span once for each repeat.
- ``maxColumnDefinitions``: per sheet, its `<col>` elements.
- ``maxSheets``: the sheets the read is asked for.
- ``maxStyles``: the whole workbook, every entry of its style lists: in
  xl/styles.xml the cell formats, cell style formats, named styles, fonts, fills,
  borders, number formats and differential formats, added up; in an ODS file the
  common and automatic styles of styles.xml and content.xml.
- ``maxElements``: per part, its XML elements, used or not: each becomes a node.
- ``maxAttributes``: per XML element.
- ``maxNamespaceLookups``: the whole file, the namespace declarations in scope
  added up over its XML elements and attributes (`archive.tag_limit`). A part
  read again counts again.

Each check runs before the thing it bounds is built. Configured like the
archive limits: positive ints keyed by name; an unknown key or anything else
(a bool included -- `bool` is an `int` here) is ``ArchiveRefused("read_limits")``.
"""

from __future__ import annotations

import re
from typing import Any

from ..archive.source_archive import DEFAULT_LIMITS as DEFAULT_ARCHIVE_LIMITS
from ..archive.source_archive import resolve_limits
from ..archive.tag_limit import check as check_tags
from ..exceptions import ArchiveRefused, ReadLimitExceeded
from ..workbook.cell_address import CellAddress
from .ods.ns import php_trim
from .xml import attr_local, count_xml, stream_xml

#: Mirrors PHP `ReadLimits::DEFAULTS`, where the reason for each is. Five of them
#: grow with an archive limit the app raised: see `ReadLimits.from_options`.
DEFAULT_READ_LIMITS: dict[str, int] = {
    "maxRows": 1048576,
    "maxColumns": 16384,
    "maxCells": 5368709,
    "maxSharedStrings": 20000000,
    "maxDataValidations": 100000,
    "maxRepeatedCells": 250000,
    "maxRepeatedTextBytes": 268435456,
    "maxMergedRegions": 100000,
    "maxColumnDefinitions": 16384,
    "maxSheets": 10000,
    "maxStyles": 50000,
    "maxElements": 8388608,
    "maxAttributes": 256,
    "maxNamespaceLookups": 268435456,
}

#: The most ``maxCells`` grows to by itself. An app can still set more.
MOST_CELLS = 20000000

#: The lists whose entries are styles, directly under the root of a part: .xlsx, then .ods.
_STYLE_LISTS = frozenset({
    "cellXfs", "cellStyleXfs", "cellStyles", "fonts", "fills", "borders", "numFmts", "dxfs",
    "styles", "automatic-styles",
})

#: What a part used again counts for at least, so that tiny ones are bounded too.
_LEAST_REUSED_BYTES = 4096

_CANONICAL = re.compile(r"([A-Z]{1,7})([0-9]{1,15})", re.ASCII)
_DIGITS = re.compile(r"[0-9]+", re.ASCII)
_ASCII_UPPER = str.maketrans("abcdefghijklmnopqrstuvwxyz", "ABCDEFGHIJKLMNOPQRSTUVWXYZ")


class _SheetCount:
    """One worksheet's running count while it streams."""

    def __init__(self) -> None:
        self.rows = 0
        self.columns = 0
        self.cells = 0
        self.definitions = 0
        self.merges = 0
        self.seen_cols = False
        self.seen_sheet_data = False
        self.seen_merges = False
        self.inside: str | None = None  # "cols" | "sheetData" | "mergeCells" | None: the depth-1 element we are in
        self.in_row = False


class ReadLimits:
    """One instance per read; it carries the running cell count."""

    def __init__(self, limits: dict[str, int], archive: dict[str, int] | None = None) -> None:
        self._limits = limits
        #: The archive limits, resolved over their defaults.
        self.archive: dict[str, int] = archive if archive is not None else dict(DEFAULT_ARCHIVE_LIMITS)
        self._cells = 0
        self._validations = 0
        self._repeated_cells = 0
        self._text_bytes = 0
        self._merges = 0
        #: The styles of each part counted so far, by name.
        self._styles: dict[str, int] = {}
        self._reused_bytes = 0
        self._namespace_lookups = 0
        #: The namespace lookups of each part read so far, by name.
        self._parts_read: dict[str, int] = {}
        self._letters: dict[str, int] = {}

    @classmethod
    def from_options(cls, limits: Any = None) -> "ReadLimits":
        """Any of the limits, by name (since 0.13.0 the archive limits too).
        A read limit that is not a positive int, or a name that is no limit, is
        ``ArchiveRefused("read_limits")``; a bad archive limit is
        ``ArchiveRefused("archive_limits")``. The message names the setting.
        Every key is checked before anything is opened. Mirrors PHP
        `ReadLimits::from`.

        A limit that is not given has its default, and five defaults are at
        least a share of an archive limit: ``maxCells`` one for 50 bytes of
        ``maxExpandedBytes`` (to 20,000,000), ``maxRepeatedTextBytes`` all of it,
        ``maxElements`` one for 8 bytes of ``maxPartBytes``,
        ``maxNamespaceLookups`` 4 for each byte of ``maxPartBytes`` or 1 for each
        of ``maxExpandedBytes``, whichever is more. No ordinary file is that dense, so these stop a crafted one without asking an app that raised
        the byte limits for more. ``maxColumnDefinitions`` is at least
        ``maxColumns``."""
        limits = {} if limits is None else limits
        if not isinstance(limits, dict):
            raise ArchiveRefused("read_limits")
        read: dict[str, int] = {}
        archive: dict[str, Any] = {}
        for key, value in limits.items():
            if key in DEFAULT_ARCHIVE_LIMITS:
                archive[key] = value
                continue
            known = key in DEFAULT_READ_LIMITS
            if not known or isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ArchiveRefused.bad_setting("read_limits", key, known)
            read[key] = value
        sizes = resolve_limits(archive)
        resolved = {**DEFAULT_READ_LIMITS, **read}
        least = {
            "maxCells": min(MOST_CELLS, sizes["maxExpandedBytes"] // 50),
            "maxRepeatedTextBytes": sizes["maxExpandedBytes"],
            "maxElements": sizes["maxPartBytes"] // 8,
            "maxColumnDefinitions": resolved["maxColumns"],
            "maxNamespaceLookups": max(4 * sizes["maxPartBytes"], sizes["maxExpandedBytes"]),
        }
        for key, value in least.items():
            if key not in read:
                resolved[key] = max(resolved[key], value)
        return cls(resolved, sizes)

    def max(self, limit: str) -> int:
        return self._limits[limit] if limit in self._limits else self.archive[limit]

    def shared_strings(self, count: int) -> None:
        _check("maxSharedStrings", self._limits["maxSharedStrings"], count)

    def data_validations(self, ranges: int) -> None:
        """The ranges one more data validation covers, before a rule is built for each."""
        self._validations += ranges
        _check("maxDataValidations", self._limits["maxDataValidations"], self._validations)

    def sheets(self, count: int) -> None:
        """The sheets a read is about to build."""
        _check("maxSheets", self._limits["maxSheets"], count)

    def styles_part(self, name: str, xml: bytes | str | None) -> None:
        """Count the styles of a part BEFORE it is parsed, and add them to those
        of the workbook's other parts. A part is counted once, however many times
        it is parsed. Every entry of every list counts, whether the read uses it
        or not. Mirrors PHP `ReadLimits::stylesPart`."""
        if xml is None or name in self._styles:
            return
        count = 0
        in_list = False

        def visit(depth: int, element: str, attrib: dict[str, str]) -> None:
            nonlocal count, in_list
            if depth == 1:
                in_list = element in _STYLE_LISTS
            elif depth == 2 and in_list:
                count += 1

        stream_xml(xml, 2, visit)
        self._styles[name] = count
        _check("maxStyles", self._limits["maxStyles"], sum(self._styles.values()))

    def merged_regions(self, count: int) -> None:
        """Merged regions about to be built."""
        self._merges += count
        _check("maxMergedRegions", self._limits["maxMergedRegions"], self._merges)

    def repeated_cells(self, count: int) -> None:
        """Cells about to be built that the file does not store one by one; `sheet()` counts them too."""
        self._repeated_cells += count
        _check("maxRepeatedCells", self._limits["maxRepeatedCells"], self._repeated_cells)

    def repeated_text(self, count: int) -> None:
        """Bytes of text (UTF-8) one more use of a shared or repeated text comes to, before it is made."""
        self._text_bytes += count
        _check("maxRepeatedTextBytes", self._limits["maxRepeatedTextBytes"], self._text_bytes)

    def part(self, name: str, data: bytes) -> bool:
        """One part of the package, BEFORE it is parsed. Refuses more elements,
        or more attributes on one element, than the limits allow: every element
        of a part becomes a node, used or not. A part read a second time (many
        sheets may name one part) costs its bytes again, and those count against
        ``maxExpandedBytes`` as the first reading's did, and its namespace lookups
        count again. True when it was read before. Mirrors PHP `ReadLimits::part`."""
        if name in self._parts_read:
            self._reused_bytes += max(len(data), _LEAST_REUSED_BYTES)
            if self._reused_bytes > self.archive["maxExpandedBytes"]:
                raise ArchiveRefused("archive_limit", "maxExpandedBytes", self.archive["maxExpandedBytes"], self._reused_bytes)
            self._namespace_lookups += self._parts_read[name]
            _check("maxNamespaceLookups", self._limits["maxNamespaceLookups"], self._namespace_lookups)
            return True
        before = self._namespace_lookups
        self.elements(data)
        self._parts_read[name] = self._namespace_lookups - before
        return False

    def elements(self, data: bytes) -> None:
        """The elements of one part, the attributes of each and the namespace
        lookups of the file with it, against the limits, before it is parsed."""
        self._namespace_lookups = check_tags(
            data, self._limits["maxAttributes"], self._limits["maxNamespaceLookups"], self._namespace_lookups
        )
        count_xml(data, self._limits["maxElements"], lambda count: _check("maxElements", self._limits["maxElements"], count))

    def sheet(self, rows: int, columns: int, cells: int) -> None:
        """One sheet's extent and cell count, checked in order: rows, columns, cells."""
        _check("maxRows", self._limits["maxRows"], rows)
        _check("maxColumns", self._limits["maxColumns"], columns)
        self._cells += cells
        _check("maxCells", self._limits["maxCells"], self._cells)

    def worksheet_part(self, xml: bytes | str | None, again: bool = False) -> None:
        """Count a worksheet part BEFORE it is parsed: the highest row a
        `<row r>` or a cell uses, the highest column a cell or a `<col max>`
        uses, and every `<c>`. Streams the part (`stream_xml`), building no
        tree: until 0.13.0 this walked the parsed tree, so a limit refused a
        10,000,000-cell sheet only after the whole tree existed. Matches what the
        parse reads: the root's first `cols` and `sheetData`, their `col` / `row`
        children and a row's `c` children, by local name. The cell count refuses
        the moment the workbook passes ``maxCells`` (the message says "at
        least"); a malformed part is counted up to the error. Mirrors PHP
        `ReadLimits::worksheetPart`."""
        count = _SheetCount()
        max_cells = self._limits["maxCells"]

        def visit(depth: int, name: str, attrib: dict[str, str]) -> None:
            if depth == 1:
                count.inside = None
                if name == "cols" and not count.seen_cols:
                    count.inside, count.seen_cols = "cols", True
                elif name == "sheetData" and not count.seen_sheet_data:
                    count.inside, count.seen_sheet_data = "sheetData", True
                elif name == "mergeCells" and not count.seen_merges:
                    count.inside, count.seen_merges = "mergeCells", True
                return
            if depth == 2:
                count.in_row = False
                if count.inside == "cols" and name == "col":
                    count.definitions += 1
                    count.columns = max(count.columns, _number(attr_local(attrib, "max")))
                elif count.inside == "sheetData" and name == "row":
                    count.rows = max(count.rows, _number(attr_local(attrib, "r")))
                    count.in_row = True
                elif count.inside == "mergeCells" and name == "mergeCell":
                    count.merges += 1
                return
            if depth != 3 or not count.in_row or name != "c":
                return
            count.cells += 1
            if count.cells + self._cells > max_cells:
                raise ReadLimitExceeded("maxCells", max_cells, count.cells + self._cells)
            count.columns, count.rows = self._cell_extent(attr_local(attrib, "r") or "", count.columns, count.rows)

        stream_xml(xml, 3, visit)
        self.sheet(count.rows, count.columns, count.cells)
        if again:
            self.repeated_cells(count.cells)
        _check("maxColumnDefinitions", self._limits["maxColumnDefinitions"], count.definitions)
        self.merged_regions(count.merges)

    def shared_strings_part(self, xml: bytes | str | None) -> None:
        """Count a shared-strings part's `si` entries BEFORE it is parsed.
        Mirrors PHP `ReadLimits::sharedStringsPart`."""
        count = 0

        def visit(depth: int, name: str, attrib: dict[str, str]) -> None:
            nonlocal count
            if depth == 1 and name == "si":
                count += 1

        stream_xml(xml, 1, visit)
        self.shared_strings(count)

    def _cell_extent(self, ref: str, columns: int, rows: int) -> tuple[int, int]:
        """The extent one cell address adds: (columns, rows) after it."""
        m = _CANONICAL.fullmatch(ref)
        if m is not None:
            # The canonical form every writer emits; address() gives the same answer.
            letters = m.group(1)
            col_index = self._letters.get(letters)
            if col_index is None:
                col_index = CellAddress.index(letters)
                if len(self._letters) < 20000:
                    self._letters[letters] = col_index
            return max(columns, col_index + 1), max(rows, int(m.group(2)))
        at = address(ref)
        return (columns, rows) if at is None else (max(columns, at[0] + 1), max(rows, at[1]))


def text_bytes(*texts: Any) -> int:
    """The bytes of text in one cell, as `ReadLimits.repeated_text` counts them."""
    return sum(len(text.encode("utf-8", "surrogatepass")) for text in texts if isinstance(text, str))


def address(value: str) -> tuple[int, int] | None:
    """(column index, row) of an A1 address, or None. Mirrors PHP
    `ReadLimits::address`: trim()'s set, ASCII upper-casing only, at most seven
    letters and fifteen digits."""
    m = _CANONICAL.fullmatch(php_trim(value).translate(_ASCII_UPPER))
    return (CellAddress.index(m.group(1)), int(m.group(2))) if m is not None else None


def _number(value: str | None) -> int:
    """A row or column number from an attribute; mirrors PHP `ReadLimits::number`."""
    text = php_trim(value or "")
    if _DIGITS.fullmatch(text) is None:
        return 0
    return 10**15 if len(text.lstrip("0")) > 15 else int(text)


def _check(limit: str, maximum: int, actual: int) -> None:
    if actual > maximum:
        raise ReadLimitExceeded(limit, maximum, actual)
