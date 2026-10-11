import json
import io
import subprocess
import sys
import tempfile
import unittest
import zipfile
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from docx import Document
from openpyxl import Workbook
from pipeline import doc_parser, office_converter, office_worker
from pipeline.material_index import build_material_index


class OfficeParsingTests(unittest.TestCase):
    def test_compound_doc_with_embedded_theme_zip_is_not_incomplete_docx(self):
        archive_bytes = io.BytesIO()
        with zipfile.ZipFile(archive_bytes, "w") as archive:
            archive.writestr("[Content_Types].xml", "<Types/>")
            archive.writestr("theme/theme/theme1.xml", "<theme/>")
        source = self.root / "legacy.docx"
        source.write_bytes(bytes.fromhex("d0cf11e0a1b11ae1") + archive_bytes.getvalue())
        self.assertTrue(zipfile.is_zipfile(source))
        self.assertFalse(doc_parser._is_incomplete_docx_package(str(source)))

    def test_legacy_format_detection_checks_streams_not_extension_or_embedded_zip(self):
        source = self.root / "legacy.docx"
        source.write_bytes(bytes.fromhex("d0cf11e0a1b11ae1") + b"compound document")
        for kind, stream, expected in (("word", "WordDocument", ".doc"), ("excel", "Workbook", ".xls"), ("excel", "Book", ".xls")):
            compound = MagicMock()
            compound.__enter__.return_value.exists.side_effect = lambda name: name == stream
            with self.subTest(kind=kind, stream=stream), patch("olefile.OleFileIO", return_value=compound):
                self.assertEqual(office_converter._detect_source_suffix(source, kind), expected)

    def test_encrypted_office_container_is_not_mistaken_for_legacy_doc(self):
        source = self.root / "encrypted.docx"
        source.write_bytes(bytes.fromhex("d0cf11e0a1b11ae1") + b"encrypted package")
        compound = MagicMock()
        compound.__enter__.return_value.exists.side_effect = lambda name: name in {"EncryptedPackage", "EncryptionInfo"}
        with patch("olefile.OleFileIO", return_value=compound):
            self.assertIsNone(office_converter._detect_source_suffix(source, "word"))

    def test_invalid_compound_container_preserves_original_format(self):
        source = self.root / "corrupt.docx"
        source.write_bytes(bytes.fromhex("d0cf11e0a1b11ae1") + b"not a valid compound file")
        self.assertIsNone(office_converter._detect_source_suffix(source, "word"))

    def test_conversion_stages_correct_suffix_copy_and_preserves_source(self):
        source = self.root / "材料.docx"
        contents = b"legacy source data"
        source.write_bytes(contents)
        staged_sources = []

        def fake_run(command, **_kwargs):
            staged = Path(command[4])
            staged_sources.append(staged)
            self.assertEqual(staged.suffix, ".doc")
            self.assertEqual(staged.read_bytes(), contents)
            Path(command[5]).write_bytes(b"converted package")
            return subprocess.CompletedProcess(command, 0, b"", b"")

        with patch.object(office_converter, "OFFICE_AUTOMATION_ENABLED", True), patch.object(office_converter.sys, "platform", "win32"), patch.object(office_converter, "_detect_source_suffix", return_value=".doc"), patch.object(office_converter.subprocess, "run", side_effect=fake_run) as worker, patch.object(office_converter, "terminate_owned_application"):
            with office_converter.office_conversion_session():
                converted, error = office_converter.convert_office_file(str(source), "word")
                self.assertTrue(converted)
                self.assertEqual(error, "")
                repeated, _error = office_converter.convert_office_file(str(source), "word")
                self.assertEqual(repeated, converted)
                self.assertEqual(source.read_bytes(), contents)
            worker.assert_called_once()
        self.assertFalse(staged_sources[0].exists())
        self.assertEqual(source.read_bytes(), contents)

    def test_correct_legacy_suffix_does_not_copy_source(self):
        source = self.root / "source.doc"
        source.write_bytes(b"legacy")
        session = office_converter.OfficeConversionSession()
        self.addCleanup(session.close)
        with patch.object(office_converter, "OFFICE_AUTOMATION_ENABLED", True), patch.object(office_converter.sys, "platform", "win32"), patch.object(office_converter, "_detect_source_suffix", return_value=".doc"), patch.object(session, "_run_worker", return_value=(None, "unavailable")) as worker:
            session.convert(str(source), "word")
        self.assertEqual(worker.call_args.args[0], source)

    def test_worker_error_keeps_open_stage_word_message_and_com_codes(self):
        app = MagicMock()
        app.Documents.Count = 0
        error = RuntimeError("generic exception")
        error.hresult = -2147352567
        error.excepinfo = (0, "Microsoft Word", "文件格式与文件扩展名不匹配。", "help", 25776, -2146821992)
        app.Documents.Open.side_effect = error
        fake_modules = {"win32com": MagicMock(), "win32com.client": MagicMock(), "win32process": MagicMock()}
        fake_modules["win32com"].client = fake_modules["win32com.client"]
        fake_modules["win32com.client"].DispatchEx.return_value = app
        with patch.dict(sys.modules, fake_modules), patch.object(office_worker, "_register_application"), self.assertRaises(RuntimeError) as raised:
            office_worker._convert("word", "source", "target", Path("identity"))
        message = str(raised.exception)
        self.assertIn("open_source", message)
        self.assertIn("0x80020009", message)
        self.assertIn("0x800A1898", message)
        self.assertIn("文件格式与文件扩展名不匹配", message)
        app.Quit.assert_called_once()

    def test_worker_sets_security_before_open_and_closes_its_instance(self):
        for kind in ("word", "excel"):
            app = MagicMock()
            document = MagicMock()
            app.Documents.Count = 0
            app.Documents.Open.return_value = document
            app.Workbooks.Open.return_value = document
            fake_modules = {"win32com": MagicMock(), "win32com.client": MagicMock(), "win32process": MagicMock()}
            fake_modules["win32com"].client = fake_modules["win32com.client"]
            fake_modules["win32com.client"].DispatchEx.return_value = app
            with self.subTest(kind=kind), patch.dict(sys.modules, fake_modules), patch.object(office_worker, "_register_application") as register:
                office_worker._convert(kind, "source", "target", Path("identity"))
            self.assertEqual(app.AutomationSecurity, 3)
            self.assertFalse(app.Visible)
            register.assert_called_once()
            document.Close.assert_called_once_with(False)
            app.Quit.assert_called_once()
            opened = app.Documents.Open if kind == "word" else app.Workbooks.Open
            self.assertTrue(opened.call_args.kwargs["ReadOnly"])
            if kind == "word":
                self.assertFalse(opened.call_args.kwargs["AddToRecentFiles"])
            else:
                self.assertEqual(opened.call_args.kwargs["UpdateLinks"], 0)
                self.assertFalse(app.EnableEvents)

    def test_worker_refuses_to_open_sources_in_existing_word_instance(self):
        app = MagicMock()
        app.Documents.Count = 1
        fake_modules = {"win32com": MagicMock(), "win32com.client": MagicMock(), "win32process": MagicMock()}
        fake_modules["win32com"].client = fake_modules["win32com.client"]
        fake_modules["win32com.client"].DispatchEx.return_value = app
        with patch.dict(sys.modules, fake_modules), self.assertRaises(RuntimeError):
            office_worker._convert("word", "source", "target", Path("identity"))
        app.Documents.Open.assert_not_called()
        app.Quit.assert_not_called()

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)

    def make_docx(self):
        target = self.root / "converted.docx"
        document = Document()
        document.add_heading("程序部署清单", level=1)
        document.add_paragraph("程序名称：Nginx 安装路径：/opt/nginx 监听端口：8080")
        table = document.add_table(rows=2, cols=2)
        table.cell(0, 0).text = "主机名"
        table.cell(0, 1).text = "IP地址"
        table.cell(1, 0).text = "app01"
        table.cell(1, 1).text = "10.0.0.1"
        document.save(target)
        return target

    def make_xlsx(self):
        target = self.root / "converted.xlsx"
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "部署"
        sheet.append(["程序名称", "端口"])
        sheet.append(["Nginx", 8080])
        workbook.save(target)
        workbook.close()
        return target

    def test_doc_uses_word_before_antiword_and_keeps_source_locations(self):
        source = self.root / "原文件.doc"
        source.write_bytes(b"legacy")
        converted = self.make_docx()
        with patch.object(doc_parser, "_convert_office_file", return_value=str(converted)), patch.object(doc_parser, "_parse_doc_with_antiword") as antiword:
            flat = doc_parser.parse_file(str(source))
            blocks = doc_parser._parse_structured_file(str(source), "原文件.doc")
        antiword.assert_not_called()
        self.assertEqual(flat["file_name"], "原文件.doc")
        self.assertIn("Nginx", flat["content"])
        self.assertTrue(all(block["path"] == "原文件.doc" for block in blocks))
        row = next(block for block in blocks if "app01" in block["content"])
        self.assertEqual(row["source_location"]["row"], 2)
        self.assertEqual(row["section"], "程序部署清单")

    def test_doc_unavailable_or_bad_word_result_uses_antiword(self):
        source = self.root / "legacy.doc"
        source.write_bytes(b"legacy")
        for output in (None, "�" * 40):
            with self.subTest(output=output), patch.object(doc_parser, "_parse_doc_with_office", return_value=output), patch.object(doc_parser, "_parse_doc_with_antiword", return_value="主机名：app01") as fallback:
                result = doc_parser.parse_file(str(source))
            fallback.assert_called_once()
            self.assertIn("app01", result["content"])

    def test_doc_structured_bad_conversion_uses_antiword(self):
        source = self.root / "legacy.doc"
        source.write_bytes(b"legacy")
        converted = self.root / "bad.docx"
        converted.write_bytes(b"invalid package")
        with patch.object(doc_parser, "_convert_office_file", return_value=str(converted)), patch.object(doc_parser, "_parse_doc_with_antiword", return_value="主机名：app01"):
            blocks = doc_parser._parse_structured_file(str(source), "legacy.doc")
        self.assertIn("app01", blocks[0]["content"])

    def test_docx_native_success_does_not_start_word(self):
        source = self.make_docx()
        with patch.object(doc_parser, "_convert_office_file") as conversion:
            self.assertIsNotNone(doc_parser.parse_file(str(source)))
            self.assertTrue(doc_parser._parse_structured_file(str(source), "original.docx"))
        conversion.assert_not_called()

    def test_docx_exception_and_garbled_content_use_word(self):
        source = self.root / "broken.docx"
        source.write_bytes(b"invalid package")
        converted = self.make_docx()
        with patch.object(doc_parser, "_convert_office_file", return_value=str(converted)):
            result = doc_parser.parse_file(str(source))
            blocks = doc_parser._parse_structured_file(str(source), "broken.docx")
        self.assertIn("Nginx", result["content"])
        self.assertTrue(any(block.get("source_columns") for block in blocks))
        with patch.object(doc_parser, "_parse_docx", return_value="�" * 30), patch.object(doc_parser, "_parse_office_fallback_text", return_value="软件部署端口：8080") as conversion:
            result = doc_parser.parse_file(str(source))
        conversion.assert_called_once()
        self.assertIn("8080", result["content"])

    def test_short_valid_docx_survives_unavailable_word(self):
        source = self.root / "short.docx"
        document = Document()
        document.add_paragraph("有效短文")
        document.save(source)
        with patch.object(doc_parser, "_convert_office_file", return_value=None):
            result = doc_parser.parse_file(str(source))
        self.assertEqual(result["content"], "有效短文")

    def test_xls_and_xlsx_failure_use_excel_with_rows_and_original_source(self):
        converted = self.make_xlsx()
        for suffix in (".xls", ".xlsx"):
            source = self.root / f"原文件{suffix}"
            source.write_bytes(b"invalid workbook")
            with self.subTest(suffix=suffix), patch.object(doc_parser, "_convert_office_file", return_value=str(converted)) as conversion:
                result = doc_parser.parse_file(str(source))
                blocks = doc_parser._parse_structured_file(str(source), source.name)
            self.assertTrue(all(call.args[1] == "excel" for call in conversion.call_args_list))
            self.assertEqual(result["file_name"], source.name)
            row = next(block for block in blocks if "8080" in block["content"])
            self.assertEqual(row["source_location"]["sheet"], "部署")
            self.assertEqual(row["source_location"]["row"], 2)
            self.assertEqual(row["path"], source.name)

    def test_conversion_reused_for_both_parsers_and_cleaned_after_index_build(self):
        source = self.root / "材料.doc"
        source.write_bytes(b"legacy")
        converted = self.make_docx()
        converted_bytes = converted.read_bytes()
        converted.unlink()
        targets = []

        def fake_worker(_session, _source, target, _identity, _kind):
            target.write_bytes(converted_bytes)
            targets.append(target)
            return str(target), ""

        with patch.object(office_converter, "OFFICE_AUTOMATION_ENABLED", True), patch.object(office_converter.sys, "platform", "win32"), patch.object(office_converter.OfficeConversionSession, "_run_worker", autospec=True, side_effect=fake_worker) as worker:
            index = build_material_index(str(self.root))
        worker.assert_called_once()
        self.assertFalse(targets[0].exists())
        self.assertIn("Nginx", index.docs[0]["content"])
        self.assertTrue(any(block.get("source_columns") for block in index.blocks))

    def test_failed_conversion_cached_only_within_current_session(self):
        source = self.root / "legacy.doc"
        source.write_bytes(b"legacy")
        with patch.object(office_converter, "OFFICE_AUTOMATION_ENABLED", True), patch.object(office_converter.sys, "platform", "win32"), patch.object(office_converter.OfficeConversionSession, "_run_worker", return_value=(None, "unavailable")) as worker:
            with office_converter.office_conversion_session():
                office_converter.convert_office_file(str(source), "word")
                office_converter.convert_office_file(str(source), "word")
            self.assertEqual(worker.call_count, 1)
            with office_converter.office_conversion_session():
                office_converter.convert_office_file(str(source), "word")
            self.assertEqual(worker.call_count, 2)

    def test_timeout_cleans_only_owned_application_and_returns_fallback(self):
        session = office_converter.OfficeConversionSession()
        with patch.object(office_converter.subprocess, "run", side_effect=subprocess.TimeoutExpired("worker", 60)), patch.object(office_converter, "terminate_owned_application") as cleanup:
            result = session._run_worker(self.root / "source.doc", self.root / "converted.docx", self.root / "application.json", "word")
        self.assertIsNone(result[0])
        cleanup.assert_called_once_with(self.root / "application.json", "word")

    def test_process_cleanup_refuses_pid_reuse_or_wrong_executable(self):
        identity = self.root / "application.json"
        identity.write_text(json.dumps({"pid": 100, "created": 42, "executable": "winword.exe"}), encoding="utf-8")
        kernel = MagicMock()

        @contextmanager
        def fake_handle(_process_id):
            yield kernel, 1

        for actual in ({"created": 43, "executable": "winword.exe"}, {"created": 42, "executable": "excel.exe"}):
            with patch.object(office_worker.sys, "platform", "win32"), patch.object(office_worker, "_process_handle", side_effect=fake_handle), patch.object(office_worker, "_process_identity", return_value=actual):
                office_worker.terminate_owned_application(identity, "word")
        kernel.TerminateProcess.assert_not_called()

    def test_process_cleanup_terminates_only_verified_owned_process(self):
        identity = self.root / "application.json"
        identity.write_text(json.dumps({"pid": 100, "created": 42, "executable": "winword.exe"}), encoding="utf-8")
        kernel = MagicMock()
        kernel.WaitForSingleObject.return_value = 258

        @contextmanager
        def fake_handle(_process_id):
            yield kernel, 1

        with patch.object(office_worker.sys, "platform", "win32"), patch.object(office_worker, "_process_handle", side_effect=fake_handle), patch.object(office_worker, "_process_identity", return_value={"created": 42, "executable": "winword.exe"}):
            office_worker.terminate_owned_application(identity, "word")
        kernel.TerminateProcess.assert_called_once_with(1, 1)

    def test_process_already_exiting_does_not_raise_cleanup_warning(self):
        identity = self.root / "application.json"
        identity.write_text(json.dumps({"pid": 100, "created": 42, "executable": "winword.exe"}), encoding="utf-8")
        kernel = MagicMock()
        kernel.WaitForSingleObject.side_effect = [258, 0]

        @contextmanager
        def fake_handle(_process_id):
            yield kernel, 1

        with patch.object(office_worker.sys, "platform", "win32"), patch.object(office_worker, "_process_handle", side_effect=fake_handle), patch.object(office_worker, "_process_identity", side_effect=OSError("exiting")):
            office_worker.terminate_owned_application(identity, "word")
        kernel.TerminateProcess.assert_not_called()

    def test_office_disabled_and_non_windows_do_not_launch_process(self):
        session = office_converter.OfficeConversionSession()
        with patch.object(office_converter, "OFFICE_AUTOMATION_ENABLED", False), patch.object(office_converter.subprocess, "run") as worker:
            self.assertIsNone(session.convert(str(self.root / "source.doc"), "word")[0])
        worker.assert_not_called()

    def test_quality_checks_reject_binary_noise_but_accept_short_valid_text(self):
        for text in ("", "�" * 50, "\x00" * 50 + "text"):
            self.assertFalse(doc_parser._is_usable_text(text, ".doc"))
        self.assertTrue(doc_parser._is_usable_text("程序：Nginx", ".doc"))


if __name__ == "__main__":
    unittest.main()
