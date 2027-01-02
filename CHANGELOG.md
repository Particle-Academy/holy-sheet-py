# Changelog

All notable changes to this project are documented here.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

**Pre-1.0: breaking changes land in MINOR releases.** Until `1.0.0`, a bump from
`0.1.x` to `0.2.0` may change or remove API. Pin accordingly, and read the entry
before upgrading — every breaking change here says what you have to DO, not just
what moved.

## [Unreleased]

## [0.19.3] - 2027-01-02

### Security

- The CSV formula guard now also covers cells that start with invisible or control characters.

### Fixed

- Files whose writer streams its output (small ZIP64 archives) open again.

## [0.19.2] - 2027-01-01

### Security

- A small crafted spreadsheet could use far more memory than its size. Reads
  now enforce the configured budget for metadata as well as repeated cells.
  **Consumer action:** upgrade if you read files from others. Raise a limit
  only when the application deliberately needs a larger read budget.

### Fixed

- Reading and saving a workbook no longer makes hidden or veryHidden sheets,
  hidden rows or hidden columns visible. **Consumer action:** re-hide affected
  sheets, rows and columns in files already saved by earlier versions; restore
  their visibility settings from an original file. Keep the flags `read()`
  returned when editing; add them only when the user asks to hide content.
- Readers now choose the first visible sheet when a file selects a hidden tab,
  so a read can be written back. App-supplied hidden active sheets still refuse.
  **Consumer action:** none.
- Row and column edits now keep hidden rows/columns, row heights, chart anchors
  and data-validation targets in position. Deleted validation targets remove
  their rules; charts remain, including when their anchors are deleted.
  **Consumer action:** remove manual repositioning for these fields. Continue
  supplying changes to formulas and referring ranges explicitly.
- Valid formulas using unquoted Unicode sheet names or finite scientific
  constants no longer report a syntax error. **Consumer action:** none.

## [0.19.1] - 2027-01-01

### Fixed

- **`reduce` no longer leaves old numbers in formulas.** After an edit to a cell,
  every formula that read it, directly or through other formulas, kept the result
  from before the edit, and the written file held that old number. Now `reduce`
  removes those results, and the spreadsheet program calculates them when the file
  is opened. The same goes for a sheet that is renamed, removed, added or replaced,
  and for rows and columns that are inserted or deleted. A formula whose inputs
  can't be known from its text (`INDIRECT`, `OFFSET`, `NOW`, a table, another
  workbook) loses its result on any change. Nothing is calculated here.
  **Consumer action:** none. A formula without a stored result (`computedValue`) is
  now possible after an edit, so code that reads one should expect it to be missing.
- `diff` also lists the results that changed inputs would remove, so
  `reduce(a, diff(a, b))` still equals `b`. A diff of a changed input can have one
  more `set_cell` for each formula that depends on it. Stored diffs still apply; a
  diff made by an earlier version leaves those results out.
- One edit to a very large sheet takes longer, because the formulas have to be followed: about a second more
  with 50,000 formulas.
- A long list of edits to one sheet is applied much faster: the cells were copied
  for every single edit.

## [0.19.0] - 2026-12-31

### Security

- **BREAKING (in a minor): an OpenDocument spreadsheet (`.ods`) may hold at most 2,500,000 elements and
  4,000,000 attributes.** The reader had no total for either, so a small `.ods` file from a stranger could
  use up the server's memory. Now both are counted over the whole file before anything is built, and a file
  over a limit is refused with `ReadLimitExceeded`. Upgrade if you read files from other people. **Consumer action:** trusted files above these defaults need explicit `limits.maxOdsElements` / `limits.maxOdsAttributes` overrides. XLSX defaults and the existing repeat limits are unchanged.

### Fixed

- Reading long ODS text retains bounded chunks instead of one allocation per character; text, whitespace and mixed-content order are unchanged. **Consumer action:** none.

- Large XLSX worksheet reads use less memory by discarding completed XML
  fragments and compacting internal cell records. Returned cell dictionaries
  remain independently editable, with the same limits and refusal messages.
  **Consumer action:** none.

## [0.18.0] - 2026-12-31

### Security

- **BREAKING (in a minor): a workbook may define at most 50,000 styles.** The reader
  built every style a file defines, used or not, without a limit, so a small file
  from a stranger could use up the server's memory. Now the styles are counted
  first (fonts, fills, borders, number formats, cell formats and named styles
  together), and a file over the new limit `maxStyles` is refused with
  `ReadLimitExceeded` before they are built.
  **Consumer action:** upgrade if you read files from other people; there is nothing
  to set. If a workbook you trust is refused, raise the limit for that read:
  `read(data, limits={"maxStyles": 200_000})`.
- **BREAKING (in a minor): a workbook may hold at most 500,000 elements that are not
  cells, strings or styles.** Defined names, comments, hyperlinks, data validations,
  conditional formats, drawings, charts and content the reader does not know had no
  total, and used memory the same way. Now they are counted together, for the whole
  workbook, before they are built, and a file over the new limit
  `maxStructureElements` is refused with `ReadLimitExceeded`. Cells do not count, so
  a sheet full of data is not affected. A workbook of 50 sheets with 5,000 comments,
  10,000 hyperlinks and 20 charts of 5,000 points each reads as before.
  **Consumer action:** upgrade if you read files from other people; there is nothing
  to set. If a workbook you trust is refused, raise the limit for that read:
  `read(data, limits={"maxStructureElements": 2_000_000})`.
- **You can now say whether the reader is given contents or a file name.** `from_csv`
  accepted either in one argument and guessed which it was, so text sent by a user
  could be taken for the name of a file on the server. The new option `source` settles
  it: `bytes` is always contents, `path` is always a local file, and a missing file is
  an error. Without the option the package still guesses, but never treats an address
  such as `https://` as a file name.
  **Consumer action:** pass `source="bytes"` wherever the contents come from a user. Code that
  reads its own trusted files can stay as it is, or pass `path`.

### Fixed

- `write()` now refuses malformed `mergedRegions` before writing instead of
  silently losing a merge. Validation names each invalid entry or address and
  shows the required `{"start":"A1","end":"D1"}` shape. Use a list of these
  objects with valid A1 addresses;
  `validate_and_repair()` reports ambiguous merges without guessing a repair.
  Readers omit malformed merge addresses from external files so their output
  remains writable.

## [0.17.0] - 2026-12-30

### Fixed

- A comment that begins `<!-->` ends at the next `-->`, as XML says. Nothing to do.

### Security

- **BREAKING (in a minor): a file with an XML part in an encoding that spreadsheet
  files do not use is an `UnsupportedFormatException`.** Before, such a part was read
  or taken as missing, depending on the encoding. UTF-8, UTF-16, ISO-8859, Windows-125x,
  KOI8 and the usual Chinese, Japanese and Korean encodings are read as before.
  **What to do:** nothing; spreadsheet programs write UTF-8.
- **A small crafted `.xlsx` or `.ods` can no longer keep a read busy.** The limit
  on the attributes of one XML element (`maxAttributes`, 256) could be avoided, and
  the namespace declarations of a file had no limit. The first now holds whatever
  the rest of the file looks like. The second is new: `maxNamespaceLookups`, in
  `limits`, counts the declarations in scope at each XML element and attribute of the
  file. It is 268,435,456, or more when you raise `maxPartBytes` or
  `maxExpandedBytes`; an ordinary file is far below it. Both hold for every part a
  read or a template conversion parses, and are checked before it does. This
  package reads such a file quickly; it refuses it so that a file gets the same
  answer here as in the PHP package, where it did not. **What to
  do:** upgrade; there is nothing to set. If a file you trust is refused, raise the
  limit the refusal names, for that read.

## [0.16.0] - 2026-12-30

### Security

- **BREAKING (in a minor): a small crafted `.xlsx` or `.ods` can no longer make a
  read take unbounded time or memory.** A few hundred bytes could ask for millions
  of cells, merged regions or characters, and each was built before anything
  counted it. Everything a file can multiply is now counted first, and a read past
  a limit is a `ReadLimitExceeded` that names it. The new limits, each an option in
  `limits=`: `maxRepeatedCells` (250,000), `maxRepeatedTextBytes` (256 MiB),
  `maxMergedRegions` (100,000), `maxColumnDefinitions` (16,384 per sheet),
  `maxSheets` (10,000), `maxElements` (8,388,608 per part) and `maxAttributes` (256
  per element). The README says what each one counts. **What to do:** upgrade. If
  you read untrusted files, there is nothing to set. If a file you trust is now
  refused, raise the limit the refusal names, for that read.
- **BREAKING (in a minor): `maxCells` is 5,368,709 by default, down from
  20,000,000.** A cell takes some 500 to 700 bytes once read, so the old default
  let a file use more than 10 GB. The new one follows the bytes: 1 cell for 50 of
  `maxExpandedBytes`, to 20,000,000, so it grows when you raise that. A sheet of
  300,000 x 50 was refused at the defaults before (by `maxPartBytes`) and still
  is; with the byte limits raised to admit its 865 MB, `maxCells` admits it too.
  **What to do:** nothing for most files. If you read workbooks of more than 5
  million cells, set `maxCells` beside the byte limits; one of very short numbers
  can have more than 1 cell for 50 bytes.
- **BREAKING (in a minor): at most 250,000 cells that a file repeats instead of
  storing (`maxRepeatedCells`).** They have a limit apart from `maxCells` because
  they cost the file nothing: 540 bytes asked for 19 million. A sheet made in
  LibreOffice with one value or one row repeated over more than 250,000 cells is
  now refused, and the refusal names the limit. The empty rows and columns that
  spreadsheet programs repeat to the end of a sheet are not cells, and read as
  before. **What to do:** if you read such sheets, pass
  `limits={"maxRepeatedCells": ...}` with the number you need.
