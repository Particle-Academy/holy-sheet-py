"""How big a spreadsheet a read will expand, beyond the archive's byte limits.

A port of PHP `Reader\\ReadLimits`. The archive guard bounds the bytes of each
part; these bound what those bytes turn into, which is where a read spends its
memory: a 64 MiB part can hold millions of `<c>` elements, and one ODS cell can
repeat across a whole sheet.

- ``maxRows``, ``maxColumns``: per sheet, the highest row and column it uses (a
  cell, or a `<row>` / `<col>` element). Default: Excel's own sheet limits.
- ``maxCells``: the whole workbook: data cells and materialized XLSX column
  widths and hidden-column indexes, counted before each list is built.
- ``maxSharedStrings``: entries in xl/sharedStrings.xml.
- ``maxDataValidations``: the whole workbook, every range a data validation covers.
- ``maxRepeatedCells``: the whole workbook, the cells a file repeats instead of
  storing: ODS repeat counts, and a sheet part a second `<sheet>` names too.
  ODS hidden repeats cost n-1 after clamping. Reused XLSX parts also charge
  retained hidden-row and row-height copies; stored first uses are free.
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
- ``maxStructureElements``: the whole workbook, its XML elements that are not
  cells, strings or styles, which the limits above count (`structure_count` says
  what is one of those): defined names, relationships, comments, hyperlinks, data
  validations, conditional formats, drawings, charts, rows without a cell, elements
  nobody knows. A part used again counts again.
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
from collections.abc import Callable, Iterable
from typing import Any

from ..archive.source_archive import DEFAULT_LIMITS as DEFAULT_ARCHIVE_LIMITS
from ..archive.source_archive import resolve_limits
from ..archive.tag_limit import check as check_tags
from ..archive.ods_budget import OdsBudget
from ..exceptions import ArchiveRefused, ReadLimitExceeded
from ..workbook.cell_address import CellAddress
from .ods.ns import php_trim
from .structure_count import StructureCount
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
    "maxStructureElements": 500000,
    "maxElements": 8388608,
    "maxOdsElements": 2500000,
    "maxOdsAttributes": 4000000,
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


#: What most cells hold, which is stepped over without a call (`stream_xml`).
_PLAIN = frozenset({"v", "f"})


class _SheetCount:
    """What one worksheet part holds, counted while it streams. Mirrors PHP `WorksheetCount`."""

    def __init__(self, structure: StructureCount, before: int, max_cells: int) -> None:
        """`before`: the cells of the sheets before it."""
        self.structure = structure
        self._before = before
        self._max_cells = max_cells
        self.rows = 0
        self.columns = 0
        self.cells = 0
        self.definitions = 0
        self.merges = 0
        #: The depth-1 elements met already: only the first of each is read.
        self._seen: set[str] = set()
        self._inside: str | None = None  # "cols" | "sheetData" | "mergeCells" | None: the depth-1 element we are in
        self._in_row = False
        #: In a cell, or just after one in the same row: `structure` knows the place.
        self._in_cell = False
        #: Whether `structure` knows what this cell holds so far.
        self._told = False
        self._letters: dict[str, int] = {}

    def element(self, depth: int, name: str, attrib: dict[str, str], met: set[str] | None = None) -> bool:
        """One element, in document order. True for a cell, whose plain children need no call."""
        if depth == 3 and self._in_cell and name == "c":
            # Most of a sheet is cells after a cell.
            self._told = False
            self._cell(attrib)
            return True
        if depth > 3:
            if self._in_cell and not self._told:
                self.structure.cell(3, met or set())
                self._told = True
            self.structure.element(depth, name)
            return False
        self.structure.element(depth, name)
        self._told = self._in_cell = False
        if depth == 1:
            self._inside = None
            if name in ("cols", "sheetData", "mergeCells") and name not in self._seen:
                self._inside = name
                self._seen.add(name)
        elif depth == 2:
            self._in_row = False
            if self._inside == "cols" and name == "col":
                self.definitions += 1
                self.columns = max(self.columns, _number(attr_local(attrib, "max")))
            elif self._inside == "sheetData" and name == "row":
                self.rows = max(self.rows, _number(attr_local(attrib, "r")))
                self._in_row = True
            elif self._inside == "mergeCells" and name == "mergeCell":
                self.merges += 1
        elif depth == 3 and self._in_row and name == "c":
            self._in_cell = True
            self._cell(attrib)
            return True
        return False

    def _cell(self, attrib: dict[str, str]) -> None:
        self.cells += 1
        if self.cells + self._before > self._max_cells:
            raise ReadLimitExceeded("maxCells", self._max_cells, self.cells + self._before)
        ref = attr_local(attrib, "r") or ""
        # The canonical form every writer emits, of a column met before; address() gives the same answer.
        letters = ref.rstrip("0123456789")
        column = self._letters.get(letters)
        if column is None or not 1 <= len(ref) - len(letters) <= 15:
            at = address(ref)
            if at is None:
                return
            column, row = at
            if len(self._letters) < 20000 and _CANONICAL.fullmatch(ref) is not None:
                self._letters[letters] = column
        else:
            row = int(ref[len(letters):])
        if column >= self.columns:
            self.columns = column + 1
        if row > self.rows:
            self.rows = row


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
        self._structure = 0
        #: The elements of each part that holds only structure, by name.
        self._structure_of: dict[str, int] = {}
        self._reused_bytes = 0
        self._namespace_lookups = 0
        #: The namespace lookups of each part read so far, by name.
        self._parts_read: dict[str, int] = {}
        self._ods: OdsBudget | None = None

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

    def for_ods(self) -> ReadLimits:
        """Enable the ODS-only budget before template classification."""
        if self._ods is None:
            self._ods = OdsBudget(self._limits)
        return self

    def ods_part(self, name: str, xml: bytes | None) -> None:
        if self._ods is not None and xml is not None:
            self._ods.check(xml, name)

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

    def styles_part(self, name: str, xml: bytes | str | None, root: str = "ods") -> None:
        """Count the styles of a part BEFORE it is parsed, and add them to those
        of the workbook's other parts, and with them its elements that are neither
        styles nor, in an .ods, cells (`root`: a place of `StructureCount`). A part
        is counted once, however many times it is parsed. Every entry of every list counts, whether the read uses it
        or not. Mirrors PHP `ReadLimits::stylesPart`."""
        if xml is None or name in self._styles:
            return
        count = 0
        in_list = False

        def visit(depth: int, element: str) -> None:
            nonlocal count, in_list
            if depth == 1:
                in_list = element in _STYLE_LISTS
            elif depth == 2 and in_list:
                count += 1

        self._counting(root, xml, visit)
        self._styles[name] = count
        _check("maxStyles", self._limits["maxStyles"], sum(self._styles.values()))

    def merged_regions(self, count: int) -> None:
        """Merged regions about to be built."""
        self._merges += count
        _check("maxMergedRegions", self._limits["maxMergedRegions"], self._merges)

    def repeated_cells(self, count: int) -> None:
        """Additional copies; data cells also pass through sheet(), row metadata does not."""
        self._repeated_cells += count
        _check("maxRepeatedCells", self._limits["maxRepeatedCells"], self._repeated_cells)

    def expanded_indexes(self, ranges: Iterable[tuple[int, int] | tuple[int, int, float]]) -> None:
        """Count materialized column records against maxCells, once per index in a list."""
        next_index = None
        for item in sorted(ranges, key=lambda r: (r[0], r[1])):
            first = item[0] if next_index is None else max(item[0], next_index)
            last = item[1]
            if first > last:
                continue
            left = self._limits['maxCells'] - self._cells
            self._cells += min(last - first, left) + 1
            _check('maxCells', self._limits['maxCells'], self._cells)
            next_index = last + 1

    def repeated_indexes(self, ranges: Iterable[tuple[int, int]]) -> None:
        """ODS ranges are disjoint: charge copies beyond the stored occurrence."""
        for first, last in ranges:
            if last <= first:
                continue
            left = self._limits['maxRepeatedCells'] - self._repeated_cells
            self.repeated_cells(min(last - first, left + 1))

    def repeated_text(self, count: int) -> None:
        """Bytes of text (UTF-8) one more use of a shared or repeated text comes to, before it is made."""
        self._text_bytes += count
        _check("maxRepeatedTextBytes", self._limits["maxRepeatedTextBytes"], self._text_bytes)

    def part(self, name: str, data: bytes, mixed: bool = False) -> bool:
        """One part of the package, BEFORE it is parsed. Refuses more elements,
        or more attributes on one element, than the limits allow: every element
        of a part becomes a node, used or not. A part read a second time (many
        sheets may name one part) costs its bytes again, and those count against
        ``maxExpandedBytes`` as the first reading's did, and its namespace lookups
        count again. True when it was read before. Mirrors PHP `ReadLimits::part`.

        `mixed`: a worksheet, the shared strings, the styles or an .ods part, whose
        elements are not all structure. `worksheet_part`, `shared_strings_part` and
        `styles_part` count those that are, and the caller goes on to one of them."""
        again = self._bytes_of(name, data, mixed)
        if not mixed:
            self._add_structure(self._structure_of[name])
        return again

    def _bytes_of(self, name: str, data: bytes, mixed: bool) -> bool:
        if name in self._parts_read:
            self._reused_bytes += max(len(data), _LEAST_REUSED_BYTES)
            if self._reused_bytes > self.archive["maxExpandedBytes"]:
                raise ArchiveRefused("archive_limit", "maxExpandedBytes", self.archive["maxExpandedBytes"], self._reused_bytes)
            self._namespace_lookups += self._parts_read[name]
            _check("maxNamespaceLookups", self._limits["maxNamespaceLookups"], self._namespace_lookups)
            if not mixed and name not in self._structure_of:
                self._structure_of[name] = self._count_elements(data, True)
            return True
        before = self._namespace_lookups
        elements = self._nodes(data, not mixed)
        if not mixed:
            self._structure_of[name] = elements
        self._parts_read[name] = self._namespace_lookups - before
        return False

    def declaration(self, data: bytes) -> None:
        """A part that says what the package is, before it is parsed: all of it is structure."""
        self._add_structure(self._nodes(data, True))

    def elements(self, data: bytes) -> None:
        """The elements of one part, the attributes of each and the namespace
        lookups of the file with it, against the limits, before it is parsed."""
        self._nodes(data, False)

    def _nodes(self, data: bytes, structure: bool) -> int:
        self._namespace_lookups = check_tags(
            data, self._limits["maxAttributes"], self._limits["maxNamespaceLookups"], self._namespace_lookups
        )
        return self._count_elements(data, structure)

    def _count_elements(self, data: bytes, structure: bool) -> int:
        """The elements of a part, at most those the limits still allow; exact when they are `structure`."""
        most = self._limits["maxElements"]
        left = self._limits["maxStructureElements"] - self._structure if structure else most

        def over(count: int) -> None:
            _check("maxElements", most, count)
            self._add_structure(left + 1)

        return count_xml(data, min(most, left), over, structure)

    def _add_structure(self, elements: int) -> None:
        """More elements that are neither cells, strings nor styles."""
        most = self._limits["maxStructureElements"]
        self._structure += elements
        # One past it, however many more there are: a part that streams is left there too.
        _check("maxStructureElements", most, min(self._structure, most + 1))

    def _counting(self, root: str, xml: bytes | str | None, visit: Callable[[int, str], None]) -> None:
        """`stream_xml`, with the structure of the part counted while it is gone through."""
        structure = StructureCount(root, self._structure, self._limits["maxStructureElements"])

        def element(depth: int, name: str, attrib: dict[str, str]) -> None:
            structure.element(depth, name)
            visit(depth, name)

        stream_xml(xml, element)
        self._structure = structure.total()

    def sheet(self, rows: int, columns: int, cells: int) -> None:
        """One sheet's extent and cell count, checked in order: rows, columns, cells."""
        _check("maxRows", self._limits["maxRows"], rows)
        _check("maxColumns", self._limits["maxColumns"], columns)
        self._cells += cells
        _check("maxCells", self._limits["maxCells"], self._cells)

    def worksheet_part(self, xml: bytes | str | None, again: bool = False) -> None:
        """Count a worksheet part BEFORE it is parsed: the highest row a
        `<row r>` or a cell uses, the highest column a cell or a `<col max>`
        uses, and every `<c>`, and with them the elements that are no part of a
        cell. Streams the part (`stream_xml`), building no
        tree: until 0.13.0 this walked the parsed tree, so a limit refused a
        10,000,000-cell sheet only after the whole tree existed. Matches what the
        parse reads: the root's first `cols` and `sheetData`, their `col` / `row`
        children and a row's `c` children, by local name. The cell count refuses
        the moment the workbook passes ``maxCells`` (the message says "at
        least"); a malformed part is counted up to the error. Mirrors PHP
        `ReadLimits::worksheetPart`."""
        structure = StructureCount("sheet", self._structure, self._limits["maxStructureElements"])
        count = _SheetCount(structure, self._cells, self._limits["maxCells"])
        stream_xml(xml, count.element, _PLAIN)
        self._structure = structure.total()
        self.sheet(count.rows, count.columns, count.cells)
        if again:
            self.repeated_cells(count.cells)
        _check("maxColumnDefinitions", self._limits["maxColumnDefinitions"], count.definitions)
        self.merged_regions(count.merges)

    def shared_strings_part(self, xml: bytes | str | None) -> None:
        """Count a shared-strings part's `si` entries BEFORE it is parsed.
        Mirrors PHP `ReadLimits::sharedStringsPart`."""
        count = 0

        def visit(depth: int, name: str) -> None:
            nonlocal count
            if depth == 1 and name == "si":
                count += 1

        self._counting("strings", xml, visit)
        self.shared_strings(count)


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
