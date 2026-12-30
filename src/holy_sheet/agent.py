"""The Agent surface -- Holy Sheet's structured-tool API.

Built for LLM tool-use: validate-then-write semantics, a structured error
format, a JSON Schema export for tool definitions, and round-trip
introspection. Everything here is a module-level function, which is the Python
shape of PHP's all-static `Agent` class and TS's `Agent` object literal -- no DI
container, no construction ceremony, one import.

Applications that want injection should reach for the underlying services
directly (`Validator`, `Normalizer`, `XlsxWriter`), exactly as the peers advise.

Naming: the peers' camelCase becomes snake_case (`toBytes` -> `to_bytes`), which
is the only thing about this surface that differs between the three runtimes.
"""

from __future__ import annotations

import json
import os
from importlib import resources
from typing import Any

from .archive import office_template
from .archive.source_archive import DEFAULT_LIMITS, open_for_reading
from .exceptions import ArchiveRefused, UnsupportedFormatException
from .helpers.array_builder import ArrayBuilder
from .helpers.csv_builder import CsvBuilder
from .ops._php_array import is_array, is_php_list, php_pairs
from .ops.sheet_diff import SheetDiff
from .ops.sheet_op_schema import SheetOpSchema
from .ops.sheet_reducer import SheetReducer
from .reader.format_sniffer import FormatSniffer
from .reader.ods_reader import OdsReader
from .reader.read_limits import ReadLimits
from .reader.rows_view import rows_view
from .reader.xlsx_reader import XlsxReader
from .schema.formula_linter import FormulaLinter
from .schema.normalizer import Normalizer
from .schema.validator import Validator
from .writer.xlsx_writer import XlsxWriter

#: This package's own version. It moves on its own schedule, like every package
#: in the suite; the FEATURE baseline it was ported from is PHP holy-sheet 1.3.0.
def _installed_version() -> str:
    """This package's version, read from the INSTALLED distribution metadata.

    Not a literal. A literal here is a second copy of a number that already
    lives in ``pyproject.toml``, and the two drift with nothing comparing them.
    That is not hypothetical in this estate: ``fancy-flow-py`` shipped
    ``__version__ = "0.1.0"`` against a 0.4.0 distribution for three releases,
    and the runtime's first outside consumer installed 0.4.0, read 0.1.0, and
    reported it.

    Reading from metadata removes the second copy rather than re-syncing it, so
    there is nothing left to drift. The fallback covers a source tree that was
    never installed — a case where ``pyproject.toml`` is the only truth and no
    distribution exists to disagree with it.
    """
    from importlib.metadata import PackageNotFoundError
    from importlib.metadata import version as _distribution_version

    try:
        return _distribution_version("fancy-holy-sheet")
    except PackageNotFoundError:  # pragma: no cover — an uninstalled source tree
        return "0.0.0+unknown"


VERSION = _installed_version()

#: The PHP release whose behaviour this port reproduces. Recorded because the
#: three engines version independently and "which holy-sheet is this?" is
#: otherwise unanswerable from the package alone.
FEATURE_BASELINE = "1.3.0"

_SCHEMA_FILENAME = "holy_sheet.schema.json"


def validate(schema: Any) -> list[dict[str, Any]]:
    """Validate without writing anything. Empty list means valid."""
    return Validator().validate(schema)


def validate_and_repair(schema: Any) -> dict[str, Any]:
    """Validate and apply conservative repairs in one call.

    Returns `{schema, errors, repairs}` -- the repaired schema, the errors that
    remain after repair, and human-readable notes on what was changed. The notes
    matter: an agent that logs them stops emitting the same malformed shape,
    which auto-repair alone would let it do forever.
    """
    return Validator().validate_and_repair(schema)


