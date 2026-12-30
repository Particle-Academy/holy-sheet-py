"""The shared fixture table the parity + determinism suites run over.

Ported from `holy-sheet-js/tests/parity.test.ts`, with two additions this port
needs and the Node table lacks -- see `numericHazards` and `wide` below.

Every fixture pins `meta` so `docProps/core.xml` is not a clock. Without it the
two runtimes stamp their own `gmdate()` and the part diff becomes a race
against the second boundary, which reads as a parity failure roughly once per
run and passes the rest of the time -- the worst possible test.
"""

from __future__ import annotations

from typing import Any

META = {"creator": "Parity", "created": "2024-01-01T00:00:00Z"}


def _wide_cells() -> dict[str, Any]:
    """30 columns of one row: A1 … Z1, AA1 … AD1.

    Pins the cell order within a row past column Z across all three engines:
    ascending column INDEX (A..Z, AA..AD), as OOXML requires. Until 2026-10-28
    every engine wrote these lexicographically (A, AA, AB, …, B, C), and
    Google Sheets silently dropped every cell after A1 in such a row. The fix
    landed in PHP, Node and Python together; this fixture's parts parity is
    what holds them together.
    """
    letters = [chr(65 + i) for i in range(26)] + ["AA", "AB", "AC", "AD"]
    return {f"{letter}1": {"value": index} for index, letter in enumerate(letters)}


