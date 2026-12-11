import json
import io
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import MagicMock, PropertyMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from docx import Document
from openpyxl import Workbook
import config
from pipeline import doc_parser, office_converter, office_worker
from pipeline.archive_handler import _fix_filename
from pipeline.material_index import build_material_index
from services.runtime_settings import document_tools


class OfficeParsingTests(unittest.TestCase):
    def test_document_tools_require_deployed_roots_and_ignore_snapshot_roots(self):
        installed = self.root / "Installed Office"
        outside = self.root / "outside"
        installed.mkdir()
        outside.mkdir()
        name = document_tools._LIBREOFFICE_NAMES[0]
        trusted = installed / name
        untrusted = outside / name
        wrong_name = installed / "different.exe"
        for executable in (trusted, untrusted, wrong_name):
            executable.touch()
            executable.chmod(0o755)
        with (
            patch.object(document_tools, "_TOOL_ROOTS", (str(installed),)),
            patch.object(document_tools, "_STARTUP_PATH", (str(installed),)),
            patch.object(document_tools, "_DEPLOYED_LIBREOFFICE", ""),
        ):
            self.assertEqual(document_tools.resolve_document_tools({"LIBREOFFICE_PATH": str(trusted)}).libreoffice, str(trusted.resolve()))
            for invalid in (str(untrusted), str(wrong_name), str(trusted) + " --headless", str(installed / ".." / "outside" / name), name, "\\\\server\\share\\" + name):
                with self.subTest(path=invalid):
                    values = {"LIBREOFFICE_PATH": invalid, "SETTINGS_TOOL_ROOTS": str(outside)}
                    tools = document_tools.resolve_document_tools(values)
                    self.assertEqual(tools.libreoffice, str(trusted.resolve()))
                    self.assertEqual(tools.rejected_settings, ("LIBREOFFICE_PATH",))
                    probe = document_tools.document_tools_probe(values)
                    self.assertEqual(probe["status"], "unavailable")
                    self.assertTrue(probe["message"])
                    self.assertTrue(probe["libreoffice"])
                    self.assertIn("LIBREOFFICE_PATH", probe["rejected_settings"])

            probe = document_tools.document_tools_probe({"LIBREOFFICE_PATH": str(trusted)})
            self.assertEqual(probe["status"], "ok")
            self.assertIn("LibreOffice", probe["message"])

            link = installed / "linked" / name
            resolve_path = document_tools._resolved_path
            with patch.object(document_tools, "_resolved_path", side_effect=lambda path: untrusted.resolve() if path == link else resolve_path(path)):
                tools = document_tools.resolve_document_tools({"LIBREOFFICE_PATH": str(link)})
            self.assertEqual(tools.libreoffice, str(trusted.resolve()))
            self.assertIn("LIBREOFFICE_PATH", tools.rejected_settings)

        with (
            patch.object(document_tools, "_TOOL_ROOTS", ()),
            patch.object(document_tools, "_STARTUP_PATH", ()),
            patch.object(document_tools, "_DEPLOYED_LIBREOFFICE", str(untrusted)),
        ):
            self.assertEqual(document_tools.resolve_document_tools({}).libreoffice, str(untrusted.resolve()))

    def test_document_tools_probe_reports_unavailable_with_no_tools(self):
        with patch.object(document_tools, "_STARTUP_PATH", ()):
            probe = document_tools.document_tools_probe({
                "LIBREOFFICE_PATH": "", "ANTIWORD_PATH": "", "OFFICE_AUTOMATION_ENABLED": False,
            })
        self.assertEqual(probe["status"], "unavailable")
        self.assertTrue(probe["message"])
        self.assertEqual({key: probe[key] for key in ("libreoffice", "antiword", "word", "excel")}, {
            "libreoffice": False, "antiword": False, "word": False, "excel": False,
        })

    def test_office_text_and_antiword_use_one_snapshot(self):
        first = self.root / "first"
        second = self.root / "second"
        first.mkdir()
        second.mkdir()
        values = [
            {
                "LIBREOFFICE_PATH": str(directory / document_tools._LIBREOFFICE_NAMES[0]),
                "ANTIWORD_PATH": str(directory / document_tools._ANTIWORD_NAMES[0]),
                "ANTIWORD_MAP": mapping,
                "OFFICE_AUTOMATION_TIMEOUT": timeout,
                "OFFICE_AUTOMATION_ENABLED": False,
            }
            for directory, mapping, timeout in ((first, "UTF-8.txt", 15), (second, "8859-1.txt", 25))
        ]
        for value in values:
            for key in ("LIBREOFFICE_PATH", "ANTIWORD_PATH"):
                executable = Path(value[key])
                executable.touch()
                executable.chmod(0o755)
        current = values[0]
        commands = []

        def fake_run(command, **options):
            nonlocal current
            commands.append((command, options["timeout"]))
            if "--outdir" in command:
                current = values[1]
                output = Path(command[command.index("--outdir") + 1]) / "source.txt"
                output.write_text("Valid converted material", encoding="utf-8")
            return subprocess.CompletedProcess(command, 0, b"Valid legacy document material", b"")

        with (
            patch.object(config, "_settings_provider", lambda: current),
            patch.object(document_tools, "_TOOL_ROOTS", (str(self.root),)),
            patch.object(doc_parser.subprocess, "run", side_effect=fake_run),
        ):
            with office_converter.office_conversion_session() as session:
                self.assertIn("未启用", session.convert(str(self.root / "source.doc"), "word")[1])
                self.assertEqual(doc_parser._convert_office_to_text(str(self.root / "source.docx"))[1], "")
                self.assertTrue(doc_parser._parse_doc_with_antiword(str(self.root / "source.doc")))
            with office_converter.office_conversion_session():
                self.assertEqual(doc_parser._convert_office_to_text(str(self.root / "source.docx"))[1], "")
                self.assertTrue(doc_parser._parse_doc_with_antiword(str(self.root / "source.doc")))

        self.assertEqual([(Path(command[0]).parent.name, timeout) for command, timeout in commands], [
            ("first", 15), ("first", 15), ("second", 25), ("second", 25),
        ])
        self.assertEqual(commands[1][0][1:3], ["-m", "UTF-8.txt"])
        self.assertEqual(commands[3][0][1:3], ["-m", "8859-1.txt"])

    def test_parser_worker_receives_captured_values_and_timeout(self):
        source = self.root / "material.txt"
        source.write_text("material", encoding="utf-8")
        values = {"REVIEW_FILE_TIMEOUT": 22, "ZIP_FILENAME_ENCODING": "gbk",
                  "DOCUMENT_SERVICE_URL": "", "DOCUMENT_SERVICE_TOKEN": ""}

        def wait(timeout):
            self.assertGreater(timeout, 21)
            self.assertLessEqual(timeout, 22)
            arguments = owned.call_args.args[1]
            Path(arguments[2]).write_text('{"doc": null, "blocks": []}', encoding="utf-8")
            return 0

        with (
            config.settings_scope(values),
            patch.dict(os.environ, {"REVIEW_TASK_ID": "test"}),
            patch("services.parse_subprocess.OwnedProcess") as owned,
        ):
            owned.return_value.__enter__.return_value.wait.side_effect = wait
            self.assertEqual(doc_parser.parse_material_directory(str(self.root), [source]), ([], []))
        captured = owned.call_args.kwargs["settings"]
        self.assertEqual({key: captured[key] for key in values}, values)

    def test_legacy_zip_filename_uses_captured_encoding(self):
        filename = "材料.txt"
        member = zipfile.ZipInfo(filename.encode("gbk").decode("cp437"))
        with config.settings_scope({"ZIP_FILENAME_ENCODING": "gbk"}):
            self.assertEqual(_fix_filename(member), filename)
        with config.settings_scope({"ZIP_FILENAME_ENCODING": "cp437"}):
            self.assertEqual(_fix_filename(member), member.filename)
        member.flag_bits = 0x800
        with config.settings_scope({"ZIP_FILENAME_ENCODING": "gbk"}):
            self.assertEqual(_fix_filename(member), member.filename)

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
        app = self.fake_application("word")
        error = RuntimeError("generic exception")
        error.hresult = -2147352567
        error.excepinfo = (0, "Microsoft Word", "文件格式与文件扩展名不匹配。", "help", 25776, -2146821992)
        app.Documents.Open.side_effect = error
        with self.assertRaises(RuntimeError) as raised:
            office_worker._convert_document(app, "word", "source", "target", self.root / "bootstrap.docx")
        message = str(raised.exception)
        self.assertIn("open_source", message)
        self.assertIn("0x80020009", message)
        self.assertIn("0x800A1898", message)
        self.assertIn("文件格式与文件扩展名不匹配", message)
        app.Quit.assert_called_once()

    def test_worker_sets_security_before_open_and_closes_its_instance(self):
        for kind in ("word", "excel"):
            app = self.fake_application(kind)
            document = MagicMock()
            app.Documents.Open.return_value = document
            app.Workbooks.Open.return_value = document
            with self.subTest(kind=kind):
                office_worker._convert_document(app, kind, "source", "target", self.root / ("bootstrap.docx" if kind == "word" else "bootstrap.xlsx"))
            self.assertEqual(app.AutomationSecurity, 3)
            self.assertFalse(app.Visible)
            document.Close.assert_called_once_with(False)
            app.Quit.assert_called_once()
            opened = app.Documents.Open if kind == "word" else app.Workbooks.Open
            self.assertTrue(opened.call_args.kwargs["ReadOnly"])
            if kind == "word":
                self.assertFalse(opened.call_args.kwargs["AddToRecentFiles"])
            else:
                self.assertEqual(opened.call_args.kwargs["UpdateLinks"], 0)
                self.assertFalse(app.EnableEvents)

    def test_worker_refuses_source_when_bootstrap_does_not_match(self):
        for kind in ("word", "excel"):
            app = self.fake_application(kind)
            documents = app.Documents if kind == "word" else app.Workbooks
            documents.Item.return_value.FullName = str(self.root / "unexpected-document")
            with self.subTest(kind=kind), self.assertRaisesRegex(RuntimeError, "verify_bootstrap"):
                office_worker._convert_document(app, kind, "source", "target", self.root / "bootstrap")
            documents.Open.assert_not_called()
            documents.Item.return_value.Close.assert_not_called()
            app.Quit.assert_called_once()

    def test_bootstrap_accepts_another_path_to_the_same_file(self):
        bootstrap = self.root / "bootstrap.docx"
        bootstrap.write_bytes(b"bootstrap")
        alias = self.root / "bootstrap-alias.docx"
        alias.hardlink_to(bootstrap)
        app = self.fake_application("word")
        app.Documents.Item.return_value.FullName = str(alias)
        office_worker._convert_document(app, "word", "source", "target", bootstrap)
        app.Documents.Open.assert_called_once()

    def fake_application(self, kind):
        app = MagicMock()
        type(app).Hwnd = PropertyMock(side_effect=AttributeError("Application.Hwnd is not available"))
        documents = app.Documents if kind == "word" else app.Workbooks
        documents.Count = 1
        documents.Item.return_value.FullName = str(self.root / ("bootstrap.docx" if kind == "word" else "bootstrap.xlsx"))
        return app

    @contextmanager
    def fake_owned_process(self):
        process = MagicMock()
        thread = MagicMock()
        job = MagicMock()
        modules = {name: MagicMock() for name in ("win32con", "win32event", "win32job", "win32process")}
        modules["win32con"].CREATE_SUSPENDED = 4
        modules["win32con"].CREATE_NO_WINDOW = 0x08000000
        modules["win32event"].WAIT_OBJECT_0 = 0
        modules["win32event"].WaitForSingleObject.return_value = 0
        modules["win32job"].CreateJobObject.return_value = job
        modules["win32job"].QueryInformationJobObject.return_value = {"BasicLimitInformation": {"LimitFlags": 0}}
        modules["win32process"].CreateProcess.return_value = (process, thread, 42, 43)
        with patch.dict(sys.modules, modules), patch.object(office_worker, "_office_executable", return_value=r"C:\Office\WINWORD.EXE"), patch.object(office_worker, "_create_bootstrap", return_value=self.root / "bootstrap.docx"), patch.object(office_worker, "_record_application") as record:
            yield modules, process, thread, job, record

    def test_office_process_is_registered_and_in_job_before_it_can_start(self):
        order = []
        with self.fake_owned_process() as (modules, process, thread, job, record):
            modules["win32job"].AssignProcessToJobObject.side_effect = lambda *_args: order.append("assign")
            record.side_effect = lambda *_args: order.append("record")
            modules["win32process"].ResumeThread.side_effect = lambda *_args: order.append("resume")
            with office_worker._owned_application("word", self.root / "application.json") as owned:
                self.assertEqual(order, ["assign", "record", "resume"])
                self.assertEqual(owned[0], 42)
            created = modules["win32process"].CreateProcess.call_args.args
            self.assertTrue(created[5] & 4)
            self.assertFalse(created[4])
            self.assertIn("/x", created[1])
            modules["win32job"].TerminateJobObject.assert_called_once_with(job, 1)
            process.Close.assert_called_once()
            thread.Close.assert_called_once()
            job.Close.assert_called_once()

    def test_job_assignment_failure_terminates_only_suspended_owned_process(self):
        with self.fake_owned_process() as (modules, process, thread, job, record):
            modules["win32job"].AssignProcessToJobObject.side_effect = OSError("job rejected")
            modules["win32event"].WaitForSingleObject.side_effect = [258, 0]
            with self.assertRaisesRegex(OSError, "job rejected"):
                with office_worker._owned_application("word", self.root / "application.json"):
                    self.fail("unsafe Office startup")
            modules["win32process"].ResumeThread.assert_not_called()
            record.assert_not_called()
            modules["win32process"].TerminateProcess.assert_called_once_with(process, 1)
            job.Close.assert_called_once()
            process.Close.assert_called_once()
            thread.Close.assert_called_once()

    def test_identity_recording_failure_never_resumes_office(self):
        with self.fake_owned_process() as (modules, process, thread, job, record):
            record.side_effect = OSError("identity write failed")
            with self.assertRaisesRegex(OSError, "identity write failed"):
                with office_worker._owned_application("word", self.root / "application.json"):
                    self.fail("Office started before identity was recorded")
            modules["win32process"].ResumeThread.assert_not_called()
            modules["win32job"].TerminateJobObject.assert_called_once_with(job, 1)
            job.Close.assert_called_once()
            process.Close.assert_called_once()
            thread.Close.assert_called_once()

    def test_attribute_error_during_attach_still_cleans_owned_process(self):
        for kind in ("word", "excel"):
            with self.subTest(kind=kind), self.fake_owned_process() as (modules, _process, _thread, job, _record):
                with patch.object(office_worker, "_attach_application", side_effect=AttributeError("missing Window.Hwnd")), self.assertRaisesRegex(office_worker.OfficeConversionError, "attach_owned_application.*missing Window.Hwnd"):
                    office_worker._convert(kind, "source", "target", self.root / "application.json")
                modules["win32job"].TerminateJobObject.assert_called_once_with(job, 1)
                job.Close.assert_called_once()

    def test_process_creation_failure_closes_job_without_com_activation(self):
        with self.fake_owned_process() as (modules, _process, _thread, job, record):
            modules["win32process"].CreateProcess.side_effect = OSError("start failed")
            with self.assertRaisesRegex(OSError, "start failed"):
                with office_worker._owned_application("word", self.root / "application.json"):
                    self.fail("unexpected startup")
            record.assert_not_called()
            modules["win32process"].ResumeThread.assert_not_called()
            job.Close.assert_called_once()

    def test_attach_uses_window_object_in_owned_pid_and_never_dispatches_new_application(self):
        modules = {name: MagicMock() for name in ("pythoncom", "pywintypes", "win32com", "win32com.client", "win32con", "win32event", "win32gui", "win32process")}
        modules["win32com"].client = modules["win32com.client"]
        modules["pywintypes"].error = OSError
        modules["win32event"].WAIT_OBJECT_0 = 0
        modules["win32event"].WaitForSingleObject.return_value = 258
        modules["win32process"].GetWindowThreadProcessId.return_value = (1, 42)
        modules["win32gui"].SendMessageTimeout.return_value = (1, 500)
        window = modules["win32com.client"].Dispatch.return_value
        window.Hwnd = 123
        window.Application = self.fake_application("word")
        with patch.dict(sys.modules, modules), patch.object(office_worker, "_application_windows", return_value=[123]):
            app = office_worker._attach_application(42, MagicMock(), "word")
        self.assertIs(app, window.Application)
        modules["win32com.client"].DispatchEx.assert_not_called()
        modules["win32process"].GetWindowThreadProcessId.assert_any_call(123)

    def test_attach_refuses_a_native_object_from_another_process(self):
        modules = {name: MagicMock() for name in ("pythoncom", "pywintypes", "win32com", "win32com.client", "win32con", "win32event", "win32gui", "win32process")}
        modules["win32com"].client = modules["win32com.client"]
        modules["pywintypes"].error = OSError
        modules["win32event"].WAIT_OBJECT_0 = 0
        modules["win32event"].WaitForSingleObject.return_value = 258
        modules["win32process"].GetWindowThreadProcessId.side_effect = [(1, 42), (1, 99)]
        modules["win32gui"].SendMessageTimeout.return_value = (1, 500)
        window = modules["win32com.client"].Dispatch.return_value
        window.Hwnd = 456
        with patch.dict(sys.modules, modules), patch.object(office_worker, "_application_windows", return_value=[123]), self.assertRaisesRegex(RuntimeError, "another process"):
            office_worker._attach_application(42, MagicMock(), "word")
        modules["win32com.client"].DispatchEx.assert_not_called()

    def test_quit_failure_does_not_prevent_job_cleanup(self):
        app = self.fake_application("word")
        app.Quit.side_effect = RuntimeError("Word is not responding")
        with self.fake_owned_process() as (modules, _process, _thread, job, _record), patch.object(office_worker, "_attach_application", return_value=app):
            office_worker._convert("word", "source", "target", self.root / "application.json")
            modules["win32job"].TerminateJobObject.assert_called_once_with(job, 1)
            job.Close.assert_called_once()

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

    def test_conversion_log_distinguishes_success_failure_and_timeout(self):
        target = self.root / "converted.docx"
        target.write_bytes(b"result")
        for outcome in ("succeeded", "failed", "timeout"):
            with self.subTest(outcome=outcome), patch.object(office_converter.subprocess, "run") as run, patch.object(office_converter, "terminate_owned_application", return_value="already_exited"), self.assertLogs(office_converter.logger, "INFO") as logs:
                if outcome == "timeout":
                    run.side_effect = subprocess.TimeoutExpired("worker", 60)
                else:
                    run.return_value = subprocess.CompletedProcess([], 0 if outcome == "succeeded" else 1, b"", b"")
                office_converter.OfficeConversionSession()._run_worker(self.root / "source.doc", target, self.root / "application.json", "word")
            self.assertTrue(any(f"outcome={outcome} cleanup=already_exited" in entry for entry in logs.output))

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
        kernel.WaitForSingleObject.side_effect = [258, 0]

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

    def test_job_kill_racing_with_pid_cleanup_is_not_reported_as_failure(self):
        identity = self.root / "application.json"
        identity.write_text(json.dumps({"pid": 100, "created": 42, "executable": "winword.exe"}), encoding="utf-8")
        kernel = MagicMock()
        kernel.WaitForSingleObject.side_effect = [258, 0]
        kernel.TerminateProcess.return_value = False

        @contextmanager
        def fake_handle(_process_id):
            yield kernel, 1

        with patch.object(office_worker.sys, "platform", "win32"), patch.object(office_worker, "_process_handle", side_effect=fake_handle), patch.object(office_worker, "_process_identity", return_value={"created": 42, "executable": "winword.exe"}):
            self.assertEqual(office_worker.terminate_owned_application(identity, "word"), "already_exited")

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
