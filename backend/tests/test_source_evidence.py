import json
import io
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

try:
    import pymupdf as fitz
except ModuleNotFoundError:  # pragma: no cover - compatibility with older PyMuPDF releases
    import fitz
from docx import Document
from openpyxl import Workbook
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from config import settings_scope
from db.models import Base, ReviewItem, ReviewRun, ReviewTask, System
from services.review_store import save_full_review
from services.runtime_settings import document_tools
from services.source_evidence import (
    EvidencePreviewError,
    _annotate_pdf,
    _convert_office_to_pdf,
    _read_source_member,
    build_evidence_preview,
    list_item_evidence,
)


class SourceEvidenceTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.upload_dir = self.root / "uploads"
        self.archive_dir = self.upload_dir / "review-tasks"
        self.archive_dir.mkdir(parents=True)
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(self.engine, expire_on_commit=False)

    def tearDown(self):
        self.engine.dispose()
        self.temp_dir.cleanup()

    def test_preview_releases_database_session_before_rendering(self):
        from contextlib import contextmanager
        import main

        open_sessions = []
        source = object()

        @contextmanager
        def session():
            open_sessions.append(True)
            try:
                yield None
            finally:
                open_sessions.pop()

        def render(value):
            self.assertIs(value, source)
            self.assertFalse(open_sessions)
            return b"pdf", [], "ready"

        with patch.object(main, "SessionLocal", session), patch.object(main, "resolve_evidence_preview", return_value=source), \
             patch.object(main, "render_evidence_preview", side_effect=render):
            self.assertEqual(main._build_item_evidence_preview(1, 2, "test"), (b"pdf", [], "ready"))

    def test_full_review_persists_its_evidence_run_and_lists_no_paths(self):
        archive = self.archive_dir / "source.zip"
        self._write_pdf_archive(archive, "evidence.pdf", "The unified service desk owner is Lin Wei.")
        with self.Session() as db:
            result = save_full_review(db, self._report("The unified service desk owner is Lin Wei."), "source.zip", 20)
            run_id = result["run"]["id"]
            task = ReviewTask(
                task_type="new_full", status="succeeded", system_id=result["system"]["id"],
                review_run_id=run_id, source_file_name="source.zip",
                source_file_path="review-tasks/source.zip", source_file_size=20,
            )
            db.add(task)
            db.commit()
            item = db.query(ReviewItem).filter_by(run_id=run_id).one()
            with patch("services.source_evidence.UPLOAD_DIR", self.upload_dir):
                listed = list_item_evidence(db, run_id, item.id)

        self.assertEqual(listed["evidences"][0]["evidence_run_id"], run_id)
        self.assertEqual(listed["evidences"][0]["status"], "ready")
        self.assertNotIn("source_file_path", json.dumps(listed))
        self.assertNotIn(str(self.upload_dir), json.dumps(listed))

    def test_preview_opens_source_without_highlight_when_saved_quote_is_absent(self):
        archive = self.archive_dir / "source.zip"
        self._write_pdf_archive(archive, "evidence.pdf", "Original source text")
        with self.Session() as db:
            result = save_full_review(db, self._report("Saved quote with removed credential"), "source.zip", 20)
            run_id = result["run"]["id"]
            db.add(ReviewTask(
                task_type="new_full", status="succeeded", system_id=result["system"]["id"],
                review_run_id=run_id, source_file_name="source.zip",
                source_file_path="review-tasks/source.zip", source_file_size=20,
            ))
            db.commit()
            item = db.query(ReviewItem).filter_by(run_id=run_id).one()
            with patch("services.source_evidence.UPLOAD_DIR", self.upload_dir):
                evidence_id = list_item_evidence(db, run_id, item.id)["evidences"][0]["id"]
                content, matches, status = build_evidence_preview(db, run_id, item.id, evidence_id)
        self.assertEqual(status, "evidence_not_found")
        self.assertEqual(matches, [])
        with fitz.open(stream=content, filetype="pdf") as document:
            self.assertEqual(len(document), 1)
            self.assertEqual(len(list(document[0].annots() or [])), 0)

    def test_legacy_recheck_follows_base_run_and_force_pass_skips_its_raw_copy(self):
        archive = self.archive_dir / "base.zip"
        self._write_pdf_archive(archive, "evidence.pdf", "The unified service desk owner is Lin Wei.")
        with self.Session() as db:
            system = System(system_key="s", system_name="S", normalized_name="s", domain="S")
            db.add(system)
            db.flush()
            base_report = self._report("The unified service desk owner is Lin Wei.")
            base = self._run(system.id, 1, "full", base_report, base_report)
            db.add(base)
            db.flush()
            base_item = self._item(system.id, base.id, base_report["check_results"][0])
            db.add_all([
                base_item,
                ReviewTask(task_type="new_full", status="succeeded", system_id=system.id,
                           review_run_id=base.id, source_file_name="base.zip",
                           source_file_path="review-tasks/base.zip", source_file_size=20),
            ])
            db.flush()

            recheck_report = self._report("The unified service desk owner is Lin Wei.")
            recheck = self._run(system.id, 2, "recheck", recheck_report, {"check_results": []})
            db.add(recheck)
            db.flush()
            recheck_item = self._item(system.id, recheck.id, recheck_report["check_results"][0])
            db.add_all([
                recheck_item,
                ReviewTask(task_type="recheck", status="succeeded", system_id=system.id,
                           base_run_id=base.id, review_run_id=recheck.id, source_file_name="new.zip",
                           source_file_path="review-tasks/missing.zip", source_file_size=20),
            ])
            force_report = self._report("The unified service desk owner is Lin Wei.")
            force_report["force_pass_base_run_id"] = base.id
            force = self._run(system.id, 3, "force_pass", force_report, force_report)
            db.add(force)
            db.flush()
            force_item = self._item(system.id, force.id, force_report["check_results"][0])
            db.add(force_item)
            db.commit()

            with patch("services.source_evidence.UPLOAD_DIR", self.upload_dir):
                recheck_list = list_item_evidence(db, recheck.id, recheck_item.id)
                force_list = list_item_evidence(db, force.id, force_item.id)

        self.assertEqual(recheck_list["evidences"][0]["evidence_run_id"], base.id)
        self.assertEqual(recheck_list["evidences"][0]["status"], "ready")
        self.assertEqual(force_list["evidences"][0]["evidence_run_id"], base.id)

    def test_pdf_highlights_every_exact_occurrence_and_reports_pages(self):
        document = fitz.open()
        for text in ("Evidence quote appears here.", "Evidence quote appears here again."):
            page = document.new_page()
            page.insert_text((72, 72), text)
        annotated, pages = _annotate_pdf(document.tobytes(), "Evidence quote appears here")
        rendered = fitz.open(stream=annotated, filetype="pdf")
        annotations = [list(page.annots() or []) for page in rendered]
        self.assertEqual([match[0] for match in pages], [1, 2])
        self.assertEqual([len(items) for items in annotations], [1, 1])
        rendered.close()
        document.close()

    def test_pdf_does_not_guess_when_quote_is_absent_or_file_is_scanned(self):
        document = fitz.open()
        page = document.new_page()
        page.insert_text((72, 72), "Different text")
        with self.assertRaises(EvidencePreviewError) as raised:
            _annotate_pdf(document.tobytes(), "Evidence not here")
        self.assertEqual(raised.exception.status, "evidence_not_found")
        document.close()

        scanned = fitz.open()
        scanned.new_page()
        with self.assertRaises(EvidencePreviewError) as raised:
            _annotate_pdf(scanned.tobytes(), "Evidence not here")
        self.assertEqual(raised.exception.status, "scanned_pdf_unsupported")
        scanned.close()

    def test_duplicate_source_names_are_ambiguous_and_traversal_is_ignored(self):
        archive = self.root / "duplicates.zip"
        with zipfile.ZipFile(archive, "w") as zipped:
            zipped.writestr("one/evidence.pdf", b"first")
            zipped.writestr("two/evidence.pdf", b"second")
            zipped.writestr("../evidence.pdf", b"outside")
        with self.assertRaises(EvidencePreviewError) as raised:
            _read_source_member(archive, "evidence.pdf", "first")
        self.assertEqual(raised.exception.status, "source_ambiguous")

    def test_duplicate_source_names_resolve_only_when_quote_is_unique(self):
        archive = self.root / "duplicates-with-evidence.zip"
        first = fitz.open()
        first.new_page().insert_text((72, 72), "Other content")
        second = fitz.open()
        second.new_page().insert_text((72, 72), "Unique evidence quote")
        with zipfile.ZipFile(archive, "w") as zipped:
            zipped.writestr("one/evidence.pdf", first.tobytes())
            zipped.writestr("two/evidence.pdf", second.tobytes())
        first.close()
        second.close()
        member, content = _read_source_member(archive, "evidence.pdf", "Unique evidence quote")
        self.assertEqual(member, "two/evidence.pdf")
        with fitz.open(stream=content, filetype="pdf") as document:
            self.assertTrue(document[0].search_for("Unique evidence quote"))

    def test_docx_and_xlsx_conversion_outputs_can_be_annotated(self):
        docx = Document()
        docx.add_paragraph("Evidence quote appears here")
        docx_stream = io.BytesIO()
        docx.save(docx_stream)

        workbook = Workbook()
        workbook.active["A1"] = "Evidence quote appears here"
        xlsx_stream = io.BytesIO()
        workbook.save(xlsx_stream)

        pdf = fitz.open()
        pdf.new_page().insert_text((72, 72), "Evidence quote appears here")
        pdf_bytes = pdf.tobytes()
        pdf.close()

        installed = Path(self.temp_dir.name) / document_tools._LIBREOFFICE_NAMES[0]
        installed.touch()
        installed.chmod(0o755)

        def fake_convert(command, **kwargs):
            self.assertEqual(command[0], str(installed.resolve()))
            self.assertIn("--headless", command)
            self.assertTrue(kwargs["check"])
            self.assertEqual(kwargs["timeout"], 19)
            output_dir = Path(command[command.index("--outdir") + 1])
            (output_dir / "source.pdf").write_bytes(pdf_bytes)

        with (
            settings_scope({"LIBREOFFICE_PATH": str(installed), "OFFICE_AUTOMATION_TIMEOUT": 19}),
            patch.object(document_tools, "_TOOL_ROOTS", (str(installed.parent),)),
            patch("services.source_evidence.subprocess.run", side_effect=fake_convert),
        ):
            for extension, content in (
                (".doc", docx_stream.getvalue()),
                (".docx", docx_stream.getvalue()),
                (".xls", xlsx_stream.getvalue()),
                (".xlsx", xlsx_stream.getvalue()),
            ):
                with self.subTest(extension=extension):
                    converted = _convert_office_to_pdf(content, extension, f"source{extension}")
                    annotated, matches = _annotate_pdf(converted, "Evidence quote appears here")
                    self.assertEqual(len(matches), 1)
                    with fitz.open(stream=annotated, filetype="pdf") as result:
                        self.assertEqual(len(list(result[0].annots() or [])), 1)

    def _write_pdf_archive(self, archive: Path, member_name: str, text: str):
        document = fitz.open()
        page = document.new_page()
        page.insert_text((72, 72), text)
        with zipfile.ZipFile(archive, "w") as zipped:
            zipped.writestr(member_name, document.tobytes())
        document.close()

    def _report(self, quote: str) -> dict:
        item = {
            "item_name": "统一服务台",
            "pass": True,
            "score": 90,
            "reason": "已核实",
            "fields": {
                "负责人": {
                    "found": True,
                    "value": "Lin Wei",
                    "source": "evidence.pdf",
                    "evidence": quote,
                },
            },
        }
        return {
            "system_name": "S",
            "domain": "S",
            "summary": {"total": 1, "passed": 1, "failed": 0, "pass_rate": 100, "average_score": 90},
            "check_results": [item],
            "coverage": {},
        }

    def _run(self, system_id: int, run_no: int, review_type: str, merged: dict, raw: dict) -> ReviewRun:
        return ReviewRun(
            system_id=system_id, run_no=run_no, review_type=review_type, status="passed",
            result_message="通过", domain="S", system_name="S", total=1, passed=1, failed=0,
            pass_rate=100, merged_report_json=json.dumps(merged), raw_report_json=json.dumps(raw),
        )

    def _item(self, system_id: int, run_id: int, item: dict) -> ReviewItem:
        return ReviewItem(
            system_id=system_id, run_id=run_id, item_name=item["item_name"], score=item["score"],
            pass_threshold=80, passed=True, reason=item["reason"], fields_json=json.dumps(item["fields"]),
            raw_item_json=json.dumps(item),
        )


if __name__ == "__main__":
    unittest.main()
