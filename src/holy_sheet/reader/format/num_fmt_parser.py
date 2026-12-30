"""The reverse of `NumFmtBuilder`.

Maps an Excel number-format code (or a built-in numFmtId) back to a Holy Sheet
`displayFormat` + `decimals` + `currency` triple. Designed to recognise both
halves of the problem: every code this package's writer emits (the common path),
and the 50 standard built-in ids so a foreign Excel file still describes
cleanly.

Returns None when nothing matches -- the caller keeps the raw code rather than
guessing.

A currency is only ever returned WITH its name. A currency without one is what
everything downstream shows as US dollars, so a sign this cannot name (`"kr"`)
is not a currency here: it is a code to keep as it is.

Codes come from untrusted files. Everything here is one pass over the code;
don't bring back a pattern like `\\[[^\\]]*\\]`, which rescans the rest of the
code from every unclosed bracket.
"""

from __future__ import annotations

import re
from typing import Any

_BUILTIN = {
    0: "General",
    1: "0",
    2: "0.00",
    3: "#,##0",
    4: "#,##0.00",
    # 5 to 8, 42 and 44 show the currency of whoever opens the file, which the
    # file does not name. These are the same formats without the sign.
    5: "#,##0 ;(#,##0)",
    6: "#,##0 ;[Red](#,##0)",
    7: "#,##0.00;(#,##0.00)",
    8: "#,##0.00;[Red](#,##0.00)",
    9: "0%",
    10: "0.00%",
    11: "0.00E+00",
    12: "# ?/?",
    13: "# ??/??",
    14: "mm-dd-yy",
    15: "d-mmm-yy",
    16: "d-mmm",
    17: "mmm-yy",
    18: "h:mm AM/PM",
    19: "h:mm:ss AM/PM",
    20: "h:mm",
    21: "h:mm:ss",
    22: "m/d/yy h:mm",
    37: "#,##0 ;(#,##0)",
    38: "#,##0 ;[Red](#,##0)",
    39: "#,##0.00;(#,##0.00)",
    40: "#,##0.00;[Red](#,##0.00)",
    41: r'_(* #,##0_);_(* \(#,##0\);_(* "-"_);_(@_)',
    42: r'_(* #,##0_);_(* \(#,##0\);_(* "-"_);_(@_)',
    43: r'_(* #,##0.00_);_(* \(#,##0.00\);_(* "-"??_);_(@_)',
    44: r'_(* #,##0.00_);_(* \(#,##0.00\);_(* "-"??_);_(@_)',
    45: "mm:ss",
    46: "[h]:mm:ss",
    47: "mmss.0",
    48: "##0.0E+0",
    49: "@",
}

# Symbol -> ISO, mirroring NumFmtBuilder's table. The yen sign is ambiguous
# (the writer emits it for both JPY and CNY); JPY is the more common read.
_SYMBOL_TO_ISO = {
    "$": "USD",
    "€": "EUR",
    "£": "GBP",
    "¥": "JPY",
    "₹": "INR",
    "₩": "KRW",
    "A$": "AUD",
    "C$": "CAD",
    "CHF": "CHF",
}

#: ISO 4217 codes in use: what tells `"NZD "#,##0` from `"QTY "#,##0`.
_ISO_4217 = frozenset((
    "AED AFN ALL AMD ANG AOA ARS AUD AWG AZN BAM BBD BDT BGN BHD BIF BMD BND BOB BRL BSD BTN "
    "BWP BYN BZD CAD CDF CHF CLP CNY COP CRC CUP CVE CZK DJF DKK DOP DZD EGP ERN ETB EUR FJD "
    "FKP GBP GEL GHS GIP GMD GNF GTQ GYD HKD HNL HTG HUF IDR ILS INR IQD IRR ISK JMD JOD JPY "
    "KES KGS KHR KMF KPW KRW KWD KYD KZT LAK LBP LKR LRD LSL LYD MAD MDL MGA MKD MMK MNT MOP "
    "MRU MUR MVR MWK MXN MYR MZN NAD NGN NIO NOK NPR NZD OMR PAB PEN PGK PHP PKR PLN PYG QAR "
    "RON RSD RUB RWF SAR SBD SCR SDG SEK SGD SHP SLE SOS SRD SSP STN SVC SYP SZL THB TJS TMT "
    "TND TOP TRY TTD TWD TZS UAH UGX USD UYU UZS VED VES VND VUV WST XAF XCD XCG XOF XPF YER "
    "ZAR ZMW ZWG"
).split(" "))

