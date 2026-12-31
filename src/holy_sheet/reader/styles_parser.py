"""`xl/styles.xml` -> a list of `CellFormat` indexed by xf id.

Excel's style model is indirect: a cell carries `s="N"`, which indexes
`cellXfs`, whose Nth `<xf>` points at a font, a fill, a border and a number
format. This flattens all of that into one lookup the worksheet parser can use
directly.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
from xml.etree.ElementTree import Element

from ..workbook.cell_format import BORDER_STYLES, DATE_CODES, LOCALE_DATES, CellFormat
from .format.num_fmt_parser import NumFmtParser
from .ods.ns import ascii_lower, php_trim
from .xml import attr, find, find_all, parse_xml_or_none

if TYPE_CHECKING:
    from .read_limits import ReadLimits


class StylesParser:
    @staticmethod
    def parse(styles_xml: bytes | str | None, limits: "ReadLimits | None" = None) -> list[CellFormat | None]:
        """The styles are counted before any is built (``maxStyles``)."""
        if limits is not None:
            limits.styles_part("styles", styles_xml, "styles")
        root = parse_xml_or_none(styles_xml)
        if root is None:
            return []

        num_fmts = _parse_num_fmts(root)
        fonts = _parse_fonts(root)
        fills = _parse_fills(root)
        borders = _parse_borders(root)

        # Each code is read once, however many formats use it: a code can be as
        # long as the file, and a million formats can name the same one.
        codes: dict[int, tuple[str | None, dict[str, Any] | None, bool]] = {}
        xfs: list[CellFormat | None] = []
        for xf in find_all(find(root, "cellXfs"), "xf"):
            font_id = _int_attr(xf, "fontId", 0)
            fill_id = _int_attr(xf, "fillId", 0)
            border_id = _int_attr(xf, "borderId", 0)
            num_fmt_id = _int_attr(xf, "numFmtId", 0)

            alignment = find(xf, "alignment")
            align = attr(alignment, "horizontal") if alignment is not None else None

            font = fonts[font_id] if font_id < len(fonts) else None
            fill = fills[fill_id] if fill_id < len(fills) else None
            border = borders[border_id] if border_id < len(borders) else None
            if num_fmt_id not in codes:
                code = num_fmts.get(num_fmt_id, NumFmtParser.builtin(num_fmt_id))
                codes[num_fmt_id] = (code, NumFmtParser.parse(code), code is not None and _is_foreign_code(code))
            custom_code, num_fmt, is_foreign = codes[num_fmt_id]
            # A code no displayFormat describes is kept verbatim, so it is
            # reported (and written back) rather than silently lost.
            foreign = custom_code if num_fmt is None and is_foreign else None
            # A date keeps the layout it has in the file.
            date = (num_fmt or {}).get("displayFormat")
            if date in DATE_CODES and custom_code is not None:
                if num_fmt_id not in num_fmts and num_fmt_id in LOCALE_DATES:
                    num_fmt = {**(num_fmt or {}), "builtinFormat": num_fmt_id}
                elif custom_code != DATE_CODES[date] and is_foreign:
                    foreign = custom_code

            # Index 0 is Excel's unformatted base; keeping it as None (rather
            # than an empty CellFormat) is what makes an unstyled cell describe
            # back with no `format` key at all.
            if not xfs and font is None and fill is None and border is None and not num_fmt and foreign is None and align is None:
                xfs.append(None)
                continue

            xfs.append(_build_cell_format(font, fill, border, num_fmt, align, foreign))

        return xfs


def _is_foreign_code(code: str) -> bool:
    """Whether a code is one to keep. Excel's own limit is 255 characters, and so
    is the validator's: a longer one is no format, and is left out."""
    if len(code) > 255:
        return False
    trimmed = php_trim(code)
    return trimmed != "" and ascii_lower(trimmed) != "general" and len(code.encode("utf-8")) <= 255