SCHEMAS: dict[str, Any] = {
    "currencies": {
        "meta": META,
        "sheets": [
            {
                "name": "Money",
                "cells": {
                    "A1": {"value": 1234.5, "format": {"displayFormat": "currency", "currency": "NZD", "decimals": 0}},
                    "A2": {"value": 1234.5, "format": {"displayFormat": "currency", "currency": "CNY"}},
                    "A3": {"value": 1234.5, "format": {"displayFormat": "currency", "currency": "JPY", "decimals": 0}},
                    "A4": {"value": 1234.5, "format": {"displayFormat": "currency", "currency": "AUD"}},
                    "A5": {"value": 1234.5, "format": {"formatCode": '#,##0.00\\ "kr"'}},
                    "A6": {"value": 1234.5, "format": {"formatCode": "[$NZ$-1409]#,##0.00", "currency": "NZD", "bold": True}},
                },
            }
        ],
    },
    # The floor the parity suite checks itself against: if this one stops
    # producing parts, every other assertion in the file has quietly stopped
    # asserting too.
    "minimal": {
        "meta": META,
        "sheets": [{"name": "Sheet 1", "columns": [{"header": "A"}], "rows": [[1]]}],
    },
    # The numeric hazards, as an actual PARITY case rather than two per-engine
    # tables that happen to agree. Each row was a real shipped disagreement:
    #
    #   "1e5"    PHP 100000               JS 1        (parseInt stops at 'e')
    #   "2e-3"   PHP 0                    JS 0.002    (dot test -> (int))
    #   "1e21"   PHP 9223372036854775807  JS 1        (PHP_INT_MAX clamp)
    #   1e21     PHP 1000…0               JS "1e+21"  (not valid <v> content)
    #   1e300    PHP exact expansion      JS "1e+3"   (the trim ate the exponent)
    #
    # Python's own versions of the same traps are different and are covered
    # here too: `float()` accepts "inf"/"nan"/"1_000" where PHP's is_numeric
    # does not, `bool` is a subclass of `int`, and -- the one that needs a
    # fixture rather than an argument -- `f"{v:.14f}"` rounds half to EVEN
    # while PHP's `number_format` rounds half AWAY FROM ZERO. The last row
    # holds two exact ties at the 14th decimal (j/2**15 is the only shape of
    # double whose decimal expansion terminates in a 5 there), so a half-even
    # formatter fails this fixture instead of shipping.
    # An explicit `{value: <string>}` cell is text exactly as given; the same
    # strings bare in the next row are still coerced. Mirrored in
    # holy-sheet-js's parity suite.
    "explicitStrings": {
        "meta": META,
        "sheets": [
            {
                "name": "Explicit",
                "columns": [
                    {"header": "Explicit"},
                    {"header": "Number"},
                    {"header": "Currency", "type": "currency"},
                ],
                "rows": [
                    [{"value": "+1"}, {"value": "007"}, {"value": "1e5", "format": {"bold": True}}],
                    ["+1", "007", "1e5"],
                ],
            },
            {
                "name": "Sparse",
                "cells": {
                    "E1": {"value": "-0"},
                    "E2": {"value": "1.50"},
                    "E3": {"value": "=1+1"},
                    "E4": {"value": 42},
                },
            }
        ],
    },
    "numericHazards": {
        "meta": META,
        "sheets": [
            {
                "name": "Numbers",
                "rows": [
                    ["exponent strings", "1e5", "1E5", "1.5e3", "2e-3"],
                    ["magnitude past int range", "1e21", "99999999999999999999"],
                    ["large floats", 1e21, 1e300],
                    ["small + signed", 0.1, 1 / 3, -2.25, -0.0],
                    ["zero in optional positions", 0, "0", "007", ".5"],
                    ["ties at the 14th decimal", 3.0517578125e-05, 9.1552734375e-05],
                ],
            }
        ],
    },
    "sparse": {
        "meta": META,
        "sheets": [
            {
                "name": "Data",
                "cells": {
                    "A1": {"value": "Region"},
                    "A2": {"value": "North"},
                    "B1": {"value": "Revenue"},
                    "B2": {"value": 12000},
                    "B3": {"value": 9800.5},
                    "B4": {"formula": "SUM(B2:B3)"},
                    "C1": {"value": True},
                    "D1": {"value": "2024-03-15", "format": {"displayFormat": "date"}},
                },
            }
        ],
    },
    # A table AND explicit cells on one sheet. The cells overlay the table: B3
    # overrides the table's value and merges `bold` onto the currency column +
    # banded-row format beneath it; D1 lands where the table has nothing. Until
    # the fix this port returned early on `cells` and dropped the table.
    "cellsOverTable": {
        "meta": META,
        "sheets": [
            {
                "name": "Report",
                "columns": [
                    {"header": "Region"},
                    {"header": "Revenue", "type": "currency", "currency": "USD"},
                ],
                "rows": [["North", 100], ["South", 200]],
                "cells": {
                    "B3": {"value": 250, "format": {"bold": True}},
                    "D1": {"value": "Note", "format": {"italic": True}},
                },
            }
        ],
    },
    "rowOriented": {
        "meta": META,
        "sheets": [
            {
                "name": "Sales",
                "theme": "default",
                "columns": [
                    {"header": "Region", "type": "string"},
                    {"header": "Revenue", "type": "currency", "currency": "USD"},
                    {"header": "Margin", "type": "percent", "decimals": 1},
                ],
                "rows": [
                    ["North", 12000, 0.12],
                    ["South", 9800.5, 0.08],
                    ["East", 15000, 0.21],
                ],
                "totals": {"Revenue": "sum", "Margin": "avg"},
            }
        ],
    },
    # A column `format` code (holy-sheet 2.11.5): written as a custom numFmt,
    # with the type still deciding the value, through the totals row; and a
    # date formula whose cached value is the ISO string describe() now returns.
    "columnFormats": {
        "meta": META,
        "sheets": [
            {
                "name": "Loads",
                "theme": "default",
                "columns": [
                    {"header": "When", "type": "date", "format": "dd/mm/yyyy"},
                    {"header": "Weight", "type": "number", "format": '#,##0.000" kg"'},
                    {"header": "Ratio", "format": "0.0000"},
                ],
                "rows": [
                    ["2026-11-07", 1.5, 0.25],
                    ["2026-11-08", 2.25, 0.5],
                ],
                "totals": {"Weight": "sum"},
            },
            {
                "name": "Due",
                "cells": {
                    "A1": {"value": "2026-11-07", "format": {"displayFormat": "date"}},
                    "A2": {"formula": "A1+1", "computedValue": "2026-11-08", "format": {"displayFormat": "date"}},
                    "A3": {"formula": "A1+0.25", "computedValue": "2026-11-07T06:00:00Z", "format": {"displayFormat": "datetime"}},
                },
            },
        ],
    },
    "decorated": {
        "meta": META,
        "sheets": [
            {
                "name": "Decorated",
                "cells": {
                    "A1": {
                        "value": "Title",
                        "format": {
                            "bold": True,
                            "fontSize": 14,
                            "color": "#FF0000",
                            "textAlign": "center",
                        },
                    },
                    "A2": {
                        "value": "x",
                        "comment": {"text": "a note", "author": "Ada"},
                        "format": {"backgroundColor": "#FFFF00"},
                    },
                    "B2": {"value": "y", "format": {"borderBottom": "#000000"}},
                },
                "mergedRegions": [{"start": "A1", "end": "B1"}],
                "columnWidths": {0: 120, 1: 80},
                "frozenRows": 1,
                "frozenCols": 1,
            }
        ],
    },
    # CC-fancy-0012 (holy-sheet 2.13.0 / 0.12.0): every border style, per side,
    # beside the bare colour that still means thin and a thin object that must
    # dedupe with it. Mirrored in holy-sheet-js's parity fixtures.
    "borderStyles": {
        "meta": META,
        "sheets": [
            {
                "name": "Borders",
                "cells": {
                    "A1": {"value": "thin", "format": {"borderTop": "#000000"}},
                    "A2": {"value": "thin object", "format": {"borderTop": {"style": "thin", "color": "#000000"}}},
                    "B1": {"value": "medium", "format": {"borderBottom": {"style": "medium", "color": "#1F3A5F"}}},
                    "B2": {"value": "thick", "format": {"borderLeft": {"style": "thick"}}},
                    "C1": {"value": "dashed", "format": {"borderRight": {"style": "dashed", "color": "#C2410C"}}},
                    "C2": {"value": "dotted", "format": {"borderTop": {"style": "dotted", "color": "#10B981"}, "borderBottom": "#E5E7EB"}},
                    "D1": {
                        "value": "double box",
                        "format": {
                            "bold": True,
                            "borderTop": {"style": "double", "color": "#111827"},
                            "borderRight": {"style": "double", "color": "#111827"},
                            "borderBottom": {"style": "double", "color": "#111827"},
                            "borderLeft": {"style": "double", "color": "#111827"},
                        },
                    },
                    "D2": {"value": "default object", "format": {"borderLeft": {}}},
                },
            }
        ],
    },
    "multiSheet": {
        "meta": META,
        "sheets": [
            {"name": "One", "cells": {"A1": {"value": 1}}},
            {"name": "Two", "cells": {"A1": {"value": 2}, "A2": {"value": "two"}}},
        ],
    },
    "wide": {
        "meta": META,
        "sheets": [{"name": "Wide", "cells": _wide_cells()}],
    },
    # CC-fancy-0050: a schema naming an active sheet writes <workbookView
    # activeTab>, and reads back as {"index", "name"}. Mirrored in
    # holy-sheet-js's parity suite.
    "activeSheet": {
        "meta": META,
        "activeSheet": "Second",
        "sheets": [
            {"name": "First", "cells": {"A1": "first"}},
            {"name": "Second", "cells": {"A1": "second"}},
            {"name": "Third", "cells": {"A1": "third"}},
        ],
    },
    # Print setup + row heights: a height on a row with no cells, a fractional
    # height, and a literal "&" in the footer. Same document as the Node port's.
    "printSetup": {
        "meta": META,
        "sheets": [
            {
                "name": "Print",
                "cells": {"A1": {"value": "Title"}, "B2": {"value": 42}},
                "rowHeights": {"1": 32, "3": 20.5},
                "print": {
                    "orientation": "landscape",
                    "fitToWidth": True,
                    "footer": {"left": "Q3 & Q4", "right": "Page {page} of {pages}"},
                },
            }
        ],
    },
    # One page wide and tall. Same document as the Node port's.
    "printFitToPage": {
        "meta": META,
        "sheets": [{"name": "Fit", "cells": {"A1": {"value": "Title"}}, "print": {"orientation": "portrait", "fitToPage": True}}],
    },
    # Charts: every type, a cross-sheet range, a sheet with comments AND a chart
    # (rel ids), a coloured series, a formula cell with no cached value (no point
    # cached), and a default position. Same document as the Node port's.
    "charts": {
        "meta": META,
        "sheets": [
            {
                "name": "Q3 Revenue",
                "cells": {
                    "A4": {"value": "Region"},
                    "B4": {"value": "Revenue", "comment": {"text": "USD"}},
                    "A5": {"value": "North"},
                    "B5": {"value": 1250000.5},
                    "C5": {"value": 0.184},
                    "A6": {"value": "South"},
                    "B6": {"value": 980400.25},
                    "C6": {"value": -0.042},
                    "A7": {"value": "EMEA"},
                    "B7": {"value": 2100000},
                    "C7": {"value": 0.311},
                    "B8": {"formula": "SUM(B5:B7)"},
                },
                "charts": [
                    {
                        "type": "column",
                        "title": "Q3 revenue & growth",
                        "categories": "A5:A7",
                        "series": [{"name": "Revenue", "values": "B5:B7", "color": "#1F3A5F", "points": [{"index": 2, "color": "#C2410C"}]}],
                        "position": {"from": "E2", "to": "L18"},
                        "dataLabels": True,
                        "format": "$#,##0",
                    },
                    {"type": "bar", "categories": "A5:A7", "series": [{"name": "Growth", "values": "C5:C7"}], "dataLabels": True, "format": "0.0%"},
                    {"type": "line", "categories": "A5:A7", "series": [{"values": "B5:B8", "points": [{"index": 3, "color": "#111827"}]}, {"name": "Growth", "values": "C5:C7", "color": "#F97316"}]},
                    {"type": "pie", "categories": "A5:A7", "series": [{"values": "B5:B7", "points": [{"index": 0, "color": "#0F766E"}]}], "legend": False},
                ],
            },
            {
                "name": "Summary",
                "cells": {"A1": {"value": "See chart"}},
                "charts": [{"type": "column", "categories": "'Q3 Revenue'!A5:A7", "series": [{"values": "'Q3 Revenue'!B5:B7"}]}],
            },
        ],
    },
    # Data validation (holy-sheet 2.12.0 / 0.11.0): column rules and a sheet
    # list, every type, a cross-sheet and a same-sheet source, a quote in an
    # inline choice, escaped message text, a hidden dropdown arrow, and the
    # element's position between mergeCells and pageSetup. The same fixture as
    # PHP's DataValidationTest and holy-sheet-js's `dataValidations`.
    "dataValidations": {
        "meta": META,
        "sheets": [
            {
                "name": "Catalog",
                "columns": [
                    {"header": "SKU"},
                    {
                        "header": "Category",
                        "validation": {
                            "type": "list",
                            "source": "'Lists'!A1:A3",
                            "prompt": {"title": "Category", "text": "Pick a category."},
                            "error": {"style": "stop", "title": "Unknown category", "text": "Choose a category from the list."},
                        },
                    },
                    {"header": "Status", "validation": {"type": "list", "values": ["Draft", "Live", 'Retired "old"'], "showDropdown": True}},
                    {"header": "Qty", "type": "integer", "validation": {"type": "whole", "operator": "between", "min": 0, "max": 1000}},
                ],
                "rows": [
                    ["A-1", "Tools", "Draft", 3],
                    ["A-2", "Parts", "Live", 10],
                ],
                "mergedRegions": [{"start": "K1", "end": "L1"}],
                "print": {"orientation": "landscape"},
                "dataValidations": [
                    {"range": "E2:E500", "type": "decimal", "operator": "greaterThanOrEqual", "value": 0.5, "allowBlank": False,
                     "error": {"style": "warning", "text": "Below the minimum & then some <x>"}},
                    {"range": "F2:F500", "type": "date", "operator": "notBetween", "min": "2026-01-01", "max": "2026-12-31",
                     "error": {"style": "information"}},
                    {"range": "G2:G500", "type": "textLength", "operator": "lessThanOrEqual", "value": 40,
                     "prompt": {"text": "At most 40 characters."}},
                    {"range": "H2:H500", "type": "list", "values": ["Yes", "No", 7], "showDropdown": False},
                    {"range": "i2:I500", "type": "list", "source": "A20:A22"},
                    {"range": "J2", "type": "decimal", "operator": "lessThan", "value": 2.25},
                ],
            },
            {"name": "Lists", "cells": {"A1": "Tools", "A2": "Parts", "A3": "Kits"}},
        ],
    },
}