- A part that several sheets name costs its bytes again for each, toward
  `maxExpandedBytes`, and its cells count as repeated. Nothing to do.
- **BREAKING (in a minor): a part with more than 257 elements inside each other is
  malformed**, as it already was in the PHP package. Deeper ones ended in a
  `RecursionError`. **What to do:** nothing; no spreadsheet
  program writes them.
- Reading takes time that grows with the file, not with its square, for: column definitions that cover the same
  columns, column styles over many cells, chains of parent styles, number styles
  that refer to each other, one long number format used by many cell formats, and
  many merged regions in `rows()`.
  `from_csv()` does too, for a wide header over many short rows. The results are the
  same. Nothing to do.
- `rows()` counts a last row past 1,048,576 toward its `max_cells`, so one cell far down
  no longer returns millions of empty rows. Nothing to do.

## [0.15.0] - 2026-12-30

### Added

- **`read()` returns `format.formatCode`** for a number format in the file that no
  `displayFormat` describes (`0.000 "kg"`), and writing accepts it on a cell, as
  the PHP package already did. Before this the format was lost on reading.
  Nothing to do; a cell that only had such a format is now in the result.
- The JSON Schema for a cell's `format` lists `currency` and `formatCode`. Both
  were accepted and written before, but a caller held to the schema could not
  send them.

### Changed

- **BREAKING (what two ops do):** `rename_sheet` and `remove_sheet` now also
  change what refers to the sheet. See Fixed. What to do: nothing, if you apply
  an op once and keep the result. If you store op lists and replay them, a
  stored rename or removal now gives workbooks whose formulas follow, which
  the old replay did not; a later op in the list that writes the old formula
  still wins. If you corrected the formulas yourself after a rename, that code
  finds nothing left to correct.
- **BREAKING (in a minor): `read()` returns a currency only when the file names
  one.** An amount formatted with a sign that belongs to no single currency
  (`"kr"#,##0`, `"R$ "#,##0.00`), or with text that is not a currency at all
  (`"Qty "0`), used to come back as `displayFormat: "currency"` with no
  `currency`, which every consumer shows as US dollars. It now comes back as
  `formatCode`, the format exactly as the file has it, and is written back
  unchanged. **What to do:** if you look for `displayFormat === "currency"`,
  also handle a cell that has `formatCode` instead: show the value through that
  code, or as a plain number. Never fall back to dollars.
- **BREAKING (in a minor): the same for `.ods`.** A currency cell whose file
  names no currency comes back with a `formatCode` (or as a plain number when it
  has no sign at all). A `$` marked with a country reads as that country's
  dollar: New Zealand's was read as USD. **What to do:** as above.
- **BREAKING (in a minor): the value of a cell with `displayFormat: "date"` can
  carry a time.** It is `YYYY-MM-DD` for a whole day, as before, and
  `YYYY-MM-DDTHH:MM:SSZ` when the value in the file has a time of day. **What to
  do:** if you need the day alone, take the first 10 characters. If you give a
  time to a `date` cell and don't want it in the file, leave the time out: it
  used to be cut off for you.
- **BREAKING (in a minor): `read()` returns `displayFormat: "number"`,
  `"percentage"` or `"currency"` only for a format that shows a number exactly as
  they do.** `0` and `0.00` have no thousands separator, but came back as
  `number`, which has one: the year 2024 was saved again as 2,024. They come back
  as `formatCode` now, and so do codes with brackets or red for negatives
  (`#,##0;(#,##0)`, `"$"#,##0.00_);("$"#,##0.00)`), leading zeros, optional
  digits, or a percentage with a thousands separator or a space. `currency` is
  still beside the code when the code names one. The same goes for number and
  percentage formats in `.ods` files, which also lost the words around a number.
  **What to do:** where you look at `displayFormat`, handle `formatCode` too: show
  the value through the code, or as a plain number. In document exchange such a
  number has the format `{kind: "number"}` and is reported as
  `format-approximated`, as every `formatCode` is.
- **BREAKING (in a minor): Excel's built-in formats come back as what they
  are.** Ids 1, 2, 39 and 40 came back as `number` and now have a `formatCode`,
  as above. Ids 5 to 8, 11 to 13, 37, 38, 41 to 44 and 48 came back with no
  format and now have a `formatCode` too. For 5 to 8, 42 and 44, which show the
  currency of whoever opens the file, it is the same format without a sign: the
  file does not name the currency, and neither does `read()`. **What to do:** as
  above.
- **BREAKING (in a minor): `from_csv` makes a field a number only when writing that
  number gives the field back.** `007` became 7, a twenty-digit id became
  9223372036854775807 or lost its last digits, and `+15550100` and `1e5` became
  other numbers too. They are text now, and so is a field that begins with `=`,
  which became a formula when the result was written. `3.00` is the number 3, and
  its column has `decimals: 2`. **What to do:** a cell in `rows` can be an object
  now, `{"value": "007"}` for such text; read its value if you walk the rows yourself. To
  have a formula, set one on the cell. To compute with `1e5` or `+5`, convert it
  first.
- A Chinese yuan amount is written with the number format `[$¥-804]#,##0.00`
  instead of `"¥"#,##0.00`. It looks the same in a spreadsheet application. The
  yen has the same sign, and without the mark a yuan amount was read back as yen.
  Nothing to do, unless you compare the styles of written files.
- Tests: the fancy-conformance pin moved from 0.71.0 to 0.72.0 (dev-only). No runtime change; nothing to do.
- Tests: the fancy-conformance pin moved from 0.70.0 to 0.71.0 (dev-only). No runtime change; nothing to do.
- Tests: the fancy-conformance pin moved from 0.64.0 to 0.70.0 (dev-only). No runtime change; nothing to do.
- Tests: the CSV writer now runs the shared `exchange/csv` and
  `exchange/number-display` suites from `fancy-conformance` (56 rows, no
  disagreement with PHP or Node). Test-only; nothing to do.
- CI: the fancy-conformance pin moved v0.62.0 to v0.64.0 (CI checkout ref and `PINNED_SUITE_VERSION`). CI-only; no runtime change, nothing to do.

- Conformance fixtures 0.62.0: the shared-suite rows this port runs are now pinned at fancy-conformance 0.62.0 (was 0.46.0), in the CI checkout ref and `PINNED_SUITE_VERSION`. Test-only; no runtime change, nothing to do.
- Tests: the fancy-conformance pin moved from 0.72.0 to 0.75.0 (dev-only), and its
  `spreadsheet/*` suites run here. No runtime change; nothing to do.

### Fixed

- **A date keeps the layout of the file.** A date cell whose format is not the one
  this package writes (`d mmm yyyy`, `dd/mm/yyyy h:mm`, `h:mm AM/PM`) came back as
  `displayFormat: "date"` or `"datetime"` alone and was saved again as
  `yyyy-mm-dd`. It now has a `formatCode` beside the `displayFormat`, and the
  writer uses it, for `.ods` files too. Excel's two dates that follow the reader's
  own computer (formats 14 and 22) have no fixed layout, so they come back as
  `builtinFormat: 14` or `22` and are written as that. A date you give a
  `displayFormat` only is written as before. Nothing to do; to change how such a
  date is shown, replace the whole `format`.
- **Dropdowns and other data validations are read.** `read()` returns them as each
  sheet's `dataValidations`, in the shape it is written in, one rule for each range
  of cells. Until now a workbook that was read and saved had lost them. A rule this
  package has no name for (a custom formula, a time, a computed list) is left out,
  not guessed. A rule the file does not enforce comes back with
  `error: {style: "information"}`. `maxDataValidations` in `limits` sets how many
  a read accepts (100,000 by default). For `.xlsx` only. Nothing to do.
- A line break in a validation's prompt or error message is written so that a
  spreadsheet application shows it. It became a space. Nothing to do.
- **A currency written by its letters keeps its name.** A file with
  `"NZD "#,##0` came back with no currency, and the amount was then shown and
  saved again as US dollars. Every currency the writer can write now reads back:
  the letters of any currency, and `A$`, `C$` and `CHF`, which had the same
  fault. Files saved from such a reading by an earlier version do say dollars;
  read the original again if you still have it. `"CHF "#,##0.00` and `"USD "#,##0`,
  with a space, come back as `formatCode` with their `currency` beside it, because
  the writer's own format for those currencies looks different.
- **A very small number keeps its value.** `1.5e-20` was written as 0, and numbers
  below 0.005 could lose digits. Where that happened they are written with an
  exponent now, as spreadsheet applications write them. Every other number is
  written as before.
  Nothing to do.
- **`displayFormat: "text"` is written**, as the text format of a spreadsheet, so
  what is typed into that cell stays as typed. `decimals` without a
  `displayFormat` is written too (`0.00`, with no thousands separator) and comes
  back as that `formatCode`. Both were left out of the file. Nothing to do.
- A byte order mark at the start of a .csv is no longer part of the first header
  `from_csv` gives. Nothing to do.
- A number format with more than 10 decimal places comes back as `formatCode`. It
  came back with a `decimals` that `validate()` refuses. Nothing to do.
- **Excel's own currency formats keep their currency.** `[$NZD] #,##0.00`,
  `[$NZ$-1409]#,##0.00`, `#,##0.00 [$€-407]` and `#,##0.00 "€"` come back as
  `formatCode`, with `currency` beside it when the format is certain about it.
- **A date cell keeps its time of day.** A number such as 1234.5 in a cell
  formatted as a date came back as `"1903-05-18"`, and a time given for such a
  cell was dropped when it was written. Both keep the time now, for a formula's
  stored result and for `.ods` files too. How the cell is shown does not change.
- **Text in a date cell stays text.** `"TBD"` or `"007"` in a cell formatted as a
  date was written as day zero, 1899-12-30.
