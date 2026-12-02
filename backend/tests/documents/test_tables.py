"""Tests for spreadsheet import parsing (CSV / ODS / XLSX)."""

from __future__ import annotations

import io
import zipfile

from backend.documents.tables import parse_table_file

import pytest

ODS_NS = (
    'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
    'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" '
    'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"'
)

XLSX_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"


def _ods_bytes(table_rows: list[list[tuple[str, str, int]]], sheet: str = "Sheet1") -> bytes:
    """Build an ODS archive.

    Each cell is ``(value_type, value, repeat)``; repeat expands
    ``table:number-columns-repeated`` / ``table:number-rows-repeated``.
    """
    row_xml: list[str] = []
    for row in table_rows:
        row_xml.append("<table:table-row>")
        for value_type, value, repeat in row:
            attrs = f'office:value-type="{value_type}"'
            if value_type != "string":
                attrs += f' office:value="{value}"'
            if repeat > 1:
                attrs += f' table:number-columns-repeated="{repeat}"'
            row_xml.append(f'<table:table-cell {attrs}><text:p>{value}</text:p></table:table-cell>')
        row_xml.append("</table:table-row>")
    content = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<office:document-content {ODS_NS}>'
        "<office:body><office:spreadsheet>"
        f'<table:table table:name="{sheet}">{"".join(row_xml)}</table:table>'
        "</office:spreadsheet></office:body>"
        "</office:document-content>"
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("mimetype", "application/vnd.oasis.opendocument.spreadsheet")
        archive.writestr("content.xml", content)
    return buffer.getvalue()


