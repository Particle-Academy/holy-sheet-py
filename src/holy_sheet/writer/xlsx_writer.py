"""XLSX writer -- emits a complete OOXML SpreadsheetML package as bytes.

Everything here is string concatenation, and that is the CONTRACT rather than a
style choice. The observable agreement between the three engines is at the level
of part bytes: attribute order (`<c r="A1" s="3" t="inlineStr">`, in that
order), self-closing style (`<c r="A1"/>` for a null cell, but `<xf …></xf>`
always as a pair), the absence of inter-element whitespace, and `&apos;` rather
than `&#39;`. A DOM serialiser owns every one of those decisions, which is why
`xml.etree` is used for READING and never for writing.

The package it emits is exactly these parts and no others -- no
`sharedStrings.xml`, no `calcChain.xml`, no `theme1.xml`. Those are the classic
sources of xlsx diff noise and all three engines deliberately skip them.
"""

from __future__ import annotations

import io
import math
import zipfile
from datetime import datetime, timezone

from ..helpers.php import PHP_INT_MAX, PHP_INT_MIN, format_float, php_number_format
from ..helpers.xml import xml_escape
from ..schema import data_validations
from ..workbook.cell import Cell
from ..workbook.cell_address import CellAddress
from ..workbook.sheet import Sheet
from ..workbook.workbook import Workbook
from . import chart_xml
from .styles_registry import StylesRegistry

# A fixed DOS timestamp (the zip format's own minimum) instead of "now". Without
# it the container is a clock and the same input produces different bytes every
# run, which makes a golden fixture impossible and hides anything else
# timestamp-shaped that leaks in.
_ZIP_DATE = (1980, 1, 1, 0, 0, 0)


def footer_codes(footer: dict[str, str]) -> str:
    """A footer as Excel's header/footer codes (mirrors PHP ``XlsxWriter::footerCodes``).

    &L / &C / &R open a section, &P is the page number, &N the count, and a
    literal "&" is written "&&" so it cannot start a code.
    """
    codes = ""
    for slot, code in (("left", "&L"), ("center", "&C"), ("right", "&R")):
        if footer[slot] != "":
            codes += code + footer[slot].replace("&", "&&").replace("{pages}", "&N").replace("{page}", "&P")
    return codes


def _decimal(value: float) -> str:
    """The shortest decimal, as PHP ``number_format($v, 4)`` trimmed: 24.0 -> "24"."""
    out = php_number_format(value, 4).rstrip("0").rstrip(".")
    return "0" if out in ("", "-0") else out


