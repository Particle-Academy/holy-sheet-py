"""How many XML elements of a part are neither cells, nor strings, nor styles.

A port of PHP `Reader\\StructureCount`, where the rest is documented.
"""

from __future__ import annotations

from ..exceptions import ReadLimitExceeded


def _leaves(*names: str) -> dict[str, str]:
    """The elements of a place that are each met once and hold nothing."""
    return dict.fromkeys(names, "leaf")


_STRING = {"t": "leaf", "r": "run", "rPh": "phonetic", "phoneticPr": "leaf"}
_FONT = _leaves(
    "b", "i", "strike", "condense", "extend", "outline", "shadow", "u", "vertAlign", "sz", "color", "name", "rFont",
    "family", "charset", "scheme",
)
_FILL = {"patternFill": "pattern", "gradientFill": "leaf"}
_BORDER = dict.fromkeys(("left", "right", "top", "bottom", "diagonal", "start", "end", "vertical", "horizontal"), "side")
_ROWS = {"table-row": "odsRow", "table-rows": "rows", "table-header-rows": "rows", "table-row-group": "rows"}

#: Place => local name => place. ``*`` is any other name. The tables of PHP `StructureCount`.
_PLACES: dict[str, dict[str, str]] = {
    # A worksheet part.
    "sheet": {"sheetData": "sheetData"},
    "sheetData": {"row": "row"},
    "row": {"c": "cell"},
    "cell": {"v": "leaf", "f": "leaf", "is": "string"},
    # The shared strings, and a string inside a cell.
    "strings": {"si": "item"},
    "item": _STRING,
    "string": _STRING,
    "run": {"rPr": "font", "t": "leaf"},
    "phonetic": {"t": "leaf"},
    # xl/styles.xml, whose lists ``maxStyles`` counts.
    "styles": {
        "cellXfs": "xfs", "cellStyleXfs": "xfs", "cellStyles": "plain", "numFmts": "plain",
        "fonts": "fonts", "fills": "fills", "borders": "borders", "dxfs": "dxfs",
    },
    "xfs": {"*": "xf"},
    "plain": {"*": "bare"},
    "fonts": {"*": "fontEntry"},
    "fills": {"*": "fillEntry"},
    "borders": {"*": "borderEntry"},
    "dxfs": {"*": "dxf"},
    "xf": _leaves("alignment", "protection"),
    "fontEntry": _FONT,
    "font": _FONT,
    "fillEntry": _FILL,
    "fill": _FILL,
    "pattern": _leaves("fgColor", "bgColor"),
    "borderEntry": _BORDER,
    "border": _BORDER,
    "side": _leaves("color"),
    "dxf": {"font": "font", "fill": "fill", "border": "border", **_leaves("numFmt", "alignment", "protection")},
    # content.xml and styles.xml of an .ods.
    "ods": {"styles": "odsStyles", "automatic-styles": "odsStyles", "body": "body"},
    "odsStyles": {"*": "odsStyle"},
    "odsStyle": _leaves(
        "table-cell-properties", "text-properties", "paragraph-properties", "table-properties",
        "table-column-properties", "table-row-properties", "number", "scientific-number", "fraction",
        "currency-symbol", "text", "text-content", "boolean", "era", "year", "month", "day", "day-of-week", "hours",
        "minutes", "seconds", "am-pm",
    ),
    "body": {"spreadsheet": "spreadsheet"},
    "spreadsheet": {"table": "table"},
    "table": _ROWS,
    "rows": _ROWS,
    "odsRow": {"table-cell": "odsCell", "covered-table-cell": "odsCell"},
    "odsCell": {"p": "text", "h": "text"},
    "text": dict.fromkeys(("span", "a", "s", "tab", "line-break"), "text"),
}
_NOTHING: dict[str, str] = {}

#: Places there may be any number of in one parent.
_MANY = frozenset({
    "row", "cell", "item", "run", "phonetic", "xfs", "plain", "fonts", "fills", "borders", "dxfs", "xf", "bare",
    "fontEntry", "fillEntry", "borderEntry", "dxf", "odsStyles", "odsStyle", "table", "rows", "odsRow", "odsCell",
    "text",
})

#: Places that count although what is in them is known.
_FRAME = frozenset({
    "sheetData", "xfs", "plain", "fonts", "fills", "borders", "dxfs", "odsStyles", "body", "spreadsheet", "table",
    "rows",
})


class StructureCount:
    """Counts them while the part streams (``maxStructureElements``). What
    belongs to a cell, a string or a style is known by its place, and everything
    else counts: an element nobody knows, a second `<v>` in one cell, a row
    without a cell, and whatever is inside any of them."""

    def __init__(self, root: str, count: int, maximum: int) -> None:
        """`root`: the place of the part's root (``sheet``, ``strings``,
        ``styles`` or ``ods``). `count`: the elements of the parts before it."""
        self._root = root
        self._count = count
        self._max = maximum
        #: The place of the element at each depth, None where it is not known.
        self._at: list[str | None] = []
        #: The names met once already in the element at each depth.
        self._met: list[set[str]] = []
        #: The depth of a row no cell was met in yet, or -1.
        self._empty_row = -1

    def element(self, depth: int, name: str) -> None:
        """One element, in document order, its root at depth 0."""
        if depth <= self._empty_row:
            self._empty_row = -1
            self._add()
        if depth == len(self._at):
            self._at.append(None)
            self._met.append(set())
        place: str | None = self._root
        if depth > 0:
            parent = self._at[depth - 1]
            places = _NOTHING if parent is None else _PLACES.get(parent, _NOTHING)
            place = places.get(name) or places.get("*")
            if place is not None and place not in _MANY:
                met = self._met[depth - 1]
                if name in met:
                    place = None
                else:
                    met.add(name)
        self._at[depth] = place
        if place is None:
            self._add()
            return
        if place == "leaf":
            return
        self._met[depth].clear()
        if place in ("cell", "odsCell"):
            self._empty_row = -1
        elif place in ("row", "odsRow"):
            self._empty_row = depth
        elif depth == 0 or place in _FRAME:
            self._add()

    def cell(self, depth: int, met: set[str]) -> None:
        """Another cell of the row the last one was in, at the same depth, with the
        `<v>` and `<f>` it holds up to here (`met`): what `element` was not told,
        said when it has to know."""
        self._met[depth] = set(met)
        # What comes next is another child of the cell, or inside the last of these.
        if depth + 1 == len(self._at):
            self._at.append(None)
            self._met.append(set())
        self._at[depth + 1] = "leaf"

    def total(self) -> int:
        """The count with this part's, once it has all been met."""
        if self._empty_row >= 0:
            self._empty_row = -1
            self._add()
        return self._count

    def _add(self) -> None:
        self._count += 1
        if self._count > self._max:
            raise ReadLimitExceeded("maxStructureElements", self._max, self._count)