#: Signs several countries share, by the locale (Windows LCID, hex) that settles
#: which one is meant: `[$$-1409]` is New Zealand's. A locale not listed names no
#: currency.
_LOCALE_SIGNS: dict[str, tuple[str, tuple[str, ...]]] = {
    "409": ("USD", ("$", "US$")),
    "1409": ("NZD", ("$", "NZ$")),
    "C09": ("AUD", ("$", "A$", "AU$")),
    "1009": ("CAD", ("$", "C$", "CA$")),
    "C0C": ("CAD", ("$", "C$", "CA$")),
    "1004": ("SGD", ("$", "S$")),
    "C04": ("HKD", ("$", "HK$")),
    "404": ("TWD", ("$", "NT$")),
    "80A": ("MXN", ("$", "MX$")),
    "809": ("GBP", ("£",)),
    "411": ("JPY", ("¥", "￥")),
    "804": ("CNY", ("¥", "￥")),
    "41D": ("SEK", ("kr",)),
    "406": ("DKK", ("kr", "kr.")),
    "414": ("NOK", ("kr",)),
    "40F": ("ISK", ("kr", "kr.")),
}

#: Signs whose currency depends on the country when one is given.
SHARED_SIGNS = ("$", "£", "¥")

#: Public for the ODS reader, which reads the same symbols out of data styles.
SYMBOL_TO_ISO = _SYMBOL_TO_ISO

_LETTERS = re.compile(r"[A-Z]{3} ")
_BODY = re.compile(r"#,##0(?:\.0+)?")
_PHP_TRIM = " \t\n\r\0\x0b"
_DATE_TOKEN = re.compile(r"[ymd]", re.IGNORECASE)
_TIME_TOKEN = re.compile(r"[hHsS]")
_WRITTEN_NUMBER = re.compile(r"(#,##0(?:\.0+)?|0(?:\.0+)?%)(?:;-\1)?")
_DECIMALS = re.compile(r"0\.(0+)")


class NumFmtParser:
    @staticmethod
    def parse(format_code: str | None) -> dict[str, Any] | None:
        parsed = NumFmtParser._describe(format_code)
        # `decimals` goes to 10. A code with more is kept as it is.
        return None if parsed is not None and parsed.get("decimals", 0) > 10 else parsed

    @staticmethod
    def builtin(num_fmt_id: int) -> str | None:
        """The code of a built-in number format, or None for an id that has none."""
        return _BUILTIN.get(num_fmt_id)

    @staticmethod
    def _describe(format_code: str | None) -> dict[str, Any] | None:
        if format_code is None:
            return None
        code = format_code

        if code in ("", "General", "@"):
            return {"displayFormat": "text" if code == "@" else "auto"}

        if _looks_like_date(code):
            return {"displayFormat": "datetime" if _has_time_component(code) else "date"}

        # A number or a percentage exactly as NumFmtBuilder writes it. A negative
        # section that only repeats it behind a minus shows the same.
        written = _WRITTEN_NUMBER.fullmatch(code)
        if written is not None:
            kind = "percentage" if written.group(1).endswith("%") else "number"
            return {"displayFormat": kind, "decimals": _decimals_after(code)}

        currency = _written_currency(code)
        if currency is not None:
            return {"displayFormat": "currency", "decimals": _decimals_after(code), "currency": currency}

        return None

    @staticmethod
    def parse_builtin(num_fmt_id: int) -> dict[str, Any] | None:
        code = _BUILTIN.get(num_fmt_id)
        if code is None:
            return None
        return NumFmtParser.parse(code)

    @staticmethod
    def currency_of(code: str) -> str | None:
        """The currency a code names, when it is certain; None otherwise.

        For a code `parse` does not describe (`[$NZ$-1409]#,##0.00`,
        `#,##0.00 "€"`), so the reader can say which currency it is beside the
        code it keeps. `"kr"` alone is four countries' sign and names none.
        """
        found: str | None = None
        for sign, locale in _scan(code)[1]:
            iso = NumFmtParser.iso_of(sign, locale)
            if iso is None or iso == found:
                continue
            if found is not None:
                return None  # two currencies: it names neither
            found = iso
        return found

    @staticmethod
    def iso_of(sign: str, locale: str | None = None) -> str | None:
        """The ISO code of one currency sign, or None when it does not settle one.

        `locale` is the LCID beside it (`1409` in `[$$-1409]`), when there is one.
        """
        sign = sign.replace("\u00a0", " ").replace("\u202f", " ").strip(_PHP_TRIM)
        if sign in _ISO_4217:
            return sign
        if sign in _SYMBOL_TO_ISO and not (sign in SHARED_SIGNS and locale is not None):
            return _SYMBOL_TO_ISO[sign]
        if locale is None:
            return None
        iso, signs = _LOCALE_SIGNS.get(locale.lstrip("0").upper(), (None, ()))
        return iso if sign in signs else None