def to_bytes(schema: Any, *, formulas: str = "promote") -> bytes:
    """The xlsx bytes, without touching disk.

    The universal entry point -- an HTTP response body, a blob, an attachment.
    Raises `SchemaException` when the schema is invalid; call `validate()` first
    to dry-run instead.

    ``formulas`` is ``"promote"`` (the default: a bare string beginning with
    "=" is a formula) or ``"explicit"`` (it is text; only a ``{"formula": ...}``
    cell writes one). Use ``"explicit"`` when cell text comes from anyone but
    the caller, such as customer data in an export. Anything else raises
    ``ValueError`` before the schema is checked. Mirrors PHP
    ``Agent::toBytes($schema, ['formulas' => ...])``.
    """
    normalizer = Normalizer(formulas)
    Validator().assert_valid(schema)
    workbook = normalizer.normalize(schema)
    return XlsxWriter().to_bytes(workbook)


def write(schema: Any, path: str, *, formulas: str = "promote") -> dict[str, Any]:
    """Write a workbook to disk. Synchronous.

    Deliberately NOT async. PHP's is synchronous; Node's is async only because
    browsers have no synchronous filesystem, which is not a constraint Python
    shares. Returns `{path, bytes, sheets}`. ``formulas`` is `to_bytes()`'s.
    """
    normalizer = Normalizer(formulas)
    Validator().assert_valid(schema)
    workbook = normalizer.normalize(schema)
    XlsxWriter().write(workbook, path)
    return {
        "path": path,
        "bytes": os.path.getsize(path),
        "sheets": len(workbook.sheets),
    }


def read(data: bytes, *, sheet: str | None = None, limits: dict[str, int] | None = None) -> dict[str, Any]:
    """Round-trip xlsx or ods BYTES back to a Holy Sheet schema.

    The format is told apart by content, never by name, and both describe to
    the same schema. Raises `UnsupportedFormatException` (a `RuntimeError`) for
    anything else.

    ``sheet`` reads only the sheet of that exact name (the others are never
    parsed); an unknown name raises `SheetNotFoundException` listing them all.
    ``limits`` overrides `DEFAULT_READ_LIMITS` (``maxRows``, ``maxColumns``,
    ``maxCells``, ``maxSharedStrings``, ``maxDataValidations``); a read past one raises
    `ReadLimitExceeded` (an `ArchiveRefused`). Mirrors PHP
    ``Agent::read($bytes, ['sheet' => ..., 'limits' => [...]])``.
    """
    return _read_spreadsheet(data, None, sheet, limits)


def rows(sheet: dict[str, Any], *, formulas: str = "computed", max_cells: int | None = None) -> list[list[Any]]:
    """A read sheet as rows of values in column order (row 1 and column A at
    index 0). A blank row in the middle is ``[]``; trailing blank rows are not
    padded. A formula gives its cached ``computedValue`` unless
    ``formulas="formula"``; a merged region's value is at its top-left only.
    Mirrors PHP ``Agent::rows()`` (its ``maxCells`` is ``max_cells`` here)."""
    return rows_view(sheet, formulas, max_cells)


def _read_options(sheet: Any, limits: Any) -> ReadLimits:
    """Checked before the file is opened, as PHP's `Agent::readOptions`."""
    if sheet is not None and not isinstance(sheet, str):
        raise TypeError("[holy-sheet] read option sheet must be a sheet name (a string)")
    return ReadLimits.from_options(limits)


def _read_spreadsheet(data: bytes, path: str | None, sheet: str | None = None, limits: Any = None) -> dict[str, Any]:
    read_limits = _read_options(sheet, limits)
    # Opened once, under the read's archive limits: the sniffed archive is the one read.
    kind, archive = FormatSniffer.sniff_archive(data, path, read_limits.archive)
    if kind == FormatSniffer.ODS:
        return OdsReader().describe(archive, sheet, read_limits)
    return XlsxReader().describe(archive, sheet, read_limits)


