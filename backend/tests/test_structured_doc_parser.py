import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from openpyxl import Workbook
from docx import Document
from pipeline.doc_parser import parse_directory, parse_structured_directory


class StructuredDocumentParserTests(unittest.TestCase):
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

    def test_incomplete_docx_package_reports_parse_error_without_office_conversion(self):
        path = self.root / "broken.docx"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("[Content_Types].xml", "<Types/>")
            archive.writestr("theme/theme1.xml", "<a:theme/>")

        blocks = parse_structured_directory(str(self.root))

        error = next(block for block in blocks if block.get("parse_error"))
        self.assertEqual(error["path"], "broken.docx")
        self.assertIn("word/document.xml", error["parse_error"])


if __name__ == "__main__":
    unittest.main()