- A number too large or too small to be a date (a date format over 1e15) comes
  back as that number. Reading such a
  file raised an error.
- Elapsed time (`[h]:mm`, `[mm]:ss`) reads as `datetime`, as the other time
  formats do. It read as `date` and lost the time.
- A formula's stored text, true/false or error result is written with its type.
  It was written as if it were a number, which a spreadsheet application may
  report as damage. Nothing to do.
- A `%` inside text (`"5% "0`) no longer makes a number read as a percentage.
- `rename_sheet` left everything on the old name: `=Data!B1*2` went on asking
  for a sheet that was gone. Formulas on every sheet, chart ranges, the source
  of a dropdown, defined names and `activeSheet` now follow the new name, with
  quotes where the name needs them (`'Q1 data'!B1`). Text that mentions the
  sheet stays as it is.
- `remove_sheet` leaves `#REF!` where the sheet was read (`=#REF!B1*2`), as a
  spreadsheet application does, and drops the stored result of those cells.
  Before, a sheet added later under the same name was read in its place. A
  dropdown that took its choices from the removed sheet does not pass
  `validate()` until it has another source, as before.
- A formula with `#REF!` in it is reported by `lint()` as `#REF!`, with a hint
  that says so. It was `#NAME?`.
- A chart range on a removed sheet (`#REF!$B$1:$B$3`) is read and written as it
  is, not as a sheet called `#REF`.

### Security

- The decimal places an `.ods` file gives a number format are limited to 10. A
  hostile file could ask for billions, and writing the result again then used
  that much memory. Nothing to do.
- A number format made of many unclosed brackets no longer takes a time that
  grows with the square of its length to read (100,000 brackets took 9
  seconds in Node). Nothing to do.

## [0.14.1] - 2026-11-20

### Fixed

- **Workbooks with absolute relationship targets (openpyxl, LibreOffice and
  others) now read; a missing part now raises instead of being skipped
  silently.** The reader built every worksheet path as `"xl/" + target`, so
  openpyxl's `Target="/xl/worksheets/sheet1.xml"` became
  `xl/xl/worksheets/sheet1.xml`, was not found, and `read()` returned ZERO
  sheets with no error. Every relationship target now resolves per OPC
  (ECMA-376 Part 2): against the directory of the part that owns the
  relationship, or package-absolute when it starts with `/`, with `.` and `..`
  normalised (`RelsParser.resolve`). That covers the workbook's sheets, each
  sheet's comments and drawings, and each drawing's charts. Also fixed on the
  way:
  - a sheet's rels part is found from its ACTUAL part name
    (`xl/worksheets/_rels/<name>.xml.rels`), not positionally as
    `sheet{i+1}.xml.rels`, which handed each sheet another sheet's comments and
    charts whenever the tab order and the part names differed;
  - styles and shared strings are found through the workbook's relationships,
    falling back to `xl/styles.xml` / `xl/sharedStrings.xml` only when none is
    declared;
  - `TargetMode="External"` relationships (hyperlinks, linked files) are never
    read as parts (`RelsParser.is_external`).
- **Behaviour change: a relationship whose part is missing raises
  `MissingPartException`** (new, exported, a `RuntimeError` subclass carrying
  `part`, `source` and `rel_id`), as does a `<sheet>` whose `r:id` names no
  relationship. Before, the sheet, comments or chart was dropped silently. What
  to do: nothing for a well-formed file. If you read damaged packages on
  purpose, catch `MissingPartException` (or `RuntimeError`, which already caught
  a missing `xl/workbook.xml`). A sheet left out by `read(..., sheet=...)` is
  never opened, so its part is not required. The shared active-sheet cases for
  a missing sheet part moved from "fall back" to "raises". Mirrors PHP
  holy-sheet and Node, from the shared `tests/fixtures/rels-targets` fixtures.

## [0.14.0] - 2026-11-19

### Added

- **`read()` names the sheet the workbook opens on** (CC-fancy-0050):
  `read(data)["activeSheet"]` is `{"index": 1, "name": "Summary"}`, right after
  `sheets`, from the first `<workbookView activeTab>` (absent or not a
  non-negative integer: 0; past the last sheet: the last), or an `.ods` view's
  `ActiveTable`. The index counts the described sheets, so a sheet the reader
  skipped does not shift it. Left out when `sheet=` narrows the read, which is
  not the whole workbook. `describe()` returns it too. Mirrors PHP holy-sheet.
  Additive; a caller that ignores the key sees nothing change.
- **The writer takes `activeSheet`**, a sheet name or the object `read()`
  returns (its `name` decides), and writes `<workbookView activeTab>`. Naming
  the first sheet, or nothing, writes no `bookViews`, so existing output is
  byte-identical. The validator refuses an unknown name or a non-string with
  the usual structured error, the same one PHP and Node return.
- **Write option `formulas="promote" | "explicit"`** on `to_bytes()` and
  `write()` (CC-fancy-0050). `"promote"`, the default, is today's behaviour,
  byte-identical: a bare string starting with `=` is a formula. Under
  `"explicit"` that string is written as text, and only a `{"formula": ...}`
  cell writes `<f>`. Additive; the default is unchanged. **Use
  `formulas="explicit"` for untrusted data** (customer text in an export), where
  promotion is formula injection. Any other value raises `ValueError` before the
  schema is checked.
- Tests: `tests/test_active_sheet.py`, driven by the PHP repo's shared
  `tests/fixtures/active-sheet/cases.json`, with part-for-part parity against
  the PHP writer for every case (`scripts/php_tobytes.php` takes an optional
  options file), and an `activeSheet` fixture in the shared parity table. The
  tool schema and the agent guide describe both; their hash pins moved.

## [0.13.3] - 2026-11-19

### Fixed

