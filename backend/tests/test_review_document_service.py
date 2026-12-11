import io
import json
import re
import sys
import time
import zipfile
from datetime import datetime, time as clock_time, timedelta
from pathlib import Path

from openpyxl import Workbook
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config
from pipeline import archive_handler, doc_parser, document_service_adapter, orchestrator
from pipeline.ai_extractor import _normalize_extracted
from pipeline.material_index import build_material_index
from services import parse_subprocess
from services.document_service_client import DocumentServiceError
from services.process_control import start_process_runtime
from test_document_text_service import _text_server, _values, error_response, success_response


REQUEST_ID = "f" * 32
LOCAL = {"DOCUMENT_SERVICE_URL": "", "DOCUMENT_SERVICE_TOKEN": ""}


def located(**fields):
    return {"origin": "original", **fields}


def block(kind, position, children=None, **fields):
    result = {"type": kind, "source_location": position, **fields}
    if children is not None:
        result["children"] = children
    return result


def response(kind, blocks, warnings=()):
    return {"doc": {"format": kind, "file_name": f"material.{kind}", "text": "service flat content"},
            "request_id": REQUEST_ID, "blocks": blocks, "attachments": [], "warnings": list(warnings)}


def parse_with_response(path, payload, relative=None):
    with _text_server() as (url, replies, requests):
        replies[path.read_bytes()] = (200, payload)
        result = doc_parser.parse_file_bundle(str(path), relative or path.name, document_values=_values(url, "fixture"))
    kind = payload["doc"]["format"]
    assert requests == [("/v1/office/parse?includeMarkdown=false&parseAttachments=false", "Bearer fixture",
                         f"material.{kind}", path.read_bytes())]
    return result


def sheet_cell(sheet, row, column, value, **fields):
    return block("cell", located(sheet_name=sheet, row_number=row, cell_address=f"{column}{row}"), value=value, **fields)


@pytest.mark.parametrize("kind", ["docx", "xlsx", "pdf"])
def test_service_text_without_any_source_blocks_is_a_protocol_failure(tmp_path, kind):
    source = tmp_path / f"material.{kind}"
    source.write_bytes(b"fixture")
    result = parse_with_response(source, response(kind, []))
    assert result["service_error"] == {
        "code": "DOCUMENT_SERVICE_RESPONSE_INVALID", "status": 200, "request_id": REQUEST_ID,
    }
    assert result["blocks"] == []


@pytest.mark.parametrize(("kind", "node"), [
    ("docx", block("paragraph", located(block_index=1), text="  ")),
    ("xlsx", block("sheet", located(sheet_name="Sheet"), [])),
    ("pdf", block("pdf_page", located(page_number=1), [])),
])
def test_service_text_with_empty_structural_blocks_stops_review(tmp_path, kind, node):
    source = tmp_path / f"material.{kind}"
    source.write_bytes(b"fixture")
    payload = response(kind, [node])
    with _text_server() as (url, replies, _), config.settings_scope(_values(url, "fixture")):
        replies[source.read_bytes()] = (200, payload)
        with pytest.raises(DocumentServiceError, match="DOCUMENT_SERVICE_RESPONSE_INVALID") as raised:
            doc_parser.parse_material_directory(str(tmp_path))
    assert (raised.value.status, raised.value.request_id) == (200, REQUEST_ID)


def test_empty_flat_text_allows_attachment_only_and_hidden_cell_results(tmp_path):
    source = tmp_path / "book.xlsx"
    source.write_bytes(b"fixture")
    children = [block("attachment", located(sheet_name="Sheet"), attachment_id="att_1")]
    payload = response("xlsx", [block("sheet", located(sheet_name="Sheet"), children, hidden=True)])
    payload["doc"]["text"] = ""
    result = parse_with_response(source, payload)
    assert result["doc"] is None and "service_error" not in result
    assert result["blocks"][0]["attachment_id"] == "att_1"
    assert result["blocks"][-1]["parse_error"] == "DOCUMENT_NO_USABLE_CONTENT"
    children.append(block("sheet_row", located(sheet_name="Sheet", row_number=1), [
        sheet_cell("Sheet", 1, "A", 0), sheet_cell("Sheet", 1, "B", False),
    ]))
    assert parse_with_response(source, payload)["doc"]["content"] == "0\tFalse"