def convert_template(data_or_path: bytes | str | os.PathLike[str], to: str | None = None) -> bytes:
    """Turn an Excel `.xltx` / LibreOffice `.ots` template into its `.xlsx` /
    `.ods` twin, or back. `to` is "document", "template", or None to flip.
    Takes bytes or a path (PHP's superset, as `from_csv` does); returns bytes.

    Only the declaration moves: the workbook part's content type in
    `[Content_Types].xml`, or the ODF `mimetype` entry together with the
    manifest's root media-type (ODF 1.3 requires them to agree). Every other
    member is copied as its original zip record, byte for byte.

    Raises `OfficeTemplateRefused` (macro-enabled, mismatched, already that
    kind), `ArchiveRefused` (archive guard), or `UnsupportedFormatException` for
    a package that is not a spreadsheet.
    """
    if isinstance(data_or_path, (bytes, bytearray, memoryview)):
        data, label = bytes(data_or_path), None
    else:
        label = os.fspath(data_or_path)
        data = read_file_bounded(label)
    archive = open_for_reading(data, label)
    raw = archive.read("mimetype")
    mimetype = raw.decode("utf-8", "replace").strip() if raw is not None else None
    odf = mimetype is not None and mimetype.startswith("application/vnd.oasis.opendocument.spreadsheet")
    if not odf and (mimetype is not None or archive.read("xl/workbook.xml") is None):
        raise UnsupportedFormatException.unknown_package(label, mimetype)
    return office_template.convert(data, to)


def read_file_bounded(path: str, limit: int | None = None) -> bytes:
    """A regular file, refused before allocation past `limit` (the read's
    ``maxArchiveBytes``; the default ceiling when None)."""
    if limit is None:
        limit = DEFAULT_LIMITS["maxArchiveBytes"]
    if not os.path.isfile(path):
        raise ArchiveRefused("archive_path")
    with open(path, "rb") as handle:
        size = os.fstat(handle.fileno()).st_size
        if size > limit:
            raise ArchiveRefused.over_limit("maxArchiveBytes", limit, size)
        # Sized by the file, bounded by the limit: read(n) allocates n bytes up
        # front, so read(limit + 1) cost a raised maxArchiveBytes on every read.
        # The +1 still catches a file that grew past the limit since fstat.
        data = handle.read(min(size, limit) + 1)
        if len(data) > size and len(data) <= limit:
            data += handle.read(limit + 1 - len(data))
    if len(data) > limit:
        raise ArchiveRefused.over_limit("maxArchiveBytes", limit, len(data))
    return data


def describe(path: str, *, sheet: str | None = None, limits: dict[str, int] | None = None) -> dict[str, Any]:
    """Round-trip an xlsx or ods FILE back to a Holy Sheet schema.

    Returns `{"error": "not_found", "path": ...}` for a missing path rather than
    raising -- an agent tool call that returns a structured miss is recoverable,
    where an exception is a dead end. ``sheet`` and ``limits`` are `read()`'s.
    """
    read_limits = _read_options(sheet, limits)
    if not os.path.isfile(path):
        return {"error": "not_found", "path": path}
    # Bounded before allocation, as PHP's SourceArchive::fromPath and Node's
    # readFileBounded are; until 0.13.0 this read the whole file first.
    return _read_spreadsheet(read_file_bounded(path, read_limits.archive["maxArchiveBytes"]), path, sheet, limits)


def tool_definition() -> dict[str, Any]:
    """The JSON Schema describing the input format.

    Drop it into an Anthropic `tool_use` block, an OpenAI function definition,
    or anything else that consumes JSON Schema.

    **This file is byte-identical across all three engines by hand**, and each
    repo pins its SHA-256 (see `tests/test_schema_sync.py`) so a one-sided edit
    fails a build instead of quietly telling an LLM that one backend's API is
    different from the others'.

    A missing file RAISES rather than returning `{}`. PHP's version returns an
    empty array, which is the worse failure: an empty tool definition handed to
    a model produces no error anywhere, just a model with no idea what the tool
    accepts.
    """
    try:
        text = resources.files(__package__).joinpath(_SCHEMA_FILENAME).read_text("utf-8")
    except (FileNotFoundError, OSError) as error:
        raise RuntimeError(
            f"[holy-sheet] {_SCHEMA_FILENAME} is missing from the installed package. "
            "It is the tool definition handed to an LLM; returning an empty one would "
            "silently strip every hint the model has."
        ) from error
    return json.loads(text)


