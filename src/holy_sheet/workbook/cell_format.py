"""Per-cell format.

Mirrors fancy-sheets' `CellFormat` shape so a `<Spreadsheet>` workbook passes
straight through without translation. The writer's `StylesRegistry` dedupes
equal formats -- a 10k-row sheet with one bold-header style records that style
once, not 10,000 times.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class CellFormat:
    """Internal value object. Not part of the input contract.

    The INPUT is a plain dict (see `schema/types.py`); this is what the
    Normalizer produces from it, and like its PHP/TS peers it is a real object.
    """

    bold: bool = False
    italic: bool = False
    text_align: str | None = None  # 'left' | 'center' | 'right'
    display_format: str | None = None  # auto|text|number|date|datetime|percentage|currency
    decimals: int | None = None
    color: str | None = None  # hex
    background_color: str | None = None  # hex
    font_size: int | None = None
    border_top: str | None = None
    border_right: str | None = None
    border_bottom: str | None = None
    border_left: str | None = None
    currency: str | None = None  # ISO-4217
    #: A number-format code no displayFormat describes, written verbatim: a
    #: foreign code read from a file, a cell's `formatCode`, or a column's `format`.
    format_code: str | None = None
    #: A side's line style when it is not thin (one of BORDER_STYLES); None is thin.
    border_top_style: str | None = None
    border_right_style: str | None = None
    border_bottom_style: str | None = None
    border_left_style: str | None = None
    #: 14 or 22: a date in the layout of whoever opens the file (LOCALE_DATES).
    builtin_format: int | None = None

    def key(self) -> tuple:
        """Stable dedup key for StylesRegistry.

        PHP hashes a serialized array; a tuple is the same idea without the
        hashing, and cannot collide.
        """
        return (
            self.bold,
            self.italic,
            self.text_align,
            self.display_format,
            self.decimals,
            self.color,
            self.background_color,
            self.font_size,
            self.border_top,
            self.border_right,
            self.border_bottom,
            self.border_left,
            self.currency,
            self.format_code,
            self.border_top_style,
            self.border_right_style,
            self.border_bottom_style,
            self.border_left_style,
            self.builtin_format,
        )

    def is_empty(self) -> bool:
        """True when nothing is set -- the caller can skip emitting a style."""
        return (
            not self.bold
            and not self.italic
            and self.text_align is None
            and self.display_format is None
            and self.decimals is None
            and self.color is None
            and self.background_color is None
            and self.font_size is None
            and self.border_top is None
            and self.border_right is None
            and self.border_bottom is None
            and self.border_left is None
            and self.currency is None
            and self.format_code is None
            and self.builtin_format is None
        )

    @staticmethod
    def from_dict(data: dict[str, Any]) -> "CellFormat":
        """Build from the loose input shape (camelCase keys, agent-emitted)."""

        def _int_or_none(key: str) -> int | None:
            value = data.get(key)
            return None if value is None else int(value)

        top, top_style = border_side(data.get("borderTop"))
        right, right_style = border_side(data.get("borderRight"))
        bottom, bottom_style = border_side(data.get("borderBottom"))
        left, left_style = border_side(data.get("borderLeft"))

        return CellFormat(
            bold=bool(data.get("bold", False)),
            italic=bool(data.get("italic", False)),
            text_align=data.get("textAlign"),
            display_format=data.get("displayFormat"),
            decimals=_int_or_none("decimals"),
            color=data.get("color"),
            background_color=data.get("backgroundColor"),
            font_size=_int_or_none("fontSize"),
            border_top=top,
            border_right=right,
            border_bottom=bottom,
            border_left=left,
            currency=data.get("currency"),
            format_code=data["formatCode"] if isinstance(data.get("formatCode"), str) else None,
            border_top_style=top_style,
            border_right_style=right_style,
            border_bottom_style=bottom_style,
            border_left_style=left_style,
            builtin_format=data["builtinFormat"] if type(data.get("builtinFormat")) is int else None,
        )

    def merge_with(self, other: "CellFormat | None") -> "CellFormat":
        """Merge `other` on top of this one -- `other` wins where it is set."""
        if other is None:
            return self
        return CellFormat(
            bold=other.bold or self.bold,
            italic=other.italic or self.italic,
            text_align=_coalesce(other.text_align, self.text_align),
            display_format=_coalesce(other.display_format, self.display_format),
            decimals=_coalesce(other.decimals, self.decimals),
            color=_coalesce(other.color, self.color),
            background_color=_coalesce(other.background_color, self.background_color),
            font_size=_coalesce(other.font_size, self.font_size),
            border_top=_coalesce(other.border_top, self.border_top),
            border_right=_coalesce(other.border_right, self.border_right),
            border_bottom=_coalesce(other.border_bottom, self.border_bottom),
            border_left=_coalesce(other.border_left, self.border_left),
            currency=_coalesce(other.currency, self.currency),
            # A displayFormat set on top replaces a code beneath it (PHP).
            format_code=other.format_code
            if other.display_format is not None
            else _coalesce(other.format_code, self.format_code),
            # A side's style travels with its colour: whichever side wins brings its own.
            border_top_style=other.border_top_style if other.border_top is not None else self.border_top_style,
            border_right_style=other.border_right_style if other.border_right is not None else self.border_right_style,
            border_bottom_style=other.border_bottom_style if other.border_bottom is not None else self.border_bottom_style,
            border_left_style=other.border_left_style if other.border_left is not None else self.border_left_style,
            builtin_format=other.builtin_format
            if other.display_format is not None
            else _coalesce(other.builtin_format, self.builtin_format),
        )


#: Excel's built-in number formats whose layout is the reader's own, by the
#: displayFormat they are: 5/6/2024 in one country is 06.05.2024 in another. No
#: code says that, so the id itself is kept. Mirrors PHP `CellFormat::LOCALE_DATES`.
LOCALE_DATES = {14: "date", 22: "datetime"}

#: The layout a date has when nothing says otherwise.
DATE_CODES = {"date": "yyyy-mm-dd", "datetime": "yyyy-mm-dd hh:mm:ss"}

#: The line styles a border side can have. `thin` is the default, and a bare colour means it.
BORDER_STYLES = ("thin", "medium", "thick", "dashed", "dotted", "double")


def border_side(side: Any) -> tuple[str | None, str | None]:
    """One side from the schema: a bare colour (thin), or ``{style?, color?}``
    (thin and black when omitted). Thin is carried as a None style, so a thin
    object and the bare colour it means are one format. Mirrors PHP
    `CellFormat::border` -- including that `[]` is the empty map there."""
    if isinstance(side, str):
        return side, None
    if isinstance(side, list) and not side:
        side = {}
    if not isinstance(side, dict):
        return None, None
    color = side.get("color") if isinstance(side.get("color"), str) else "#000000"
    style = side.get("style", "thin")
    if style is None:
        style = "thin"
    return color, style if isinstance(style, str) and style != "thin" and style in BORDER_STYLES else None


def _coalesce(preferred, fallback):
    """PHP's `??` -- null falls through, everything else (0, "", False) wins."""
    return fallback if preferred is None else preferred
