"""CellFormat -> the Excel number-format code that goes in `<numFmt formatCode>`.

Returns None when the format needs no numFmt (plain text). Built-in Excel
formats occupy ids below 164; this always emits a custom code (>= 164) so the
rendering does not shift between Excel versions and locales.
"""

from __future__ import annotations

from ...reader.format.num_fmt_parser import NumFmtParser
from ...workbook.cell_format import DATE_CODES, CellFormat

_CURRENCY_SYMBOLS = {
    "USD": "$",
    "EUR": "€",
    "GBP": "£",
    "JPY": "¥",
    "INR": "₹",
    "AUD": "A$",
    "CAD": "C$",
    "CHF": "CHF",
    "KRW": "₩",
}


class NumFmtBuilder:
    @staticmethod
    def build(fmt: CellFormat) -> str | None:
        display = fmt.display_format
        decimals = fmt.decimals

        # Excel's own code for text: what is typed into the cell stays as typed.
        if display == "text":
            return "@"
        if display is None or display == "auto":
            # Decimal places alone round what is shown. A `formatCode` has its own.
            if decimals is None or (display is None and fmt.format_code):
                return None
            return "0." + "0" * decimals if decimals > 0 else "0"
        if display == "number":
            return _number_format(decimals)
        if display == "percentage":
            return _percent_format(decimals)
        if display == "currency":
            return _currency_format(fmt.currency, decimals)
        if display in DATE_CODES:
            # A date's own layout (`dd/mm/yyyy`) beside its displayFormat is the
            # one to write, as long as it is a layout for that: a code left over
            # from another displayFormat is not.
            code = fmt.format_code
            return code if code and (NumFmtParser.parse(code) or {}).get("displayFormat") == display else DATE_CODES[display]
        return None


def _number_format(decimals: int | None) -> str:
    if decimals is None or decimals <= 0:
        return "#,##0"
    return "#,##0." + "0" * decimals


def _percent_format(decimals: int | None) -> str:
    places = 1 if decimals is None else decimals
    if places <= 0:
        return "0%"
    return "0." + "0" * places + "%"


def _currency_format(currency: str | None, decimals: int | None) -> str:
    iso = currency or "USD"
    # Yuan and yen share a sign. The locale beside it is what lets a reader tell
    # them apart; both show as "¥".
    symbol = "[$¥-804]" if iso.upper() == "CNY" else f'"{_currency_symbol(iso)}"'
    places = 2 if decimals is None else decimals
    body = "#,##0" if places <= 0 else "#,##0." + "0" * places
    return f"{symbol}{body};-{symbol}{body}"


def _currency_symbol(iso: str) -> str:
    return _CURRENCY_SYMBOLS.get(iso.upper(), iso + " ")