def _written_currency(code: str) -> str | None:
    """The currency of a code in the shape NumFmtBuilder writes, or None."""
    if code.startswith('"'):
        end = code.find('"', 1)
        if end == -1:
            return None
        text = code[1:end]
        if text not in _SYMBOL_TO_ISO and _LETTERS.fullmatch(text) is None:
            return None
        iso, token = _SYMBOL_TO_ISO.get(text, text[:3]), code[: end + 1]
        # `"CHF "#,##0`: the writer has a sign for this one, so it would show as
        # something else (`CHF5`, `$5` for `"USD "`). The code is kept.
        if text not in _SYMBOL_TO_ISO and (iso == "CNY" or iso in _SYMBOL_TO_ISO.values()):
            return None
    elif code.startswith("[$¥-804]"):
        iso, token = "CNY", "[$¥-804]"
    else:
        return None

    # Three letters are a currency when they are a known one, or when the code is
    # exactly the two sections the writer emits for any code.
    rest = code[len(token):]
    body = _BODY.match(rest)
    if body is None:
        return None
    negative = rest[body.end():]
    if negative == "":
        return iso if iso in _ISO_4217 else None
    return iso if negative == ";-" + token + body.group(0) else None


def _scan(code: str) -> tuple[str, list[tuple[str, str | None]]]:
    """One pass over a code: `(bare, signs)`.

    `bare` is the code without its literal text, padding and brackets; `signs` is
    every candidate for a currency sign in the first section, with the locale
    written beside it.
    """
    bare: list[str] = []
    signs: list[tuple[str, str | None]] = []
    first = True
    i, length = 0, len(code)
    while i < length:
        ch = code[i]
        if ch in ('"', "["):
            end = code.find('"' if ch == '"' else "]", i + 1)
            if end == -1:
                break
            text = code[i + 1 : end]
            if ch == "[" and text != "" and text.lower().strip(text[0].lower()) == "" and text[0] in "hmsHMS":
                bare.append(text)  # elapsed time, `[h]:mm`
            elif first:
                if ch == '"':
                    signs.append((text, None))
                elif text.startswith("$"):
                    # Excel always writes the locale. Without one a shared sign
                    # (`[$$]`) has not said whose it is.
                    sign, _, locale = text[1:].partition("-")
                    signs.append((sign, locale))
            i = end
        elif ch in ("_", "*"):
            i += 1
        elif ch == ";":
            first = False
            bare.append(ch)
        else:
            escaped = ch == "\\"
            sign = code[i + 1 : i + 2] if escaped else ch
            if sign != "" and sign in "$€£¥₹₩":
                if first:
                    signs.append((sign, None))
                if escaped:
                    i += 1
            elif escaped:
                i += 1
            else:
                bare.append(ch)
        i += 1
    return "".join(bare), signs


def _looks_like_date(code: str) -> bool:
    # Quoted literals and [locale] prefixes first -- "Monday" is not a date
    # token and `[$-409]` is not a month.
    return _DATE_TOKEN.search(_scan(code)[0]) is not None


def _has_time_component(code: str) -> bool:
    stripped = _scan(code)[0]
    # `mm:` is minutes, not months, whenever a colon follows it.
    return _TIME_TOKEN.search(stripped) is not None or "mm:" in stripped.lower()


def _decimals_after(code: str) -> int:
    match = _DECIMALS.search(code.split(";")[0])
    return len(match.group(1)) if match else 0