def _xlsx_bytes(
    rows: list[list[tuple[str, str, str]]],
    sheet: str = "Data",
    shared: list[str] | None = None,
) -> bytes:
    """Build an XLSX archive.

    Each cell is ``(ref, t, value)``; ``t`` is the ``<c t=...>`` type (empty
    for numbers). If ``shared`` is given, cells with ``t="s"`` index into it.
    """
    row_xml: list[str] = []
    for row in rows:
        cells = "".join(_xlsx_cell_xml(ref, t, value) for ref, t, value in row)
        row_xml.append(f"<row>{cells}</row>")
    sheet_xml = (
        f'<worksheet xmlns="{XLSX_NS}">'
        f"<sheetData>{''.join(row_xml)}</sheetData>"
        "</worksheet>"
    )
    shared_xml = ""
    if shared:
        items = "".join(f"<si><t>{text}</t></si>" for text in shared)
        shared_xml = f'<sst xmlns="{XLSX_NS}">{items}</sst>'
    workbook_xml = (
        f'<workbook xmlns="{XLSX_NS}"><sheets>'
        f'<sheet name="{sheet}" sheetId="1"/></sheets></workbook>'
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("xl/workbook.xml", workbook_xml)
        if shared_xml:
            archive.writestr("xl/sharedStrings.xml", shared_xml)
        archive.writestr("xl/worksheets/sheet1.xml", sheet_xml)
    return buffer.getvalue()


def _xlsx_cell_xml(ref: str, t: str, value: str) -> str:
    if t == "inlineStr":
        return f'<c r="{ref}" t="inlineStr"><is><t>{value}</t></is></c>'
    inner = f"<v>{value}</v>"
    attr = f' t="{t}"' if t else ""
    return f'<c r="{ref}"{attr}>{inner}</c>'


def test_csv_basic(tmp_path):
    target = tmp_path / "data.csv"
    target.write_text("name,value\napple,3\npear,7\n", encoding="utf-8")
    result = parse_table_file(str(target))
    assert result["name"] == "data"
    assert result["rows"] == [["name", "value"], ["apple", "3"], ["pear", "7"]]


def test_csv_quoted_cells_and_delimiter(tmp_path):
    target = tmp_path / "quoted.tsv"
    target.write_text("name\tnotes\na\t\"has, comma\"\nb\t\"quoted \"\"word\"\"\"\n", encoding="utf-8")
    result = parse_table_file(str(target))
    assert result["rows"] == [["name", "notes"], ["a", "has, comma"], ["b", 'quoted "word"']]


def test_csv_semicolon_detected(tmp_path):
    target = tmp_path / "semi.csv"
    target.write_text("a;b;c\n1;2;3\n", encoding="utf-8")
    assert parse_table_file(str(target))["rows"] == [["a", "b", "c"], ["1", "2", "3"]]


def test_csv_latin1_fallback(tmp_path):
    target = tmp_path / "latin.csv"
    target.write_bytes("name,caf\xe9\ncaf\xe9,5\n".encode("latin-1"))
    assert parse_table_file(str(target))["rows"] == [["name", "café"], ["café", "5"]]


def test_csv_trims_trailing_empty_rows(tmp_path):
    target = tmp_path / "trail.csv"
    target.write_text("a,b\n1,2\n\n\n", encoding="utf-8")
    assert parse_table_file(str(target))["rows"] == [["a", "b"], ["1", "2"]]


def test_ods_basic(tmp_path):
    target = tmp_path / "sheet.ods"
    target.write_bytes(
        _ods_bytes(
            [
                [("string", "Item", 1), ("string", "Qty", 1)],
                [("string", "Widget", 1), ("float", "12", 1)],
                [("string", "Gadget", 1), ("float", "7.5", 1)],
            ],
            sheet="Inventory",
        )
    )
    result = parse_table_file(str(target))
    assert result["name"] == "Inventory"
    assert result["rows"] == [["Item", "Qty"], ["Widget", "12"], ["Gadget", "7.5"]]


def test_ods_repeated_rows_and_columns(tmp_path):
    target = tmp_path / "repeat.ods"
    target.write_bytes(
        _ods_bytes(
            [
                [("string", "x", 3)],
                [("string", "y", 1), ("string", "z", 2)],
            ]
        )
    )
    assert parse_table_file(str(target))["rows"] == [["x", "x", "x"], ["y", "z", "z"]]


def test_ods_numeric_cell_without_text(tmp_path):
    target = tmp_path / "num.ods"
    target.write_bytes(_ods_bytes([[("float", "42", 1), ("string", "label", 1)]]))
    assert parse_table_file(str(target))["rows"] == [["42", "label"]]


def test_xlsx_shared_strings(tmp_path):
    target = tmp_path / "shared.xlsx"
    target.write_bytes(
        _xlsx_bytes(
            [
                [("A1", "s", "0"), ("B1", "s", "1")],
                [("A2", "", "10"), ("B2", "s", "2")],
            ],
            sheet="Orders",
            shared=["item", "qty", "widget"],
        )
    )
    result = parse_table_file(str(target))
    assert result["name"] == "Orders"
    assert result["rows"] == [["item", "qty"], ["10", "widget"]]


def test_xlsx_inline_string_and_formula_result(tmp_path):
    target = tmp_path / "mixed.xlsx"
    target.write_bytes(
        _xlsx_bytes(
            [
                [("A1", "inlineStr", "inline text"), ("B1", "str", "=SUM(1,2)")],
            ]
        )
    )
    rows = parse_table_file(str(target))["rows"]
    assert rows == [["inline text", "=SUM(1,2)"]]


def test_xlsx_column_gaps(tmp_path):
    target = tmp_path / "gaps.xlsx"
    target.write_bytes(
        _xlsx_bytes(
            [
                [("A1", "", "1"), ("D1", "", "4")],
            ]
        )
    )
    assert parse_table_file(str(target))["rows"] == [["1", "", "", "4"]]


def _ods_with_cell(cell_xml: str) -> bytes:
    content = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<office:document-content {ODS_NS}>'
        "<office:body><office:spreadsheet>"
        f'<table:table table:name="S"><table:table-row>{cell_xml}</table:table-row></table:table>'
        "</office:spreadsheet></office:body>"
        "</office:document-content>"
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("content.xml", content)
    return buffer.getvalue()


def test_ods_keeps_text_after_formatted_runs_and_spaces(tmp_path):
    target = tmp_path / "styled.ods"
    target.write_bytes(
        _ods_with_cell(
            '<table:table-cell office:value-type="string"><text:p>Hello '
            "<text:span>world</text:span>,<text:s text:c=\"2\"/>again</text:p></table:table-cell>"
        )
    )
    assert parse_table_file(str(target))["rows"] == [["Hello world,  again"]]


def test_xlsx_keeps_empty_rows_between_data(tmp_path):
    sheet_xml = (
        f'<worksheet xmlns="{XLSX_NS}"><sheetData>'
        '<row r="1"><c r="A1"><v>1</v></c></row>'
        '<row r="4"><c r="A4"><v>4</v></c></row>'
        "</sheetData></worksheet>"
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("xl/worksheets/sheet1.xml", sheet_xml)
    target = tmp_path / "sparse.xlsx"
    target.write_bytes(buffer.getvalue())
    assert parse_table_file(str(target))["rows"] == [["1"], [], [], ["4"]]


def test_xlsx_reads_the_first_sheet_the_workbook_lists(tmp_path):
    def sheet(value: str) -> str:
        return f'<worksheet xmlns="{XLSX_NS}"><sheetData><row><c r="A1" t="inlineStr"><is><t>{value}</t></is></c></row></sheetData></worksheet>'

    rel_ns = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    workbook_xml = (
        f'<workbook xmlns="{XLSX_NS}" xmlns:r="{rel_ns}"><sheets>'
        '<sheet name="Summary" sheetId="1" r:id="rId2"/>'
        '<sheet name="Raw" sheetId="2" r:id="rId1"/>'
        "</sheets></workbook>"
    )
    rels_xml = (
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Target="worksheets/sheet1.xml"/>'
        '<Relationship Id="rId2" Target="worksheets/sheet10.xml"/>'
        "</Relationships>"
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("xl/workbook.xml", workbook_xml)
        archive.writestr("xl/_rels/workbook.xml.rels", rels_xml)
        archive.writestr("xl/worksheets/sheet1.xml", sheet("raw data"))
        archive.writestr("xl/worksheets/sheet10.xml", sheet("summary data"))
    target = tmp_path / "ordered.xlsx"
    target.write_bytes(buffer.getvalue())
    result = parse_table_file(str(target))
    assert result == {"name": "Summary", "rows": [["summary data"]]}


def test_xlsx_caps_where_a_cell_may_say_it_is(tmp_path):
    target = tmp_path / "huge.xlsx"
    target.write_bytes(_xlsx_bytes([[("A1", "", "1"), ("ZZZZZZ1", "", "far away")]]))
    assert parse_table_file(str(target))["rows"] == [["1"]]


def test_unsupported_extension(tmp_path):
    target = tmp_path / "notes.doc"
    target.write_text("hello", encoding="utf-8")
    with pytest.raises(ValueError, match="Unsupported spreadsheet extension"):
        parse_table_file(str(target))


def test_missing_file_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        parse_table_file(str(tmp_path / "nope.csv"))


def test_detect_delimiter_skips_blank_lines(tmp_path):
    target = tmp_path / "blank.csv"
    target.write_text("\n\na,b\n1,2\n", encoding="utf-8")
    assert parse_table_file(str(target))["rows"] == [[], [], ["a", "b"], ["1", "2"]]


def test_detect_delimiter_all_blank_returns_comma(tmp_path):
    target = tmp_path / "blankonly.csv"
    target.write_text("\n\n", encoding="utf-8")
    assert parse_table_file(str(target))["rows"] == []


def test_ods_without_tables_uses_stem(tmp_path):
    content = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<office:document-content {ODS_NS}>'
        "<office:body><office:spreadsheet></office:spreadsheet></office:body>"
        "</office:document-content>"
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("content.xml", content)
    target = tmp_path / "empty.ods"
    target.write_bytes(buffer.getvalue())
    result = parse_table_file(str(target))
    assert result["name"] == "empty"
    assert result["rows"] == []


def test_ods_cells_without_text_and_non_cell_child(tmp_path):
    content = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<office:document-content {ODS_NS}>'
        "<office:body><office:spreadsheet>"
        '<table:table table:name="Raw">'
        "<table:table-row>"
        '<text:p>ignored stray</text:p>'
        '<table:table-cell office:value-type="string" office:string-value="S"/>'
        '<table:table-cell office:value-type="float" office:value="3.5"/>'
        "<table:table-cell/>"
        "</table:table-row>"
        "</table:table>"
        "</office:spreadsheet></office:body>"
        "</office:document-content>"
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("content.xml", content)
    target = tmp_path / "raw.ods"
    target.write_bytes(buffer.getvalue())
    assert parse_table_file(str(target))["rows"] == [["S", "3.5"]]


def test_ods_trims_trailing_empty_rows(tmp_path):
    target = tmp_path / "trail.ods"
    target.write_bytes(_ods_bytes([[("float", "1", 1)], [("float", "", 1)]]))
    assert parse_table_file(str(target))["rows"] == [["1"]]


def test_xlsx_no_worksheet_returns_sheet_name_only(tmp_path):
    workbook_xml = (
        f'<workbook xmlns="{XLSX_NS}">'
        '<sheets><sheet name="Blank" sheetId="1"/></sheets></workbook>'
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("xl/workbook.xml", workbook_xml)
    target = tmp_path / "empty.xlsx"
    target.write_bytes(buffer.getvalue())
    result = parse_table_file(str(target))
    assert result["name"] == "Blank"
    assert result["rows"] == []


def test_xlsx_without_workbook_uses_stem(tmp_path):
    sheet_xml = (
        f'<worksheet xmlns="{XLSX_NS}"><sheetData>'
        '<row><c r="A1"><v>1</v></c></row>'
        "</sheetData></worksheet>"
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("xl/worksheets/sheet1.xml", sheet_xml)
    target = tmp_path / "rowsonly.xlsx"
    target.write_bytes(buffer.getvalue())
    result = parse_table_file(str(target))
    assert result["name"] == "rowsonly"
    assert result["rows"] == [["1"]]


def test_xlsx_worksheet_without_sheetdata(tmp_path):
    sheet_xml = f'<worksheet xmlns="{XLSX_NS}"/>'
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("xl/worksheets/sheet1.xml", sheet_xml)
    target = tmp_path / "nosheet.xlsx"
    target.write_bytes(buffer.getvalue())
    assert parse_table_file(str(target))["rows"] == []


def test_xlsx_inline_str_without_is_and_cell_without_ref(tmp_path):
    sheet_xml = (
        f'<worksheet xmlns="{XLSX_NS}"><sheetData>'
        '<row><c t="inlineStr"/><c t="s"><v>5</v></c></row>'
        "</sheetData></worksheet>"
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("xl/worksheets/sheet1.xml", sheet_xml)
    target = tmp_path / "odd.xlsx"
    target.write_bytes(buffer.getvalue())
    assert parse_table_file(str(target))["rows"] == [["", "5"]]
