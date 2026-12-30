"""Cell styles and data styles -> `CellFormat`.

Mirrors PHP `Reader\\Ods\\OdsStyles`, where what is and is not mapped is
documented. A cell's style is found in content.xml's automatic styles, then
styles.xml's common styles, and inherits along `style:parent-style-name` down to
the table-cell `style:default-style`. The nearest style that sets a property
wins.
"""

from __future__ import annotations

import math
import re
from typing import Any
from xml.etree.ElementTree import Element

from ...workbook.cell_format import DATE_CODES, CellFormat
from ..format.num_fmt_parser import SHARED_SIGNS, NumFmtParser
from . import ns

_PT_SIZE = re.compile(r"([0-9]*\.?[0-9]+)pt", re.ASCII)
_BORDER_OFF = re.compile(r"\b(none|hidden)\b", re.ASCII)
_BORDER_HEX = re.compile(r"#([0-9a-f]{6})\b", re.ASCII)
_HEX = re.compile(r"#([0-9a-fA-F]{6})", re.ASCII)
_ISO_CODE = re.compile(r"[A-Z]{3}", re.ASCII)
_PCRE_SPACE = re.compile(r"[ \t\n\r\f\v]+")

#: `number:country` on a currency sign -> the LCID NumFmtParser.iso_of() knows the
#: country's sign by. Any other country is "", which settles no shared sign: `$`
#: with country AR is not US dollars.
_COUNTRY_LOCALES = {
    "US": "409", "NZ": "1409", "AU": "C09", "CA": "1009", "SG": "1004", "HK": "C04",
    "TW": "404", "MX": "80A", "GB": "809", "JP": "411", "CN": "804", "SE": "41D",
    "DK": "406", "NO": "414", "IS": "40F",
}


