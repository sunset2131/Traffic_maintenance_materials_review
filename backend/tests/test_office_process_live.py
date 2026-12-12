"""Real Office conversions against an explicitly selected disposable server."""
import os
import sys
from pathlib import Path

import pymupdf
import pytest
from docx import Document
from openpyxl import Workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.document_service_client import preview_pdf
from services.source_evidence import _annotate_pdf


@pytest.mark.parametrize("kind", ["docx", "xlsx"])
def test_office_preview_and_highlight(tmp_path, kind):
    target = os.environ.get("TEST_DOCUMENT_SERVICE_URL")
    token = os.environ.get("TEST_DOCUMENT_SERVICE_TOKEN")
    if not target or not token:
        pytest.skip("需要专用测试文档服务")
    source = tmp_path / ("proof." + kind)
    quote = "EvidenceFixture"
    if kind == "docx":
        doc = Document()
        doc.add_paragraph(quote)
    else:
        doc = Workbook()
        doc.active.cell(1, 1, quote)
        doc.active.column_dimensions["A"].width = 40
    doc.save(source)
    pdf, request_id = preview_pdf(source, values={"DOCUMENT_SERVICE_URL": target, "DOCUMENT_SERVICE_TOKEN": token})
    assert request_id and pdf.startswith(b"%PDF")
    annotated, matches = _annotate_pdf(pdf, quote)
    assert len(matches) == 1
    with pymupdf.open(stream=annotated, filetype="pdf") as result:
        assert len(list(result[0].annots() or [])) == 1
