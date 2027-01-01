"""Which formulas read a changed cell, directly or through other formulas.

Mirrors PHP `Ops\\Dependents`.

A formula is a node. So are a range that formulas name and a defined name, one
node each however many formulas use it. Following the changes visits a node
once, so a circle of references ends, and it is a loop, so a long chain does not
nest.

A range is found from a cell in it without reading its cells: it is filed under
the few power-of-two blocks of columns that cover it, and each block keeps its
ranges by first row, with the furthest last row on top. A range that was found
is taken out. The work grows with formulas, ranges and changed cells, never with
one times another.
"""

from __future__ import annotations

from typing import Iterable

from ._formula_inputs import LAST_COLUMN, LOST_SHEET, PLACE, UNKNOWN, Inputs, formula_inputs

#: In a sheet, but at an address that is not known (a cell of `rows`).
SOMEWHERE = -1
#: In a sheet, where no reference reaches.
OFF_GRID = 0
#: In no sheet: a range or a defined name.
_NOWHERE = -1


def position(column: int, row: int) -> int:
    """A cell's position as one number: column and row from 1."""
    return row * LAST_COLUMN + column - 1


class _Tree:
    """Ranges by first row, and over them a binary tree of the furthest last row."""

    def __init__(self, ranges: list[int], rows: dict[int, tuple[int, int]]) -> None:
        self.ranges = sorted(ranges, key=lambda node: rows[node][0])
        self.first = [rows[node][0] for node in self.ranges]
        leaves = 1
        while leaves < len(ranges):
            leaves *= 2
        self.leaves = leaves
        # From index 1; 0 is a range that was taken.
        last = [0] * (2 * leaves)
        last[leaves : leaves + len(ranges)] = [rows[node][1] for node in self.ranges]
        for i in range(leaves - 1, 0, -1):
            last[i] = max(last[2 * i], last[2 * i + 1])
        self.last = last

    def take(self, row: int) -> list[int]:
        """Takes every range with `row` in it out of the tree."""
        last = self.last
        leaves = self.leaves
        found: list[int] = []
        while last[1] >= row:
            # The first range that ends at or after the row.
            i = 1
            while i < leaves:
                i *= 2
                if last[i] < row:
                    i += 1
            # It starts after the row, and so does every one behind it.
            if self.first[i - leaves] > row:
                break
            found.append(self.ranges[i - leaves])
            last[i] = 0
            i >>= 1
            while i > 0:
                last[i] = max(last[2 * i], last[2 * i + 1])
                i >>= 1
        return found