class OdsStyles:
    def __init__(self, content: Element | None, styles: Element | None) -> None:
        self._automatic: dict[str, Element] = {}
        self._common: dict[str, Element] = {}
        self._default: Element | None = None
        self._data_styles: dict[str, Element] = {}
        self._resolved: dict[str, dict[str, Any]] = {}
        #: What each parent style says with all it inherits.
        self._said: dict[str, dict[str, str | None]] = {}
        self._data_formats: dict[tuple[int, str], dict[str, Any] | None] = {}
        self._formats: dict[tuple[str, str | None, str | None, bool], CellFormat | None] = {}

        if content is not None:
            self._index(ns.child(content, ns.OFFICE, "automatic-styles"), self._automatic)
        if styles is not None:
            self._index(ns.child(styles, ns.OFFICE, "styles"), self._common)
            self._index(ns.child(styles, ns.OFFICE, "automatic-styles"), self._common)
        self._default_font_size = self._properties("Default")["font_size"]

    def cell_format(
        self,
        style_name: str,
        value_type: str | None,
        currency: str | None,
        date_has_time: bool,
    ) -> CellFormat | None:
        """The format of one cell.

        `style_name` is the cell's effective style (cell, row default, column
        default, or "Default"); `value_type` is office:value-type; `currency` is
        the office:currency ISO code; `date_has_time` says whether a date value
        carries a time of day.
        """
        key = (style_name, value_type, currency if value_type == "currency" else None, date_has_time)
        if key not in self._formats:
            self._formats[key] = self._build_format(style_name, value_type, currency, date_has_time)
        return self._formats[key]

    def _build_format(
        self, style_name: str, value_type: str | None, currency: str | None, date_has_time: bool
    ) -> CellFormat | None:
        p = self._properties(style_name)
        data: dict[str, Any] | None = p["data"]
        display = data.get("displayFormat") if data else None

        # The value type says what the value IS; the data style only says how it is shown.
        if value_type == "date":
            if display not in ("date", "datetime"):
                data = {"displayFormat": "datetime" if date_has_time else "date"}
        elif value_type == "time":
            if display != "datetime":
                data = {"displayFormat": "datetime"}
        elif value_type == "percentage":
            if display != "percentage" and "%" not in ((data or {}).get("formatCode") or ""):
                data = {"displayFormat": "percentage", **({"decimals": data["decimals"]} if data and data.get("decimals") is not None else {})}
        elif value_type == "currency":
            # Only when the file names the currency. Without a name the style's
            # own format stands: a currency nobody named is what every consumer
            # shows as US dollars.
            if currency is not None and currency != "":
                data = {
                    "displayFormat": "currency",
                    **({"decimals": data["decimals"]} if data and data.get("decimals") is not None else {}),
                    "currency": currency,
                }

        fmt = CellFormat(
            bold=p["bold"],
            italic=p["italic"],
            text_align=p["text_align"],
            display_format=data.get("displayFormat") if data else None,
            # A code carries its own decimal places.
            decimals=data.get("decimals") if data and "formatCode" not in data else None,
            color=p["color"],
            background_color=p["background_color"],
            font_size=p["font_size"] if p["font_size"] is not None and p["font_size"] != self._default_font_size else None,
            border_top=p["border_top"],
            border_right=p["border_right"],
            border_bottom=p["border_bottom"],
            border_left=p["border_left"],
            currency=data.get("currency") if data else None,
            format_code=data.get("formatCode") if data else None,
            builtin_format=data.get("builtinFormat") if data else None,
        )
        return None if fmt.is_empty() else fmt

    # ------------------------------------------------------------------ #

    def _index(self, container: Element | None, into: dict[str, Element]) -> None:
        if container is None:
            return
        for el in ns.children_in(container, ns.STYLE):
            family = ns.attr(el, ns.STYLE, "family") or ""
            name = ns.local(el)
            if name == "default-style" and family == "table-cell":
                if self._default is None:
                    self._default = el
            elif name == "style" and family == "table-cell":
                into.setdefault(ns.attr(el, ns.STYLE, "name") or "", el)
        for el in ns.children_in(container, ns.NUMBER):
            self._data_styles.setdefault(ns.attr(el, ns.STYLE, "name") or "", el)

    def _sayings(self, name: str) -> dict[str, str | None]:
        """What the style a cell names says with all it inherits. It is normally
        automatic; a parent is always common."""
        el = self._automatic.get(name)
        if el is None or name not in self._common:
            return self._inherited(name)
        return {**self._inherited(_parent_of(el)), **_own(el)}

    def _inherited(self, name: str) -> dict[str, str | None]:
        """What a parent style says with all it inherits itself: each value from
        the nearest style that sets it, ending with the default style. Every
        style is worked out once, from its parent's answer. Walking each cell's
        ancestors to the end instead took time that grew with the square of a
        chain of styles."""
        # The ancestors no answer is known for yet, nearest first.
        chain: list[tuple[str, Element]] = []
        place: dict[str, int] = {}
        said = self._said.get(name)
        while said is None:
            if name in place:
                # Styles that are each other's ancestors: each has what the others
                # say from where it stands, so the loop is gone through twice.
                chain += chain[place[name] :]
                break
            # Explicit None checks: an Element with no children is falsy.
            el = self._common.get(name)
            if el is None:
                el = self._automatic.get(name)
            if el is None:
                break
            place[name] = len(chain)
            chain.append((name, el))
            name = _parent_of(el)
            said = self._said.get(name)
        if said is None:
            said = _own(self._default) if self._default is not None else {}
        for style, el in reversed(chain):
            said = self._said[style] = {**said, **_own(el)}
        return said

    def _properties(self, name: str) -> dict[str, Any]:
        cached = self._resolved.get(name)
        if cached is not None:
            return cached

        said = self._sayings(name)
        weight = said.get("weight")
        size = said.get("size")
        background = said.get("background")
        size_match = _PT_SIZE.fullmatch(size) if size is not None else None
        resolved = {
            "bold": weight is not None and (weight == "bold" or (ns.php_is_numeric(weight) and ns.php_int(weight) >= 600)),
            "italic": said.get("slant") in ("italic", "oblique"),
            "text_align": _text_align(said),
            "color": said.get("color"),
            "background_color": None if background is None or background == "transparent" else _hex(background),
            "font_size": math.trunc(float(size_match.group(1))) if size_match else None,
            "border_top": said.get("top"),
            "border_right": said.get("right"),
            "border_bottom": said.get("bottom"),
            "border_left": said.get("left"),
            "data": self._data_format(said.get("data_style"), 0),
        }
        self._resolved[name] = resolved
        return resolved

    def _data_format(self, name: str | None, depth: int) -> dict[str, Any] | None:
        """A data style -> displayFormat, decimals, currency."""
        if name is None or depth > 4:
            return None
        el = self._data_styles.get(name)
        if el is None:
            return None
        # Once for each style and depth: styles whose maps name each other would
        # otherwise be read again for every way through them.
        if (depth, name) not in self._data_formats:
            self._data_formats[(depth, name)] = self._read_data_format(el, depth)
        return self._data_formats[(depth, name)]

    def _read_data_format(self, el: Element, depth: int) -> dict[str, Any] | None:
        # LibreOffice writes a signed format as the NEGATIVE sub-format with a map
        # to the positive one; the positive one is the format as authored.
        for mapping in ns.children_in(el, ns.STYLE):
            if ns.local(mapping) != "map":
                continue
            condition = _PCRE_SPACE.sub("", ns.attr(mapping, ns.STYLE, "condition") or "")
            if condition in ("value()>=0", "value()>0"):
                mapped = self._data_format(ns.attr(mapping, ns.STYLE, "apply-style-name") or "", depth + 1)
                if mapped is not None:
                    return self._signed_format(el, mapped)

        parts = ns.children_in(el, ns.NUMBER)
        names = [ns.local(p) for p in parts]
        number = next((p for p in parts if ns.local(p) == "number"), None)
        decimals: int | None = None
        if number is not None:
            places = ns.attr(number, ns.NUMBER, "decimal-places")
            if places is None:
                places = ns.attr(number, ns.NUMBER, "min-decimal-places")
            # Bounded: the writer writes one zero for each.
            decimals = max(0, min(10, ns.php_int(places))) if places is not None else None

        kind = ns.local(el)
        if kind == "number-style":
            if "scientific-number" in names or "fraction" in names:
                return None
            # A currency written as literal text around a number: "$#,##0.00"
            # converted from xlsx arrives this way, not as a currency-style.
            for text in (p for p in parts if ns.local(p) == "text"):
                raw = ns.own_text(text)
                for ch in ("-", "(", ")", '"', "\u00a0"):
                    raw = raw.replace(ch, "")
                iso = NumFmtParser.iso_of(raw)
                if iso is not None:
                    return {"displayFormat": "currency", "decimals": decimals if decimals is not None else 0, "currency": iso}
            if number is None:
                return None
            return _exactly(el, {"displayFormat": "number", "decimals": decimals if decimals is not None else 0})
        if kind == "percentage-style":
            return _exactly(el, {"displayFormat": "percentage", "decimals": decimals if decimals is not None else 0})
        if kind == "currency-style":
            places = decimals if decimals is not None else 0
            element = next((p for p in parts if ns.local(p) == "currency-symbol"), None)
            symbol = ns.php_trim(ns.own_text(element))
            if symbol != "":
                country = ns.attr(element, ns.NUMBER, "country")
                # The element says it is a currency, so three letters are one.
                iso = (
                    symbol
                    if _ISO_CODE.fullmatch(symbol)
                    else NumFmtParser.iso_of(symbol, _COUNTRY_LOCALES.get(country, "") if country is not None else None)
                )
                if iso is not None:
                    return {"displayFormat": "currency", "decimals": places, "currency": iso}
                code = _code_of(el, places)
                if code is not None:
                    return {"formatCode": code, "decimals": places}
            return {"displayFormat": "number", "decimals": places}
        if kind == "date-style":
            return _date_format(el, "datetime" if any(n in names for n in ("hours", "minutes", "seconds", "am-pm")) else "date")
        if kind == "time-style":
            return _date_format(el, "datetime")
        if kind == "text-style":
            return {"displayFormat": "text"}
        return None  # boolean-style, and anything newer than this reader

    def _signed_format(self, el: Element, positive: dict[str, Any]) -> dict[str, Any]:
        """A number or percentage style whose negatives (and zeros) have a style of
        their own, as a code with a section for each: `#,##0;(#,##0)`. A negative
        that is the positive behind a minus needs none."""
        if ns.local(el) not in _NUMERIC_STYLES or positive.get("currency") is not None:
            return positive
        maps: dict[str, Element | None] = {}
        for mapping in ns.children_in(el, ns.STYLE):
            if ns.local(mapping) != "map":
                continue
            condition = _PCRE_SPACE.sub("", ns.attr(mapping, ns.STYLE, "condition") or "")
            if maps.get(condition) is None:
                maps[condition] = self._data_styles.get(ns.attr(mapping, ns.STYLE, "apply-style-name") or "")
        if maps.get("value()>=0") is not None:
            sections = [maps["value()>=0"], el]
        else:
            sections = [maps.get("value()>0"), maps.get("value()<0"), el]

        codes: list[str] = []
        for i, section in enumerate(sections):
            code = _code_of(section) if section is not None and ns.local(section) in _NUMERIC_STYLES else None
            if section is None or not code:
                return positive
            color = ns.attr(ns.child(section, ns.STYLE, "text-properties"), ns.FO, "color") if i > 0 else None
            codes.append(("[Red]" if color is not None and color.lower() == "#ff0000" else "") + code)
        if len(codes) == 2 and codes[1] == '"-"' + codes[0]:
            return positive
        joined = ";".join(codes)
        return {"formatCode": joined, "decimals": positive.get("decimals") or 0} if len(joined.encode("utf-8")) <= 255 else positive


