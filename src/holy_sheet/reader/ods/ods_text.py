"""The text of a cell or annotation: its paragraphs, one line each.

Mirrors PHP `Reader\\Ods\\OdsText`. A paragraph is mixed content -- runs, links,
`text:s` for extra spaces, `text:tab`, `text:line-break` -- and its meaning
depends on ORDER, so it is walked through `.text` and each child's `.tail`.
Inside a paragraph, elements are matched by local name, as the PHP reader
matches them.

White space follows ODF 1.3 section 6.1.2, the way LibreOffice applies it: a run
of space, tab, CR and LF characters is ONE space, and white space at the start of
a paragraph or straight after another collapsed space is dropped. `text:s` is
never collapsed.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING
from xml.etree.ElementTree import Element

from ..xml import attr as local_attr
from . import ns

if TYPE_CHECKING:
    from ..read_limits import ReadLimits

#: Elements whose text is not part of the paragraph (a note, a comment).
_SKIPPED = frozenset({"annotation", "note"})
_DIGITS = re.compile(r"[0-9]+", re.ASCII)
_WHITESPACE = re.compile(r"[ \t\n\r]+")
#: The most one count is read as: past every limit, and still an exact number.
_MANY = 10**15


class _State:
    __slots__ = ("limits", "out", "ignore_space")

    def __init__(self, limits: "ReadLimits | None") -> None:
        self.limits = limits
        self.out: list[str] = []
        self.ignore_space = True


def paragraphs(element: Element, limits: "ReadLimits | None" = None) -> str | None:
    """The `text:p` / `text:h` children joined with "\\n", or None when there are
    none. The spaces a `text:s` stands for are counted against `limits` before
    they are made: thirty bytes can ask for any number of them."""
    lines = [
        paragraph(c, limits)
        for c in element
        if c.tag in (ns.qn(ns.TEXT, "p"), ns.qn(ns.TEXT, "h"))
    ]
    return None if not lines else "\n".join(lines)


def paragraph(p: Element, limits: "ReadLimits | None" = None) -> str:
    state = _State(limits)
    _walk(p, state)
    return "".join(state.out)


def _walk(node: Element, state: _State) -> None:
    if node.text:
        _append(state, node.text)
    for c in node:
        if isinstance(c.tag, str):
            name = ns.local(c)
            if name not in _SKIPPED:
                if name == "s":
                    count_attr = local_attr(c, "c")
                    count = 1
                    if count_attr is not None and _DIGITS.fullmatch(count_attr):
                        digits = count_attr.lstrip("0")
                        count = _MANY if len(digits) > 15 else max(1, int(digits or 0))
                    if count > 1 and state.limits is not None:
                        state.limits.repeated_text(count)
                    state.out.append(" " * count)
                    state.ignore_space = False
                elif name == "tab":
                    state.out.append("\t")
                    state.ignore_space = False
                elif name == "line-break":
                    state.out.append("\n")
                    state.ignore_space = False
                _walk(c, state)
        if c.tail:
            _append(state, c.tail)


def _append(state: _State, chars: str) -> None:
    # Keep both the normalisation scratch space and the retained list bounded.
    for at in range(0, len(chars), 65536):
        chunk = _WHITESPACE.sub(" ", chars[at:at + 65536])
        if state.ignore_space and chunk.startswith(" "):
            chunk = chunk[1:]
        if not chunk:
            continue
        state.out.append(chunk)
        state.ignore_space = chunk.endswith(" ")