class Dependents:
    def __init__(
        self, sheets: dict[str, int], sheet_count: int, defined_names: dict[str, str | None], room: int
    ) -> None:
        """`sheets` is a sheet's name, in lower case, to its number. A defined
        name means None when what it means cannot be told. `room` is how many
        edges to keep at most: a formula past it counts as one that cannot be
        told."""
        self._sheets = sheets
        self._sheet_count = sheet_count
        self._defined_names = defined_names
        self._room = room

        # By node: its sheet, its position, and the flags of its `Inputs`.
        self._sheet_of: list[int] = []
        self._position_of: list[int] = []
        self._flags_of: list[int] = []

        # First edge by sheet and position, by sheet for anything in it, and by
        # range or defined name.
        self._of_cell: dict[tuple[int, int], int] = {}
        self._of_sheet: dict[int, int] = {}
        self._of_node: dict[int, int] = {}

        # The node that last got an edge from the sheet.
        self._last_of_sheet: dict[int, int] = {}

        # Edges, as linked lists: the node that reads, and the next edge. 0 ends a list.
        self._reader: list[int] = [0]
        self._next: list[int] = [0]

        # Defined name to its node, None for one that cannot be told.
        self._names: dict[str, int | None] = {}
        # A range to its node, and that to its rows.
        self._ranges: dict[tuple[int, int, int, int, int], int] = {}
        self._rows_of: dict[int, tuple[int, int]] = {}
        # Range nodes by sheet and block of columns.
        self._blocks: dict[int, dict[int, list[int]]] = {}

    def add(self, sheet: int, at: int, formula: str) -> int:
        """Adds a formula; returns its node."""
        node = self._node(sheet, at)
        self._flags_of[node] = self._link(node, sheet, formula_inputs(formula)) if self._room > 0 else UNKNOWN
        return node

    def add_whole_sheet(self, sheet: int) -> None:
        """Adds something at an address that is not known, which reads the whole sheet."""
        self._edge(self._of_sheet, sheet, self._node(sheet, SOMEWHERE))

    def flags(self, node: int) -> int:
        return self._flags_of[node]

    def _node(self, sheet: int, at: int) -> int:
        self._sheet_of.append(sheet)
        self._position_of.append(at)
        self._flags_of.append(0)
        return len(self._flags_of) - 1

    def _edge(self, firsts: dict, key: object, reader: int) -> None:
        self._next.append(firsts.get(key, 0))
        self._reader.append(reader)
        firsts[key] = len(self._reader) - 1
        self._room -= 1

    def _link(self, node: int, own: int, inputs: Inputs) -> int:
        for name in inputs.names:
            named = self._name(name)
            if named is None:
                return inputs.flags | UNKNOWN
            self._edge(self._of_node, named, node)

        for name, c1, r1, c2, r2 in inputs.ranges:
            sheet = own
            if name is not None:
                number = self._sheets.get(name)
                if number is None:
                    number = self._sheets[name] = self._sheet_count
                    self._sheet_count += 1
                sheet = number

            if c1 == c2 and r1 == r2:
                self._edge(self._of_cell, (sheet, position(c1, r1)), node)
                self._reads_sheet(sheet, node)
                continue

            key = (sheet, c1, r1, c2, r2)
            found = self._ranges.get(key)
            if found is None:
                found = self._ranges[key] = self._node(_NOWHERE, 0)
                self._rows_of[found] = (r1, r2)
                self._reads_sheet(sheet, found)
                low = c1 - 1 + LAST_COLUMN
                high = c2 + LAST_COLUMN
                while low < high:
                    if low & 1:
                        self._file(sheet, low, found)
                        low += 1
                    if high & 1:
                        high -= 1
                        self._file(sheet, high, found)
                    low >>= 1
                    high >>= 1
            self._edge(self._of_node, found, node)

        return inputs.flags

    def _file(self, sheet: int, block: int, node: int) -> None:
        self._blocks.setdefault(sheet, {}).setdefault(block, []).append(node)
        self._room -= 1

    def _reads_sheet(self, sheet: int, node: int) -> None:
        if self._last_of_sheet.get(sheet) != node:
            self._last_of_sheet[sheet] = node
            self._edge(self._of_sheet, sheet, node)

    def _name(self, name: str) -> int | None:
        if name in self._names:
            return self._names[name]

        means = self._defined_names.get(name)
        inputs = None if means is None else formula_inputs(means)
        node = None
        # A name on a sheet that was removed had a meaning before the ops.
        if (
            inputs is not None
            and not inputs.names
            and inputs.flags & ~PLACE == 0
            and all(r[0] != LOST_SHEET for r in inputs.ranges)
        ):
            node = self._node(_NOWHERE, 0)
            self._link(node, _NOWHERE, inputs)
        self._names[name] = node
        return node

    def of(self, flags: int, changed: Iterable[int], sheets: Iterable[int], cells: dict[int, list[int]]) -> bytearray:
        """Every node that reads what changed: 1 at its place.

        `flags`: nodes with any of these changed by themselves. `changed`: nodes
        that changed by themselves. `sheets`: where anything may have changed.
        `cells`: changed positions by sheet.
        """
        found = bytearray(len(self._sheet_of))
        todo: list[int] = []
        trees: dict[tuple[int, int], _Tree] = {}
        done: set[int] = set()

        def mark_node(node: int) -> None:
            if not found[node]:
                found[node] = 1
                todo.append(node)

        def mark(edge: int) -> None:
            while edge:
                mark_node(self._reader[edge])
                edge = self._next[edge]

        def sheet_changed(sheet: int) -> None:
            if sheet not in done:
                done.add(sheet)
                mark(self._of_sheet.get(sheet, 0))

        def cell_changed(sheet: int, at: int) -> None:
            if at == OFF_GRID or sheet in done:
                return
            mark(self._of_cell.get((sheet, at), 0))
            blocks = self._blocks.get(sheet)
            if blocks is None:
                return
            row, column = divmod(at, LAST_COLUMN)
            block = column + LAST_COLUMN
            while block > 0:
                ranges = blocks.get(block)
                if ranges is not None:
                    tree = trees.get((sheet, block))
                    if tree is None:
                        tree = trees[(sheet, block)] = _Tree(ranges, self._rows_of)
                    for node in tree.take(row):
                        mark_node(node)
                block >>= 1

        for node in changed:
            mark_node(node)
        if flags:
            for node, of_node in enumerate(self._flags_of):
                if of_node & flags:
                    mark_node(node)
        for sheet in sheets:
            sheet_changed(sheet)
        for sheet, positions in cells.items():
            for at in positions:
                cell_changed(sheet, at)

        while todo:
            node = todo.pop()
            sheet = self._sheet_of[node]
            if sheet == _NOWHERE:
                mark(self._of_node.get(node, 0))
            elif self._position_of[node] == SOMEWHERE:
                sheet_changed(sheet)
            else:
                cell_changed(sheet, self._position_of[node])

        return found
