# holy-sheet

[![Fancified](art/fancified.svg)](https://particle.academy)

Zero-dependency `.xlsx` **writer + reader + formula linter** for agentic document
creation. The Python mirror of PHP
[`particle-academy/holy-sheet`](https://github.com/Particle-Academy/holy-sheet)
and Node
[`@particle-academy/holy-sheet`](https://github.com/Particle-Academy/holy-sheet-js)
— same schema in, the same `.xlsx` out, whichever runtime you happen to be on.

```python
import holy_sheet

schema = {
    "sheets": [
        {
            "name": "Sales",
            "columns": [
                {"header": "Region", "type": "string"},
                {"header": "Revenue", "type": "currency", "currency": "USD"},
            ],
            "rows": [
                ["North", 12000],
                ["South", 9800],
            ],
            "totals": {"Revenue": "sum"},
        }
    ]
}

holy_sheet.write(schema, "sales.xlsx")      # -> {"path": …, "bytes": …, "sheets": 1}
data = holy_sheet.to_bytes(schema)          # bytes, for an HTTP response
```

<!-- fancy-agents-note:start -->
> **For agents.** This package is listed on the Fancy MCP catalog server at
> `https://ui.particle.academy/mcp` (streamable HTTP, no API key; MCP id `fancy-ui`),
> with install commands and docs, alongside the rest of the kit. How an agent
> installs and uses this package is in [AGENTS.md](https://github.com/Particle-Academy/holy-sheet-py/blob/main/AGENTS.md).
<!-- fancy-agents-note:end -->

## Reading user-supplied contents

For uploaded contents, select `source: "bytes"` in the reader's options; for CSV,
this means the text itself. A trusted local filename may use `source: "path"`;
a missing file is an error. Without the option, local guessing remains for
compatibility, but `scheme://` is never a pathname. The host must choose this
option, not the upload or the model. Byte-only Python readers already take
contents without guessing; this option applies to Python's `from_csv`.

## The schema is the point

That dict is the whole API. It is **declarative and emittable in one shot** —
an agent describes the workbook it wants and hands it over, rather than driving
a builder through forty calls and hoping the state machine agrees. There is no
`Workbook()` to construct, no `add_row()`, no cursor.

Which is why the input is a **plain `dict`, not a dataclass**. The validator is
the gate, not the type system:

```python
holy_sheet.validate(schema)            # [] means valid; otherwise structured errors
holy_sheet.validate_and_repair(schema) # fixes the unambiguous mistakes, reports what it fixed
holy_sheet.lint(schema)                # evaluates every formula, reports the broken ones
```

`validate_and_repair` exists precisely because models send slightly-wrong JSON:
a singular `sheet` key, `row` where `rows` belongs, an integer-keyed rows object,
`"1200"` where a number goes. A dataclass would move the gate into a constructor
and reject exactly the input the repairer is there to rescue. `holy_sheet.schema.types`
carries `TypedDict`s for editor autocomplete; they are documentation, not
constructors.

`lint` catches what an LLM actually gets wrong with formulas — referencing the
header row instead of the first data row, a string in arithmetic, a cell that
does not exist, a circular dependency — and says what to do about it:

```python
>>> holy_sheet.lint({"sheets": [{"name": "Q4", "rows": [
...     ["Region", "Annual", "Monthly"],
...     ["NA", 12000, {"formula": "B1*12"}],
... ]}]})
[{'sheet': 'Q4', 'address': 'C2', 'formula': 'B1*12', 'error': '#VALUE!',
  'hint': 'Arithmetic on a non-numeric cell: B1 = "Annual" (string) '
          'Did you mean B2? (it holds 12000)'}]
```

## The Agent API

Small ZIP64 archives from streaming writers are supported. The same configurable
archive limits apply to their actual sizes; inconsistent metadata is refused.

Module-level functions — no class to instantiate, no DI container:

| | |
|---|---|
| `validate(schema)` | structured errors `[{path, expected, got, value, hint}]`; `[]` is valid |
| `validate_and_repair(schema)` | `{schema, errors, repairs}` |
| `to_bytes(schema, *, formulas="promote")` | `bytes`; `formulas="explicit"` writes a bare `"=..."` string as text |
| `write(schema, path, *, formulas="promote")` | `{path, bytes, sheets}` — synchronous |
| `read(data, *, sheet=None, limits=None)` | schema, from xlsx or ods **bytes**, with `activeSheet: {index, name}` |
| `describe(path, *, sheet=None, limits=None)` | schema, from an xlsx or ods **path** |
| `rows(sheet, *, formulas="computed", max_cells=None)` | a read sheet as rows of values |
| `to_csv(table, options=None)` | `{text, report}`: one portable table as RFC 4180 CSV |
| `lint(schema)` | `[{sheet, address, formula, error, hint}]` |
| `from_array(rows, headers=None, sheet_name="Sheet 1", options=None)` | schema, with inferred column types |
| `from_csv(csv_or_path, options=None)` | schema, from CSV content **or** a path |
| `tool_definition()` | the JSON Schema, for LLM tool-use |
| `diff(a, b)` | the ops that turn schema `a` into `b` |
| `reduce(schema, op_or_ops)` | a new schema with the ops applied |
| `op_schema()` | the JSON Schema for one op |
| `equivalent(a, b)` | whether two schemas write the same workbook |
| `version()` | this package's version |

`tool_definition()` is byte-identical across all three engines and checksum-pinned
in each — drop it into an Anthropic `tool_use` block or an OpenAI function
definition and every backend describes the same tool.

Lower-level services are exported under their peer names for when you want to
inject them: `Validator`, `Repairer`, `Normalizer`, `FormulaLinter`, `Inference`,
`Theme`, `XlsxWriter`, `XlsxReader`, `OdsReader`, `FormatSniffer`, `ArrayBuilder`,
`CsvBuilder`, `CellAddress`, `SheetDiff`, `SheetReducer`, `SheetOpSchema`,
`SchemaException`, `UnsupportedFormatException`, `ArchiveRefused`,
`ReadLimitExceeded`, `SheetNotFoundException`, `OptionsInvalid`.

### Reading: one sheet, rows, and read limits

```python
import holy_sheet
from holy_sheet import ReadLimitExceeded

# Only the sheet you name is parsed. Names match exactly; an unknown one raises
# SheetNotFoundException, whose message lists every sheet.
schema = holy_sheet.read(data, sheet="Contacts")

# The sheet as rows of values in column order. A blank row in the middle is [],
# so rows[n - 1] is always row n; trailing blank rows are not padded. A formula
# gives its cached computedValue; formulas="formula" gives "=SUM(B2:B9)". A
# merged region's value is at its top-left cell only.
rows = holy_sheet.rows(schema["sheets"][0])

# The sheet the file opens on. Use it rather than assuming the first sheet.
holy_sheet.read(data)["activeSheet"]    # {"index": 1, "name": "Summary"}
# Writing "activeSheet": "Summary" makes that sheet open first.
```

### Untrusted text: `formulas="explicit"`

By default a bare string starting with `=` is written as a formula. When the
cell text is not yours (customer data in an export), that is formula
injection. `formulas="explicit"` writes such a string as text; only a
`{"formula": ...}` cell is a formula:

```python
holy_sheet.to_bytes(schema, formulas="explicit")
```

Only a cell with a formula in the file is a formula: a text cell whose string
starts with `=` reads as that text. An error cell (`t="e"`) reads as its error
string, e.g. `"#DIV/0!"`, and a formula's cached error comes back the same way in
`computedValue`. A macro-enabled `.xlsm` workbook is read; its macros are ignored.

A read is bounded by what the file expands into, not only its bytes:
`maxRows` (default 1,048,576, per sheet), `maxColumns` (16,384, per sheet),
`maxCells` (5,368,709, the workbook), `maxSharedStrings` (20,000,000) and
`maxDataValidations` (100,000, the workbook, every range a rule covers), in
`DEFAULT_READ_LIMITS`. Each is checked before what it counts is built. Override
any with a positive `int`; anything else (a `bool` included) is
`ArchiveRefused` with reason `read_limits`. The keys are PHP's, like the archive
limits'.

```python
try:
    holy_sheet.read(data, limits={"maxRows": 200000})
except ReadLimitExceeded as e:
    # e.limit "maxRows", e.max 200000, e.actual 250001, and str(e) for people:
    # "Spreadsheet refused: a sheet has 250,001 rows, over the limit of 200,000 rows (maxRows) by 50,001."
    ...
```

`ReadLimitExceeded` is an `ArchiveRefused` (reason `read_limit`). The archive
limits apply first: at the defaults a worksheet part over 64 MiB is refused,
which 10 mixed columns reach at about 120,000 rows. Since 0.13 they are set
through the same `limits`; see [Large workbooks](#large-workbooks). PHP and Node
take the same options and refuse with the same reasons and messages.

What a small file can multiply has limits of its own:

| Limit | Default | Counts |
|---|---|---|
| `maxRepeatedCells` | 250,000 | the whole workbook, additional cell copies; ODS hidden row/column repeats after clamping count n-1; each further use of an XLSX sheet part also counts its retained hidden-row and row-height records. Stored single rows/columns and the first use of stored XLSX row metadata are free. Hidden padding outside the occupied extent is not expanded or charged |
| `maxRepeatedTextBytes` | 268,435,456 (256 MiB), or `maxExpandedBytes` if you raise it past that | the whole workbook, UTF-8 bytes of text that cells share or repeat, once for each use: shared strings, repeated ODS text, ODS runs of spaces |
| `maxMergedRegions` | 100,000 | the whole workbook, a repeated ODS span once for each repeat |
| `maxColumnDefinitions` | 16,384, or `maxColumns` if you raise it past that | per sheet: `<col>` elements |
| `maxSheets` | 10,000 | the sheets the read is asked for |
| `maxStyles` | 50,000 | the whole workbook, every entry of its style lists. `.xlsx`: cell formats, cell style formats, named styles, fonts, fills, borders, number formats and differential formats, added up. `.ods`: the common and automatic styles. Raise it for a workbook you trust that has collected copies of its styles over the years |
| `maxStructureElements` | 500,000 | the whole workbook, every XML element that is not a cell, a string or a style: defined names, relationships, comments and their authors, hyperlinks, data validations, conditional formats, drawings, charts, rows without a cell, and elements the reader does not know, wherever they are. A part used twice counts twice. Raise it for a workbook you trust with very many comments or chart points |
| `maxElements` | 8,388,608, or 1 for 8 bytes of `maxPartBytes` if that is more | per part: XML elements, used or not |
| `maxOdsElements` | 2,500,000 | all unique parsed ODS parts together, before any XML tree, including empty cells, text paragraphs, styles and metadata; ODS templates are checked before classification too |
| `maxOdsAttributes` | 4,000,000 | all attributes in those ODS parts together, including namespace declarations; the per-element `maxAttributes` still applies |
| `maxAttributes` | 256 | per XML element, namespace declarations included |
| `maxNamespaceLookups` | 268,435,456, or 4 for each byte of `maxPartBytes`, or 1 for each byte of `maxExpandedBytes`, whichever is most | the whole file: for each XML element and attribute, the namespace declarations in scope there. An ordinary file needs up to about 2 for each byte of its XML |

The two ODS budgets are independent of XLSX and do not grow automatically when archive byte limits are raised. A parsed part counts once per read, even when template classification reads it first. Empty stored cells count too; an untyped text cell normally adds a paragraph element. Other limits (bytes, styles, rows, columns, cells and repeats) still apply, so these counts are not a promise that every workbook of that size fits. For a trusted large ODS, set `maxOdsElements` and `maxOdsAttributes` explicitly through `limits`; untrusted reads should also run with the host's own process memory and time budgets.


`maxCells` is 1 for 50 bytes of `maxExpandedBytes` when you raise that and the
result is more than the default, to 20,000,000.

### Large workbooks

Every limit a read enforces is a setting (0.13+), in `read()` and
`describe()`'s `limits`: `maxArchiveBytes` (default 64 MiB), `maxEntries`
(16,384), `maxPartBytes` (64 MiB), `maxExpandedBytes` (256 MiB),
`maxCompressionRatio` (1,000), `maxRows` (1,048,576), `maxColumns` (16,384),
`maxCells` (5,368,709), `maxSharedStrings` (20,000,000),
`maxDataValidations` (100,000), and the ten in the table above.
`DEFAULT_ARCHIVE_LIMITS` and `DEFAULT_READ_LIMITS` hold the defaults. The keys
are PHP's.

```python
holy_sheet.read(data, limits={"maxPartBytes": 160 * 1048576, "maxCells": 2_500_000})
```

A refusal names the limit to raise (`e.limit`, `e.max`, `e.actual`). The byte
limits are checked from the zip's central directory before anything is
inflated, and `describe()` refuses a file over `maxArchiveBytes` before reading
it. Rows, columns, cells and shared strings are counted by streaming each part
through expat with nothing built, before it is parsed, and the cell count stops
the moment it passes `maxCells`. Measured, 500,000 rows x 10 columns (a 275 MB
sheet part): refused at the defaults in 0.01 s at a 40 MiB process peak; with
the part limits raised and `maxCells` at 1,000,000, refused in 4.1 s at 591 MiB.

**Need less memory? Lower `maxPartBytes`.** It bounds what one sheet costs:
a sheet that fills a whole 64 MiB part takes about 1.3 GB here and about 2 GB in
PHP. The peak falls roughly in step with the limit:
`limits={"maxPartBytes": 16 * 1048576}` for about a quarter of it. What the sheets of a
workbook come to together is held by `maxExpandedBytes`.

Measured, CPython 3.13, Windows 11, one read per process, every limit raised to
admit the file (peak is the process's committed memory). PHP and Node are the
sibling packages on the same files.

| Rows x columns | Cells | Sheet part | Python | PHP | JavaScript |
|---|---|---|---|---|---|
| 100,000 x 10 | 1,100,010 | 59 MB | 19.6 s, 1.1 GB | 12.5 s, 1.6 GB | 7.1 s, 1.5 GB |
| 250,000 x 10 | 2,500,010 | 137 MB | 52.4 s, 2.4 GB | 26.4 s, 3.6 GB | 18.2 s, 2.9 GB |
| 500,000 x 10 | 5,000,010 | 275 MB | 98.4 s, 4.8 GB | 54.0 s, 7.2 GB | 38.6 s, 6.0 GB |
| 100,000 x 50 | 5,000,050 | 284 MB | 94.5 s, 4.9 GB | 59.8 s, 7.3 GB | 38.7 s, 6.1 GB |
| 1,000,000 x 10 | 10,000,010 | 553 MB | 180.8 s, 9.7 GB | over 12 GB (stopped) | refused: too long for one string |
| 300,000 x 50 | 15,000,050 | 865 MB | over 12 GB (stopped) | over 12 GB (stopped) | refused: too long for one string |
| 2,000,000 x 10 (two sheets) | 20,000,020 | 2 x 553 MB | over 12 GB (stopped) | over 12 GB (stopped) | refused: too long for one string |

"Stopped" is a run killed at a 12 GB cap; the stopped runs in the last two rows
were measured before the streaming count landed. By the per-cell figures, this
port would need about 19 GB and 6 minutes at 2,000,000 x 10 (an estimate).

Per cell this port costs about 1,015 bytes and 18 to 21 microseconds: the least
memory of the three and the slowest. A sheet part is about 55 to 58 bytes per
cell, so set `maxPartBytes` at roughly 60 bytes times the cells you want to
admit. It crosses 30 s at about 1,500,000 cells and 2 GB at about 2,000,000
(interpolated).

**Recommended:** about **1,500,000 cells** for a read in a request. For a
**large CRM export** in a background job, up to 2,500,000 cells: `maxPartBytes`
167,772,160 (160 MiB) and `maxCells` 2,500,000, the rest at their defaults;
expect about 50 seconds and 2.4 GB. Past that a read in memory is minutes and
gigabytes: that is where a streaming reader is needed, and this package does
not have one.

### CSV

`to_csv(table, options=None)` writes one portable table
(`{"rows": [{"cells": [{"t", "v", "colSpan"?, "rowSpan"?}]}]}`) as RFC 4180
CSV, byte for byte as PHP's `Exchange\Csv::toCsv()`, and returns `{"text",
"report"}`. Options are PHP's: `{"escapeFormulas": bool, "display": bool}`.
Formula-injection escaping is on by default: a string or error field starting
with a formula lead, including behind invisible or control characters, gets a leading `'` and is reported
`csv-escaped`. Turn it off only from host code, never from agent input.

### Borders

Each border side is a bare hex colour, which is a thin line, or
`{"style": ..., "color": ...}` with `style` one of `thin`, `medium`, `thick`,
`dashed`, `dotted`, `double`: `"format": {"borderBottom": {"style": "double", "color": "#111827"}}`.

### Reading OpenDocument spreadsheets

`read()` and `describe()` accept an OpenDocument spreadsheet (`.ods`) as well as
an `.xlsx`, and return the same schema for both, so a caller needs no branch on
the file type and no second library:

```python
schema = holy_sheet.describe("upload.ods")  # or upload.xlsx: same shape
```

The format is decided from the file's contents, never its name. Anything else
raises `UnsupportedFormatException` (a `RuntimeError`, with the declared
`mimetype` when there is one). What maps and what does not is listed in the PHP
package's [`docs/ReadPath.md`](https://github.com/Particle-Academy/holy-sheet/blob/main/docs/ReadPath.md#opendocument-spreadsheets-ods);
this port reads the same fixtures and is diffed against it.

### Versions as ops

An agent that edits a workbook needs a history, and hashing xlsx bytes cannot
keep a one-cell edit small: a zip changes nearly every byte. `diff` keeps each
version as the ops that restore it instead.

```python
ops = holy_sheet.diff(new, old)          # store these with the new version
old_again = holy_sheet.reduce(new, ops)  # equals `old`, key order aside
```

- **`reduce(a, diff(a, b))` equals `b`.** The ops are verified by replaying
  them; a sheet they cannot reproduce is replaced whole, and as a last resort so
  is the workbook.
- **Small edits stay small.** One changed cell is one `set_cell`. Rows and
  columns are aligned by content first, so an inserted row is one `insert_rows`
  plus its cells.
- **A save without a change records nothing.** Schemas that write the same
  workbook diff to `[]`: an authored columns/rows sheet and the cells
  `describe()` reads back from it, or a schema without `meta.created` and its
  written copy. `equivalent(a, b)` is that check on its own. Both schemas must
  be valid, because the check writes them.
- **No old results:** an edit removes the stored result (`computedValue`) of every formula that reads the changed
  cell, unless the ops bring the new one. The spreadsheet program calculates it when the file is opened.
- **`reduce` is pure.** Nothing passed in is modified, the result shares no
  mutable structure with it, and an op naming a sheet that is not there is
  skipped rather than raised.

The ops: `set_cell`, `set_range`, `set_workbook` (fancy-sheets' `SheetOp` shapes,
with its semantics: a `set_cell` without `formula` clears the formula and keeps
the format and comment, `null` clears those), `clear_cell`, `insert_rows`,
`delete_rows`, `insert_columns`, `delete_columns`, `add_sheet`, `remove_sheet`,
`rename_sheet`, `move_sheet`, `replace_sheet`, `set_merged_regions`,
`set_column_widths`, `set_frozen` and `set_meta`. `op_schema()` is the JSON
Schema for one of them, to validate stored ops or to hand an LLM as a tool.

Row and column ops move the positional metadata listed below; referring fields
and formula text are not rewritten. `rename_sheet` and `remove_sheet` do: what names the
sheet follows the new name, or says `#REF!`. After a column insert or delete, `columnWidths` has
integer keys, the keys `describe()` returns, even where the schema came from
JSON with string keys.

**The same input gives the same ops, in the same order, as PHP's
`Agent::diff`**, so a history written by a Laravel app replays here and the
other way round. The parity suite runs the PHP package and compares op lists.

### Excel and LibreOffice templates (.xltx, .ots)

An `.xltx` is an `.xlsx` whose workbook part is declared a template; an `.ots`
is an `.ods` whose `mimetype` (and manifest root entry) says
`spreadsheet-template`. `read()` / `describe()` read both exactly as their twins
and add `"sourceKind": "template"` (also `Workbook.source_kind` from
`read_workbook()`). A document read has no `sourceKind` key, as before.

```python
holy_sheet.read(xltx_bytes)              # {..., "sourceKind": "template"}
holy_sheet.convert_template("b.xltx")    # .xlsx bytes ("document" | "template" | None = flip)
```

```
holy-sheet template:convert budget.xltx budget.xlsx
python -m holy_sheet template:convert budget.ods budget.ots --to=template
```

Conversion rewrites only the declaration: the content-type value in
`[Content_Types].xml`, or the ODF `mimetype` entry plus the manifest's root
`media-type` (ODF 1.3 requires the two to match). Every other member is copied
as its original zip record, byte for byte; `mimetype` stays first and stored.
Refused with `OfficeTemplateRefused` (a constant `reason`): macro-enabled
`.xltm` (`macro_enabled`; an `.xlsm` is never converted either) and a package
declaring a template of another family (`family_mismatch`).

Every read and conversion first passes the bounded archive guard PHP and Node
run: unsafe, duplicate or oversized members, ratio bombs, encryption, zip64 and
corrupt records raise `ArchiveRefused` with a constant `reason`.

## Moving between runtimes

The schema does not change. Only the call shape does.

| | PHP | Node / TS | Python |
|---|---|---|---|
| bytes | `Agent::toBytes($schema)` | `Agent.toBytes(schema)` | `holy_sheet.to_bytes(schema)` |
| write a file | `Agent::write($schema, $path)` | `await Agent.write(schema, path)` | `holy_sheet.write(schema, path)` |
| validate | `Agent::validate($schema)` | `Agent.validate(schema)` | `holy_sheet.validate(schema)` |
| repair | `Agent::validateAndRepair($schema)` | `Agent.validateAndRepair(schema)` | `holy_sheet.validate_and_repair(schema)` |
| lint formulas | `Agent::lint($schema)` | `Agent.lint(schema)` | `holy_sheet.lint(schema)` |
| read bytes | — | `Agent.read(bytes)` | `holy_sheet.read(data)` |
| read a path | `Agent::describe($path)` | `await Agent.describe(path)` | `holy_sheet.describe(path)` |
| from rows | `Agent::fromArray($rows, $headers)` | `Agent.fromArray(rows, headers)` | `holy_sheet.from_array(rows, headers)` |
| from CSV | `Agent::fromCsv($csvOrPath)` | `Agent.fromCsv(csv)` | `holy_sheet.from_csv(csv_or_path)` |
| tool schema | `Agent::toolDefinition()` | `Agent.toolDefinition()` | `holy_sheet.tool_definition()` |
| diff two schemas | `Agent::diff($a, $b)` | `Agent.diff(a, b)` | `holy_sheet.diff(a, b)` |
| apply ops | `Agent::reduce($schema, $ops)` | `Agent.reduce(schema, ops)` | `holy_sheet.reduce(schema, ops)` |

Three differences worth knowing, each deliberate:

- **`write` is synchronous.** PHP's is; Node's is `async` only because browsers
  have no synchronous filesystem, which is not a constraint Python shares.
- **`from_csv` accepts a path as well as content**, following PHP. Node takes
  content only, because it targets browsers.
- **`read` takes bytes and `describe` takes a path**, which is Node's split
  rather than PHP's path-only reader. Bytes are the better primitive: an upload,
  a response body and a file all work.

## What it writes

Multiple sheets · inline-string text cells · deduplicated
fonts/fills/borders/numFmts in `styles.xml` · merged regions · column widths ·
frozen panes · comments (`comments1.xml` + `vmlDrawing1.vml`) · formulas with
optional cached values · symbolic totals (`{"Revenue": "sum"}` becomes
`SUM(B2:B4)`) · four themes · data validation (dropdowns and bounds).

### Data validation (dropdowns)

A rule on what a person may type into cells: a dropdown, or a bound on a whole
number, a decimal, a date or a text length, with an optional input prompt and
error alert. Set it on a column to cover that column's data rows, or list it on
the sheet with a `range` (the form a template uses, running past its sample
rows):

```python
holy_sheet.write({
    "sheets": [
        {
            "name": "Catalog",
            "columns": [
                {"header": "SKU"},
                {"header": "Status", "validation": {"type": "list", "values": ["Draft", "Live", "Retired"]}},
            ],
            "rows": [["A-1", "Draft"]],
            "dataValidations": [
                {"range": "C2:C500", "type": "list", "source": "'Lists'!A1:A20",
                 "prompt": {"title": "Category", "text": "Pick a category."},
                 "error": {"style": "stop", "title": "Unknown category", "text": "Choose from the list."}},
                {"range": "D2:D500", "type": "whole", "operator": "between", "min": 0, "max": 1000},
                {"range": "E2:E500", "type": "date", "operator": "greaterThanOrEqual", "value": "2026-01-01"},
            ],
        },
        {"name": "Lists", "cells": {"A1": "Tools", "A2": "Parts"}},
    ],
}, "catalog-template.xlsx")
```

`type` is `list`, `whole`, `decimal`, `date` (`YYYY-MM-DD`) or `textLength`. A
`list` takes `values` (inline) or `source` (a range, on this sheet or another),
never both; inline choices cannot contain a comma and must fit in 255 characters
joined by commas, Excel's limit, which `validate()` enforces. Every other type
takes `operator` (default `between`): `between` / `notBetween` take `min` and
`max`, the rest take `value`. Optional: `allowBlank` (default true),
`showDropdown` (lists, default true), `prompt: {title, text}`,
`error: {style: "stop" | "warning" | "information", title, text}`. The written
part is byte-identical to the PHP package's. `read()`
returns them the same way, one rule per range, from an
`.xlsx`. What the schema cannot say (a custom formula, a time, a computed list) is
left out.

Exactly those parts and no others — no `sharedStrings.xml`, no `calcChain.xml`,
no `theme1.xml`. Those are the classic sources of xlsx diff noise and every
engine in this family deliberately skips them. Output is **deterministic**: the
same input produces the same bytes, always.

## No dependencies, permanently

`zipfile` and `xml.etree` are standard library and are generic infrastructure.
There is deliberately no `openpyxl`, no `xlsxwriter`, no `lxml`.

This is not minimalism for its own sake. **The schema model is the product**, and
an all-in-one spreadsheet library would own it — along with the XML layout, which
*is* the cross-runtime contract. The three engines agree at the level of part
bytes: attribute order, self-closing style, the absence of inter-element
whitespace, `&apos;` rather than `&#39;`. A library owns every one of those
decisions and cannot be talked out of them, so `tests/test_parity_php.py` — which
runs the PHP engine as a subprocess and diffs each OOXML part — would fail on the
first fixture.

Reading is different: `xml.etree` does that work, because nothing is serialised
there.

## Install

```bash
pip install fancy-holy-sheet
```

Requires Python 3.11+. Working on the package itself? See
[CONTRIBUTING.md](CONTRIBUTING.md).

The existing `diff` exception still applies: a metadata-only difference on an
empty row can give no ops when both schemas write the same workbook, even if
later edits would reveal that difference.

## Hidden content when editing a workbook

Keep `state`, `hiddenRows` and `hiddenColumns` exactly as `read()` returned
them. Do not add them unless the user asked for something to be hidden.
`state` is `visible` (the default), `hidden` or `veryHidden`; readers omit the
default. Rows use 1-based numbers through 1048576; columns use 0-based indexes
through 16383, as `columnWidths` does. Empty hidden lists are omitted.

XLSX and ODS reads keep hidden sheets, rows and columns. ODS represents a hidden
sheet as `hidden`, without Excel's separate `veryHidden` state. Reads clamp
hidden indexes to the area occupied by cells or merges, matching PHP. Writing
keeps all valid indexes supplied by the app, including ones outside that area.
At least one sheet must be visible, and an explicit `activeSheet` must name a
visible sheet. A hidden first sheet does not become the active tab by default.

`rows()` remains a raw data view, including hidden cells. Inspect the read
metadata when deciding which content to show. A partial read of a hidden sheet
is not a whole writable workbook; merge it back into its workbook first.

## Structural edit positions

Row and column insertion/deletion moves cells and their comments, merged
regions, column widths, hidden row/column indexes, row heights, explicit chart
anchors and the target ranges of data validations. Insertion inside a target
range grows it; a partial deletion shrinks it; a wholly deleted validation
target removes its rule. Chart anchors are rectangle corners: a partial cut
leaves at least a one-cell span. If both corners are deleted, the chart keeps
its previous span at the deletion boundary, moving back when necessary to fit
inside the grid.

These operations do **not** rewrite formula text, chart source ranges,
validation sources, defined names or table references. Supply those changes
explicitly in the same edit batch. Frozen panes and unknown fields stay as
supplied. The existing stored-result invalidation still applies after the batch.

The linter accepts Unicode letters in unquoted sheet qualifiers and finite
scientific literals such as `1E5` and `1.5e-2`. Other Unicode expression syntax
is unchanged. The existing address parser guards remain 40 characters and 12
column letters; this change adds no new grid restriction.

## Agent guide

The package ships a guide for models that build workbooks, returned by
`holy_sheet.guide()`. How an agent uses it is in [AGENTS.md](AGENTS.md).

## The rest of the family

`holy-sheet` writes spreadsheets. Its siblings write the other two formats an
agent gets asked for, with the same declarative-schema shape:

- **[dark-slide](https://github.com/Particle-Academy/dark-slide)** — `.pptx`
- **[last-word](https://github.com/Particle-Academy/last-word)** — `.docx`

Part of the [Fancy Dev Kit](https://ui.particle.academy).

---

## ⭐ Star Fancy Dev Kit

If this package is useful to you, a quick ⭐ on the repo really helps us build a
better kit. Thank you!
