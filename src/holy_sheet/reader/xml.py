"""Safe XML parsing for the read path.

Reading is the one half of an OOXML engine where an off-the-shelf parser is the
RIGHT answer -- nothing is serialised, only walked -- so `xml.etree` does the
work here while the writer stays a string builder.

Two things this wrapper adds:

1. **A DOCTYPE is refused, and this is the only place a part gets parsed.** A
   legitimate spreadsheet part never has one, and an internal DTD subset is the
   entry point for entity expansion. The check has two halves. The prolog is
   read first, so an ordinary refusal never reaches the parser; it looks only
   at the prolog, because searching the whole part would refuse a real cell
   whose CDATA holds an HTML page. The parser then reports any doctype it meets,
   and that report is what decides: no byte scan reads every encoding, and the
   parse stops there, before the subset is processed. A part whose encoding the
   parser cannot read is refused too. A test fails if `src/` parses XML anywhere
   else. A DOCTYPE refusal raises `UnsupportedFormatException` out of
   `parse_xml_or_none`; malformed XML and an unreadable encoding still read as
   absent there.
2. **Namespace-blind lookups.** OOXML parts bind the same namespaces under
   whatever prefixes the producer felt like, and `xml.etree` reports tags as
   `{uri}local`. Matching on the local name is what the Node reader does too,
   and it is what makes a part written by Excel, LibreOffice or this package all
   read the same.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any
from xml.etree import ElementTree

_BOMS = (b"\xef\xbb\xbf", b"\xff\xfe", b"\xfe\xff")
_DOCTYPE_REFUSED = (
    "[holy-sheet] refusing to parse XML containing a DOCTYPE declaration; "
    "a spreadsheet part never legitimately has one."
)


class XmlError(ValueError):
    """Raised when a part cannot be parsed, or refuses to be parsed."""


class XmlRefused(XmlError):
    """The part carries a DOCTYPE, or an encoding the parser cannot read.

    A malformed part is only an `XmlError`. Most callers treat the two alike;
    the package declaration is the one place the difference decides anything.
    """


class XmlDoctypeRefused(XmlRefused):
    """The part carries a DOCTYPE: the refusal that refuses the whole file.

    An unreadable encoding is refused too, but it says nothing about what the
    part holds, so outside the package declaration it still reads as absent
    (as PHP, whose libxml decodes more encodings, reads one it cannot decode).
    """


class _DoctypeMet(Exception):
    pass


class _RefusingBuilder(ElementTree.TreeBuilder):
    def doctype(self, name: str, pubid: str | None, system: str | None) -> None:
        raise _DoctypeMet


def prolog_declares_doctype(raw: bytes) -> bool:
    """Whether a DOCTYPE comes before the root element, for the encodings a byte
    walk can read: anything ASCII-compatible, and UTF-16 or UTF-32 once their
    NUL bytes are dropped (which keeps the ASCII this looks for)."""
    if b"\0" in raw[:4]:
        raw = raw.replace(b"\0", b"")
    at = 0
    for bom in _BOMS:
        if raw.startswith(bom):
            at = len(bom)
            break
    while True:
        while at < len(raw) and raw[at] in b" \t\r\n":
            at += 1
        if raw.startswith(b"<?", at):
            close = b"?>"
        elif raw.startswith(b"<!--", at):
            close = b"-->"
            at += 4  # `<!-->` only begins a comment
        else:
            return raw[at : at + 9].lower() == b"<!doctype"
        end = raw.find(close, at)
        if end == -1:
            return False
        at = end + len(close)


def parse_xml(data: bytes | str) -> ElementTree.Element:
    raw = data.encode("utf-8") if isinstance(data, str) else data
    if prolog_declares_doctype(raw):
        raise XmlDoctypeRefused(_DOCTYPE_REFUSED)
    parser = ElementTree.XMLParser(target=_RefusingBuilder())
    try:
        parser.feed(raw)
        root = parser.close()
    except _DoctypeMet:
        raise XmlDoctypeRefused(_DOCTYPE_REFUSED) from None
    except ElementTree.ParseError as error:
        raise XmlError(f"[holy-sheet] malformed XML: {error}") from error
    except (ValueError, LookupError) as error:
        # The parser hands a declared encoding it cannot read straight up as one
        # of these, and it says nothing about what the part holds.
        raise XmlRefused(f"[holy-sheet] unreadable XML encoding: {error}") from error
    if _is_too_deep(root):
        raise XmlError(f"[holy-sheet] malformed XML: more than {_MAX_DEPTH} elements inside each other")
    return root


#: Elements inside each other, root included, before a part is malformed. It is
#: libxml's own bound, so all three ports call the same part malformed, and what
#: walks a tree by recursion cannot run out of stack.
_MAX_DEPTH = 257


def _is_too_deep(root: ElementTree.Element) -> bool:
    # Level by level, keeping only the elements that hold others.
    level = [root] if len(root) else []
    for _ in range(_MAX_DEPTH - 1):
        if not level:
            return False
        level = [child for element in level for child in element if len(child)]
    return bool(level)


#: One tag, or what holds a `<` that is none. Possessive, so nothing is gone
#: through twice.
_TAG = re.compile(
    rb"<!--.*?-->|<!\[CDATA\[.*?\]\]>|<\?.*?\?>|(?P<stop><[!?])|</[^>]*+>?"
    rb"|<(?P<tag>(?:[^\"'>]++|\"[^\"]*+\"|'[^']*+')*+)",
    re.DOTALL,
)
_DECLARED = re.compile(rb"(?:\xef\xbb\xbf)?<\?xml\s[^>]*?encoding\s*=\s*[\"']([A-Za-z0-9._:-]+)[\"']")
#: Encodings whose bytes below 128 are ASCII wherever markup is looked for.
_ASCII_BASED = re.compile(
    r"(?:utf-?8|us-ascii|ascii|iso-?8859-[0-9]+|latin-?[0-9]|(?:windows-|cp)125[0-9]|koi8-[a-z]+|utf-?(?:16|32).*)", re.IGNORECASE
)


def count_xml(data: bytes, max_elements: int, over: Callable[[int], None], exact: bool = False) -> int:
    """Refuse a part that would parse into too much, BEFORE it is parsed:
    ``over(count)`` is called when its elements pass the limit, and raises.
    Every ordinary part is settled by counting `<`, which no element goes
    without; only a part with more of them than elements allowed is looked at
    tag by tag. Returns how many there are when `exact`, and otherwise at least as
    many. Mirrors PHP `PartXml::count`."""
    most = 0
    for text in _countable(data):
        starts = text.count(b"<") - text.count(b"</")
        if starts <= max_elements and not exact:
            most = max(most, starts)
            continue
        # Without a comment or CDATA to hold a `<`, that count is of elements.
        instructions = text.count(b"<?")
        if b"<!" not in text:
            if starts - instructions > max_elements:
                over(max_elements + 1)
            if instructions <= 1:
                most = max(most, starts - instructions)
                continue
        elements = 0
        for match in _TAG.finditer(text):
            if match.group("stop") is not None:
                break
            if match.group("tag") is None:
                continue
            elements += 1
            if elements > max_elements:
                over(elements)
        most = max(most, elements)
    return most


def _countable(data: bytes) -> list[bytes]:
    """The part as bytes whose markup is ASCII; both readings when it declares an encoding that has none."""
    head = data[:4]
    if head[:2] in (b"\xff\xfe", b"<\0"):
        return [data.decode("utf-16-le", "replace").encode("utf-8", "replace")]
    if head[:2] in (b"\xfe\xff", b"\0<"):
        return [data.decode("utf-16-be", "replace").encode("utf-8", "replace")]
    declared = _DECLARED.match(data[:300])
    if declared is None or _ASCII_BASED.fullmatch(declared.group(1).decode("ascii")) is not None:
        return [data]
    try:
        return [data, data.decode(declared.group(1).decode("ascii"), "replace").encode("utf-8", "replace")]
    except (LookupError, ValueError):
        # The parser cannot read it either.
        return [data]


class _StreamTarget:
    """An XMLParser target that builds nothing: it reports elements to `visit`
    (the root is at depth 0) and keeps only the depth."""

    def __init__(self, visit: Callable[..., Any], once: frozenset[str]) -> None:
        self._depth = -1
        self._visit = visit
        self._once = once
        #: The depth of children that need no call, or -1, and those met there.
        self._plain = -1
        self._met: set[str] = set()

    def start(self, tag: str, attrib: dict[str, str]) -> None:
        depth = self._depth = self._depth + 1
        name = tag.rpartition("}")[2]
        if depth == self._plain and name in self._once and name not in self._met:
            self._met.add(name)
        elif depth >= self._plain >= 0:
            self._plain = -1
            self._visit(depth, name, attrib, self._met)
        elif self._visit(depth, name, attrib) is True:
            self._plain = depth + 1
            self._met.clear()
        else:
            self._plain = -1

    def end(self, tag: str) -> None:
        self._depth -= 1

    def doctype(self, name: str, pubid: str | None, system: str | None) -> None:
        raise _DoctypeMet

    def close(self) -> None:
        return None


#: Fed to the parser in slices this size, so its own buffer stays bounded.
_STREAM_CHUNK = 1 << 20


def stream_xml(
    data: bytes | str | None, visit: Callable[..., Any], once: frozenset[str] = frozenset()
) -> bool:
    """Stream a part's elements without building a tree: `visit(depth, local
    name, attributes)` for every element. The same parser
    as `parse_xml`, so it sees the elements the parse would build; it is how a
    read counts a part BEFORE the parse that holds all of it (a 275 MB worksheet
    parses into gigabytes). A DOCTYPE raises `UnsupportedFormatException`, as
    `parse_xml_or_none` does. Returns False for a malformed or unreadable part:
    the elements up to the error were visited, which is what lets a limit refuse
    a part the parser would only call malformed after building most of it.
    `once`: names of children not worth a call. In an element for which `visit`
    returned True, the first child of each of these names is stepped over; at the
    first thing else in it, `visit` gets those met until then as a fourth argument,
    and every element after that. A million cells hold a `<v>` each.
    Mirrors PHP `PartXml::stream`."""
    if data is None:
        return False
    raw = data.encode("utf-8") if isinstance(data, str) else data
    if prolog_declares_doctype(raw):
        from ..exceptions import UnsupportedFormatException

        raise UnsupportedFormatException.refused_part()
    parser = ElementTree.XMLParser(target=_StreamTarget(visit, once))
    view = memoryview(raw)
    try:
        for at in range(0, len(view), _STREAM_CHUNK):
            parser.feed(view[at : at + _STREAM_CHUNK])
        parser.close()
    except _DoctypeMet:
        from ..exceptions import UnsupportedFormatException

        raise UnsupportedFormatException.refused_part() from None
    except (ElementTree.ParseError, ValueError, LookupError):
        return False
    return True


def attr_local(attrib: dict[str, str], name: str) -> str | None:
    """`attr()` for a streamed element's attributes: by local name."""
    if name in attrib:
        return attrib[name]
    for key, value in attrib.items():
        if local_name(key) == name:
            return value
    return None


class _WorksheetBuilder(_RefusingBuilder):
    """Keep metadata and a bounded batch of cells, never a full row tree."""

    def __init__(self) -> None:
        super().__init__()
        self.stack: list[ElementTree.Element] = []
        self.first_data: ElementTree.Element | None = None
        self.cells: list[ElementTree.Element] = []

    def start(self, tag: str, attrs: dict[str, str]) -> ElementTree.Element:
        element = super().start(tag, attrs)
        self.stack.append(element)
        if len(self.stack) == 2 and local_name(tag) == 'sheetData' and self.first_data is None:
            self.first_data = element
        return element

    def end(self, tag: str) -> ElementTree.Element:
        element = super().end(tag)
        self.stack.pop()
        if len(self.stack) == 3 and self.stack[1] is self.first_data and local_name(self.stack[2].tag) == 'row' and local_name(tag) == 'c':
            self.cells.append(element)
            # The closing element is the last child. Deleting that slot avoids
            # searching earlier custom-height rows or cells repeatedly.
            del self.stack[-1][-1]
        elif len(self.stack) == 2 and self.stack[1] is self.first_data and local_name(tag) == 'row':
            if attr(element, 'ht') is None and attr(element, 'hidden') is None:
                del self.stack[-1][-1]
                element.clear()
            else:
                element[:] = []
                element.text = None
        return element


def parse_worksheet_or_none(data: bytes | str | None, cell: Callable[[ElementTree.Element], None]) -> ElementTree.Element | None:
    """Validate first, then return metadata while consuming bounded cell batches.

    Conversion runs outside the parser's exception handlers: a cell conversion
    or read-limit error must propagate just as it does after a small tree read.
    """
    if data is None:
        return None
    raw = data.encode('utf-8') if isinstance(data, str) else data

    def check_depth(depth: int, *_: Any) -> None:
        if depth >= _MAX_DEPTH:
            raise XmlError(f'[holy-sheet] malformed XML: more than {_MAX_DEPTH} elements inside each other')

    if not stream_xml(raw, check_depth):
        return None
    target = _WorksheetBuilder()
    parser = ElementTree.XMLParser(target=target)

    def consume() -> None:
        for element in target.cells:
            cell(element)
            element.clear()
        target.cells.clear()

    view = memoryview(raw)
    for at in range(0, len(view), 1 << 16):
        try:
            parser.feed(view[at:at + (1 << 16)])
        except _DoctypeMet:
            from ..exceptions import UnsupportedFormatException

            raise UnsupportedFormatException.refused_part() from None
        except (ElementTree.ParseError, ValueError, LookupError):
            return None
        consume()
    try:
        root = parser.close()
    except _DoctypeMet:
        from ..exceptions import UnsupportedFormatException

        raise UnsupportedFormatException.refused_part() from None
    except (ElementTree.ParseError, ValueError, LookupError):
        return None
    consume()
    return root


def is_refused(data: bytes) -> bool:
    """Whether a part is refused, as opposed to merely malformed or fine."""
    try:
        parse_xml(data)
    except XmlRefused:
        return True
    except XmlError:
        return False
    return False


def parse_xml_or_none(data: bytes | str | None) -> ElementTree.Element | None:
    """Parse, or None when the part is absent or unparseable.

    Mirrors the reference engine's `PartXml::simple(...) === false` branches,
    which degrade to an empty result rather than throwing -- EXCEPT for a
    DOCTYPE, which raises `UnsupportedFormatException` (PHP 2.11.5). Read as
    absent, a worksheet carrying one came back as an empty sheet, and the
    caller could not tell that from a sheet with nothing on it.
    """
    if data is None:
        return None
    try:
        return parse_xml(data)
    except XmlDoctypeRefused:
        from ..exceptions import UnsupportedFormatException

        raise UnsupportedFormatException.refused_part() from None
    except XmlError:
        return None


def local_name(tag: str) -> str:
    """`{http://…}worksheet` -> `worksheet`."""
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def find(element: ElementTree.Element | None, name: str) -> ElementTree.Element | None:
    """First direct child with this local name."""
    if element is None:
        return None
    for child in element:
        if local_name(child.tag) == name:
            return child
    return None


def find_all(element: ElementTree.Element | None, name: str) -> list[ElementTree.Element]:
    """Every direct child with this local name, in document order."""
    if element is None:
        return []
    return [child for child in element if local_name(child.tag) == name]


def attr(element: ElementTree.Element | None, name: str) -> str | None:
    """Attribute by local name, ignoring whatever prefix bound it."""
    if element is None:
        return None
    if name in element.attrib:
        return element.attrib[name]
    for key, value in element.attrib.items():
        if local_name(key) == name:
            return value
    return None


def text_of(element: ElementTree.Element | None) -> str:
    """All descendant text, concatenated -- SimpleXML's `(string)` cast."""
    if element is None:
        return ""
    return "".join(element.itertext())