_NUMERIC_STYLES = ("number-style", "percentage-style")

#: The letters of a date part: short, long.
_DATE_LETTERS = {
    "day": ("d", "dd"),
    "day-of-week": ("ddd", "dddd"),
    "month": ("m", "mm"),
    "year": ("yy", "yyyy"),
    "hours": ("h", "hh"),
    "minutes": ("m", "mm"),
    "seconds": ("s", "ss"),
    "am-pm": ("AM/PM", "AM/PM"),
}


def _date_format(el: Element, display: str) -> dict[str, Any]:
    """A date or time style, with its layout when that is not the writer's own."""
    month = next((p for p in ns.children_in(el, ns.NUMBER) if ns.local(p) == "month"), None)
    if ns.attr(el, ns.NUMBER, "automatic-order") == "true" and ns.attr(month, ns.NUMBER, "textual") != "true":
        # In the order of whoever opens the file.
        return {"displayFormat": display, "builtinFormat": 14 if display == "date" else 22}
    code = _date_code_of(el)
    if code is None or code == DATE_CODES[display] or (NumFmtParser.parse(code) or {}).get("displayFormat") != display:
        return {"displayFormat": display}
    return {"displayFormat": display, "formatCode": code}


def _date_code_of(el: Element) -> str | None:
    """A date or time style as a number-format code; None for one no code
    describes (an era, a week number)."""
    # Hours that go past 24 are in brackets, in the first part alone.
    elapsed = ns.attr(el, ns.NUMBER, "truncate-on-overflow") == "false"
    code = ""
    for part in ns.children_in(el, ns.NUMBER):
        name = ns.local(part)
        if name == "text":
            text = ns.own_text(part).replace('"', "")
            code += text if text.strip("-/:., ") == "" else f'"{text}"'
            continue
        if name not in _DATE_LETTERS:
            return None
        letters = _DATE_LETTERS[name][ns.attr(part, ns.NUMBER, "style") == "long"]
        if name == "month" and ns.attr(part, ns.NUMBER, "textual") == "true":
            letters = "mm" + letters
        if elapsed and name in ("hours", "minutes", "seconds"):
            letters = f"[{letters}]"
            elapsed = False
        code += letters
        if name == "seconds":
            # Excel shows thousandths at most.
            places = max(0, min(3, ns.php_int(ns.attr(part, ns.NUMBER, "decimal-places") or "0")))
            code += "." + "0" * places if places > 0 else ""
    return code if code != "" and len(code.encode("utf-8")) <= 255 else None


