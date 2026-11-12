import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pipeline import office_converter, office_worker


@unittest.skipUnless(sys.platform == "win32" and os.environ.get("RUN_OFFICE_LIVE_TESTS") == "1", "Set RUN_OFFICE_LIVE_TESTS=1 on a Windows machine with Word and Excel")
class OfficeProcessLiveTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix="review-office-live-")
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)

    def assert_office_exited(self, identity, kind):
        self.assertTrue(identity.is_file())
        process_id = json.loads(identity.read_text(encoding="utf-8"))["pid"]
        with office_worker._process_handle(process_id) as (kernel, handle):
            if handle:
                self.assertEqual(kernel.WaitForSingleObject(handle, 5000), 0, f"Office PID {process_id} survived its worker")
        self.assertEqual(office_worker.terminate_owned_application(identity, kind), "already_exited")

    def test_real_word_and_excel_conversion_preserves_content_and_exits(self):
        from docx import Document
        from openpyxl import Workbook, load_workbook

        for kind in ("word", "excel"):
            with self.subTest(kind=kind):
                directory = self.root / kind
                directory.mkdir()
                source = directory / ("source.docx" if kind == "word" else "source.xlsx")
                if kind == "word":
                    document = Document()
                    document.add_paragraph("Word conversion cleanup verification.")
                    document.save(source)
                else:
                    workbook = Workbook()
                    workbook.active.append(["program", "port"])
                    workbook.active.append(["nginx", 8080])
                    workbook.save(source)
                    workbook.close()
                target = directory / ("target.docx" if kind == "word" else "target.xlsx")
                identity = directory / "application.json"
                result, error = office_converter.OfficeConversionSession()._run_worker(source, target, identity, kind)
                self.assertTrue(result, error)
                if kind == "word":
                    self.assertEqual(Document(result).paragraphs[0].text, "Word conversion cleanup verification.")
                else:
                    workbook = load_workbook(result)
                    try:
                        self.assertEqual(list(workbook.active.values), [("program", "port"), ("nginx", 8080)])
                    finally:
                        workbook.close()
                self.assert_office_exited(identity, kind)

    def test_real_open_failure_exits_office(self):
        for kind in ("word", "excel"):
            with self.subTest(kind=kind):
                directory = self.root / kind
                directory.mkdir()
                identity = directory / "application.json"
                result, error = office_converter.OfficeConversionSession()._run_worker(
                    directory / ("missing.doc" if kind == "word" else "missing.xls"),
                    directory / ("target.docx" if kind == "word" else "target.xlsx"),
                    identity, kind,
                )
                self.assertIsNone(result)
                self.assertIn("stage=open_source", error)
                self.assert_office_exited(identity, kind)

    def test_binary_legacy_word_document_converts_and_exits(self):
        import pythoncom
        from docx import Document

        source = self.root / "legacy.doc"
        setup = self.root / "setup"
        setup.mkdir()
        pythoncom.CoInitialize()
        try:
            with office_worker._owned_application("word", setup / "application.json") as (process_id, process, _bootstrap):
                app = office_worker._attach_application(process_id, process, "word")
                document = app.Documents.Item(1)
                document.Content.Text = "Legacy Word document cleanup verification."
                document.SaveAs2(FileName=str(source), FileFormat=0, AddToRecentFiles=False)
                document.Close(False)
                app.Quit(False)
        finally:
            pythoncom.CoUninitialize()
        self.assertEqual(source.read_bytes()[:8], bytes.fromhex("d0cf11e0a1b11ae1"))
        identity = self.root / "application.json"
        result, error = office_converter.OfficeConversionSession()._run_worker(source, self.root / "target.docx", identity, "word")
        self.assertTrue(result, error)
        self.assertIn("Legacy Word document cleanup verification.", "\n".join(paragraph.text for paragraph in Document(result).paragraphs))
        self.assert_office_exited(identity, "word")

    def test_hard_killed_worker_cleans_office_before_com_attach(self):
        code = (
            "import sys,time; from pathlib import Path; "
            "from pipeline.office_worker import _owned_application; "
            "identity=Path(sys.argv[1]); "
            "\nwith _owned_application(sys.argv[2], identity):"
            "\n identity.with_suffix('.ready').write_text('started'); time.sleep(120)"
        )
        for kind in ("word", "excel"):
            with self.subTest(kind=kind):
                directory = self.root / kind
                directory.mkdir()
                identity = directory / "application.json"
                process = subprocess.Popen(
                    [sys.executable, "-B", "-c", code, str(identity), kind],
                    cwd=Path(__file__).resolve().parents[1],
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
                try:
                    deadline = time.monotonic() + 20
                    while not identity.with_suffix(".ready").exists() and process.poll() is None and time.monotonic() < deadline:
                        time.sleep(0.05)
                    self.assertTrue(identity.with_suffix(".ready").exists(), "Office worker failed to reach startup handshake")
                    process.kill()
                    process.communicate(timeout=10)
                    self.assert_office_exited(identity, kind)
                finally:
                    if process.poll() is None:
                        process.kill()
                    process.communicate(timeout=10)
                    office_worker.terminate_owned_application(identity, kind)

    def test_conversion_keeps_other_office_instances_and_documents_intact(self):
        import pythoncom
        import win32event
        from docx import Document

        pythoncom.CoInitialize()
        try:
            for kind in ("word", "excel"):
                with self.subTest(kind=kind):
                    sentinel_directory = self.root / (kind + "-sentinel")
                    sentinel_directory.mkdir()
                    identity = sentinel_directory / "application.json"
                    with office_worker._owned_application(kind, identity) as (process_id, process, bootstrap):
                        sentinel = office_worker._attach_application(process_id, process, kind)
                        directory = self.root / (kind + "-conversion")
                        directory.mkdir()
                        source = directory / ("source.docx" if kind == "word" else "source.xlsx")
                        if kind == "word":
                            document = Document()
                            document.add_paragraph("The other Word instance must remain open.")
                            document.save(source)
                        else:
                            source = office_worker._create_bootstrap(kind, directory)
                        result, error = office_converter.OfficeConversionSession()._run_worker(
                            source, directory / ("target.docx" if kind == "word" else "target.xlsx"),
                            directory / "application.json", kind,
                        )
                        self.assertTrue(result, error)
                        self.assertEqual(win32event.WaitForSingleObject(process, 0), win32event.WAIT_TIMEOUT)
                        documents = sentinel.Documents if kind == "word" else sentinel.Workbooks
                        self.assertEqual(documents.Count, 1)
                        self.assertEqual(str(documents.Item(1).FullName), str(bootstrap))
                        sentinel.Quit(False) if kind == "word" else sentinel.Quit()
                    self.assert_office_exited(identity, kind)
        finally:
            pythoncom.CoUninitialize()

    def test_conversion_timeout_exits_office(self):
        script_directory = self.root / "worker"
        script_directory.mkdir()
        script = script_directory / "office_worker.py"
        script.write_text(
            "import sys,time\nfrom pathlib import Path\n"
            f"sys.path.insert(0, {str(Path(__file__).resolve().parents[1])!r})\n"
            "from pipeline.office_worker import _owned_application\n"
            "with _owned_application(sys.argv[1], Path(sys.argv[4])):\n"
            " time.sleep(120)\n",
            encoding="utf-8",
        )
        for kind in ("word", "excel"):
            with self.subTest(kind=kind):
                directory = self.root / kind
                directory.mkdir()
                identity = directory / "application.json"
                with patch.object(office_converter, "__file__", str(script_directory / "office_converter.py")), patch.object(office_converter, "OFFICE_AUTOMATION_TIMEOUT", 3):
                    result, error = office_converter.OfficeConversionSession()._run_worker(directory / "unused", directory / "target", identity, kind)
                self.assertIsNone(result)
                self.assertIn("转换超过", error)
                self.assert_office_exited(identity, kind)

    def test_review_parser_nested_job_converts_legacy_doc(self):
        from services.process_control import OwnedProcess

        source = self.root / "legacy.doc"
        source.write_text("Application nginx runs on host app01 with port 8080.", encoding="ascii")
        output = self.root / "parsed.json"
        with OwnedProcess("parse", [str(source), source.name, str(output)]) as process:
            self.assertEqual(process.wait(timeout=60), 0)
        result = json.loads(output.read_text(encoding="utf-8"))
        self.assertIn("nginx", result["doc"]["content"])
        self.assertTrue(result["blocks"])

    def test_asset_document_index_parses_legacy_doc_without_review_task(self):
        from services import asset_documents

        archive_path = self.root / "materials.zip"
        with zipfile.ZipFile(archive_path, "w") as archive:
            archive.writestr("7.change/plan.doc", "Application nginx runs on host app01 with port 8080.")
        with patch.object(asset_documents, "UPLOAD_DIR", self.root):
            result = asset_documents.build_document_payload([{"run_id": 1, "path": archive_path.name}])
        self.assertIn("nginx", json.dumps(result, ensure_ascii=False))
        self.assertFalse(result["coverage"]["errors"])


if __name__ == "__main__":
    unittest.main()