def from_array(
    rows: list[list[Any]],
    headers: list[str] | None = None,
    sheet_name: str = "Sheet 1",
    options: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a schema from a flat list of rows, with inferred column types.

    `headers` may be omitted, in which case the first row is used as the header
    row.
    """
    return ArrayBuilder.build(rows, headers, sheet_name, options or {})


def from_csv(csv_or_path: str, options: dict[str, Any] | None = None) -> dict[str, Any]:
    """Build a schema from CSV content OR a filesystem path.

    Accepting both is PHP's behaviour and is the superset; Node takes content
    only because it targets browsers. See `CsvBuilder._resolve_content` for the
    sniff rule.
    """
    return CsvBuilder.build(csv_or_path, options or {})


def lint(schema: Any) -> list[dict[str, str]]:
    """Evaluate every formula and report the cells that produce Excel errors.

    Catches what an LLM actually gets wrong: the header-row off-by-one, a string
    in arithmetic, a reference to a cell that does not exist, a circular
    dependency. Empty list means every formula evaluates cleanly.
    """
    return FormulaLinter().lint(schema)


def version() -> str:
    """This package's version."""
    return VERSION


def diff(a: Any, b: Any) -> list[dict[str, Any]]:
    """The ops that turn schema `a` into schema `b`.

    - `reduce(a, diff(a, b))` equals `b` (key order aside).
    - Schemas that write the same workbook diff to `[]`, so
      `diff(s, read(to_bytes(s))) == []`: a save without a change records
      nothing.
    - One changed cell is one `set_cell`; an inserted row is one `insert_rows`
      plus its cells.

    Store `diff(new, old)` to keep a version as the ops that restore it. Both
    schemas must be valid: the "same workbook" check writes them, and raises
    `SchemaException` otherwise.

    The PHP reference (`Agent::diff`, holy-sheet 2.3.3) returns the same ops in
    the same order for the same input.
    """
    return SheetDiff.diff(a, b)


def reduce(schema: Any, op_or_ops: Any) -> Any:
    """Apply one op, or a list of them, to a schema; returns a new schema.

    An op naming a sheet that is not there is skipped. Nothing passed in is
    modified, and the result shares no mutable structure with the inputs.
    """
    if not is_array(op_or_ops):
        raise TypeError(f"[holy-sheet] reduce() takes an op or a list of ops, got {type(op_or_ops).__name__}")
    pairs = php_pairs(op_or_ops)
    # PHP: `$opOrOps === [] || array_is_list($opOrOps) ? $opOrOps : [$opOrOps]`.
    ops = [op for _, op in pairs] if is_php_list(pairs) else [op_or_ops]
    return SheetReducer.apply_all(schema, ops)


def op_schema() -> dict[str, Any]:
    """JSON Schema for one op. `set_cell`, `set_range` and `set_workbook` are
    fancy-sheets' `SheetOp` shapes."""
    return SheetOpSchema.json_schema()


def equivalent(a: Any, b: Any) -> bool:
    """Whether two schemas write the same workbook: a columns/rows sheet and the
    cell map it becomes are equivalent, and so are a schema without
    `meta.created` and its written copy."""
    return SheetDiff.equivalent(a, b)


def guide() -> str:
    """The agent guide: what makes this kind of file professional, and the schema
    idioms that produce it. Give it to a model with the schema; it works with any
    agent loop. Byte-identical to the PHP package's agent-guide/professional-workbooks.md
    (tests/test_agent_guide.py pins the hash)."""
    return resources.files(__package__).joinpath("agent_guide.md").read_text("utf-8")