def _exactly(el: Element, fallback: dict[str, Any]) -> dict[str, Any]:
    """A number or percentage style as the displayFormat that shows the same, or
    else as its number-format code: one without a thousands separator is not
    `number`, which has one. `fallback` is for a style too long to be a code."""
    code = _code_of(el)
    if code is None:
        return fallback
    # The places too, for a cell whose value says it is a percentage or a currency.
    return NumFmtParser.parse(code) or {"formatCode": code, "decimals": fallback["decimals"]}


def _parent_of(style: Element) -> str:
    return ns.attr(style, ns.STYLE, "parent-style-name") or ""


def _own(el: Element) -> dict[str, str | None]:
    """What one style element says itself. A key is only there when it says
    something, which may be None: "no colour" is said too."""
    out: dict[str, str | None] = {}
    data_style = ns.attr(el, ns.STYLE, "data-style-name") or ""
    if data_style != "":
        out["data_style"] = data_style

    text = ns.child(el, ns.STYLE, "text-properties")
    cell = ns.child(el, ns.STYLE, "table-cell-properties")
    paragraph = ns.child(el, ns.STYLE, "paragraph-properties")
    for key, props, namespace, name in (
        ("weight", text, ns.FO, "font-weight"),
        ("slant", text, ns.FO, "font-style"),
        ("size", text, ns.FO, "font-size"),
        ("align", paragraph, ns.FO, "text-align"),
        ("align_source", cell, ns.STYLE, "text-align-source"),
        ("background", cell, ns.FO, "background-color"),
    ):
        value = ns.attr(props, namespace, name)
        if value is not None:
            out[key] = ns.php_trim(value)

    # "Automatic" colour: whatever the viewer's window text is. No fixed colour.
    color = ns.attr(text, ns.FO, "color")
    if ns.attr(text, ns.STYLE, "use-window-font-color") == "true":
        out["color"] = None
    elif color is not None:
        out["color"] = _hex(color)

    whole = ns.attr(cell, ns.FO, "border")
    for side in ("top", "right", "bottom", "left"):
        raw = ns.attr(cell, ns.FO, f"border-{side}")
        raw = whole if raw is None else raw
        if raw is not None:
            out[side] = _border(raw)
    return out


