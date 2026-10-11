import sys
import tempfile
import unittest
import zipfile
from unittest.mock import patch
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from openpyxl import Workbook
from docx import Document
from pipeline.doc_parser import parse_directory, parse_structured_directory


class StructuredDocumentParserTests(unittest.TestCase):
    def test_docx_heading_context_is_preserved_on_paragraphs_and_tables(self):
        with tempfile.TemporaryDirectory() as directory:
            document = Document()
            document.add_heading("软件部署清单", level=1)
            document.add_paragraph("程序名称：Nginx 端口：8080")
            table = document.add_table(rows=2, cols=2)
            table.cell(0, 0).text = "程序名称"
            table.cell(0, 1).text = "安装路径"
            table.cell(1, 0).text = "Nginx"
            table.cell(1, 1).text = "/opt/nginx"
            document.save(Path(directory, "系统说明.docx"))
            blocks = parse_structured_directory(directory)
        paragraph = next(block for block in blocks if "8080" in block["content"])
        deployment = next(block for block in blocks if "/opt/nginx" in block["content"])
        self.assertEqual(paragraph["section"], "软件部署清单")
        self.assertEqual(deployment["section"], "软件部署清单")

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_xlsx_blocks_preserve_sheet_row_and_header_context_without_changing_flat_parser(self):
        path = self.root / "assets.xlsx"
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "Production"
        sheet.append(["Host", "IP", "Environment"])
        sheet.append(["app-prod-01", "10.10.1.20", "Production"])
        workbook.save(path)

        flat = parse_directory(str(self.root))
        blocks = parse_structured_directory(str(self.root))

        self.assertEqual(len(flat), 1)
        self.assertIn("app-prod-01", flat[0]["content"])
        data_block = next(block for block in blocks if "app-prod-01" in block["content"])
        self.assertEqual(data_block["source_location"]["sheet"], "Production")
        self.assertEqual(data_block["source_location"]["row"], 2)
        self.assertIn("Host\tIP\tEnvironment", data_block["content"])
        self.assertEqual(data_block["source_headers"], ["Host", "IP", "Environment"])

    def test_docx_blocks_include_header_and_footer_context(self):
        path = self.root / "handover.docx"
        document = Document()
        document.add_paragraph("hostname: app-prod-01")
        document.sections[0].header.paragraphs[0].text = "header-system: Linux"
        document.sections[0].footer.paragraphs[0].text = "footer-environment: production"
        document.save(path)

        blocks = parse_structured_directory(str(self.root))
        parts = {
            block["source_location"].get("part"): block["content"]
            for block in blocks
            if block["source_location"].get("part") in {"header", "footer"}
        }
        self.assertIn("header-system: Linux", parts.get("header", ""))
        self.assertIn("footer-environment: production", parts.get("footer", ""))

    def test_incomplete_docx_package_reports_parse_error_after_word_fallback_fails(self):
        path = self.root / "broken.docx"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("[Content_Types].xml", "<Types/>")
            archive.writestr("theme/theme1.xml", "<a:theme/>")

        with patch("pipeline.doc_parser._convert_office_file", return_value=None):
            blocks = parse_structured_directory(str(self.root))

        error = next(block for block in blocks if block.get("parse_error"))
        self.assertEqual(error["path"], "broken.docx")
        self.assertIn("word/document.xml", error["parse_error"])


if __name__ == "__main__":
    unittest.main()