@pytest.mark.parametrize("epoch", [datetime(1899, 12, 30), datetime(1904, 1, 1)])
def test_excel_reconstructs_hidden_cells_and_temporal_types(tmp_path, epoch):
    source = tmp_path / "digest.xlsx"
    workbook = Workbook()
    workbook.epoch = epoch
    sheet = workbook.active
    sheet.title = "main"
    sheet.append(["Host", "IP", "Port", "Version"])
    sheet.cell(3, 1, datetime(2026, 12, 12, 5, 6, 7))
    sheet.cell(3, 3, 0)
    sheet.cell(3, 4, False)
    sheet.cell(3, 5, timedelta(days=1, seconds=90))
    sheet.cell(3, 6, clock_time(9, 30))
    sheet.cell(3, 7, "2026-12-12T05:06:07")
    sheet.cell(3, 8, "=DATE(1904,1,3)").number_format = "yyyy-mm-dd"
    sheet.cell(3, 9, "=1/0")
    sheet.row_dimensions[3].hidden = True
    sheet.column_dimensions["E"].hidden = True
    sheet.merge_cells("A4:C4")
    sheet.cell(4, 1, "anchor")
    sheet.cell(4, 4, "other")
    hidden = workbook.create_sheet("hidden")
    hidden.sheet_state = "veryHidden"
    hidden.cell(2, 1, "hidden evidence")
    workbook.save(source)
    buffer = io.BytesIO(source.read_bytes())
    serial = str((datetime(1904, 1, 3) - epoch).days).encode("ascii")
    with zipfile.ZipFile(buffer) as original, zipfile.ZipFile(source, "w") as target:
        for entry in original.infolist():
            data = original.read(entry)
            if entry.filename == "xl/worksheets/sheet1.xml":
                data = re.sub(rb'(<c r="H3"[^>]*><f>[^<]*</f><v>)</v>', rb'\g<1>' + serial + b'</v>', data)
            target.writestr(entry, data)
    main = block("sheet", located(sheet_name="main"), [
        block("sheet_row", located(sheet_name="main", row_number=1), [
            sheet_cell("main", 1, letter, value) for letter, value in zip("ABCD", ("Host", "IP", "Port", "Version"))
        ]),
        block("sheet_row", located(sheet_name="main", row_number=3), [
            sheet_cell("main", 3, "A", "2026-12-12T05:06:07"), sheet_cell("main", 3, "C", 0),
            sheet_cell("main", 3, "D", False), sheet_cell("main", 3, "E", "PT86490S"),
            sheet_cell("main", 3, "F", "09:30:00"), sheet_cell("main", 3, "G", "2026-12-12T05:06:07"),
            sheet_cell("main", 3, "H", "1904-01-03T00:00:00", formula="=DATE(1904,1,3)"),
            sheet_cell("main", 3, "I", None, formula="=1/0"),
        ], hidden=True),
        block("sheet_row", located(sheet_name="main", row_number=4), [
            sheet_cell("main", 4, "A", "anchor"), sheet_cell("main", 4, "D", "other"),
        ]),
        block("attachment", located(sheet_name="main"), attachment_id="att_1"),
    ], merge_ranges=["A4:C4"])
    second = block("sheet", located(sheet_name="hidden"), [
        block("sheet_row", located(sheet_name="hidden", row_number=2), [sheet_cell("hidden", 2, "A", "hidden evidence")]),
    ], hidden=True)
    warning = {"code": "XLSX_ATTACHMENT_POSITION_UNAVAILABLE", "message": "diagnostic value must stay upstream",
               "source_location": located(sheet_name="main")}

    result = parse_with_response(source, response("xlsx", [main, second], [warning]), "包根/资料/资产.xlsx")
    rows = [entry for entry in result["blocks"] if entry.get("source_type") == "sheet_row"]
    display = "2026-12-12 05:06:07\t\t0\tFalse\t1 day, 0:01:30\t09:30:00\t2026-12-12T05:06:07\t1904-01-03 00:00:00"
    assert result["doc"]["content"] == "Host\tIP\tPort\tVersion\n" + display + "\nanchor\t\t\tother\n=== hidden ===\nhidden evidence"
    assert result["doc"]["file_name"] == "资产.xlsx"
    assert [(r["source_location"]["sheet"], r["source_location"]["row"]) for r in rows] == [
        ("main", 1), ("main", 3), ("main", 4), ("hidden", 2),
    ]
    assert rows[1]["content"] == "表头：Host\tIP\tPort\tVersion\n" + display
    assert rows[1]["source_location"]["row_hidden"] and rows[3]["source_location"]["sheet_hidden"]
    assert rows[1]["source_columns"][1] == {"column": 3, "header": "Port", "value": "0"}
    assert rows[2]["source_location"]["merge_ranges"] == ["A4:C4"]
    assert [entry["attachment_id"] for entry in result["blocks"] if "attachment_id" in entry] == ["att_1"]
    assert [entry["parse_warning"] for entry in result["blocks"] if "parse_warning" in entry] == [warning["code"]]
    assert warning["message"] not in str(result)
    rebound = doc_parser.rebind_file_bundle(result, "另一个目录/资产.xlsx")
    assert rebound["blocks"][1]["block_id"] != result["blocks"][1]["block_id"]
    assert rebound["blocks"][1]["source_location"] == result["blocks"][1]["source_location"]
    assert doc_parser.rebind_file_bundle(rebound, result["doc"]["path"]) == result