def _border(raw: str) -> str | None:
    value = ns.ascii_lower(ns.php_trim(raw))
    if value == "" or _BORDER_OFF.search(value):
        return None
    match = _BORDER_HEX.search(value)
    return "#" + match.group(1).upper() if match else "#000000"


def _text_align(said: dict[str, str | None]) -> str | None:
    # text-align-source="value-type" means "align by what the value is": the
    # stored fo:text-align is not in effect.
    if said.get("align_source") == "value-type":
        return None
    align = said.get("align")
    if align is None or align == "":
        return None
    if align == "start":
        return "left"
    if align == "end":
        return "right"
    return align


def _hex(value: str) -> str | None:
    match = _HEX.fullmatch(ns.php_trim(value))
    return "#" + match.group(1).upper() if match else None


def _code_of(el: Element, places: int | None = None) -> str | None:
    """A data style as the number-format code that shows the same thing: its texts
    and sign as literals around the number, in the order they stand. None for one
    no code of this kind describes. `places` is the decimal places of a number that
    sets none; None shows it as General does."""
    percent = ns.local(el) == "percentage-style"
    is_percent = False
    code = ""
    for part in ns.children_in(el, ns.NUMBER):
        kind = ns.local(part)
        if kind in ("scientific-number", "fraction"):
            return None
        if kind in ("text", "currency-symbol"):
            # A literal cannot hold a quote; nothing else in it is special.
            text = ns.own_text(part).replace('"', "")
            sign = ns.php_trim(text)
            if percent and sign == "%":
                code += "%" if text == "%" else '" "%'
                is_percent = True
                continue
            if kind == "currency-symbol" and sign in SHARED_SIGNS:
                # Quoted, a `$` would be read back as US dollars.
                code += f"[${sign}]"
            elif text != "":
                # Neighbouring texts are one literal.
                code = f'{code[:-1]}{text}"' if code.endswith('"') else f'{code}"{text}"'
        elif kind == "number":
            least = ns.attr(part, ns.NUMBER, "min-decimal-places")
            given = ns.attr(part, ns.NUMBER, "decimal-places")
            given = least if given is None else given
            integers = ns.attr(part, ns.NUMBER, "min-integer-digits")
            # Bounded: a file may ask for any number of digits.
            decimals = max(0, min(10, ns.php_int(given))) if given is not None else places
            digits = max(0, min(20, ns.php_int(integers))) if integers is not None else 1
            grouping = ns.attr(part, ns.NUMBER, "grouping") == "true"
            if decimals is None:
                if digits <= 1 and not grouping:
                    code += "General"
                    continue
                decimals = 0
            integer = ("0" * digits).rjust(4 if grouping else 1, "#")
            code += f"{integer[:-3]},{integer[-3:]}" if grouping else integer
            zeros = max(0, min(decimals, ns.php_int(least))) if least is not None else decimals
            if decimals > 0:
                code += "." + "0" * zeros + "#" * (decimals - zeros)
    return code if len(code.encode("utf-8")) <= 255 and is_percent == percent else None
