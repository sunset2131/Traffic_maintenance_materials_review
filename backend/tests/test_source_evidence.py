import asyncio
import io
import json
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from threading import BoundedSemaphore, Event
from types import SimpleNamespace
from unittest.mock import patch

try:
    import pymupdf as fitz
except ModuleNotFoundError:  # pragma: no cover - compatibility with older PyMuPDF releases
    import fitz
from docx import Document
from openpyxl import Workbook, load_workbook
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from config import settings_scope
from db.models import Base, ReviewItem, ReviewRun, ReviewTask, System
from services import document_service_client, source_evidence
from services.review_store import save_full_review
from services.source_evidence import (
    EvidencePreviewError,
    EvidencePreviewSource,
    _annotate_pdf,
    build_evidence_preview,
    list_item_evidence,
    render_evidence_preview,
)

LOCAL_SETTINGS = {"DOCUMENT_SERVICE_URL": "", "DOCUMENT_SERVICE_TOKEN": "", "MATERIAL_PRIVACY_REDACTION_ENABLED": False}
REMOTE_SETTINGS = {**LOCAL_SETTINGS, "DOCUMENT_SERVICE_URL": "https://docs.internal", "DOCUMENT_SERVICE_TOKEN": "synthetic-test-token"}
REQUEST_ID = "a" * 32