def test_review_word_directory_text_does_not_replace_body_evidence(tmp_path, monkeypatch):
    source = tmp_path / "contents.docx"
    xml = (
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        '<w:body><w:p><w:r><w:t>A</w:t></w:r></w:p><w:p><w:r><w:t>B</w:t></w:r></w:p>'
        '<w:sdt><w:sdtPr><w:docPartObj><w:docPartGallery w:val="Table of Contents"/>'
        '</w:docPartObj></w:sdtPr><w:sdtContent><w:p><w:r><w:t>A</w:t></w:r></w:p>'
        '</w:sdtContent></w:sdt><w:p><w:r><w:t>C</w:t></w:r></w:p></w:body></w:document>'
    )
    with zipfile.ZipFile(source, "w") as package:
        package.writestr("word/document.xml", xml)
    toc = block("paragraph", located(block_index=3, word_xml_path=[1, 3, 2, 1]), text="A")
    body = [block("paragraph", located(block_index=position), text=text)
            for position, text in ((1, "A"), (2, "B"), (4, "C"))]
    parsed = parse_with_response(source, response("docx", [*body[:2], toc, body[2]]))
    assert parsed["blocks"][2]["source_location"]["word_xml_path"] == [1, 3, 2, 1]
    assert parsed["blocks"][2]["source_navigation"] is True
    assert parsed["doc"]["content"] == "A\nB\nA\nC"

    monkeypatch.setattr(doc_parser, "parse_file_bundle", lambda *_args, **_kwargs: parsed)
    index = build_material_index(str(tmp_path))
    assert [doc["content"] for doc in index.documents_under(str(tmp_path))] == ["A\nB\nC"]
    candidates = index.retrieve({"required_fields": []}, {}, level=2)
    assert [candidate["content"] for candidate in candidates] == ["A", "B", "C"]
    assert [candidate["source_location"]["paragraph"] for candidate in candidates] == [1, 2, 3]