class XlsxWriter:
    def write(self, workbook: Workbook, path: str) -> None:
        data = self.to_bytes(workbook)
        with open(path, "wb") as handle:
            handle.write(data)

    def to_bytes(self, workbook: Workbook) -> bytes:
        styles = StylesRegistry()

        # Render the sheets FIRST so every format is registered before
        # styles.xml is serialised. Reordering these two lines produces a
        # styles.xml that is missing every style the sheets reference.
        sheet_xmls = [self.sheet_xml(sheet, styles) for sheet in workbook.sheets]

        sheets_with_comments = [
            i for i, sheet in enumerate(workbook.sheets) if sheet.has_comments()
        ]

        parts: list[tuple[str, str]] = [
            ("[Content_Types].xml", self.content_types_xml(workbook, sheets_with_comments)),
            ("_rels/.rels", self.root_rels_xml()),
            ("xl/workbook.xml", self.workbook_xml(workbook)),
            ("xl/_rels/workbook.xml.rels", self.workbook_rels_xml(workbook)),
            ("xl/styles.xml", styles.to_xml()),
            ("docProps/core.xml", self.core_xml(workbook)),
            ("docProps/app.xml", self.app_xml()),
        ]

        # Charts are numbered across the workbook in sheet order; a sheet's
        # drawing shares its sheet's number, as its vmlDrawing does.
        first_chart: list[int] = []
        next_chart = 1
        for sheet in workbook.sheets:
            first_chart.append(next_chart)
            next_chart += len(sheet.charts)

        for i, sheet in enumerate(workbook.sheets):
            n = i + 1
            parts.append((f"xl/worksheets/sheet{n}.xml", sheet_xmls[i]))
            if sheet.has_comments() or sheet.charts:
                parts.append(
                    (
                        f"xl/worksheets/_rels/sheet{n}.xml.rels",
                        self.sheet_rels_xml(n, sheet.has_comments(), bool(sheet.charts)),
                    )
                )
            if sheet.has_comments():
                parts.append((f"xl/comments{n}.xml", self.comments_xml(sheet)))
                parts.append((f"xl/drawings/vmlDrawing{n}.vml", self.vml_drawing_xml(sheet)))
            if sheet.charts:
                parts.append((f"xl/drawings/drawing{n}.xml", chart_xml.drawing(sheet.charts, first_chart[i])))
                parts.append(
                    (f"xl/drawings/_rels/drawing{n}.xml.rels", chart_xml.drawing_rels(sheet.charts, first_chart[i]))
                )
                for k, chart in enumerate(sheet.charts):
                    parts.append((f"xl/charts/chart{first_chart[i] + k}.xml", chart_xml.chart(chart, workbook)))

        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            for name, xml in parts:
                info = zipfile.ZipInfo(name, date_time=_ZIP_DATE)
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = 0o600 << 16
                archive.writestr(info, xml.encode("utf-8"))
        return buffer.getvalue()

    # ------------------------------------------------------------------ #
    # Package parts                                                       #
    # ------------------------------------------------------------------ #

    def content_types_xml(self, workbook: Workbook, sheets_with_comments: list[int]) -> str:
        overrides = (
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
            '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
            '<Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/>'
        )
        for i in range(len(workbook.sheets)):
            n = i + 1
            overrides += (
                f'<Override PartName="/xl/worksheets/sheet{n}.xml"'
                ' ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            )
        for i in sheets_with_comments:
            n = i + 1
            overrides += (
                f'<Override PartName="/xl/comments{n}.xml"'
                ' ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.comments+xml"/>'
            )

        chart_num = 1
        for i, sheet in enumerate(workbook.sheets):
            if not sheet.charts:
                continue
            n = i + 1
            overrides += (
                f'<Override PartName="/xl/drawings/drawing{n}.xml"'
                ' ContentType="application/vnd.openxmlformats-officedocument.drawing+xml"/>'
            )
            for _ in sheet.charts:
                overrides += (
                    f'<Override PartName="/xl/charts/chart{chart_num}.xml"'
                    ' ContentType="application/vnd.openxmlformats-officedocument.drawingml.chart+xml"/>'
                )
                chart_num += 1

        defaults = (
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
        )
        if sheets_with_comments:
            defaults += (
                '<Default Extension="vml"'
                ' ContentType="application/vnd.openxmlformats-officedocument.vmlDrawing"/>'
            )

        return (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            + defaults
            + overrides
            + "</Types>"
        )

    def root_rels_xml(self) -> str:
        return (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>'
            '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties" Target="docProps/app.xml"/>'
            "</Relationships>"
        )

    def workbook_xml(self, workbook: Workbook) -> str:
        sheets = ""
        for i, sheet in enumerate(workbook.sheets):
            name = xml_escape(sheet.name)
            state = f' state="{sheet.state}"' if sheet.state in ("hidden", "veryHidden") else ""
            sheets += f'<sheet name="{name}" sheetId="{i + 1}"{state} r:id="rId{i + 1}"/>'
        # The active tab must stay visible; ordinary defaults keep their bytes.
        book_views = ""
        if workbook.sheets and workbook.sheets[0].state != "visible":
            for i, sheet in enumerate(workbook.sheets):
                if sheet.state == "visible":
                    active = workbook.active_sheet if workbook.active_sheet is not None else i
                    book_views = f'<bookViews><workbookView firstSheet="{i}" activeTab="{active}"/></bookViews>'
                    break
        elif workbook.active_sheet:
            book_views = f'<bookViews><workbookView activeTab="{workbook.active_sheet}"/></bookViews>'
        return (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
            ' xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            f"{book_views}"
            f"<sheets>{sheets}</sheets>"
            "</workbook>"
        )

    def workbook_rels_xml(self, workbook: Workbook) -> str:
        rels = ""
        for i in range(len(workbook.sheets)):
            rels += (
                f'<Relationship Id="rId{i + 1}"'
                ' Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet"'
                f' Target="worksheets/sheet{i + 1}.xml"/>'
            )
        rels += (
            f'<Relationship Id="rId{len(workbook.sheets) + 1}"'
            ' Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles"'
            ' Target="styles.xml"/>'
        )
        return (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            + rels
            + "</Relationships>"
        )

    def sheet_rels_xml(self, sheet_num: int, comments: bool = True, charts: bool = False) -> str:
        """Comments keep rId1 (vml) and rId2, which existing files always have; the chart drawing takes the next id."""
        rels = ""
        if comments:
            rels += (
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/vmlDrawing"'
                f' Target="../drawings/vmlDrawing{sheet_num}.vml"/>'
                '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/comments"'
                f' Target="../comments{sheet_num}.xml"/>'
            )
        if charts:
            rels += (
                f'<Relationship Id="{_drawing_rel_id(comments)}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/drawing"'
                f' Target="../drawings/drawing{sheet_num}.xml"/>'
            )
        return (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            + rels
            + "</Relationships>"
        )

    def sheet_xml(self, sheet: Sheet, styles: StylesRegistry) -> str:
        sheet_views_xml = ""
        if sheet.frozen_rows > 0 or sheet.frozen_cols > 0:
            top_left = CellAddress.letter(sheet.frozen_cols) + str(sheet.frozen_rows + 1)
            pane = "<pane"
            if sheet.frozen_cols > 0:
                pane += f' xSplit="{sheet.frozen_cols}"'
            if sheet.frozen_rows > 0:
                pane += f' ySplit="{sheet.frozen_rows}"'
            pane += f' topLeftCell="{top_left}" activePane="bottomRight" state="frozen"/>'
            sheet_views_xml = (
                f'<sheetViews><sheetView workbookViewId="0">{pane}</sheetView></sheetViews>'
            )

        cols_xml = ""
        hidden_columns = set(sheet.hidden_columns)
        indexes = sorted(set(sheet.column_widths) | hidden_columns)
        if indexes:
            cols_xml = "<cols>"
            for col_idx in indexes:
                px = sheet.column_widths.get(col_idx)
                width = php_number_format(max(1.0, (px - 5) / 7), 4) + '" customWidth="1' if px is not None else "8.43"
                hidden = ' hidden="1"' if col_idx in hidden_columns else ""
                col_num = col_idx + 1
                cols_xml += f'<col min="{col_num}" max="{col_num}" width="{width}"{hidden}/>'
            cols_xml += "</cols>"

        # Rows with cells and rows with only a height, in row order; heights in
        # points (pixels x 0.75), as Excel stores them.
        rows = sheet.rows()
        for row_index in sheet.row_heights:
            rows.setdefault(row_index, {})
        hidden_rows = set(sheet.hidden_rows)
        for row_index in hidden_rows:
            rows.setdefault(row_index, {})
        rows_xml = ""
        for row_index, row in sorted(rows.items()):
            cells_xml = ""
            # Ascending column INDEX (A..Z, AA, ...), as CT_Row requires. A
            # string sort gives A, AA, ..., B, and Google Sheets silently drops
            # every cell after the first out-of-order one. PHP: uksort on
            # CellAddress::index; Node: sort on CellAddress.index. Pinned
            # across engines by the `wide` parity fixture.
            for col in sorted(row.keys(), key=CellAddress.index):
                cells_xml += self.cell_xml(row[col], styles)
            height = sheet.row_heights.get(row_index)
            ht = f' ht="{_decimal(height * 0.75)}" customHeight="1"' if height is not None else ""
            if row_index in hidden_rows:
                ht += ' hidden="1"'
            rows_xml += (
                f'<row r="{row_index}"{ht}/>'
                if cells_xml == ""
                else f'<row r="{row_index}"{ht}>{cells_xml}</row>'
            )

        merges_xml = ""
        if sheet.merged_regions:
            merges_xml = f'<mergeCells count="{len(sheet.merged_regions)}">'
            for merge in sheet.merged_regions:
                merges_xml += f'<mergeCell ref="{merge.ref()}"/>'
            merges_xml += "</mergeCells>"

        legacy_drawing = '<legacyDrawing r:id="rId1"/>' if sheet.has_comments() else ""

        # Print setup, in CT_Worksheet order (see the PHP engine).
        print_setup = sheet.print_setup
        fits = print_setup is not None and (print_setup["fitToWidth"] or print_setup["fitToPage"])
        sheet_pr_xml = '<sheetPr><pageSetUpPr fitToPage="1"/></sheetPr>' if fits else ""
        page_setup_xml = ""
        if print_setup is not None and (print_setup["orientation"] is not None or fits):
            page_setup_xml = (
                "<pageSetup"
                + (f' orientation="{print_setup["orientation"]}"' if print_setup["orientation"] is not None else "")
                # fitToPage: one page wide AND tall. fitToWidth: one wide, as tall as it needs.
                + (
                    ' fitToWidth="1" fitToHeight="1"' if print_setup["fitToPage"]
                    else ' fitToWidth="1" fitToHeight="0"' if print_setup["fitToWidth"]
                    else ""
                )
                + "/>"
            )
        header_footer_xml = (
            f"<headerFooter><oddFooter>{xml_escape(footer_codes(print_setup['footer']))}</oddFooter></headerFooter>"
            if print_setup is not None and print_setup["footer"] is not None
            else ""
        )

        return (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
            ' xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            + sheet_pr_xml
            + sheet_views_xml
            + cols_xml
            + f"<sheetData>{rows_xml}</sheetData>"
            + merges_xml
            + data_validations.xml(sheet.data_validations, xml_escape)
            + page_setup_xml
            + header_footer_xml
            + (f'<drawing r:id="{_drawing_rel_id(sheet.has_comments())}"/>' if sheet.charts else "")
            + legacy_drawing
            + "</worksheet>"
        )

    def cell_xml(self, cell: Cell, styles: StylesRegistry) -> str:
        ref = cell.address
        cell_type = cell.excel_type()
        style_idx = styles.register(cell.format)
        s_attr = f' s="{style_idx}"' if style_idx > 0 else ""

        if cell.formula is not None:
            # Already canonical (no leading "="): Cell.canonical_formula().
            formula = xml_escape(cell.formula)
            cached = cell.value if cell.cached_value is None else cell.cached_value
            # A result says its type. Without `t` it is a number, and `<v>abc</v>`
            # in a numeric cell is a file Excel offers to repair.
            t_attr, value_xml = "", ""
            if isinstance(cached, bool):
                t_attr, value_xml = ' t="b"', f"<v>{'1' if cached else '0'}</v>"
            elif isinstance(cached, str):
                t_attr = ' t="e"' if cached in _ERRORS else ' t="str"'
                value_xml = f"<v>{xml_escape(cached)}</v>"
            elif cached is not None:
                value_xml = f"<v>{_number_text(cached)}</v>"
            return f'<c r="{ref}"{s_attr}{t_attr}><f>{formula}</f>{value_xml}</c>'

        if cell_type == "inlineStr":
            text = xml_escape(str(cell.value))
            return (
                f'<c r="{ref}"{s_attr} t="inlineStr">'
                f'<is><t xml:space="preserve">{text}</t></is></c>'
            )

        if cell_type == "b":
            return f'<c r="{ref}"{s_attr} t="b"><v>{"1" if cell.value is True else "0"}</v></c>'

        if cell.value is None:
            return f'<c r="{ref}"{s_attr}/>'

        return f'<c r="{ref}"{s_attr}><v>{_number_text(cell.value)}</v></c>'

    def comments_xml(self, sheet: Sheet) -> str:
        authors: list[str] = []
        comment_list = ""
        for address, comment in sheet.comments():
            author = comment.author if comment.author is not None else "Author"
            if author not in authors:
                authors.append(author)
            author_idx = authors.index(author)
            text = xml_escape(comment.text)
            comment_list += (
                f'<comment ref="{address}" authorId="{author_idx}">'
                f'<text><r><t xml:space="preserve">{text}</t></r></text>'
                "</comment>"
            )
        authors_xml = "<authors>"
        for author in authors:
            authors_xml += f"<author>{xml_escape(author)}</author>"
        authors_xml += "</authors>"
        return (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<comments xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            + authors_xml
            + f"<commentList>{comment_list}</commentList>"
            + "</comments>"
        )

    def vml_drawing_xml(self, sheet: Sheet) -> str:
        shapes = ""
        shape_id = 1024
        for address, _comment in sheet.comments():
            parsed = CellAddress.parse(address)
            if parsed is None:  # pragma: no cover - normalizer keeps these well-formed
                continue
            col, row_number = parsed
            row = row_number - 1
            shape_id += 1
            shapes += (
                f'<v:shape id="_x0000_s{shape_id}" type="#_x0000_t202" '
                'style="position:absolute;margin-left:60pt;margin-top:5pt;width:108pt;height:60pt;z-index:1;visibility:hidden" '
                'fillcolor="#ffffe1" o:insetmode="auto">'
                '<v:fill color2="#ffffe1"/>'
                '<v:shadow on="t" color="black" obscured="t"/>'
                '<v:path o:connecttype="none"/>'
                '<v:textbox><div style="text-align:left"></div></v:textbox>'
                '<x:ClientData ObjectType="Note">'
                "<x:MoveWithCells/>"
                "<x:SizeWithCells/>"
                f"<x:Anchor>{col + 1}, 15, {row}, 10, {col + 3}, 31, {row + 4}, 18</x:Anchor>"
                "<x:AutoFill>False</x:AutoFill>"
                f"<x:Row>{row}</x:Row>"
                f"<x:Column>{col}</x:Column>"
                "</x:ClientData>"
                "</v:shape>"
            )
        return (
            '<xml xmlns:v="urn:schemas-microsoft-com:vml" '
            'xmlns:o="urn:schemas-microsoft-com:office:office" '
            'xmlns:x="urn:schemas-microsoft-com:office:excel">'
            '<o:shapelayout v:ext="edit"><o:idmap v:ext="edit" data="1"/></o:shapelayout>'
            '<v:shapetype id="_x0000_t202" coordsize="21600,21600" o:spt="202" path="m,l,21600r21600,l21600,xe">'
            '<v:stroke joinstyle="miter"/><v:path gradientshapeok="t" o:connecttype="rect"/></v:shapetype>'
            + shapes
            + "</xml>"
        )

    def core_xml(self, workbook: Workbook) -> str:
        created = workbook.meta.get("created")
        now = _gmdate_z() if created is None else str(created)
        creator = xml_escape(str(_coalesce(workbook.meta.get("creator"), "Holy Sheet")))
        return (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties"'
            ' xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/"'
            ' xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
            f"<dc:creator>{creator}</dc:creator>"
            f"<cp:lastModifiedBy>{creator}</cp:lastModifiedBy>"
            f'<dcterms:created xsi:type="dcterms:W3CDTF">{now}</dcterms:created>'
            f'<dcterms:modified xsi:type="dcterms:W3CDTF">{now}</dcterms:modified>'
            "</cp:coreProperties>"
        )

    def app_xml(self) -> str:
        return (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"'
            ' xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">'
            "<Application>Holy Sheet</Application>"
            "<DocSecurity>0</DocSecurity>"
            "<ScaleCrop>false</ScaleCrop>"
            "<SharedDoc>false</SharedDoc>"
            "<HyperlinksChanged>false</HyperlinksChanged>"
            "<AppVersion>1.0</AppVersion>"
            "</Properties>"
        )


def _drawing_rel_id(comments: bool) -> str:
    return "rId3" if comments else "rId1"


def _coalesce(preferred, fallback):
    return fallback if preferred is None else preferred


def _gmdate_z() -> str:
    """PHP `gmdate('Y-m-d\\TH:i:s\\Z')` -- current UTC, seconds precision.

    Only reached when `meta.created` is absent, and any workbook that wants to
    be a reproducible artifact should set it.
    """
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# The error values a spreadsheet stores as errors rather than text.
_ERRORS = ("#NULL!", "#DIV/0!", "#VALUE!", "#REF!", "#NAME?", "#NUM!", "#N/A")


def _number_text(value: Any) -> str:
    """A number as the text of its ``<v>``."""
    if isinstance(value, int):
        # PHP's ints are 64-bit and json_decode hands anything wider back as a
        # float; Python's are unbounded, so an out-of-range int would put digits
        # in the cell that no other engine can produce. Match PHP.
        return str(value) if PHP_INT_MIN <= value <= PHP_INT_MAX else format_float(float(value))
    if isinstance(value, float):
        # NaN / Infinity have no `<v>` representation -- "NaN" in a cell is a
        # corrupt sheet, not a big number. format_float maps them to 0, which is
        # what PHP's number_format does.
        text = format_float(value)
        # 14 places are not enough for a number close to zero: 1.5e-20 was
        # written as 0. Such a number is written with an exponent.
        if math.isfinite(value) and abs(float(text) - value) > abs(value) * 1e-12:
            digits, exponent = f"{value:.14e}".split("e")
            return f"{digits.rstrip('0').rstrip('.')}E{int(exponent)}"
        return text
    return str(value) or "0"  # pragma: no cover - the normalizer stringifies anything else