class SourceEvidenceTest(unittest.TestCase):
    def setUp(self):
        scope = settings_scope(LOCAL_SETTINGS)
        scope.__enter__()
        self.addCleanup(scope.__exit__, None, None, None)
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.upload_dir = self.root / "uploads"
        self.archive_dir = self.upload_dir / "review-tasks"
        self.archive_dir.mkdir(parents=True)
        self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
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

        def render(value, deadline, cancelled):
            self.assertIs(value, source)
            self.assertFalse(open_sessions)
            self.assertGreater(deadline, time.monotonic())
            self.assertFalse(cancelled.is_set())
            return b"pdf", [], "ready"

        with patch.object(main, "SessionLocal", session), patch.object(main, "resolve_evidence_preview", return_value=source), \
             patch.object(main, "render_evidence_preview_in_worker", side_effect=render):
            self.assertEqual(main._build_item_evidence_preview(1, 2, "test", Event()), (b"pdf", [], "ready"))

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
        self.assertEqual(listed["run_no"], 1)
        self.assertEqual(listed["evidences"][0]["evidence_run_no"], 1)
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
            base.id = 77  # Global record IDs need not match the system's history.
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
        self.assertEqual((recheck_list["run_no"], recheck_list["evidences"][0]["evidence_run_no"]), (2, 1))
        self.assertEqual(recheck_list["evidences"][0]["status"], "ready")
        self.assertEqual(force_list["evidences"][0]["evidence_run_id"], base.id)
        self.assertEqual((force_list["run_no"], force_list["evidences"][0]["evidence_run_no"]), (3, 1))

    def test_history_rejects_other_domains_and_newer_same_name_archives(self):
        quote = "Original evidence"
        base_archive = self.archive_dir / "base.zip"
        later_archive = self.archive_dir / "later.zip"
        self._write_pdf_archive(base_archive, "evidence.pdf", f"{quote} from the baseline")
        self._write_pdf_archive(later_archive, "evidence.pdf", f"{quote} from the later upload")
        with self.Session() as db:
            system = System(system_key="s", system_name="S", normalized_name="s", domain="S")
            db.add(system)
            db.flush()
            report = self._report(quote)
            base = self._run(system.id, 1, "full", report, report)
            other_domain = self._run(system.id, 2, "full", report, report)
            other_domain.review_domain = "OS"
            later = self._run(system.id, 4, "full", report, report)
            db.add_all([base, other_domain, later])
            db.flush()
            for candidate, name in ((base, "base.zip"), (later, "later.zip"), (other_domain, "later.zip")):
                self._add_task(db, candidate, name)
            for explicit in (later.id, other_domain.id):
                with self.subTest(explicit=explicit):
                    inherited = {**report["check_results"][0], "evidence_run_id": explicit}
                    recheck = self._run(system.id, 3, "recheck", {"check_results": [inherited]}, {"check_results": []})
                    db.add(recheck)
                    db.flush()
                    self._add_task(db, recheck, "later.zip", base_run_id=base.id)
                    item = self._item(system.id, recheck.id, inherited)
                    db.add(item)
                    db.flush()
                    with patch.object(source_evidence, "UPLOAD_DIR", self.upload_dir):
                        evidence = list_item_evidence(db, recheck.id, item.id)["evidences"][0]
                        self.assertEqual(evidence["evidence_run_id"], base.id)
                        content, _, _ = build_evidence_preview(db, recheck.id, item.id, evidence["id"])
                    with fitz.open(stream=content, filetype="pdf") as document:
                        self.assertIn("from the baseline", document[0].get_text())

            forced_report = {**report, "force_pass_base_run_id": other_domain.id}
            forced = self._run(system.id, 5, "force_pass", forced_report, report)
            db.add(forced)
            db.flush()
            item = self._item(system.id, forced.id, {**report["check_results"][0], "evidence_run_id": other_domain.id})
            db.add(item)
            db.flush()
            evidence = list_item_evidence(db, forced.id, item.id)["evidences"][0]
            self.assertEqual(evidence["status"], "archive_missing")
            self.assertIsNone(evidence["evidence_run_id"])
            self.assertIsNone(evidence["evidence_run_no"])

    def test_prefers_verified_explicit_origin_over_identical_recent_raw_evidence(self):
        with self.Session() as db:
            system = System(system_key="s", system_name="S", normalized_name="s", domain="S")
            db.add(system)
            db.flush()
            report = self._report("Saved evidence")
            base = self._run(system.id, 1, "full", report, report)
            db.add(base)
            db.flush()
            data = {**report["check_results"][0], "evidence_run_id": base.id}
            recheck = self._run(system.id, 2, "recheck", {"check_results": [data]}, report)
            db.add(recheck)
            db.flush()
            self._add_task(db, recheck, "recheck.zip", base_run_id=base.id)
            item = self._item(system.id, recheck.id, data)
            db.add(item)
            db.flush()
            evidence = list_item_evidence(db, recheck.id, item.id)["evidences"][0]
            self.assertEqual(evidence["evidence_run_id"], base.id)
            self.assertEqual(evidence["evidence_run_no"], base.run_no)
            self.assertEqual(evidence["status"], "archive_missing")

    def test_list_ready_uses_archive_availability_without_scanning_or_converting(self):
        archive = self.archive_dir / "source.zip"
        with zipfile.ZipFile(archive, "w") as zipped:
            for section in ("one", "two"):
                zipped.writestr(f"{section}/evidence.docx", b"office material")
        run_id, item_id = self._save_full(archive, "evidence.docx", "Evidence")
        with (
            self.Session() as db,
            patch.object(source_evidence, "UPLOAD_DIR", self.upload_dir),
            patch.object(source_evidence.zipfile, "ZipFile") as read_zip,
            patch.object(document_service_client, "preview_pdf") as remote,
        ):
            row = list_item_evidence(db, run_id, item_id)["evidences"][0]
        self.assertEqual(row["status"], "ready")
        self.assertEqual(row["source_file_name"], "evidence.docx")
        for operation in (read_zip, remote):
            operation.assert_not_called()

    def test_preview_route_requires_session_and_valid_item_and_returns_original_pdf(self):
        import main
        from fastapi.testclient import TestClient
        from services.authentication import Session

        archive = self.archive_dir / "source.zip"
        self._write_pdf_archive(archive, "private-folder/evidence.pdf", "Saved evidence")
        run_id, item_id = self._save_full(archive, "private-folder/evidence.pdf", "Saved evidence")
        client = TestClient(main.app)
        self.addCleanup(client.close)
        url = f"/api/review-runs/{run_id}/items/{item_id}/evidence"
        with (
            patch.object(main, "SessionLocal", self.Session),
            patch.object(source_evidence, "UPLOAD_DIR", self.upload_dir),
            patch("auth_router.auth.read_session", return_value=Session("fixture", "101", "alice", "Alice")),
            settings_scope({**REMOTE_SETTINGS, "_DOCUMENT_SERVICE_CONFIG_INVALID": True}),
        ):
            self.assertEqual(client.get(url + "/invalid/preview.pdf").status_code, 401)
            client.cookies.set("goc_review_session", "fixture-session")
            listing = client.get(url).json()
            row = listing["evidences"][0]
            self.assertEqual((listing["run_no"], row["evidence_run_no"]), (1, 1))
            preview_url = url + f"/{row['id']}/preview.pdf"
            bad_id = client.get(url + "/invalid/preview.pdf")
            self.assertEqual((bad_id.status_code, bad_id.json()["detail"]["code"]), (404, "evidence_missing"))
            wrong_item = client.get(preview_url.replace(f"/items/{item_id}/", f"/items/{item_id + 1}/"))
            self.assertEqual((wrong_item.status_code, wrong_item.json()["detail"]["code"]), (404, "item_missing"))
            with settings_scope({**LOCAL_SETTINGS, "MATERIAL_PRIVACY_REDACTION_ENABLED": True}):
                # A retired web or file override cannot hide archived evidence.
                self.assertEqual(client.get(url).json()["evidences"][0]["status"], "ready")
            preview = client.get(preview_url)
        self.assertEqual(preview.status_code, 200, preview.text if preview.status_code != 200 else "")
        self.assertEqual(preview.headers["Content-Type"], "application/pdf")
        self.assertEqual(preview.headers["X-Evidence-Preview-Status"], "ready")
        self.assertRegex(preview.headers["X-Evidence-Matches"], r"^1:\d+:\d+$")
        self.assertEqual(row["source_file_name"], "evidence.pdf")
        with fitz.open(stream=preview.content, filetype="pdf") as document:
            self.assertTrue(document[0].first_annot)

    def test_disconnect_cancels_worker_and_releases_heavy_slot(self):
        import main
        from fastapi import HTTPException

        async def exercise():
            slots = BoundedSemaphore(1)
            loop = asyncio.get_running_loop()
            started, disconnected = asyncio.Event(), asyncio.Event()

            async def receive():
                await disconnected.wait()
                return {"type": "http.disconnect"}

            def work(_run, _item, _evidence, cancelled):
                loop.call_soon_threadsafe(started.set)
                self.assertTrue(cancelled.wait(3))

            request = SimpleNamespace(receive=receive)
            with patch("services.request_runtime._heavy_slots", slots), patch.object(main, "_build_item_evidence_preview", work):
                active = asyncio.create_task(main.get_review_item_evidence_preview(request, 1, 2, "test"))
                try:
                    await asyncio.wait_for(started.wait(), 3)
                    with self.assertRaises(HTTPException) as busy:
                        await main.get_review_item_evidence_preview(request, 1, 2, "test")
                    self.assertEqual(busy.exception.detail["code"], "HEAVY_REQUEST_BUSY")
                    self.assertEqual(busy.exception.headers["Retry-After"], "5")
                finally:
                    disconnected.set()
                    await asyncio.wait_for(active, 3)
                self.assertTrue(slots.acquire(blocking=False))
                slots.release()

        asyncio.run(exercise())

    def test_worker_rejects_truncated_results_and_cleans_work_directory(self):
        from contextlib import nullcontext

        paths = []

        def launch(_operation, arguments, **_kwargs):
            workspace = Path(arguments[0])
            paths.append(workspace)
            (workspace / "result.json").write_text('{"status":"ready","matches":[[1,20,30]],"size":100}', encoding="utf-8")
            (workspace / "preview.pdf").write_bytes(b"%PDF-1.7")
            return nullcontext(SimpleNamespace(poll=lambda: 0))

        with (
            patch("services.process_control.OwnedProcess", side_effect=launch),
            self.assertRaises(EvidencePreviewError) as raised,
        ):
            source_evidence.render_evidence_preview_in_worker(
                EvidencePreviewSource(self.root / "synthetic.zip", "evidence.pdf", "Text"),
                time.monotonic() + 5, Event(),
            )
        self.assertEqual((raised.exception.http_status, raised.exception.status), (502, "preview_worker_failed"))
        self.assertFalse(paths[0].exists())

    def test_cancelled_worker_retries_cleanup_after_a_temporary_file_lock(self):
        from contextlib import nullcontext

        cancelled = Event()
        directories, attempts = [], []
        cleanup = tempfile.TemporaryDirectory.cleanup

        def launch(_operation, arguments, **_kwargs):
            directories.append(Path(arguments[0]))
            cancelled.set()
            return nullcontext(SimpleNamespace(poll=lambda: None))

        def remove(directory):
            attempts.append(directory.name)
            if len(attempts) == 1:
                raise PermissionError("A closing worker temporarily holds a file")
            cleanup(directory)

        with (
            patch("services.process_control.OwnedProcess", side_effect=launch),
            patch.object(tempfile.TemporaryDirectory, "cleanup", remove),
        ):
            result = source_evidence.render_evidence_preview_in_worker(
                EvidencePreviewSource(self.root / "synthetic.zip", "evidence.pdf", "Text"),
                time.monotonic() + 5, cancelled,
            )
        self.assertIsNone(result)
        self.assertEqual(len(attempts), 2)
        self.assertFalse(directories[0].exists())

    @unittest.skipUnless(sys.platform == "win32", "Windows Office profile paths")
    def test_worker_workspace_removes_long_windows_profile_paths(self):
        with source_evidence._preview_workspace("profile-", self.root) as directory:
            extended = Path("\\\\?\\" + str(directory))
            deep = extended.joinpath(*(["long-profile-subdirectory"] * 12))
            deep.mkdir(parents=True)
            (deep / "fixture.txt").write_text("temporary data", encoding="utf-8")
        self.assertFalse(directory.exists())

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
            zipped.writestr("one/evidence.pdf", self._pdf("First document"))
            zipped.writestr("two/evidence.pdf", self._pdf("Second document"))
            zipped.writestr("../evidence.pdf", self._pdf("Outside document"))
            zipped.writestr("C:evidence.pdf", self._pdf("Outside document"))
        for quote in ("Outside document", "document"):
            with self.subTest(quote=quote), self.assertRaises(EvidencePreviewError) as raised:
                render_evidence_preview(EvidencePreviewSource(archive, "evidence.pdf", quote))
            self.assertEqual(raised.exception.status, "source_ambiguous")

    def test_duplicate_source_names_resolve_only_when_quote_is_unique(self):
        archive = self.root / "duplicates-with-evidence.zip"
        with zipfile.ZipFile(archive, "w") as zipped:
            zipped.writestr("wrapped/one/evidence.pdf", self._pdf("Other content"))
            zipped.writestr("wrapped/two/evidence.pdf", self._pdf("Unique evidence quote"))
        content, matches, status = render_evidence_preview(EvidencePreviewSource(archive, "two/evidence.pdf", "Unique evidence quote"))
        self.assertEqual(status, "ready")
        self.assertEqual(len(matches), 1)
        with fitz.open(stream=content, filetype="pdf") as document:
            self.assertTrue(document[0].search_for("Unique evidence quote"))

    def test_exact_path_uses_only_its_member_even_when_quote_only_matches_elsewhere(self):
        archive = self.root / "exact.zip"
        original = self._pdf("Original document")
        with zipfile.ZipFile(archive, "w") as zipped:
            zipped.writestr("first/evidence.pdf", original)
            zipped.writestr("next/evidence.pdf", self._pdf("Saved evidence"))
        for path in ("first/evidence.pdf", "first\\evidence.pdf"):
            source = EvidencePreviewSource(archive, path, "Saved evidence")
            self.assertEqual(render_evidence_preview(source), (original, [], "evidence_not_found"))
        with self.assertRaises(EvidencePreviewError) as raised:
            render_evidence_preview(EvidencePreviewSource(archive, "evidence.pdf", "Saved evidence", exact_path=True))
        self.assertEqual(raised.exception.status, "source_missing")

    def test_historical_short_path_compares_both_shallow_and_nested_members(self):
        archive = self.root / "short-path.zip"
        shallow = self._pdf("Shallow document")
        with zipfile.ZipFile(archive, "w") as zipped:
            zipped.writestr("short/evidence.pdf", shallow)
            zipped.writestr("nested/short/evidence.pdf", self._pdf("Nested document"))
        path = "short/evidence.pdf"
        historical = EvidencePreviewSource(archive, path, "Nested document")
        content, matches, status = render_evidence_preview(historical)
        self.assertEqual((status, len(matches)), ("ready", 1))
        with fitz.open(stream=content, filetype="pdf") as document:
            self.assertTrue(document[0].search_for("Nested document"))
        for quote in ("document", "Absent quote"):
            with self.subTest(quote=quote), self.assertRaises(EvidencePreviewError) as raised:
                render_evidence_preview(EvidencePreviewSource(archive, path, quote))
            self.assertEqual(raised.exception.status, "source_ambiguous")
        trusted = EvidencePreviewSource(archive, path, "Nested document", exact_path=True)
        self.assertEqual(render_evidence_preview(trusted), (shallow, [], "evidence_not_found"))

    def test_historical_short_path_excludes_same_name_in_unrelated_directory(self):
        archive = self.root / "wrapped.zip"
        original = self._pdf("Original document")
        with zipfile.ZipFile(archive, "w") as zipped:
            zipped.writestr("wrapper/first/evidence.pdf", original)
            zipped.writestr("wrapper/second/evidence.pdf", self._pdf("Saved evidence"))
        source = EvidencePreviewSource(archive, "first/evidence.pdf", "Saved evidence")
        self.assertEqual(render_evidence_preview(source), (original, [], "evidence_not_found"))

    def test_zip_limits_and_member_read_error_prevent_ambiguous_selection(self):
        archive = self.root / "limited.zip"
        original = self._pdf("Saved evidence")
        with zipfile.ZipFile(archive, "w") as zipped:
            zipped.writestr("first/evidence.pdf", original)
            zipped.writestr("next/evidence.pdf", b"invalid PDF")
        source = EvidencePreviewSource(archive, "evidence.pdf", "Saved evidence")
        for limit, size, code in (
            ("MAX_SOURCE_MEMBERS", 1, "archive_missing"),
            ("MAX_SOURCE_EXPANDED_BYTES", len(original), "archive_missing"),
            ("MAX_SOURCE_MEMBER_BYTES", len(original) - 1, "conversion_failed"),
        ):
            with self.subTest(limit=limit), patch.object(source_evidence, limit, size):
                with self.assertRaises(EvidencePreviewError) as raised:
                    render_evidence_preview(source)
                self.assertEqual(raised.exception.status, code)
        with self.assertRaises(EvidencePreviewError) as raised:
            render_evidence_preview(source)
        self.assertEqual(raised.exception.status, "conversion_failed")

    def test_candidate_conversion_result_is_reused_and_budget_and_snapshot_are_shared(self):
        archive = self.root / "candidates.zip"
        with zipfile.ZipFile(archive, "w") as zipped:
            zipped.writestr("first/evidence.docx", b"selected")
            zipped.writestr("second/evidence.docx", b"other")
        calls = []

        def convert(path, *, values, render_attachments, download, remaining_budget):
            self.assertEqual(path.name, "material.docx")
            self.assertFalse(render_attachments)
            self.assertFalse(download)
            self.assertEqual(values, REMOTE_SETTINGS)
            calls.append((path.read_bytes(), remaining_budget, values))
            clock.monotonic.return_value += 1
            text = "Saved quote" if path.read_bytes() == b"selected" else "Other text"
            return self._pdf(text), REQUEST_ID

        with (
            settings_scope(REMOTE_SETTINGS),
            patch.object(source_evidence, "time") as clock,
            patch.object(document_service_client, "preview_pdf", side_effect=convert),
        ):
            clock.monotonic.return_value = 100
            pdf, matches, status = render_evidence_preview(
                EvidencePreviewSource(archive, "evidence.docx", "Saved quote"), deadline=108,
            )
        self.assertEqual([entry[0] for entry in calls], [b"selected", b"other"])
        self.assertEqual([entry[1] for entry in calls], [7.75, 6.75])
        self.assertIs(calls[0][2], calls[1][2])
        self.assertEqual(status, "ready")
        self.assertEqual(len(matches), 1)
        with fitz.open(stream=pdf, filetype="pdf") as document:
            self.assertTrue(document[0].first_annot)

    def test_candidate_failure_preserves_typed_error_after_preceding_match(self):
        archive = self.root / "candidates.zip"
        with zipfile.ZipFile(archive, "w") as zipped:
            zipped.writestr("first/evidence.docx", b"first")
            zipped.writestr("second/evidence.docx", b"second")
        for upstream, status, code in (
            (document_service_client.DocumentServiceError("DOCUMENT_ENCRYPTED", 422, REQUEST_ID), 409, "conversion_failed"),
            (document_service_client.DocumentServiceError("UNSUPPORTED_FORMAT", 415, REQUEST_ID), 409, "unsupported_format"),
            (document_service_client.DocumentServiceError("DOCUMENT_PROCESSING_TIMEOUT", 504, REQUEST_ID), 409, "processing_timeout"),
            (document_service_client.DocumentServiceError("SERVICE_BUSY", 503, REQUEST_ID), 503, "service_unavailable"),
            (document_service_client.DocumentServiceError("DOCUMENT_SERVICE_TIMEOUT", request_id=REQUEST_ID), 503, "service_unavailable"),
            (document_service_client.DocumentServiceError("UNAUTHORIZED", 401, REQUEST_ID), 503, "service_configuration_error"),
            (document_service_client.DocumentServiceError("DOCUMENT_SERVICE_RESPONSE_INVALID", 200, REQUEST_ID), 502, "service_response_invalid"),
        ):
            with (
                self.subTest(upstream=upstream.code),
                settings_scope(REMOTE_SETTINGS),
                patch.object(document_service_client, "preview_pdf", side_effect=[(self._pdf("Saved quote"), REQUEST_ID), upstream]),
                self.assertRaises(EvidencePreviewError) as raised,
            ):
                render_evidence_preview(EvidencePreviewSource(archive, "evidence.docx", "Saved quote"))
            self.assertEqual((raised.exception.http_status, raised.exception.status), (status, code))
            self.assertEqual(raised.exception.detail()["request_id"], REQUEST_ID)

    def test_account_members_are_sanitized_before_each_upload(self):
        secret = "SYNTHETIC_ACCOUNT_PASSWORD_749"
        workbook = Workbook()
        workbook.active.append(["用户名", "密码"])
        workbook.active.append(["test-user", secret])
        shifted = workbook.create_sheet("主机账号清单")
        shifted.append([secret])
        shifted.append([])
        shifted.append(["用户名", "密码", "未知列", "用途"])
        shifted.append(["second-user", secret, secret, "=B4"])
        stream = io.BytesIO()
        workbook.save(stream)
        workbook.close()
        basename = "11.1 主机账号清单.xlsx"
        archive = self.root / "accounts.zip"
        with zipfile.ZipFile(archive, "w") as zipped:
            for section in ("first", "系统后台账号"):
                zipped.writestr(f"{section}/{basename}", stream.getvalue())
        archive_before = archive.read_bytes()
        uploads = []

        def convert(path, **_kwargs):
            with zipfile.ZipFile(path) as sanitized:
                self.assertTrue(all(secret.encode() not in sanitized.read(member) for member in sanitized.namelist()))
            book = load_workbook(path)
            try:
                self.assertEqual(book["主机账号清单"]["A4"].value, "second-user")
                self.assertIsNone(book["主机账号清单"]["B4"].value)
            finally:
                book.close()
            uploads.append(path.name)
            return self._pdf("test-user" if len(uploads) == 1 else "another-user"), REQUEST_ID

        source = EvidencePreviewSource(archive, basename, "test-user")
        with settings_scope(REMOTE_SETTINGS), patch.object(document_service_client, "preview_pdf", side_effect=convert):
            pdf, _, status = render_evidence_preview(source)
        self.assertEqual(status, "ready")
        self.assertEqual(uploads, ["material.xlsx", "material.xlsx"])
        with fitz.open(stream=pdf, filetype="pdf") as document:
            self.assertNotIn(secret, document[0].get_text())
        self.assertEqual(archive_before, archive.read_bytes())

        for values, error, broken in (
            ({**REMOTE_SETTINGS, "MATERIAL_PRIVACY_REDACTION_ENABLED": True}, "conversion_failed", True),
            (REMOTE_SETTINGS, "conversion_failed", True),
        ):
            with (
                self.subTest(error=error),
                settings_scope(values),
                patch.object(document_service_client, "preview_pdf") as upload,
                patch.object(source_evidence, "sanitize_os_account_workbook_bytes", side_effect=ValueError(secret)) as sanitizer,
                self.assertRaises(EvidencePreviewError) as raised,
            ):
                render_evidence_preview(source)
            self.assertEqual(raised.exception.status, error)
            self.assertNotIn(secret, str(raised.exception.detail()))
            upload.assert_not_called()
            self.assertEqual(sanitizer.called, broken)

    def test_unrecognized_account_sheet_prevents_preview_upload(self):
        book = Workbook()
        book.active.append(["用户名", "密码"])
        book.active.append(["operator", "synthetic-private-marker"])
        book.create_sheet("未知表").append(["synthetic-private-marker"])
        data = io.BytesIO()
        book.save(data)
        book.close()
        archive = self.root / "unverified.zip"
        name = "11.1 主机账号清单.xlsx"
        with zipfile.ZipFile(archive, "w") as zipped:
            zipped.writestr(name, data.getvalue())
        with (
            settings_scope(REMOTE_SETTINGS),
            patch.object(document_service_client, "preview_pdf") as upload,
            self.assertRaises(EvidencePreviewError) as raised,
        ):
            render_evidence_preview(EvidencePreviewSource(archive, name, "operator"))
        self.assertEqual(raised.exception.status, "conversion_failed")
        upload.assert_not_called()

    def test_unconfigured_office_preview_is_a_service_error_and_original_pdf_still_works(self):
        archive = self.archive_dir / "mixed.zip"
        with zipfile.ZipFile(archive, "w") as package:
            package.writestr("proof.pdf", self._pdf("Saved quote"))
            for name in ("evidence.docx", "evidence.xlsx", "old.doc", "old.xls"):
                package.writestr(name, b"fixture")
        with settings_scope(LOCAL_SETTINGS):
            for name in ("evidence.docx", "evidence.xlsx", "old.doc", "old.xls"):
                with self.subTest(name=name), self.assertRaises(EvidencePreviewError) as caught:
                    render_evidence_preview(EvidencePreviewSource(archive, name, "Saved quote"))
                expected = "service_configuration_error" if name.endswith("x") else "unsupported_format"
                self.assertEqual(caught.exception.status, expected)
            pdf, matches, status = render_evidence_preview(EvidencePreviewSource(archive, "proof.pdf", "Saved quote"))
            self.assertEqual(status, "ready")
            self.assertTrue(matches and pdf.startswith(b"%PDF"))

    def _pdf(self, text: str) -> bytes:
        with fitz.open() as document:
            page = document.new_page()
            if text:
                page.insert_text((72, 72), text)
            return document.tobytes()

    def _write_pdf_archive(self, archive: Path, member_name: str, text: str):
        with zipfile.ZipFile(archive, "w") as zipped:
            zipped.writestr(member_name, self._pdf(text))

    def test_markdown_route_uses_single_request_and_current_session(self):
        import contextlib
        import main
        from fastapi.testclient import TestClient
        from services.authentication import Session
        from test_document_service_client import service, response, parsed, values

        archive = self.archive_dir / "test.zip"
        text = "Owner Lin Wei 10.20.30.40"
        with zipfile.ZipFile(archive, "w") as zipped:
            zipped.writestr("folder/safe.txt", text)
        run_id, item_id = self._save_full(archive, "folder/safe.txt", text)
        payload = parsed("txt", text, [{"type": "text", "text": text, "source_location": {
            "origin": "original", "line_number": 1,
        }}], markdown=text)
        path = f"/api/review-runs/{run_id}/items/{item_id}/evidence"
        auth = Session("fixture", "101", "alice", "Alice")
        with (
            service(response(payload), response(payload)) as (endpoint, requests),
            contextlib.closing(TestClient(main.app)) as client,
            settings_scope(values(endpoint)),
            patch.object(source_evidence, "UPLOAD_DIR", self.upload_dir),
            patch.object(main, "SessionLocal", self.Session),
            patch("auth_router.auth.read_session", return_value=auth) as read_session,
        ):
            self.assertEqual(client.get(path + "/test/markdown").status_code, 401)
            client.cookies.set("goc_review_session", "fixture")
            row = client.get(path).json()["evidences"][0]
            self.assertEqual(row["status"], "unsupported_format")
            self.assertEqual(row["markdown_status"], "available")
            url = path + "/" + row["id"] + "/markdown"
            with patch.object(source_evidence, "EVIDENCE_MARKDOWN_ENABLED", False):
                self.assertNotIn("markdown_status", client.get(path).json()["evidences"][0])
                self.assertEqual(client.get(url).status_code, 404)
            self.assertEqual(requests, [])
            result = client.get(url)
            self.assertEqual(result.status_code, 200, result.text)
            self.assertEqual(result.headers["cache-control"], "no-store")
            self.assertEqual(result.json()["markdown"], text)
            self.assertEqual(result.json()["file_name"], "safe.txt")
            self.assertEqual(result.json()["evidence_run_id"], run_id)
            self.assertNotIn("blocks", result.json())
            self.assertEqual(len(requests), 1)
            self.assertIn("includeMarkdown=true", requests[0].path)
            self.assertEqual(requests[0].files, [("file", "material.txt", text.encode())])
            read_session.side_effect = [auth, None]
            self.assertEqual(client.get(url).status_code, 401)
            self.assertEqual(len(requests), 1)
            read_session.side_effect = [auth, auth, None]
            self.assertEqual(client.get(url).status_code, 401)
            self.assertEqual(len(requests), 2)

    def test_markdown_refuses_hidden_sensitive_path_and_ambiguous_origin(self):
        from services.evidence_markdown import _prepare_file
        archive = self.archive_dir / "test.zip"
        for names, code in ((["账号/notes.txt"], "sensitive_source"),
                            (["notes.txt", "history/notes.txt"], "source_ambiguous")):
            with zipfile.ZipFile(archive, "w") as zipped:
                for name in names:
                    zipped.writestr(name, "not sent")
            with self.assertRaises(EvidencePreviewError) as raised:
                _prepare_file(EvidencePreviewSource(archive, "notes.txt", "not sent"), self.root, time.monotonic() + 5)
            self.assertEqual(raised.exception.status, code)
        field = {"source": "notes.txt", "evidence": "same"}
        history = [source_evidence.EvidenceRun(i, i, SimpleNamespace(id=i), {"owner": field}, full=i == 1) for i in (2, 1)]
        for explicit in (None, 3, False):
            status, _ = source_evidence._markdown_source(history, explicit, "owner", field, {})
            self.assertEqual(status, "source_ambiguous")
        status, result = source_evidence._markdown_source(history, 1, "owner", field, {1: "ready"})
        self.assertEqual((status, result[0].id), ("available", 1))

    def test_unsuccessful_task_cannot_authorize_reading_an_archive(self):
        archive = self.archive_dir / "ambiguous.zip"
        with zipfile.ZipFile(archive, "w") as zipped:
            zipped.writestr("sample.txt", "quote")
        run_id, item_id = self._save_full(archive, "sample.txt", "quote")
        with self.Session() as db:
            run = db.get(ReviewRun, run_id)
            db.query(ReviewTask).filter_by(review_run_id=run.id).one().status = "failed"
            db.flush()
            self.assertIsNone(source_evidence._claimed_task(db, run))
            row = source_evidence.list_item_evidence(db, run_id, item_id)["evidences"][0]
            self.assertNotEqual(row["markdown_status"], "available")

    def test_reading_limits_and_warning_allowlist(self):
        from services import evidence_markdown as reading

        def parse():
            return reading._parse(Path("material.txt"), "sample.txt", time.monotonic() + 5)

        text = "中" * 699050 + "ab"
        doc = {"text": "sample", "format": "txt", "markdown": text}
        payload = {"doc": doc, "blocks": [{"type": "text", "text": "sample"}],
                   "warnings": [{"code": "untrusted-text"}, {"code": "PDF_PAGE_NO_TEXT"}],
                   "request_id": "a" * 32}
        with patch.object(reading.client, "parse_document", return_value=payload) as request:
            self.assertEqual(parse()["warnings"], ["DOCUMENT_WARNING", "PDF_PAGE_NO_TEXT"])
            for value, reason in [(text + "a", "markdown_too_large"), (" ", "markdown_empty")]:
                doc["markdown"] = value
                with self.assertRaises(EvidencePreviewError) as caught:
                    parse()
                self.assertEqual(caught.exception.status, reason)
            doc["markdown"] = "## Sheet1"
            payload["blocks"] = [{"type": "attachment", "text": "notes.txt"},
                                 {"type": "sheet", "hidden": True, "children": payload["blocks"]}]
            with self.assertRaises(EvidencePreviewError) as caught:
                parse()
            self.assertEqual(caught.exception.status, "markdown_empty")
            for code, status, reason in [("CALLER_BUSY", 429, "markdown_busy"),
                                         ("PDF_NO_TEXT_LAYER", 422, "markdown_empty")]:
                request.side_effect = reading.client.DocumentServiceError(code, status)
                with self.assertRaises(EvidencePreviewError) as caught:
                    parse()
                self.assertEqual(caught.exception.status, reason)

    def test_comparison_uses_nearest_base_and_reauthorizes_each_upload(self):
        import contextlib
        import main
        from fastapi.testclient import TestClient
        from services.authentication import Session
        from test_document_service_client import service, response, parsed, values

        def reply(text):
            return response(parsed("txt", text, [{"type": "text", "text": text, "source_location": {
                "origin": "original", "line_number": 1,
            }}], markdown=text))

        def package(number, text, folder="pack"):
            filename = f"{number}.zip"
            with zipfile.ZipFile(self.archive_dir / filename, "w") as zip_file:
                zip_file.writestr(f"{folder}/1.资料/{'read' if text else 'other'}.txt", text or "other")
            return filename

        report = self._report("origin")
        report["check_results"][0]["fields"]["负责人"]["source"] = "read.txt"
        with self.Session() as db:
            system = System(system_key="s", system_name="S", normalized_name="s", domain="S")
            db.add(system)
            db.flush()
            for number, body, base in [(1, "origin", None), (2, "old", 1), (3, "unrelated", 1), (4, "new", 2)]:
                run = self._run(system.id, number, "recheck" if base else "full", report,
                                {"check_results": []} if base else report)
                run.id = 100 + number
                db.add(run)
                db.flush()
                self._add_task(db, run, package(number, body, f"pack{number}"), base_run_id=100+base if base else None)
            item = self._item(system.id, run.id, {**report["check_results"][0], "evidence_run_id": 101})
            db.add(item)
            db.commit()
        path = f"/api/review-runs/104/items/{item.id}/evidence"
        auth = Session("fixture", "101", "alice", "Alice")
        with (
            service(reply("old"), reply("new"), reply("old")) as (endpoint, requests),
            contextlib.closing(TestClient(main.app)) as client,
            settings_scope(values(endpoint)),
            patch.object(source_evidence, "UPLOAD_DIR", self.upload_dir),
            patch.object(main, "SessionLocal", self.Session),
            patch("auth_router.auth.read_session", return_value=auth) as read_session,
        ):
            client.cookies.set("goc_review_session", "fixture")
            listing = client.get(path).json()
            self.assertTrue(listing["can_compare"])
            url = path + "/" + listing["evidences"][0]["id"] + "/comparison"
            with patch.object(source_evidence, "EVIDENCE_MARKDOWN_ENABLED", False):
                self.assertEqual(client.get(url).status_code, 404)
            result = client.get(url)
            self.assertEqual(result.status_code, 200, result.text)
            body = result.json()
            self.assertEqual((body["evidence_run_no"], body["previous_run_no"], body["current_run_no"]), (1, 2, 4))
            self.assertEqual(body["lines"], [[1, None, "old"], [None, 1, "new"]])
            self.assertEqual([r.files[0][-1] for r in requests], [b"old", b"new"])
            self.assertEqual(result.headers["cache-control"], "no-store")
            read_session.side_effect = [auth, auth, None]
            self.assertEqual(client.get(url).status_code, 401)
            self.assertEqual(len(requests), 3)
            read_session.side_effect = None
            for value, status in [(None, "inherited"), ("old", "identical")]:
                package(4, value)
                data = client.get(url).json()
                self.assertEqual(data["status"], status)
                self.assertNotIn("before", data)
            package(2, "secret", "账号")
            self.assertEqual(client.get(url).json()["detail"]["code"], "sensitive_source")
            (self.archive_dir / "2.zip").unlink()
            self.assertEqual(client.get(url).json()["detail"]["code"], "archive_missing")
            self.assertEqual(len(requests), 3)

    def test_comparison_pairing_rejects_collisions_and_distinguishes_equal_text(self):
        from services.evidence_comparison import compare

        chain = [{"id": i, "run_no": i, "path": str(self.archive_dir / f"{i}.zip")} for i in (2, 1)]
        source = EvidencePreviewSource(Path(chain[0]["path"]), "1.材料/a.txt", "", True)
        with zipfile.ZipFile(source.archive, "w") as archive:
            archive.writestr(source.path, "current")
        calls = []
        def parse(path, name, deadline):
            return {"markdown": "same"}

        def run():
            return compare(source, {"origin": 2, "chain": chain}, self.root,
                           time.monotonic() + 10, parse, calls.append)

        for members, expected in [
            (["1.材料/b.txt"], "no_baseline"),
            (["1.材料/a.txt", "包/1.材料/A.txt"], "source_ambiguous"),
            (["包/1.材料/a.txt"], "same_text"),
        ]:
            with zipfile.ZipFile(chain[1]["path"], "w") as archive:
                for path in members:
                    archive.writestr(path, "previous")
            if expected == "source_ambiguous":
                with self.assertRaises(EvidencePreviewError) as caught:
                    run()
                self.assertEqual(caught.exception.status, expected)
            else:
                self.assertEqual(run()["status"], expected)
            self.assertEqual(calls, [0, 1] if expected == "same_text" else [])
        with self.assertRaises(EvidencePreviewError) as caught:
            compare(source, {"origin": 2, "chain": chain}, self.root, 0, parse, calls.append)
        self.assertEqual(caught.exception.http_status, 503)

    def test_comparison_limits(self):
        from services.evidence_comparison import changes
        self.assertTrue(changes("aa\n" * 2000, "bb\n" * 2000)["limited"])
        self.assertTrue(changes("X" * 2000, "y")["limited"])
        self.assertEqual(changes("a\nb\nc", "a\nc")["lines"], [[1, 1, "a"], [2, None, "b"], [3, 2, "c"]])

    def test_item_materials_include_unreferenced_and_verify_paths_and_identity(self):
        import contextlib
        import main
        from fastapi.testclient import TestClient
        from services.authentication import Session

        archive = self.archive_dir / "catalog.zip"
        pdf = self._pdf("Not an evidence quotation")
        with zipfile.ZipFile(archive, "w") as z:
            z.writestr("外层/01-统一服务台/a/report.pdf", pdf)
            z.writestr("外层/01-统一服务台/b/report.pdf", self._pdf("Selected"))
            z.writestr("外层/01-统一服务台/a/密码.xlsx", b"blocked")
            z.writestr("外层/01-统一服务台/a/old.xls", b"unsupported")
            z.writestr("外层/01-统一服务台/a/scan.png", b"image")
            z.writestr("外层/01-统一服务台/~$temp.docx", b"skipped")
            z.writestr("外层/02.其他/01-统一服务台/report.pdf", pdf)
            z.writestr("外层/else.pdf", pdf)
        run_id, item_id = self._save_full(archive, "b/report.pdf", "Selected")
        with self.Session() as db:
            item = db.get(ReviewItem, item_id)
            data = json.loads(item.raw_item_json)
            data["parse_errors"] = ["外层/01-统一服务台/a/report.pdf"]
            data["parse_warnings"] = [{"path": "外层/01-统一服务台/b/report.pdf"}]
            item.raw_item_json = json.dumps(data)
            db.commit()
        url = f"/api/review-runs/{run_id}/items/{item_id}/materials"
        with (
            contextlib.closing(TestClient(main.app)) as client,
            patch.object(source_evidence, "UPLOAD_DIR", self.upload_dir),
            patch.object(main, "SessionLocal", self.Session),
            patch("auth_router.auth.read_session", return_value=Session("fixture", "101", "alice", "Alice")),
        ):
            self.assertEqual(client.get(url).status_code, 401)
            client.cookies.set("goc_review_session", "fixture")
            with patch.object(zipfile.ZipFile, "open", side_effect=AssertionError("unexpected body read")):
                listing = client.get(url)
            self.assertEqual(listing.status_code, 200, listing.text)
            self.assertNotIn(str(self.root), listing.text)
            self.assertEqual(listing.headers["cache-control"], "no-store")
            rows = {r["path"].split("/", 2)[2]: r for r in listing.json()["materials"]}
            self.assertEqual(set(rows), {"a/report.pdf", "b/report.pdf", "a/密码.xlsx", "a/old.xls", "a/scan.png"})
            self.assertFalse(rows["a/report.pdf"]["referenced"])
            self.assertTrue(rows["b/report.pdf"]["referenced"])
            self.assertEqual(rows["a/report.pdf"]["parse_status"], "error")
            self.assertEqual(rows["b/report.pdf"]["parse_status"], "warning")
            for key in ("a/old.xls", "a/scan.png"):
                self.assertEqual(rows[key]["status"], "unsupported_format")
            for action in ("preview.pdf", "markdown", "comparison"):
                denied = client.get(f"{url}/{rows['a/密码.xlsx']['id']}/{action}")
                self.assertEqual(denied.json()["detail"]["code"], "sensitive_source")
            preview = f"{url}/{rows['a/report.pdf']['id']}/preview.pdf"
            self.assertEqual(client.get(url + "/mat_fake/preview.pdf").status_code, 404)
            self.assertEqual(client.get(preview.replace("/materials/", "/evidence/")).status_code, 404)
            self.assertEqual(client.get(preview.replace(f"/{item_id}/materials", "/777/materials")).status_code, 404)
            response = client.get(preview)
            self.assertEqual(response.status_code, 200, response.content[:150])
            self.assertEqual(response.content, pdf)
            self.assertEqual(response.headers["X-Evidence-Matches"], "")
            self.assertEqual(response.headers["X-Evidence-Preview-Status"], "ready")
            with patch.object(main, "render_evidence_preview_in_worker", return_value=None) as render:
                client.get(preview)
                selected = render.call_args.args[0]
            self._write_pdf_archive(archive, selected.path, "Replacement")
            with self.assertRaises(EvidencePreviewError):
                render_evidence_preview(selected)
            self.assertEqual(client.get(preview).status_code, 404)

    def test_materials_no_fields_uses_actual_chain_and_compares_selected_versions(self):
        import contextlib
        import main
        from fastapi.testclient import TestClient
        from services.authentication import Session
        from test_document_service_client import service, response, parsed, values

        def reply(text):
            return response(parsed("txt", text, [{"type": "text", "text": text, "source_location": {
                "origin": "original", "line_number": 1,
            }}], markdown=text))

        report = self._report("")
        report["check_results"][0]["fields"] = {}
        with self.Session() as db:
            system = System(system_key="s", system_name="S", normalized_name="s", domain="S")
            db.add(system)
            db.flush()
            for no, parent, files in [
                (1, None, {"a/read.txt": "before", "b/read.txt": "keep", "scan.pdf": "pdf"}),
                (2, 1, {"only2.txt": "two"}), (3, 1, {"only3.txt": "three"}),
                (4, 2, {"a/read.txt": "after"}),
            ]:
                with zipfile.ZipFile(self.archive_dir / f"{no}.zip", "w") as z:
                    for name, text in files.items():
                        z.writestr(f"系统{no}/{no}.统一服务台/{name}", text)
                run = self._run(system.id, no, "recheck" if parent else "full", report, report)
                run.id = 100 + no
                db.add(run)
                db.flush()
                self._add_task(db, run, f"{no}.zip", base_run_id=100 + parent if parent else None)
            item = self._item(system.id, run.id, report["check_results"][0])
            db.add(item)
            db.commit()
        url = f"/api/review-runs/104/items/{item.id}/materials"
        with (
            service(reply("after"), reply("before"), reply("after")) as (endpoint, requests),
            contextlib.closing(TestClient(main.app)) as client, settings_scope(values(endpoint)),
            patch.object(source_evidence, "UPLOAD_DIR", self.upload_dir),
            patch.object(main, "SessionLocal", self.Session),
            patch("auth_router.auth.read_session", return_value=Session("fixture", "101", "alice", "Alice")),
        ):
            client.cookies.set("goc_review_session", "fixture")
            rows = {r["path"].split("/", 2)[2]: r for r in client.get(url).json()["materials"]}
            self.assertEqual(set(rows), {"a/read.txt", "b/read.txt", "only2.txt", "scan.pdf"})
            self.assertTrue(rows["b/read.txt"]["inherited"])
            self.assertFalse(rows["b/read.txt"]["can_compare"])
            self.assertEqual(rows["b/read.txt"]["evidence_run_no"], 1)
            current = rows["a/read.txt"]
            self.assertEqual(current["status"], "unsupported_format")
            self.assertTrue(current["can_compare"])
            self.assertEqual(current["markdown_status"], "available")
            path = f"{url}/{current['id']}"
            with patch.object(source_evidence, "EVIDENCE_MARKDOWN_ENABLED", False):
                self.assertEqual(client.get(path + "/markdown").status_code, 404)
                self.assertEqual(client.get(path + "/comparison").status_code, 404)
            self.assertEqual(client.get(f"{url}/{rows['b/read.txt']['id']}/comparison").status_code, 409)
            self.assertEqual(requests, [])
            result = client.get(path + "/markdown")
            self.assertEqual(result.status_code, 200, result.text)
            self.assertEqual(result.json()["markdown"], "after")
            self.assertEqual(result.json()["evidence_id"], current["id"])
            diff = client.get(path + "/comparison")
            self.assertEqual(diff.status_code, 200, diff.text)
            body = diff.json()
            self.assertEqual((body["previous_run_no"], body["base_run_no"], body["current_run_no"]), (1, 2, 4))
            self.assertEqual(body["lines"], [[1, None, "before"], [None, 1, "after"]])
            self.assertEqual(len(requests), 3)
            with self.Session() as db:
                prior = db.get(ReviewRun, 102)
                prior.review_domain = "B"
                db.commit()
            self.assertEqual(client.get(url).status_code, 409)
            with self.Session() as db:
                prior = db.get(ReviewRun, 102)
                prior.review_domain = "S"
                db.commit()
            (self.archive_dir / "2.zip").unlink()
            self.assertEqual(client.get(url).json()["detail"]["code"], "archive_missing")

    def test_live_materials_unquoted_office_previews(self):
        import contextlib
        import os
        import main
        from fastapi.testclient import TestClient
        from services.authentication import Session
        from test_document_service_client import values

        endpoint = os.environ.get("TEST_DOCUMENT_SERVICE_URL")
        token = os.environ.get("TEST_DOCUMENT_SERVICE_TOKEN")
        if not endpoint or not token:
            self.skipTest("需要独立文档服务测试实例")
        archive = self.archive_dir / "live.zip"
        doc = Document()
        doc.add_paragraph("Sample Word")
        sheet = Workbook()
        sheet.active.append(["Sample Excel"])
        with zipfile.ZipFile(archive, "w") as z:
            for obj, ext in [(sheet, "xlsx"), (doc, "docx")]:
                stream = io.BytesIO()
                obj.save(stream)
                z.writestr(f"package/2.统一服务台/unquoted.{ext}", stream.getvalue())
        run_id, item_id = self._save_full(archive, "", "")
        url = f"/api/review-runs/{run_id}/items/{item_id}/materials"
        with (
            contextlib.closing(TestClient(main.app)) as client, settings_scope(values(endpoint, token)),
            patch.object(source_evidence, "UPLOAD_DIR", self.upload_dir),
            patch.object(main, "SessionLocal", self.Session),
            patch("auth_router.auth.read_session", return_value=Session("fixture", "101", "alice", "Alice")),
        ):
            client.cookies.set("goc_review_session", "fixture")
            rows = client.get(url).json()["materials"]
            self.assertEqual(len(rows), 2)
            for row in rows:
                self.assertFalse(row["referenced"])
                response = client.get(f"{url}/{row['id']}/preview.pdf")
                self.assertEqual(response.status_code, 200, response.content[:160])
                self.assertFalse(response.headers["X-Evidence-Matches"])
                with fitz.open(stream=response.content, filetype="pdf") as pdf:
                    self.assertIn("Sample Word" if row["path"].endswith(".docx") else "Sample Excel", pdf[0].get_text())

    def test_materials_ambiguous_short_reference_and_colliding_folders(self):
        from services import item_materials
        archive = self.archive_dir / "base.zip"
        with zipfile.ZipFile(archive, "w") as z:
            z.writestr("1.统一服务台/info.pdf", b"hello")
            z.writestr("2.其他/info.pdf", b"outside")
        run_id, item_id = self._save_full(archive, "info.pdf", "saved")
        with patch.object(source_evidence, "UPLOAD_DIR", self.upload_dir), self.Session() as db:
            scope = item_materials.snapshot(db, run_id, item_id)
        row, = item_materials.listing(scope, time.monotonic()+5)["materials"]
        self.assertIsNone(row["referenced"])
        with zipfile.ZipFile(archive, "a") as z:
            z.writestr("3.统一服务台/more.pdf", b"ambiguous")
        with self.assertRaises(EvidencePreviewError) as error:
            item_materials.listing(scope, time.monotonic()+5)
        self.assertEqual(error.exception.status, "source_ambiguous")

    def test_materials_force_pass_keeps_original_reference_separate_from_replacement(self):
        from services import item_materials
        archive = self.archive_dir / "original.zip"
        self._write_pdf_archive(archive, "1.统一服务台/evidence.pdf", "old")
        base, base_item = self._save_full(archive, "1.统一服务台/evidence.pdf", "old")
        self._write_pdf_archive(self.archive_dir / "change.zip", "新版/3.统一服务台/evidence.pdf", "new")
        with self.Session() as db, patch.object(source_evidence, "UPLOAD_DIR", self.upload_dir):
            system_id = db.get(ReviewRun, base).system_id
            original = json.loads(db.get(ReviewItem, base_item).raw_item_json)
            merged = {"check_results": [original]}
            changed = self._run(system_id, 2, "recheck", merged, {"check_results": []})
            db.add(changed)
            db.flush()
            self._add_task(db, changed, "change.zip", base_run_id=base)
            confirmed = self._run(system_id, 3, "force_pass", {**merged, "force_pass_base_run_id": changed.id}, merged)
            db.add(confirmed)
            db.flush()
            item = self._item(system_id, confirmed.id, original)
            db.add(item)
            db.flush()
            saved = list_item_evidence(db, confirmed.id, item.id)["evidences"][0]
            scope = item_materials.snapshot(db, confirmed.id, item.id)
        only, = item_materials.listing(scope, time.monotonic() + 5)["materials"]
        self.assertEqual(saved["evidence_run_no"], 1)
        self.assertEqual(only["evidence_run_no"], 2)
        self.assertTrue(only["inherited"])
        self.assertFalse(only["referenced"])
        self.assertFalse(only["can_compare"])

    def test_materials_repeated_quote_without_origin_is_not_marked_unreferenced(self):
        from services import item_materials
        archive = self.archive_dir / "original.zip"
        self._write_pdf_archive(archive, "1.统一服务台/evidence.pdf", "repeat")
        base, _ = self._save_full(archive, "evidence.pdf", "repeat")
        self._write_pdf_archive(self.archive_dir / "revision.zip", "1.统一服务台/evidence.pdf", "repeat")
        with self.Session() as db, patch.object(source_evidence, "UPLOAD_DIR", self.upload_dir):
            system_id = db.get(ReviewRun, base).system_id
            report = self._report("repeat")
            changed = self._run(system_id, 2, "recheck", report, report)
            db.add(changed)
            db.flush()
            self._add_task(db, changed, "revision.zip", base_run_id=base)
            item = self._item(system_id, changed.id, report["check_results"][0])
            db.add(item)
            db.flush()
            scope = item_materials.snapshot(db, changed.id, item.id)
        only, = item_materials.listing(scope, time.monotonic() + 5)["materials"]
        self.assertIsNone(only["referenced"])

    def _save_full(self, archive: Path, source: str, quote: str) -> tuple[int, int]:
        report = self._report(quote)
        report["check_results"][0]["fields"]["负责人"]["source"] = source
        with self.Session() as db:
            result = save_full_review(db, report, archive.name, archive.stat().st_size)
            run = db.get(ReviewRun, result["run"]["id"])
            self._add_task(db, run, archive.name)
            db.commit()
            return run.id, db.query(ReviewItem).filter_by(run_id=run.id).one().id

    def _add_task(self, db, run, archive_name, *, base_run_id=None):
        db.add(ReviewTask(
            task_type="recheck" if run.review_type == "recheck" else "new_full",
            status="succeeded", system_id=run.system_id, review_run_id=run.id, base_run_id=base_run_id,
            source_file_name=archive_name, source_file_path=f"review-tasks/{archive_name}", source_file_size=20,
        ))
        db.flush()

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