def test_review_word_resolves_toc_style_names_and_inheritance(tmp_path):
    source = tmp_path / "contents.docx"
    ns = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    styles = f'''<w:styles {ns}>
      <w:style w:type="paragraph" w:styleId="31"><w:name w:val="toc 3"/></w:style>
      <w:style w:type="paragraph" w:styleId="Entry"><w:basedOn w:val="Intermediate"/></w:style>
      <w:style w:type="paragraph" w:styleId="Intermediate"><w:basedOn w:val="31"/></w:style>
      <w:style w:type="paragraph" w:styleId="82"><w:name w:val="TOC 3 notes"/><w:basedOn w:val="Cycle"/></w:style>
      <w:style w:type="paragraph" w:styleId="Cycle"><w:basedOn w:val="82"/></w:style>
      <w:style w:type="character" w:styleId="Inline"><w:name w:val="toc 1"/></w:style>
    </w:styles>'''
    samples = ("82", "31", "Entry", "TOC1", None, "Inline")
    paragraphs, nodes = [], []
    for number, style in enumerate(samples, 1):
        style_xml = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
        text = f"Text {number} on page 4"
        paragraphs.append(f'<w:p>{style_xml}<w:r><w:t>Text {number} on page </w:t></w:r>'
                          '<w:fldSimple w:instr="PAGEREF chapter"><w:r><w:t>4</w:t></w:r></w:fldSimple></w:p>')
        nodes.append(block("paragraph", located(block_index=number, word_xml_path=[1, number]), text=text))
    with zipfile.ZipFile(source, "w") as package:
        package.writestr("word/document.xml", f'<w:document {ns}><w:body>{"".join(paragraphs)}</w:body></w:document>')
        package.writestr("word/styles.xml", styles)

    parsed = parse_with_response(source, response("docx", nodes))
    blocks = parsed["blocks"]
    assert parsed["doc"]["content"] == "\n".join(node["text"] for node in nodes)
    assert parsed["doc"]["review_content"] == "\n".join(nodes[i]["text"] for i in (0, 4, 5))
    assert [entry["source_location"]["word_xml_path"] for entry in blocks] == [[1, i] for i in range(1, 7)]
    assert [entry["source_location"]["paragraph"] for entry in blocks] == list(range(1, 7))
    assert [entry["source_location"]["block_index"] for entry in blocks if entry.get("source_navigation")] == [2, 3, 4]


@pytest.mark.parametrize("styles_xml", [None, "<styles", "oversized", "doctype"])
def test_review_word_retains_inline_toc_markers_without_usable_styles(tmp_path, monkeypatch, styles_xml):
    source = tmp_path / "contents.docx"
    ns = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    styles = f'''<w:styles {ns}>
      <w:style w:type="paragraph" w:styleId="31"><w:name w:val="toc 3"/></w:style>
    </w:styles>'''
    if styles_xml == "oversized":
        monkeypatch.setattr(document_service_adapter, "_WORD_STYLES_LIMIT", len(styles.encode()) - 1)
        styles_xml = styles
    if styles_xml == "doctype":
        styles_xml = "<!DOCTYPE w:styles>" + styles
    document = f'''<w:document {ns}><w:body>
      <w:p><w:pPr><w:pStyle w:val="31"/></w:pPr></w:p>
      <w:p><w:pPr><w:pStyle w:val="TOC1"/></w:pPr></w:p>
      <w:sdt><w:sdtPr><w:docPartObj><w:docPartGallery w:val="目录"/></w:docPartObj></w:sdtPr>
        <w:sdtContent><w:p/></w:sdtContent></w:sdt>
    </w:body></w:document>'''
    with zipfile.ZipFile(source, "w") as package:
        package.writestr("word/document.xml", document)
        if styles_xml is not None:
            package.writestr("word/styles.xml", styles_xml)

    assert document_service_adapter._word_toc_paths(source) == ({(1, 2), (1, 3, 2, 1)}, 1)