- **A sheet with both a table and cells no longer drops the table.** A sheet
  with `columns` / `rows` AND `cells` used to write only the `cells`: the
  Normalizer returned early on `cells` and silently discarded `columns`,
  `rows`, `totals` and `theme`, while `validate()` reported nothing. The cells
  now overlay the table, as in PHP and Node: an explicit cell wins at its
  address, and its format is merged onto the one beneath it (a cell that sets
  only `bold` keeps the column's currency format and the row banding). The same
  schema now writes the same parts as PHP and Node, pinned by the
  `cellsOverTable` parity fixture and a Node cross-check. If you relied on the
  old drop, remove the table from that sheet.

- **Docs: an `.xlsm` is read; only an `.xltm` is refused.** The agent guide
  called an `.xlsm` a "macro-enabled template" that is "refused, never read".
  `read()` reads an `.xlsm` workbook's values and ignores its macros, as this
  changelog already said. The guide, README and `AGENTS.md` now also say that a
  text cell starting with `=` reads as text (only a cell with a formula is a
  formula) and that an error cell reads as its error string, e.g. `"#DIV/0!"`.
  New tests pin all three on workbooks built from raw XML. No code changed;
  nothing to do.

### Changed

- **CI: the lab-certificate gate verifies against the lab's rotated key list.**
  The lab's first signing key is retired: certificates it already issued still
  verify, and nothing new it signs ever can. Consumers do nothing.

- **Releases need a lab-run certificate.** `publish.yml` gains a read-only
  `lab-certificate` job that every publishing job needs: a tag is published only
  when the fancy-labs lab has certified that exact version and commit. Consumers
  do nothing; this changes how releases are cut, not what the package does.
- Rebranded the display name to Fancy Dev Kit (README and package description). Package names, the npm scope, URLs and the `fancy-ui` MCP id are unchanged.
- **Docs:** `AGENTS.md` is now the guide to using this package (install, its entries on the Fancy MCP catalog server, API essentials, traps). The contributor notes it held moved to `CONTRIBUTING.md`, and `CLAUDE.md` is now a symlink to it. The README points to the MCP server and to `AGENTS.md`. No code changed; nothing to do.
- CI: re-pin org third-party allowlist to 2614224

## [0.13.2] - 2026-11-10

### Fixed

- **`lint` reads a formula with a leading `=` the way `write` does** (PHP
  holy-sheet 2.14.2). The writer always stripped it (`"=A2*2"` was written
  `<f>A2*2</f>`), but the linter parsed the raw text and reported `#NAME?`
  "Syntax error: unexpected '='", so an agent following lint, ops, reduce, lint
  wrote `"=A2*2"`, was told it was broken, and looped. The stripping now happens
  once, in `Cell` (`Cell.canonical_formula()`), so every entry point sees the
  same text; `validate`, `validate_and_repair`, `reduce`, `diff` and
  `equivalent` already agreed and are pinned by tests. A lint issue's `formula`
  is now the canonical text (no leading `=`). Nothing to do as a consumer: a
  formula written either way writes the same bytes as before.
- `op_schema()` describes `set_cell.formula`: written without the leading `=`, a
  leading `=` accepted and stripped, byte-identical to PHP's. The agent guide
  says the same in its lint-and-fix section.
- Dev only: the ops parity suite lints a replayed `"=..."` formula in both
  engines (`scripts/php_ops.php` takes `reduceLint`) and requires both clean.

## [0.13.1] - 2026-11-10

### Changed

- **The agent guide (`guide()`) catches up with the PHP package's 2.10 to 2.14**
  (this package's 0.9 to 0.13). New: building a large or formula-heavy workbook
  in passes, checking after each; fixing only the cells a lint issue names
  (`lint` -> ops checked against `op_schema()` -> `reduce`), with a worked
  example; `diff`, `equivalent` and `validate_and_repair`; data validation;
  border styles; reading with `sheet` and `limits`, `rows`,
  `convert_template`, and refusals that name the limit. Byte-identical to the
  PHP package's copy (new SHA-256 in all three repos). **What to do:** nothing;
  guide text only, a patch.
- Dev only: `tests/test_agent_guide_covers_the_api.py` fails when an exported
  `holy_sheet.agent` function is not named in the guide (snake_case or its
  camelCase form) and not on its allowlist, where each entry carries its reason
  (`guide`, `version`). It failed on the old guide, which named none of 12.

## [0.13.0] - 2026-11-07

The port of PHP holy-sheet 2.14.0. Owner decision, 2026-11-07: "all
limitations need to be a config option so apps can build to their use case."
Every default stays where it was; an app can now set every limit a read
enforces. Same names, defaults, refusals and messages as PHP and Node, held to
PHP's cases (`read-options/cases.json`).

### Added

- **Every limit is configurable.** `read(data, limits=...)` and
  `describe(path, limits=...)` now take the archive guard's five limits beside
  the four read limits: `maxArchiveBytes`, `maxEntries`, `maxPartBytes`,
  `maxExpandedBytes`, `maxCompressionRatio`, `maxRows`, `maxColumns`,
  `maxCells`, `maxSharedStrings`. Until now `read()` and `describe()` opened the
  archive with no limits passed at all (`open_for_reading`), so a sheet part
  over 64 MiB (about 120,000 rows of 10 columns) could not be read whatever the
  app wanted. `DEFAULT_ARCHIVE_LIMITS` is now exported.
  **What to do:** nothing; every default is unchanged. To read a large export,
  raise the limits it needs; the README's "Large workbooks" section has the
  measured memory and time per row.
- **A refusal over a limit says which one.** `ArchiveRefused` now carries
  `limit`, `max` and `actual` (None when the refusal is not about a limit), and
  an `archive_limit` message names them: `Source archive refused: archive_limit
  (maxPartBytes is 67,108,864; this file needs at least 275,497,997)`.

### Changed

- **The read limits are now counted BEFORE the part is parsed, not after.**
  The worksheet was parsed into an element tree and counted afterwards, so with
  `maxPartBytes` raised, a 500,000-row upload grew to 4.8 GB before `maxCells`
  could refuse it. Rows, columns and cells are now counted by streaming the
  part through the same expat parser with a target that builds nothing
  (`stream_xml`), and the cell count refuses the moment the workbook passes
  `maxCells`; shared strings are counted the same way. Measured peak at
  refusal, 500,000 rows x 10 columns (a 275,497,997-byte sheet part):
  - at the **defaults**: refused by `maxPartBytes`, from the zip's central
    directory before anything is inflated, in 0.01 s at a **40 MiB** process
    peak;
  - with the part limits raised and `maxCells` at 1,000,000: refused by
    `maxCells` in 4.1 s at **591 MiB**, not 4.8 GB.
  A worksheet or shared-strings part cut off mid-document is counted up to the
  cut, so a truncated part over a limit is now refused; before, it parsed as
  malformed and read as empty, unseen by any limit.
  **What to do:** nothing; reads that succeeded still succeed with the same
  result. The stream replaces the old walk of the parsed tree, and measured
  4 to 8% more time on a full read (5,000,050 cells: 94.5 s against 87.6 s).
- **A bad limit setting names itself**: `read_limits (maxRows must be a
  positive integer)`, `archive_limits (maxPartBytes must be a positive
  integer)`, `read_limits (unknown limit "maxBogus")`. The reasons are
  unchanged. **What to do:** nothing, unless you compare `str(e)` exactly;
  compare `reason`.
- **`read()` and `describe()` open the archive once.** The format sniffer
  opened and inflated every part, then the reader opened them all again.

### Fixed

- **`describe(path)` read the whole file before checking its size.** It
  called `handle.read()` with no bound, so the archive guard's
  `maxArchiveBytes` only applied after the file was in memory. It now refuses
  before reading, as PHP and Node do, and reads no more than the limit.
  **What to do:** nothing.

## [0.12.0] - 2026-11-07

The port of PHP holy-sheet 2.13.0, approved in the change council as
CC-fancy-0012 and CC-fancy-0013 (owner, plus MOIC and Tynn, 2 of 2 each). The
same options, defaults, refusals and messages as PHP and Node, held to PHP's own
cases (`holy-sheet/tests/fixtures/read-options/cases.json`, run by
`tests/test_read_options.py`).

### Added

- **Read one sheet by name: `read(data, sheet="Contacts")`** (and
  `describe(path, sheet=...)`). Only that sheet is parsed. Names match exactly.
  An unknown name raises the new `SheetNotFoundException` (a `ValueError`) with
  `sheet`, `available` and a message listing every sheet. Works for `.ods` too.
  **What to do:** nothing; without `sheet` a read returns every sheet as before.
- **`rows(sheet, *, formulas="computed", max_cells=None)`: a read sheet as rows
  of values in column order.** A blank row in the middle is `[]`, so indexes are
  row numbers minus one; trailing blank rows are not padded. A formula gives its
  cached `computedValue` by default (None when none was cached);
  `formulas="formula"` gives the formula with its `=`. A merged region's value
  is at its top-left only. The view refuses past `max_cells` positions
  (`ReadLimitExceeded`) before it pads anything.
  **What to do:** nothing; it is new.
- **Border styles beyond thin.** A border side is a bare colour (thin, byte for
  byte as before) or `{"style", "color"}`, `style` one of `thin`, `medium`,
  `thick`, `dashed`, `dotted`, `double` (thin when omitted), `color` `#RRGGBB`
  (black when omitted). `validate()` reports a bad side at its path, with PHP's
  texts; `read()` gives a thin side back as the bare colour and another style as
  the object. Byte-identical to PHP (the `borderStyles` parity fixture). The
  shared JSON Schema gains a `Border` definition (new SHA-256 in all three
  repos).
  **What to do:** nothing. To use a style, give the side a dict.
- **`to_csv(table, options=None)`, a CSV writer matching PHP's
  `Exchange\Csv::toCsv()` byte for byte**, text and report: RFC 4180, CRLF line
  ends, formula-injection escaping on by default (a leading `=`, `+`, `-`, `@`,
  TAB or CR gets a `'`, reported `csv-escaped`; only host code should pass
  `{"escapeFormulas": False}`). Options and report keys are PHP's camelCase, so
  one JSON payload drives all three engines. Bad options raise the new
  `OptionsInvalid` (a `ValueError`). Held to PHP call for call by
  `tests/test_csv_parity_php.py` over `holy-sheet/tests/fixtures/csv/tables.json`.
  One deliberate difference: a table whose rows do not form a grid past the
  first bad row raises `TypeError` here, where PHP reads past its layout with a
  warning and writes a garbled row.
  **What to do:** nothing; it is new. Use it rather than joining fields
  yourself, which is how formula injection gets in.
- **Read limits on rows, columns, cells and shared strings**, through
  `read(data, limits={...})` / `describe(path, limits={...})`, with
  `DEFAULT_READ_LIMITS` exported: `maxRows` 1,048,576 and `maxColumns` 16,384
  (Excel's own sheet limits, per sheet), `maxCells` 20,000,000 (the workbook)
  and `maxSharedStrings` 20,000,000. The keys are PHP's camelCase, like the
  archive limits'. Each is checked before what it counts is built: a worksheet
  is counted from its parsed part before one cell exists, the shared-strings
  table before one string is rendered, an `.ods` repeat before it is expanded. A
  bad value (a `bool` included) or unknown key is
  `ArchiveRefused("read_limits")`. A refusal is the new `ReadLimitExceeded` (an
  `ArchiveRefused`, reason `read_limit`) with `limit`, `max`, `actual` and a
  message for people: `Spreadsheet refused: a sheet has 1,200,000 rows, over
  the limit of 1,048,576 rows (maxRows) by 151,424.` Why each default is what
  it is, and the measurements behind them (1,000,000 x 10 = 10,000,010 cells
  and 300,000 x 50 = 15,000,050 cells, both admitted), are in PHP holy-sheet's
  2.13.0 entry; this port measured 905 bytes per cell at its tracemalloc peak
  reading 1,100,010 cells.
  **Measured limits you will meet first.** Neither measured workbook can be read
  today, with or without this release: the archive guard refuses their worksheet
  parts (553 MB and 865 MB) against `maxPartBytes` of 64 MiB, so 10 mixed
  columns stop at about 120,000 rows. That is recorded here, not changed.
  **What to do:** nothing for an ordinary workbook. If you show refusals to
  people, catch `ReadLimitExceeded` (or keep catching `ArchiveRefused`) and show
  `str(e)`.

### Security

- **One `<col>` element could exhaust a read.** The column-width reader expanded
  `<col min="1" max="...">` one column at a time, so a 1.5 KB file with
  `max="2000000000"` ran a loop two billion iterations long. The default
  `maxColumns` now refuses it before the loop, and an `.ods` cell repeated
  across rows and columns is bounded by `maxCells`.
  **What to do:** upgrade if you read uploaded files.

## [0.11.0] - 2026-11-07

### Added

- **Data validation: dropdowns and bounds**, mirroring PHP holy-sheet 2.12.0. A
  sheet's `dataValidations` list (`{range, type, ...}`) and a column's
  `validation` (covering that column's data rows) write Excel data validation:
  `type: "list"` is a dropdown whose choices come inline from `values` or from
  cells through `source` (on this sheet or another); `whole`, `decimal`, `date`
  and `textLength` bound the entry with `operator` (`between`, `notBetween`,
  `equal`, `notEqual`, `greaterThan`, `lessThan`, `greaterThanOrEqual`,
  `lessThanOrEqual`) and `min` / `max` or `value`. `allowBlank`,
  `showDropdown`, an input `prompt` and an `error` alert (`stop`, `warning` or
  `information`) are optional. `validate()` reports a bad rule at its path in
  PHP's wording, including an inline list over Excel's 255-character limit;
  `validate_and_repair()` fixes only the case of a type, operator or error style,
  and never mutates the schema it is given. The worksheet part is byte-identical
  to PHP's (new `dataValidations` parity fixture). The reader does not return
  validations yet.
  **What to do:** nothing unless you want dropdowns. Workbooks without
  validations are written byte for byte as before. To add one, see the README's
  "Data validation" section; a template's dropdown usually belongs in
  `dataValidations` with a range past the sample rows, like `"B2:B500"`.

## [0.10.5] - 2026-11-07

Mirrors `particle-academy/holy-sheet` 2.11.5.

### Security

- **A `DOCTYPE` in any XML part now refuses the file, instead of reading as an
  empty part.** 0.10.4 stopped such a part from being expanded but read it as
  absent, so a worksheet carrying one came back as an EMPTY sheet, which a
  caller cannot tell from a sheet that holds nothing. `read()` and `describe()`
  of a file with a `DOCTYPE` in any part now raise `UnsupportedFormatException`
  (a `RuntimeError`), as one in `[Content_Types].xml` already did. A missing
  part is still just absent, and a part that is merely malformed, or in an
  encoding the parser cannot read, is handled exactly as before.
  **What to do:** nothing for real spreadsheets, which carry no `DOCTYPE`. If you
  read files you did not write and catch `RuntimeError` around a read, you
  already handle this; if you relied on such a file reading with empty sheets,
  it is now refused.

### Fixed

- **Workbooks in the 1904 date system read every date four years early.** The
  reader ignored `<workbookPr date1904="1"/>` and counted every serial from
  1899-12-30, so a date in such a file (older Mac Excel saves) came back 1462
  days too early. It now uses the 1904-01-01 epoch for that workbook.
  **What to do:** nothing. Dates in 1904-system files now read correctly; files
  in the default 1900 system read exactly as before. Writing one back produces
  the same dates in the 1900 system.
- **A rich inline string read as `None`.** A cell holding
  `<is><r><t>..</t></r></is>` lost its text. Its runs are now joined, exactly as
  a rich shared string's already were.
  **What to do:** nothing. Those cells now have their text.
- **BEHAVIOUR CHANGE: the cached value of a date-formatted formula is now an ISO
  string.** `computedValue` came back as the raw serial (`46334`) while the
  cell's own `value` was converted, so a date formula read as a number nobody
  wrote. It is now converted like `value`: `"2026-11-08"` for a date format,
  `"2026-11-08T06:00:00Z"` for a datetime one, in both xlsx and ods. Writing
  that output back turns it into the serial again, so `read()` output
  round-trips through `to_bytes()`.
  **What to do:** if your code reads `computedValue` of a date-formatted formula
  as a number, read it as an ISO date string instead (parse it, or check
  `isinstance(v, str)` first if you must handle both). Formulas that are not
  date-formatted are unchanged.
- **A column's `format` code was ignored.** The schema has documented
  `columns[].format`, a custom Excel number-format string that overrides the
  type-derived format, but the normalizer never read it. It is now written as a
  custom number format and applied to every cell in the column, including the
  totals row; the column `type` still decides the value (a `date` column's
  strings still become dates). A cell that sets its own `displayFormat` still
  wins. `validate()` now reports a `format` that cannot be written (not a
  string, empty, or longer than 255 bytes) at `sheets[i].columns[j].format`,
  with PHP's wording. Byte parity with PHP is pinned by a new `columnFormats`
  parity fixture.
  **What to do:** nothing, unless you set `format` on a column and relied on it
  having no effect. Remove it to keep the type-derived format.

### Changed

- **The shared conformance fixtures are pinned at 0.46.0** (were 0.34.0), in the
  test and in CI's checkout together. Re-run first: shared/decimal 18 passed, 0
  failed, 0 skipped, the same count as at 0.34.0. Test-only.
  **What to do:** nothing.

## [0.10.4] - 2026-11-04

### Security

- **The reader's `DOCTYPE` refusal now holds for every part of an xlsx or ods.**
  The earlier check did not cover every part as written, so a crafted file could
  define its own entities and have them expanded into the values and text the
  reader returned. No file contents were reachable this way and no external file
  was loaded. All parts now go through one gate, which behaves as PHP's does.
  **What to do:** upgrade if you read files you did not write. No code changes.
  Real spreadsheets carry no `DOCTYPE`, so they read as before. A refused
  `xl/workbook.xml` or ods `content.xml` still raises `RuntimeError`, and any
  other part is read as absent, as a malformed part always was.
- **A package whose `[Content_Types].xml` carries a `DOCTYPE` is now refused.**
  It was treated as declaring nothing, so the checks that depend on what a
  package declares did not run on it. Reading or converting one now raises
  `UnsupportedFormatException`, a `RuntimeError`.
  **What to do:** nothing, unless you catch `OfficeTemplateRefused` alone around
  a read.

### Fixed

- **A part declaring an encoding this parser cannot read no longer escapes the
  reader as a bare `ValueError`.** It counts as a refusal: an absent part, the
  `RuntimeError` above for the workbook part, or `UnsupportedFormatException` for
  `[Content_Types].xml`. PHP can decode some of these, so such a file reads there
  and not here.
- **Text that only looks like a `DOCTYPE` is no longer refused.** A shared string
  or chart title whose CDATA holds an HTML page near the start of its part was
  dropped along with the rest of that part. It now reads.

## [0.10.3] - 2026-10-28

### Fixed

- **Data loss in Google Sheets for sheets wider than 26 columns.** Cells within
  a row were written in string order of the column letter (`A, AA, AB, ..., B,
  C`) instead of the ascending column order OOXML requires. Google Sheets drops
  every cell in such a row after the first out-of-order one, silently: a row
  written `A1, AA1..AE1, B1..Z1` came back from a Sheets import/export holding
  only `A1`. Cells are now written `A..Z, AA, AB, ...`, byte-identical to PHP
  holy-sheet. LibreOffice 26.2 read both orders without loss; Excel was not
  measured. Sheets of 26 columns or fewer were never affected, and their bytes
  do not change.
  **What to do:** regenerate any file wider than 26 columns that was written by
  an earlier version and may be opened in Google Sheets. Nothing else changes:
  no API, schema or reader behaviour moved.

## [0.10.2] - 2026-10-28

### Fixed

`lint()` now follows Excel's formula semantics in the places below, ported from
PHP holy-sheet 2.11.1 (plus lazy `IF`, which all three linters gain together).
What you will notice: **fewer false `#NAME?` and `#DIV/0!` reports** on
formulas Excel accepts, and **some new true positives** on formulas Excel
rejects or errors on that the linter used to pass. `lint()`'s signature and the
issue shape `{sheet, address, formula, error, hint}` are unchanged. Nothing to
do unless you assert on the exact set of issues a formula produces. Error labels
and hint texts are byte-identical to PHP and Node.

- **`IF` evaluates only the branch it takes.** `=IF(A2=0,0,1/A2)` with A2 = 0
  used to lint as `#DIV/0!`; it now lints clean, as does any error in the
  untaken branch. That branch is still parsed, so a syntax error or an unknown
  function there is still `#NAME?`. An error in the condition still propagates,
  after the whole `IF` has been parsed. `IFERROR` is not in the linter's
  vocabulary and is still `#NAME?`.
- **`%` is postfix percent.** `=50%` is 0.5 and `=A1%` is A1/100; these used to
  lint as `#NAME?`. A binary `%` such as `=10%2`, which the linter used to
  evaluate as `10/100*2`, is now reported, because Excel rejects it.
- **`^` binds tighter than `*` and `/`.** `=2*3^2` is 18, not 36. It stays
  left-associative (`=2^3^2` is 64) and below negation (`=-2^2` is 4), as in
  Excel.
- **A doubled quote inside text is one quote.** `="a""b"` is the three
  characters `a"b`; it used to lint as `#NAME?`. A text literal that never
  closes (`="abc`) is now reported instead of passing.
- **IF reads its condition as Excel does.** Text is TRUE or FALSE only when it
  spells one of them, in any case: `"false"` used to count as TRUE. Any other
  text, `""` included, is now `#VALUE!` (a new true positive; it used to pass).
  An error in the condition now propagates instead of picking a branch.
- **LEN counts UTF-16 code units, as Excel does.** `=LEN("😀")` is 2, not 1:
  `len()` counts code points, and Excel (and PHP and Node) count a character
  outside the Basic Multilingual Plane as two.
- **Comparisons follow Excel's type order.** Numeric text is text, and Excel
  sorts text above every number: `="5">9` is TRUE and `="10"=10` is FALSE (both
  used to compare as numbers). Text compares without regard to case
  (`="a"="A"` is TRUE), logicals sort above text, and a blank cell equals 0,
  `""` and FALSE. An error on either side now propagates instead of being
  compared as text.
- **A `#NAME?` hint says which kind it is.** The label is still `#NAME?`, but
  every cause used to get one hint, "references an unknown function or has a
  syntax error". A malformed formula now gets `Syntax error: <what and
  where>...`; an unknown function gets `Unknown function VLOOKUP. ...`; a
  `#NAME?` inherited from another cell names that cell; and an exception inside
  the linter itself says it is a linter defect. Match on the hint's prefix if
  you need to tell them apart.
- **An unknown function is `#NAME?` wherever it sits.** `=IF(FALSE, FOO(1), 1)`
  used to pass, because the error was a value that IF discarded. Excel resolves
  names first, so it is `#NAME?` there and now here (a new true positive).
- **The tokenizer uses PHP's ASCII character classes.** A no-break space, or a
  letter such as `é` outside a text literal, is now a syntax error, as it is in
  PHP; Python's Unicode-aware `isspace` / `isalpha` accepted them. A digit
  such as `²` used to reach `float()` and fail inside the linter.

## [0.10.1] - 2026-10-27

### Fixed

- **An explicit `{"value": <string>}` cell is now written as a string,
  exactly as given**, matching PHP holy-sheet and holy-sheet-js.
  Numeric-string coercion used to run on the object form too, so
  `{"value": "+1"}` was written as the number 1, `{"value": "007"}` as 7 and
  `{"value": "1e5"}` as 100000: a phone prefix, zip code or part number lost
  its characters with no error. This applies in `rows` and in the sparse
  `cells` map, under any column type or number format, and to a `set_cell`
  op's `value`. Unchanged: a BARE string in a row or a `cells` entry is still
  coerced (`"+1"` is still 1) and a bare `"=..."` is still a formula; an
  object value that is already a number is still a number; and a string under
  a `date` / `datetime` display format is still converted to a date serial.
  `read()` returns such a cell as the same string. A new `explicitStrings`
  parity fixture compares the parts with the PHP engine.
  **What a consumer must do:** if you relied on `{"value": "100"}` becoming a
  number, pass the number (`{"value": 100}`) or the bare string (`"100"`).
  Otherwise nothing.

## [0.10.0] - 2026-10-27

### Added

- **Excel `.xltx` templates read, and `.ots` templates marked.** `read()` /
  `describe()` read an `.xltx` exactly as its `.xlsx` twin and add
  `"sourceKind": "template"`; an `.ots` (already read, unmarked) now says so
  too. `Workbook` gains `source_kind` (default `"document"`). Document reads are
  unchanged and carry no `sourceKind` key, so nothing to do unless you want to
  tell the two apart. Mirrors PHP and Node holy-sheet.
- **`holy_sheet.convert_template(data_or_path, to=None)`**, the `holy-sheet`
  console script and `python -m holy_sheet`: `template:convert <in> <out>
  [--to=document|template] [--force]` turns a template into its workbook twin
  and back. Only the declaration is rewritten: the workbook part's content-type
  value (OOXML), or the `mimetype` entry plus the manifest root's `media-type`
  (ODF 1.3 Part 2 section 3.3 requires them to agree). Every other zip member is
  copied as its original record, byte for byte; `mimetype` stays first and
  stored.
- `ArchiveRefused` and `OfficeTemplateRefused`, each with a constant `reason`.

### Changed

- **A macro-enabled template (`.xltm`) is now refused** with
  `OfficeTemplateRefused("macro_enabled")`; it used to be read as a workbook
  with its VBA silently ignored. So is an `.xltx` carrying a `vbaProject.bin`.
  An `.xlsm` still reads as before but is never converted.
- A package that declares a template of another family is refused with
  `family_mismatch` instead of being read as whatever its parts looked like.

### Security

- **Reads now pass the bounded archive guard PHP and Node already ran.** Every
  reader here opened uploads with a bare `zipfile.ZipFile` and inflated whatever
  the central directory declared: no ceiling on a part, the total or the
  compression ratio, and no refusal of unsafe or duplicate member names. They
  now go through `SourceArchive`, a stdlib-only port of PHP's validation: 64 MiB
  archive / part, 256 MiB expanded, 16,384 entries, 1000:1 ratio, coherent local
  and central records, CRC and exact sizes, bounded inflation. Refusals raise
  `ArchiveRefused` (a `RuntimeError`) with the same `reason` codes as PHP and
  Node. **What to do:** nothing for a well-formed workbook. Bytes that are not a
  zip still raise `UnsupportedFormatException`; a damaged zip that used to raise
  that (via `BadZipFile`) now raises `ArchiveRefused("archive_corrupt")`, as it
  does in PHP and Node, so catch `RuntimeError` if you caught both.

## [0.9.1] — 2026-10-19

### Fixed

- **A bar or column chart's value axis starts at zero** when every plotted value
  is zero or more. Left to the renderer, an axis over values like 90-97 started
  near 88, so a three-point gap read as a collapse; reviewers gated an
  agent-built deck for exactly that. A chart with a negative value, and a line
  chart, keep the renderer's own scaling. **What to do: nothing**; bar charts
  you already write now carry `<c:min val="0"/>` on the value axis.

## [0.9.0] — 2026-10-19

### Added

- **An agent guide ships with the package: `agent-guide/professional-workbooks.md`, and
  `holy_sheet.guide()` returns it.** What makes a workbook professional and the schema
  idioms that produce it, distilled from rubric-judged agent builds in the
  Fancy document lab: every rule in it moved a measured score. Give it to a
  model together with the JSON schema; it works with any agent loop. The same
  bytes ship in the PHP, Node and Python packages (a test in each pins the
  hash). **Nothing to do**; nothing else changed.

## [0.8.0] — 2026-10-19

### Added

- **`print.fitToPage`: one page wide AND tall.** `fitToWidth` scales a sheet
  to one page wide and lets it run as many pages tall as it needs, so the page
  break fell through the chart below a board summary in three of four
  agent-built workbooks reviewed. `fitToPage: true` scales the whole sheet,
  table, notes and chart, onto one sheet of paper.
- **`charts[].series[].points`: colour single points.** `[{"index": 2,
  "color": "#C2410C"}]` colours the one bar, slice or line marker the chart is
  about (index 0-based within `values`). Reviewers marked down every comparison
  chart whose bars were all one colour, because it did not say which bar
  mattered. Written as DrawingML data points, read back by `describe()` /
  `read()`, validated with a hint per point, and published in the schema.
- **Nothing to do**: a workbook that uses neither is byte-identical to before.

## [0.7.0] — 2026-10-19

### Added

- **`charts`: native Excel charts over cell ranges.** A sheet takes
  `charts: [{type, title?, categories?, series: [{name?, values, color?}],
  position?: {from, to}, dataLabels?, legend?, format?}]`. `type` is `column`,
  `bar` (horizontal, for long labels), `line` or `pie`. Ranges are A1 ranges on
  the chart's own sheet (`"B5:B7"`) or another (`"'Q3 Revenue'!B5:B7"`).
  `position` anchors the chart between two cells and defaults to beside the
  data. `format` is an Excel number format for the axis and labels (`"$#,##0"`).
  Agent-built workbooks reviewed for a board were marked down for having no
  chart where the point was comparison, and there was no way to make one.
- These are real charts, not pictures: edit a figure and the chart follows. The
  values are cached too, so a viewer that does not recalculate still draws them.
  Styling is quiet on purpose (grey 9pt axis text, light gridlines, no tick
  marks, a bold 12pt title) so a chart reads as part of the sheet.
- Read back by `describe()` / `read()` in the same shape, validated with a hint
  per field, and published in the schema. Byte-identical across the PHP, Node
  and Python engines.
- **Nothing to do**: a workbook without `charts` is byte-identical to before. A
  sheet with comments keeps their relationship ids; the drawing takes the next.

## [0.6.0] — 2026-10-19

### Added

- **`print`** (`orientation`, `fitToWidth`, `footer` with `{page}` / `{pages}`)
  and **`rowHeights`** (pixels by 1-based row number). Read back, validated and
  published in the schema. **Nothing to do**: a workbook without them is
  byte-identical. Same as `particle-academy/holy-sheet` 2.6.0 and
  `@particle-academy/holy-sheet` 2.7.0; parity holds (`printSetup` fixture).

### Fixed

- **`tool_definition()` served a stale schema.** This port's copy of
  `holy_sheet.schema.json` had not changed since the port was created and still
  described "v0.2.0" (7.8 KB against the shared file's 11 KB), so an agent using
  the Python tool was told about a fraction of what the writer accepts. It is
  now byte-identical to the PHP and Node copies, as the sync test always
  claimed it would be.

## [0.5.0] — 2026-10-11

### Fixed

- **A cell value that cannot be represented is REFUSED and names the cell,
  instead of being written as its `repr` — `['x']` in the cell.** Mirrors the PHP
  reference fix in `particle-academy/holy-sheet` 2.5.0 ([holy-sheet#9], reported
  from MOIC production); tracked here as [#1]. PHP is normative for semantics in
  this family, so the quirk was fixed there first and this is the mirror.

  `_coerce_value()` ended with "not a scalar, so it must be safe to stringify":

  ```python
  if not isinstance(value, (str, int, float, bool)):
      return str(value)   # a LIST reaches this line
  ```

  A list gets there whenever a plain `rows` form is nested one level too deep —
  `rows: [[["x"]]]` instead of `rows: [["x"]]`. No object-cell syntax is needed,
  which is exactly the shape an AI-generated edit produces. **In Python a TUPLE
  does it too**, a shape neither peer runtime can express.

  Measured through each normalizer rather than through `str()`, because the
  three corruptions differ and the difference decides which is dangerous:

  | cell | PHP (before) | Node (before) | this port (before) |
  |---|---|---|---|
  | `["x"]` | `"Array"` | `"x"` | `"['x']"` |
  | `["x","y"]` | `"Array"` | `"x,y"` | `"['x', 'y']"` |

  This port's was the **visible** kind — someone opening the sheet sees `['x']`
  and files a bug, where Node silently wrote exactly what the author meant. Both
  were corrupt, and neither named the cell, which was the actual production
  complaint: not that it failed, but that it said nothing about *where*.

  The guard now accepts a type that defines its own `__str__` (PHP's
  `Stringable`; `__repr__` alone does not count, because a repr is a debug
  representation and never a cell value) and refuses everything else — with
  **one exclusion that is the trap in this guard**: `bytes` *does* define its
  own `__str__`, and it yields `b'x'`. Measured, not assumed. The Node port has
  the identical trap with a different type, so each port names it in a test.

  The refusal is a `SchemaException` whose structured error names the cell as
  `Sheet!A1`, with a hint explaining the nesting mistake. That differs from the
  `sheets[0].rows[1]` schema path used elsewhere, deliberately: this fault is
  always one cell, and the A1 location is what an operator can act on.

- **`validate()` no longer passes a schema that `normalize()` will throw on.**
  The same input returned **zero** validation errors, so `validate()` told a
  caller the workbook was fine and the write then failed — moving the failure to
  where it is hardest to attribute, in the exact validate-then-write order an
  agent uses. It now reports `sheets[0].rows[0][0]` for a list cell.

  The check is `is_list` (PHP's `array_is_list`, so a tuple counts), **not**
  `is_array`: a dict cell is the `{"value": …, "format": {…}}` form and has
  always been legal. Rejecting any array would have traded this bug for a far
  worse one — every formatted cell in every workbook. There is a test holding
  that line.

  **What you must do:** nothing, if your cells were already scalars, dates, or
  cell dicts. If any schema you build can nest a row one level too deep, you now
  get a `SchemaException` naming the cell where you previously got a workbook
  with `['x']` in it — read `get_errors()[0]["path"]` for the address. Released
  as a MINOR because that raise is observable to a caller whose input the
  validator previously accepted.

### Changed

- **The `fancy-conformance` fixture pin moves `0.22.1` → `0.34.0`,** twelve
  releases in one step. The suites were re-run first and not to reach green:
  `shared/decimal` reports 18 passed, 0 failed, 0 skipped — the identical count
  recorded at 0.22.0 and 0.22.1 — so the newer fixtures change no answer this
  port gives. The CI checkout `ref` moved with it; a test fails if the two
  disagree.

  Worth recording *how* this was found, because the mechanism will repeat:
  `dark-slide-py` moved to 0.34.0 on 2026-10-07 and its stale-pin issue was
  closed as fixed — for that repo. Nobody asked which **sibling ports** carried
  the same pin, so this one sat twelve versions behind with a red suite, and the
  red surfaced only because an unrelated release ran the full suite here. The
  pin only moves when a human re-runs the tables, and nothing prompts that when
  the fixture package ships.

[#1]: https://github.com/Particle-Academy/holy-sheet-py/issues/1
[holy-sheet#9]: https://github.com/Particle-Academy/holy-sheet/issues/9

## [0.4.0] - 2026-10-02

### Fixed

- **A column's own `width` is honoured. It was documented and silently ignored.**

  The shared `skills/holy-sheet.schema.json` -- the tool definition handed to an
  LLM, byte-identical across all three ports under a checksum test -- describes
  `columns[].width` as *"Column width in pixels. Same as columnWidths but
  per-column."* Only the sheet-level `columnWidths` map was ever read, so a width
  written the way the schema documents it emitted **no `<cols>` element at all**:
  no exception, no validation error, nothing from `validate_and_repair`. Silent at
  every layer.

  Reported against PHP as **holy-sheet#8** by the MOIC team, whose owner's
  complaint was "can't style spreadsheets at all". Measured, that was mostly this:
  the theme, header fill, banded rows and currency formats all landed, but a real
  account name truncated and a correctly-formatted currency rendered as `#####` --
  which is what a reader actually sees. Fixed in PHP 2.4.0, then Node 2.5.0; PHP is
  normative and this follows it exactly.

  **This port was the worst of the three.** `_normalize_column_widths` was called
  from **two** places -- the `cells` path and the `columns`/`rows` path -- so a fix
  applied to one would have left the other behaving differently. Both now call one
  `_normalize_widths(sheet)`, which is the shape that cannot drift, and a test
  covers the `cells` path specifically for that reason.

  **Precedence, identical to PHP and Node: the sheet-level `columnWidths` map is
  applied LAST and wins.** It is the mechanism that already worked, so a consumer
  who moved to it to route around this bug must not then find a leftover `width`
  overriding them. The two sources merge rather than replace, and the result is
  sorted ascending -- `<col>` children are expected in column order, and merging
  two sources means insertion order (which IS observable here) is no longer column
  order.

  A `width` now goes through the same `column_widths` rule the map already obeyed,
  so `"abc"` and `-5` are rejected rather than written, and **`validate()` reports
  it at `sheets[0].columns[0].width`**. That half matters as much as the fix: the
  original defect's cost was that an agent composes against the schema doc, gets
  no error, and never learns the field was dropped.

  **What you must do: nothing, and do not migrate off `columnWidths`.** Output
  bytes change for anyone who already set `width`, which is why this is a minor.

## [0.3.2] - 2026-09-14

### Fixed

- **A `columnWidths` key that is not a column index made `to_bytes()` raise.** The
  normalizer did `int(key)`, so `{"abc": 999}` raised `ValueError` from
  `to_bytes()`, `write()` and `diff()`. PHP overwrote column A with it and Node
  wrote a NaN column; all three follow one rule now, mirroring PHP holy-sheet
  2.3.4 (`holy_sheet/schema/column_widths.py`):
  - a **key** is a 0-based column index from 0 to 16383, as an `int` or a string
    of ASCII digits;
  - a **width** is a non-negative finite number (not a `bool`), or a string of
    digits (`"80.5"`).
  - `validate()` reports each other entry by path (`sheets[0].columnWidths.abc`),
    so `write()` and `to_bytes()` refuse it with `SchemaException` instead of
    `ValueError`.
  - `validate_and_repair()` turns a one- or two-letter key into its index (`"B"`
    is 1) and drops an entry it cannot repair, and lists both.
  - The normalizer skips such an entry.

  **What you must do:** nothing, unless you caught `ValueError` from a bad width;
  it is `SchemaException` now, from `validate()` first.

## [0.3.1] - 2026-09-14

### Fixed

Six defects in the op code, mirroring `particle-academy/holy-sheet` 2.3.3, which is the reference. 0.3.0 reproduced PHP 2.3.1's behaviour exactly, and five of these were PHP defects this port found and reported (fixed in PHP 2.3.2); the sixth was fixed in PHP 2.3.3. Each has a test ported from PHP's `SheetOpsTest.php`, and each fails against 0.3.0.

- **`op_schema()` rejected most `set_column_widths` ops `diff()` emits.** PHP encodes widths keyed 0..n-1 as a JSON list (`[120, 80, 140]`), and 0.3.0 allowed only an empty list. `columnWidths` is now an object or an array of non-negative numbers, a list indexed by position; the schema matches PHP 2.3.3's key for key, description included.
- **An op with a non-string `type` could remove a sheet.** 0.3.0 mirrored PHP's loose `switch`, so `type: True` matched `remove_sheet`. A `type` that is not a string naming an op type now skips the op.
- **A padded address wrote a key of its own.** `set_cell` stored `" a1 "` under `" A1 "`, and `clear_cell` could not reach A1 with it. Both now trim with PHP's `trim()` set (space, tab, LF, CR, NUL, vertical tab; not NBSP) before upper-casing.
- **A column-width key that is not a column index was read as column A** by `insert_columns` and `delete_columns` (`(int) "abc"` is 0), and could overwrite column A's width. It is dropped. An int key and a string of ASCII digits (`"007"`) are still indexes.
- **Two values JSON cannot hold compared as the same.** `SheetDiff.same()` encoded both to `""`, so a cell going from NaN to infinity, or between two strings holding different lone surrogates (invalid UTF-8 in PHP), recorded no change. It now raises `ValueError`, as PHP throws `JsonException`, for NaN, an infinity, an int too large for a float, a lone surrogate in a string or a key, and more than 4096 nested arrays (PHP's depth, where every array counts, an empty one included). `diff()` raises with it. The comparison walks an explicit stack instead of recursing, so the depth limit is PHP's rather than Python's recursion limit. `reduce()` is not changed and still deep-copies its result with `copy.deepcopy`, which raises `RecursionError` for a value nested past about 490 levels, where PHP has no limit.
- **An op with a position or count that is not a number moved or unfroze things.** `add_sheet.index`, `move_sheet.toIndex`, `set_frozen.rows`/`cols` and the row and column ops' `at`/`count` were read with PHP's `(int)` cast, so `toIndex: "last"` moved a sheet to the front, `index: "end"` inserted one there, and `rows: "one"` unfroze the panes. A present value that is not an int or a string of ASCII digits (`None`, `True`, `2.0` and `"1e3"` included) now skips the op; absent keys keep their defaults (`add_sheet` appends, `move_sheet` stays, `set_frozen` uses 0). As in PHP, the check covers every op that reaches a sheet, so a junk `count` on a `set_cell` skips it too. `SheetReducer.integer()` is PHP's helper for the rule.

`tests/test_sheet_ops_parity_php.py` gains PHP-checked reducer cases for each fix, diff cases for a list of widths and a padded cell key, and `SheetDiff.same` at 4095 to 4097 levels, which `scripts/php_ops.php` builds in PHP (a new `nested` call) so the nesting never crosses JSON.

**What you must do:** nothing, unless you relied on one of the above. `diff()` output changes only for a schema holding a padded cell key, where it matches PHP 2.3.3's, and `diff()` now raises on a value JSON cannot hold, which parsed JSON never contains.

## [0.3.0] - 2026-09-14

### Added

- **`diff()`, `reduce()`, `op_schema()` and `equivalent()`: a workbook's versions stored as ops** (holy-sheet [#7](https://github.com/Particle-Academy/holy-sheet/issues/7)). Hashing xlsx bytes cannot keep a one-cell edit small, because a zip changes nearly every byte, so a version history had to store a whole file per edit. `diff(new, old)` is the op list that restores `old` from `new`. Ported from `particle-academy/holy-sheet` 2.3.0, which is the reference, with the op schema as corrected in 2.3.1.
  - `reduce(a, diff(a, b))` equals `b`, key order aside. The ops are verified by replaying them: a sheet the granular ops cannot reproduce is replaced whole, and so, as a last resort, is the workbook.
  - One changed cell is one `set_cell`. Rows and columns are aligned by content first, so an inserted row is one `insert_rows` plus its cells rather than every cell below it rewritten.
  - Schemas that write the same workbook diff to `[]`, so a save without a change records nothing. A columns/rows sheet and the cells it becomes are the same, and so is the creation time the writer stamps on a schema that names none.
  - `set_cell`, `set_range` and `set_workbook` are fancy-sheets' `SheetOp` shapes and behave as its reducer does (a `set_cell` without a formula clears it and keeps the format). The rest are holy-sheet's: `clear_cell`, `insert_rows`/`delete_rows`, `insert_columns`/`delete_columns`, `add_sheet`/`remove_sheet`/`rename_sheet`/`move_sheet`/`replace_sheet`, `set_merged_regions`, `set_column_widths`, `set_frozen` and `set_meta`.
  - Row and column ops move cells, merged regions and column widths. They do not rewrite formula text; a formula that changes with an insert is its own `set_cell`.
  - `op_schema()` accepts `set_column_widths` with an empty `columnWidths` array, which is what `diff()` emits when every width is removed (PHP 2.3.1's fix, taken here before the first release).

  **The same ops as PHP, not merely ops that work.** A history written by one runtime is replayed by the other, so `tests/test_sheet_ops_parity_php.py` sends 214 calls to the PHP reference through a new `scripts/php_ops.php` and compares each result as the JSON PHP prints: op order, op key order, int versus float. The cases are every edit in both directions, the branches of the rename pairing, a seeded run of random op lists (diffed and reduced), the reducer's edge cases, `equivalent` pairs, the op schema and `hunks`. `tests/test_sheet_ops.py` ports PHP's `SheetOpsTest.php` case for case, including its seeded random-edit run (`random.Random(20260915)`).

  Python differs from PHP where its builtins do, and the port follows PHP each time: `True == 1` and `1 == 1.0` in Python but not in PHP's comparisons; `(int)` is not `int()`; a PHP array is both a list and a map, so `{"0": 120}` is `[120]`. `columnWidths` keys arrive from JSON as strings, and a column insert or delete returns them as integers (`(int) $key`, as PHP does, and the keys `describe()` returns). `SheetDiff`, `SheetReducer` and `SheetOpSchema` are exported under their PHP names.

  **What you must do:** nothing; this only adds functions. One side effect: `from holy_sheet import *` now binds `diff` and `reduce`, so a star import placed after `from functools import reduce` replaces it.

## [0.2.1] - 2026-09-14

### Fixed

- **`lint()` accepts quoted sheet names** (holy-sheet [#6](https://github.com/Particle-Academy/holy-sheet/issues/6)). `=SUM('My Earnings Projection'!A2:A3)` linted as `#NAME?` because the tokenizer had no case for `'`, so any cross-sheet formula pointing at a sheet whose name contains a space failed. Excel's doubled-quote escape works too: `'Q3 ''Final'''!B2` is the sheet `Q3 'Final'`.
- **A reference to a sheet that does not exist is `#REF!`**, quoted or not, and the hint names the sheet and lists the ones that exist. It used to lint clean, because the missing sheet's cells read as blanks.
- **Sheet names match case-insensitively**, as in Excel.

The same fix as `particle-academy/holy-sheet` 2.2.1, with the hint text identical in all three runtimes and pinned by a test in each.

**What you must do:** nothing, unless you relied on a formula that names a missing sheet linting clean. It now reports `#REF!`.

## [0.2.0] - 2026-09-13

### Added

- **`read()` and `describe()` read OpenDocument spreadsheets (`.ods`) into the same schema as `.xlsx`.** Ported from `particle-academy/holy-sheet`'s new reader, which has the full list of what maps (values, formulas translated to A1, repeats, merges, comments, styles, data styles, metadata) and what does not (frozen panes, column widths, fonts, function-name translation). The format is sniffed from the bytes, so the caller's branch on the file type can go. `OdsReader`, `FormatSniffer` and `UnsupportedFormatException` are exported.

  PHP semantics are reproduced where Python's builtins differ: half-away-from-zero rounding through `php_round`, ASCII-only `trim` / `strtolower` / `\d`, and explicit `is None` checks, because an XML element with no children is falsy. `tests/test_ods_reader_parity_php.py` diffs this reader against PHP on the PHP repo's fixtures, key order and int/float included, through a new `scripts/php_describe.php`; `tests/test_ods_reader.py` ports the PHP assertions. Both load the fixtures from the PHP checkout, as the parity suite already located its sources.

### Changed

- **Unreadable bytes now raise `UnsupportedFormatException` instead of a bare `RuntimeError`.** It subclasses `RuntimeError`, so **an existing `except RuntimeError` keeps working: do nothing.** The message for bytes that are not a zip still says "zip archive", which `test_reader.py` pins; only code matching the rest of the old text (`cannot open the input`, `missing xl/workbook.xml`) sees different wording.

### Fixed

- **`__version__` / `version()` read the INSTALLED distribution metadata instead of a literal.** The literal happened to agree with `pyproject.toml` today and had nothing keeping it that way — a second copy of a number that already exists. Reading the metadata deletes the copy rather than re-syncing it. `test_version_is_single_sourced.py` gains a check that fails if the literal is typed back in, which is the only part that runs without an install.

- **An empty `cells: []` validates.** PHP's `describe()` reports a sheet with no cells as `cells: []`, and the validator rejected an empty list as "not a map", breaking describe-then-write for a workbook with an empty sheet. PHP (2.2.0) and Node (2.3.0) are fixed the same way. A non-empty list is still an error.

## [0.1.0] - 2026-08-18

First release. The Python mirror of PHP `particle-academy/holy-sheet` 1.3.0 and
Node `@particle-academy/holy-sheet`.

### Added

- **The Agent surface**, as module-level snake_case functions: `validate`,
  `validate_and_repair`, `to_bytes`, `write`, `read`, `describe`,
  `tool_definition`, `from_array`, `from_csv`, `lint`, `version`. No class to
  instantiate and no DI container — `import holy_sheet` is the whole setup.
- **The declarative workbook schema**, taken as a plain `dict`. Row-oriented
  (`columns` + `rows`) and sparse (`cells`) sheets, four themes, symbolic totals,
  merged regions, column widths, frozen panes, comments, formulas with cached
  values, and per-cell or per-column formatting.
- **`XlsxWriter`** — a complete OOXML package with deduplicated
  fonts/fills/borders/numFmts. Output is deterministic: fixed part order, fixed
  1980-01-01 zip timestamps, the same bytes for the same input every time.
- **`XlsxReader`** — `read(bytes)` and `describe(path)` round-trip an xlsx back
  to a schema that can be written again unchanged. Handles shared strings, which
  this writer never emits but Excel always does.
- **`FormulaLinter`** — evaluates every formula and reports `#VALUE!`, `#REF!`,
  `#NAME?`, `#DIV/0!` and `#CIRC!` with an actionable hint, including the
  header-row off-by-one ("Did you mean B2? (it holds 12000)").
- **`Validator` + `Repairer`** — structured errors, and conservative repairs for
  the unambiguous mistakes agents make (`sheet` for `sheets`, `row` for `rows`,
  integer-keyed rows objects, stringified numerics, unknown themes, whitespace in
  A1 addresses, and an omitted date column type).
- **`from_array` / `from_csv`** with header-plus-sample type inference.
  `from_csv` accepts a path as well as content, following PHP.
- **`tool_definition()`**, returning the JSON Schema that is byte-identical
  across all three engines. It **raises** when the file is missing rather than
  returning an empty dict — an empty tool definition hands a model no hints and
  produces no error anywhere.
- **Cross-runtime parity as a test result.** `tests/test_parity_php.py` drives
  the PHP writer as a subprocess and asserts byte-identical OOXML parts for every
  fixture; `tests/test_reader_parity_php.py` asserts a PHP-written file describes
  identically to a Python-written one. Both FAIL under `CI` when PHP is absent
  rather than skipping.
- **`helpers/php.py`** — PHP's numeric and string semantics written down once:
  `is_numeric_string`, `numeric_string_to_number`, `php_round`,
  `php_number_format`, `format_float`, `php_to_string`, `type_of`. Every
  numeric decision in the package routes through it, and the Python builtins it
  replaces (`round`, `float`, `f"{v:.14f}"`, `str`) are never called on a value
  that reaches a cell.

### Notes for anyone porting or reviewing this

- **`bool` is a subclass of `int` in Python**, so every type branch checks `bool`
  first. A branch that does not writes `<v>1</v>` with no `t="b"` — a sheet
  showing 1 where the author wrote TRUE, with no error anywhere.
- **`round()` is banker's rounding and `f"{v:.14f}"` rounds half to even.** PHP
  does both half away from zero. The `numericHazards` fixture carries two exact
  ties at the 14th decimal so a half-even formatter fails the build.
- **Cells within a row are ordered lexicographically on the column letter**, so a
  sheet wider than 26 columns emits `A, AA, AB, …, B, C`. This is a shared wart
  that both existing engines have; it is replicated on purpose and pinned by the
  `wide` fixture, because changing it changes the bytes of every wide sheet in
  every engine at once.
- **The XML is built by string concatenation, and must stay that way.** Attribute
  order, self-closing style and `&apos;`-vs-`&#39;` are the cross-runtime
  contract. `xml.etree` reads; it never writes.
- **`number_format` implements the rule, not PHP's floating-point artefact.** PHP
  reaches its answer via a pre-rounding step whose result changed between 8.3 and
  8.4; reproducing it would tie this package's output to the maintainer's PHP
  build. The two agree everywhere except the 15th significant digit of values
  below 10, and the parity oracle proves it part-for-part.
- **Not ported, deliberately** (the Node port omits them too): PHP's `Laravel/`
  bridge, `Toolkit/`, and `Schema/Dumper` + `DumpOptions` (`dumpJson`).

[Unreleased]: https://github.com/Particle-Academy/holy-sheet-py/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/Particle-Academy/holy-sheet-py/releases/tag/v0.1.0