def _parse_num_fmts(root: Element) -> dict[int, str]:
    out: dict[int, str] = {}
    for num_fmt in find_all(find(root, "numFmts"), "numFmt"):
        num_fmt_id = attr(num_fmt, "numFmtId")
        if num_fmt_id is None:
            continue
        out[int(num_fmt_id)] = attr(num_fmt, "formatCode") or ""
    return out


def _parse_fonts(root: Element) -> list[dict[str, Any]]:
    fonts: list[dict[str, Any]] = []
    for font in find_all(find(root, "fonts"), "font"):
        size_el = find(font, "sz")
        colour_el = find(font, "color")
        rgb = attr(colour_el, "rgb") if colour_el is not None else None
        fonts.append(
            {
                "bold": find(font, "b") is not None,
                "italic": find(font, "i") is not None,
                "size": int(float(attr(size_el, "val") or 11)) if size_el is not None else 11,
                "color": _argb_to_hex(rgb) if rgb else None,
            }
        )
    return fonts


def _parse_fills(root: Element) -> list[str | None]:
    fills: list[str | None] = []
    for fill in find_all(find(root, "fills"), "fill"):
        pattern_fill = find(fill, "patternFill")
        pattern = attr(pattern_fill, "patternType") if pattern_fill is not None else "none"
        if pattern != "solid":
            fills.append(None)
            continue
        fg = find(pattern_fill, "fgColor")
        rgb = attr(fg, "rgb") if fg is not None else None
        fills.append(_argb_to_hex(rgb) if rgb else None)
    return fills


def _parse_borders(root: Element) -> list[dict[str, Any]]:
    borders: list[dict[str, Any]] = []
    for border in find_all(find(root, "borders"), "border"):
        record: dict[str, Any] = {"top": None, "right": None, "bottom": None, "left": None, "styles": {}}
        for side in ("top", "right", "bottom", "left"):
            edge = find(border, side)
            style = attr(edge, "style") if edge is not None else None
            if edge is None or not style:
                continue
            colour = find(edge, "color")
            rgb = attr(colour, "rgb") if colour is not None else None
            if rgb:
                record[side] = _argb_to_hex(rgb)
                # One of the styles the writer has; any other Excel style
                # (hair, mediumDashDot, ...) reads as thin, as it always did.
                record["styles"][side] = style if style != "thin" and style in BORDER_STYLES else None
        borders.append(record)
    return borders


def _build_cell_format(
    font: dict[str, Any] | None,
    fill: str | None,
    border: dict[str, Any] | None,
    num_fmt: dict[str, Any] | None,
    align: str | None,
    format_code: str | None = None,
) -> CellFormat:
    font = font or {}
    border = border or {}
    num_fmt = num_fmt or {}
    size = font.get("size")
    return CellFormat(
        bold=bool(font.get("bold", False)),
        italic=bool(font.get("italic", False)),
        text_align=align,
        display_format=num_fmt.get("displayFormat"),
        decimals=num_fmt.get("decimals"),
        color=font.get("color"),
        background_color=fill,
        # 11pt is Calibri's default, so recording it would put a `fontSize` key
        # on every cell in every described workbook.
        font_size=size if size is not None and size != 11 else None,
        border_top=border.get("top"),
        border_right=border.get("right"),
        border_bottom=border.get("bottom"),
        border_left=border.get("left"),
        # Beside a kept code: the currency it names, when it is certain about it.
        currency=NumFmtParser.currency_of(format_code) if format_code is not None and not num_fmt else num_fmt.get("currency"),
        format_code=format_code,
        border_top_style=(border.get("styles") or {}).get("top"),
        border_right_style=(border.get("styles") or {}).get("right"),
        border_bottom_style=(border.get("styles") or {}).get("bottom"),
        border_left_style=(border.get("styles") or {}).get("left"),
        builtin_format=num_fmt.get("builtinFormat"),
    )


def _int_attr(element: Element, name: str, default: int) -> int:
    value = attr(element, name)
    return int(value) if value is not None else default


def _argb_to_hex(argb: str) -> str:
    text = argb.upper()
    if len(text) == 8:
        return "#" + text[2:]
    if len(text) == 6:
        return "#" + text
    return "#000000"