def test_word_reconstructs_visible_rows_and_physical_locations(tmp_path):
    source = tmp_path / "word.docx"
    source.write_bytes(b"Word input for HTTP fixture")
    part = {"kind": "footer", "path": "word/footer1.xml", "variant": "default", "section_number": 1}
    text_box = [{"textbox_index": 1}]

    def cell(row, column, text, **fields):
        position = located(block_index=4, word_table_path=[{"row_number": row, "column_number": column}])
        paragraph = {**position, "word_table_path": [{**position["word_table_path"][0], "cell_block_index": 1}]}
        return block("cell", position, [block("paragraph", paragraph, text=text)], **fields)

    def row(number, cells):
        return block("table_row", located(block_index=4, word_table_path=[{"row_number": number}]), cells)

    nodes = [
        block("paragraph", located(block_index=1), text="Heading", heading_level=1),
        block("paragraph", located(block_index=2, word_paragraph_xml_paths=[[1, 2], [1, 3]]), text="inserted moved-to"),
        block("word_textbox", located(block_index=3, word_textbox_path=text_box), [
            block("paragraph", located(block_index=3, word_textbox_path=[{"textbox_index": 1, "block_index": 1}]),
                  text="box text"),
        ]),
        block("table", located(block_index=4), [
            row(1, [cell(1, 1, "Host", column_span=2), cell(1, 3, "IP"), cell(1, 4, "Port")]),
            row(2, [cell(2, 1, "merged", column_span=2, row_span=2), cell(2, 4, "8000")]),
            row(4, [cell(4, 3, "10.0.0.1"), cell(4, 4, "9000")]),
        ]),
        block("word_footer", located(word_part=part), [block("paragraph", located(block_index=1, word_part=part),
                                                            text="shared footer")]),
    ]
    result = parse_with_response(source, response("docx", nodes), "包根/变更/word.docx")
    assert result["doc"]["content"] == ("Heading\ninserted moved-to\nbox text\n\nHost\tHost\tIP\tPort\n"
                                        "merged\tmerged\t\t8000\nmerged\tmerged\t10.0.0.1\t9000\n\nshared footer")
    rows = [entry for entry in result["blocks"] if entry["source_type"] == "table_row"]
    assert [(r["source_location"]["row"], r["source_location"]["word_table_path"][0]["row_number"]) for r in rows] == [
        (1, 1), (2, 2), (3, 4),
    ]
    assert rows[1]["section"] == "Heading"
    assert rows[1]["source_columns"][-1] == {"column": 4, "header": "Port", "value": "8000"}
    assert result["blocks"][1]["source_location"]["word_paragraph_xml_paths"] == [[1, 2], [1, 3]]
    assert result["blocks"][2]["source_location"]["word_textbox_path"][0]["block_index"] == 1
    assert result["blocks"][-1]["source_location"]["word_part"] == part
    nodes[3]["children"][-1]["children"][0]["source_location"]["word_table_path"][0]["row_number"] = 3
    invalid = parse_with_response(source, response("docx", nodes))
    assert invalid["service_error"] == {"code": "DOCUMENT_SERVICE_RESPONSE_INVALID", "status": 200, "request_id": REQUEST_ID}


def test_word_preserves_legacy_paragraph_numbers_around_content_controls(tmp_path):
    source = tmp_path / "word.docx"
    source.write_bytes(b"Word input for HTTP fixture")
    nodes = [
        block("paragraph", located(block_index=1), text="first"),
        block("paragraph", located(block_index=2, word_xml_path=[1, 2, 2, 1]), text="inside a content control"),
        block("paragraph", located(block_index=3), text=""),
        block("paragraph", located(block_index=4), text="after an empty paragraph"),
    ]
    result = parse_with_response(source, response("docx", nodes))
    assert [entry["source_location"]["paragraph"] for entry in result["blocks"]] == [1, None, 3]
    assert result["blocks"][1]["source_location"]["word_xml_path"] == [1, 2, 2, 1]
    assert "inside a content control" in result["doc"]["content"]


def test_pdf_keeps_line_coordinates_and_table_headers_without_repeating_full_text(tmp_path):
    source = tmp_path / "report.pdf"
    source.write_bytes(b"%PDF-1.4 synthetic")

    def pos(bbox):
        return located(page_number=2, bbox=bbox)

    table = block("table", pos([0, 50, 100, 95]), [
        block("table_row", pos([0, 50, 100, 70]), [
            block("cell", pos([0, 50, 50, 70]), text="Host"), block("cell", pos([50, 50, 100, 70]), text="IP"),
        ]),
        block("table_row", pos([0, 70, 100, 95]), [
            block("cell", None, text=""), block("cell", pos([50, 70, 100, 95]), text="0"),
        ]),
    ])
    pages = [block("pdf_page", located(page_number=1), []), block("pdf_page", located(page_number=2), [
        block("text", pos([0, 10, 80, 20]), text="Unique evidence"),
        block("text", pos([0, 30, 90, 40]), text="Another line"),
        table,
    ])]
    warnings = [{"code": "PDF_PAGE_NO_TEXT", "message": "no text", "source_location": located(page_number=1)},
                {"code": "PDF_TABLE_SKIPPED", "message": "table skipped", "source_location": located(page_number=2)}]
    result = parse_with_response(source, response("pdf", pages, warnings), "包根/检查项/report.pdf")
    assert result["doc"]["content"] == "Unique evidence\nAnother line"
    rows = [entry for entry in result["blocks"] if entry["source_type"] == "table_row"]
    assert rows[-1]["source_columns"] == [{"column": 2, "header": "IP", "value": "0"}]
    assert rows[-1]["source_location"]["bbox"] == [0, 70, 100, 95]
    assert [(entry["parse_warning"], entry["source_location"]["page"]) for entry in result["blocks"]
            if "parse_warning" in entry] == [("PDF_PAGE_NO_TEXT", 1), ("PDF_TABLE_SKIPPED", 2)]
    fields = _normalize_extracted({"字段": {"found": True, "value": "Unique evidence", "evidence": "Unique evidence",
                                            "source": "report.pdf"}}, ["字段"], result["blocks"])
    assert fields["字段"]["source"] == "包根/检查项/report.pdf"
    assert fields["字段"]["source_location"]["line"] == 1
    assert fields["字段"]["source_location"]["bbox"] == [0, 10, 80, 20]
    pages[1]["children"][0]["source_location"]["page_number"] = 1
    invalid = parse_with_response(source, response("pdf", pages))
    assert invalid["service_error"]["code"] == "DOCUMENT_SERVICE_RESPONSE_INVALID"


def test_lazy_review_keeps_snapshot_when_started_outside_initial_scope(tmp_path):
    initial = tmp_path / "initial"
    initial.mkdir()
    (initial / "one.txt").write_bytes(b"initial")
    (tmp_path / "pending.txt").write_bytes(b"pending")
    with _text_server() as (old_url, old_replies, old_requests), _text_server() as (new_url, new_replies, new_requests):
        old_replies[b"initial"] = (200, success_response("initial evidence"))
        old_replies[b"pending"] = (200, success_response("old evidence"))
        new_replies[b"pending"] = (200, success_response("new evidence"))
        with config.settings_scope(_values(old_url, "old-token")):
            index = build_material_index(str(tmp_path), initial_directories=[str(initial)])
        with config.settings_scope(_values(new_url, "new-token")):
            index.expand()
            docs, _ = doc_parser.parse_material_directory(str(tmp_path), [tmp_path / "pending.txt"])
    assert [doc["content"] for doc in index.docs] == ["initial evidence", "old evidence"]
    assert [doc["content"] for doc in docs] == ["new evidence"]
    assert [request[1] for request in old_requests] == ["Bearer old-token", "Bearer old-token"]
    assert [request[1] for request in new_requests] == ["Bearer new-token"]


@pytest.mark.parametrize("operation", ["parse", "parse-review"])
def test_owned_parse_empty_configuration_uses_original_local_path(tmp_path, operation):
    start_process_runtime()
    source = tmp_path / "digest.txt"
    source.write_text("local evidence", encoding="utf-8")
    result = parse_subprocess.parse_file_subprocess(source, "材料/正式名.txt", settings=LOCAL,
                                                   deadline=time.monotonic() + 15, operation=operation)
    assert result["doc"]["content"] == "local evidence"
    assert result["doc"]["file_name"] == "正式名.txt"
    assert result["blocks"][0]["path"] == "材料/正式名.txt"


@pytest.mark.parametrize("exit_code, output", [(1, '{"doc":null,"blocks":[]}'), (0, None), (0, '{"doc":nu'),
                                              (0, '{"doc":null,"blocks":[null]}'),
                                              (0, '{"doc":null,"blocks":[],"service_error":{"code":"FAKE","status":500,"request_id":null}}')])
def test_parse_process_rejects_crash_or_incomplete_output(monkeypatch, tmp_path, exit_code, output):
    class Process:
        def __init__(self, _, arguments, **kwargs):
            assert kwargs["settings"] == LOCAL
            assert float(arguments[-1]) == deadline
            if output is not None:
                Path(arguments[2]).write_text(output, encoding="utf-8")

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            pass

        def wait(self, timeout):
            assert 0 < timeout <= 3
            return exit_code

    deadline = time.monotonic() + 3
    monkeypatch.setattr(parse_subprocess, "OwnedProcess", Process)
    with pytest.raises(DocumentServiceError, match="DOCUMENT_SERVICE_WORKER_FAILED"):
        parse_subprocess.parse_file_subprocess(tmp_path / "one.txt", "one.txt", settings=LOCAL, deadline=deadline)


def test_office_service_failure_never_reaches_local_fallback(tmp_path, monkeypatch):
    source = tmp_path / "service_down.docx"
    source.write_bytes(b"test")
    monkeypatch.setattr(doc_parser, "_local_file_bundle", lambda *args: pytest.fail("local fallback"))
    with _text_server() as (url, replies, requests), config.settings_scope(_values(url, "fixture")):
        replies[b"test"] = (503, error_response("SERVICE_UNAVAILABLE", retryable=True))
        with pytest.raises(DocumentServiceError, match="SERVICE_UNAVAILABLE") as raised:
            orchestrator._fallback_documents(str(tmp_path), {})
    assert (raised.value.status, raised.value.request_id) == (503, REQUEST_ID)
    assert len(requests) == 1


def test_review_workspace_excludes_failed_redaction_before_outbound_parse(tmp_path, monkeypatch, caplog):
    secret = "synthetic-private-verification-82047"
    data = io.BytesIO()
    workbook = Workbook()
    workbook.active.append([secret])
    workbook.active.append([])
    workbook.active.append(["IP", "用户名", "密码"])
    workbook.active.append(["192.0.2.1", "operator", secret])
    second = workbook.create_sheet("other")
    second.append(["用户名", "口令", "自定义"])
    second.append(["ops", secret, secret])
    workbook.save(data)
    ambiguous = io.BytesIO()
    second.append(["口令", "登录名"])
    second.append([secret, "ops"])
    workbook.save(ambiguous)
    workbook.close()
    source = io.BytesIO()
    name = archive_handler.OS_ACCOUNT_WORKBOOK
    with zipfile.ZipFile(source, "w") as archive:
        archive.writestr(f"原包/正常/{name}", data.getvalue())
        archive.writestr(f"原包/错位/{name}", ambiguous.getvalue())
        archive.writestr(f"原包/损坏/{name}", secret)
    unpacked = tmp_path / "unpacked"
    unpacked.mkdir()
    workspace = archive_handler.material_workspace.set(str(unpacked))
    try:
        extracted = archive_handler.extract_and_filter(source.getvalue())
    finally:
        archive_handler.material_workspace.reset(workspace)
    captured = []

    def record_upload(path, **_kwargs):
        with zipfile.ZipFile(path) as package:
            assert all(secret.encode() not in package.read(entry) for entry in package.infolist())
        captured.append(Path(path).parent.name)
        return response("xlsx", [block("sheet", located(sheet_name="Sheet"), [
            block("sheet_row", located(sheet_name="Sheet", row_number=4), [sheet_cell("Sheet", 4, "B", "operator")]),
        ])])

    archive_handler.sanitize_os_account_workbooks(extracted)
    monkeypatch.setattr(doc_parser.document_service_client, "parse_document", record_upload)
    with config.settings_scope(_values("http://127.0.0.1:1", "fixture")):
        docs, blocks = doc_parser.parse_material_directory(extracted)
    assert captured == ["正常"]
    assert docs[0]["path"] == f"原包/正常/{name}"
    assert docs[0]["file_time"]["source"] == "zip_entry"
    assert secret not in json.dumps([docs, blocks], ensure_ascii=False) + caplog.text
