import asyncio
import io
import json
import sys
import tempfile
import threading
import unittest
import zipfile
from datetime import datetime, timedelta
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
import httpx
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config
from db.models import Base, ReviewRun, ReviewTask, ReviewUpload, System
from pipeline.archive_handler import extract_and_filter, material_workspace
import review_task_router as router_module
import services.review_upload_service as upload_service
import services.request_runtime as request_runtime
from services.upload_expiry import cleanup_terminal_upload_archives


class ReviewUploadTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        root = Path(self.temp_dir.name)
        self.upload_dir = root / "uploads"
        self.upload_dir.mkdir()
        self.engine = create_engine(
            f"sqlite:///{(root / 'uploads.db').as_posix()}",
            connect_args={"check_same_thread": False},
        )
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(self.engine)

        class Manager:
            accepting = True

            def wake(self):
                return None

        self.app = FastAPI()
        self.app.state.review_task_manager = Manager()
        self.app.include_router(router_module.router, prefix="/api")
        self.patches = [
            patch.object(router_module, "SessionLocal", self.Session),
            patch.object(router_module, "UPLOAD_DIR", self.upload_dir),
            patch.object(upload_service, "UPLOAD_DIR", self.upload_dir),
        ]
        for active_patch in self.patches:
            active_patch.start()
        self.client = TestClient(self.app)

    def tearDown(self):
        self.client.close()
        for active_patch in reversed(self.patches):
            active_patch.stop()
        self.engine.dispose()
        self.temp_dir.cleanup()

    def test_streamed_zip_upload_creates_task_and_reports_progress(self):
        content = self._zip_bytes()
        created = self.client.post(
            "/api/review-uploads",
            json={
                "task_type": "new_full",
                "file_name": "材料.zip",
                "file_size": len(content),
                "contacts": [{"name": "负责人", "email": "owner@example.com", "phone": "12345", "role": "旧客户端"}],
            },
        )
        self.assertEqual(created.status_code, 201)
        upload_id = created.json()["upload"]["id"]
        self.assertEqual(created.json()["upload"]["status"], "created")

        completed = self.client.put(
            f"/api/review-uploads/{upload_id}/content",
            content=content,
            headers={"Content-Type": "application/zip", "Content-Length": str(len(content))},
        )
        self.assertEqual(completed.status_code, 202)
        self.assertEqual(completed.json()["upload"]["status"], "review_queued")
        task_id = completed.json()["task"]["id"]
        with self.Session() as db:
            task = db.get(ReviewTask, task_id)
            self.assertEqual(json.loads(task.request_payload_json)["contacts"], [
                {"name": "负责人", "email": "owner@example.com", "phone": "12345", "enabled": True},
            ])
            upload = db.get(ReviewUpload, upload_id)
            self.assertEqual(upload.review_task_id, task_id)
            self.assertEqual(upload.received_bytes, len(content))
        progress = self.client.get(f"/api/review-uploads/{upload_id}")
        self.assertEqual(progress.status_code, 200)
        self.assertEqual(progress.json()["upload"]["progress"], 100)

        duplicate = self.client.put(
            f"/api/review-uploads/{upload_id}/content",
            content=content,
            headers={"Content-Type": "application/zip"},
        )
        self.assertEqual(duplicate.status_code, 409)
        self.assertEqual(self.client.post(f"/api/review-uploads/{upload_id}/confirm").status_code, 409)

    def test_legacy_office_upload_waits_and_confirmation_is_idempotent(self):
        content = self._zip_bytes({
            "手册/维护.doc": b"old",
            "手册/历史.DOC ": b"old",
            "设备/维护.XLS": b"old",
            "设备/~$维护.xls": b"lock",
            "示例.doc/说明.txt": b"explanation",
        })
        upload_id = self._create_session(len(content))
        url = f"/api/review-uploads/{upload_id}"
        response = self.client.put(f"{url}/content", content=content)
        self.assertEqual(response.status_code, 200, response.text)
        upload = response.json()["upload"]
        self.assertEqual(upload["status"], "awaiting_confirmation")
        self.assertEqual(set(upload["legacy_office_files"]), {"手册/维护.doc", "手册/历史.DOC ", "设备/维护.XLS"})
        self.assertTrue(upload["can_continue"])
        self.assertIsNone(upload["review_task_id"])
        with self.Session() as db:
            self.assertEqual(db.scalar(select(func.count(ReviewTask.id))), 0)
        self.assertEqual(upload_service.recover_interrupted_uploads(self.Session), 0)
        self.assertEqual(self.client.get(url).json()["upload"]["legacy_office_files"], upload["legacy_office_files"])

        with ThreadPoolExecutor(max_workers=2) as pool:
            confirmations = list(pool.map(self.client.post, [f"{url}/confirm"] * 2))
        self.assertEqual([reply.status_code for reply in confirmations], [202, 202])
        self.assertEqual(confirmations[0].json()["task"]["id"], confirmations[1].json()["task"]["id"])
        self.assertEqual(self.client.delete(url).status_code, 409)
        with self.Session() as db:
            self.assertEqual(db.scalar(select(func.count(ReviewTask.id))), 1)
            task = db.scalar(select(ReviewTask))
            self.assertEqual((self.upload_dir / task.source_file_path).read_bytes(), content)

        token = material_workspace.set(str(self.upload_dir))
        try:
            extracted = Path(extract_and_filter(content))
        finally:
            material_workspace.reset(token)
        self.assertTrue((extracted / "示例.doc" / "说明.txt").is_file())
        self.assertFalse(list(extracted.rglob("历史.DOC*")))
        self.assertFalse(any(path.suffix.lower() in {".doc", ".xls"} for path in extracted.rglob("*") if path.is_file()))

    def test_legacy_only_cannot_continue_and_cancellation_removes_the_zip(self):
        content = self._zip_bytes({"a.DOC": b"old", "a.txt": b"", "说明.png": b"not reviewed"})
        upload_id = self._create_session(len(content))
        url = f"/api/review-uploads/{upload_id}"
        response = self.client.put(f"{url}/content", content=content)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertFalse(response.json()["upload"]["can_continue"])
        self.assertEqual(self.client.post(f"{url}/confirm").json()["detail"]["code"], "REVIEW_UPLOAD_NO_REVIEWABLE_FILES")
        self.assertEqual(self.client.delete(url).json()["upload"]["status"], "cancelled")
        self.assertEqual(self.client.post(f"{url}/confirm").status_code, 409)
        self.assertFalse((self.upload_dir / "review-tasks" / f"{upload_id}.zip").exists())
        with self.Session() as db:
            self.assertEqual(db.scalar(select(func.count(ReviewTask.id))), 0)

    def test_queue_full_keeps_pending_zip_and_expiry_prevents_confirmation(self):
        content = self._zip_bytes({"a.xls": b"old", "说明.txt": b"readable"})
        upload_id = self._create_session(len(content))
        url = f"/api/review-uploads/{upload_id}"
        response = self.client.put(f"{url}/content", content=content)
        self.assertEqual(response.status_code, 200, response.text)
        with config.settings_scope({"REVIEW_MAX_QUEUED_TASKS": 0}):
            unavailable = self.client.post(f"{url}/confirm")
        self.assertEqual(unavailable.status_code, 429)
        self.assertEqual(self.client.get(url).json()["upload"]["status"], "awaiting_confirmation")
        final_path = self.upload_dir / "review-tasks" / f"{upload_id}.zip"
        self.assertTrue(final_path.is_file())
        with self.Session() as db:
            db.get(ReviewUpload, upload_id).last_progress_at = datetime.utcnow() - timedelta(days=1)
            db.commit()
        expired = self.client.post(f"{url}/confirm")
        self.assertEqual(expired.status_code, 409)
        self.assertEqual(expired.json()["detail"]["code"], "UPLOAD_SESSION_EXPIRED")
        self.assertFalse(final_path.exists())

    def test_cleanup_retries_staged_zip_after_cancel_or_expiry(self):
        content = self._zip_bytes({"a.doc": b"old", "readme.txt": b"readable"})
        for action in ("cancel", "expire"):
            with self.subTest(action=action):
                upload_id = self._create_session(len(content))
                url = f"/api/review-uploads/{upload_id}"
                self.assertEqual(self.client.put(f"{url}/content", content=content).status_code, 200)
                relative = f"review-tasks/{upload_id}.zip"
                final_path = self.upload_dir / relative
                if action == "expire":
                    with self.Session() as db:
                        db.get(ReviewUpload, upload_id).last_progress_at = datetime.utcnow() - timedelta(days=1)
                        db.commit()
                with patch.object(upload_service, "_unlink", return_value=False):
                    if action == "cancel":
                        self.assertEqual(self.client.delete(url).json()["upload"]["status"], "cancelled")
                    else:
                        self.assertEqual(self.client.get(url).json()["upload"]["error_code"], "UPLOAD_SESSION_EXPIRED")
                        with self.Session() as db:
                            self.assertEqual(db.get(ReviewUpload, upload_id).status, "awaiting_confirmation")
                        self.assertEqual(self.client.delete(url).status_code, 409)
                self.assertTrue(final_path.is_file())
                with self.Session() as db:
                    self.assertEqual(db.get(ReviewUpload, upload_id).temp_file_path, relative)
                with self.Session() as db:
                    cleanup_terminal_upload_archives(db)
                    self.assertIsNone(db.get(ReviewUpload, upload_id).temp_file_path)
                self.assertFalse(final_path.exists())

    def test_legacy_multipart_submission_lists_unsupported_files_without_queueing(self):
        content = self._zip_bytes({"文档/手册.doc": b"old", "说明.txt": b"readable"})
        response = self.client.post(
            "/api/review/full",
            files={"file": ("test.zip", content, "application/zip")},
            data={"contacts_json": '[{"email":"owner@example.com"}]'},
        )
        self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(response.json()["detail"]["code"], "REVIEW_UPLOAD_CONFIRMATION_REQUIRED")
        self.assertEqual(response.json()["detail"]["context"]["legacy_office_files"], ["文档/手册.doc"])
        with self.Session() as db:
            self.assertEqual(db.scalar(select(func.count(ReviewTask.id))), 0)

    def test_explicit_domain_is_normalized_and_frozen_with_latest_baseline(self):
        with self.Session() as db:
            system = System(system_key="sample_BM", system_name="sample", normalized_name="sample", domain="BM")
            db.add(system)
            db.flush()
            run = ReviewRun(system_id=system.id, run_no=1, domain="BM", system_name="sample", review_type="full", status="failed", result_message="failed", merged_report_json="{}", raw_report_json="{}")
            db.add(run)
            db.flush()
            system.latest_run_id = run.id
            db.commit()
            system_id, run_id = system.id, run.id

        response = self.client.post("/api/review-uploads", json={
            "task_type": "existing_full", "system_id": system_id,
            "domain": " s ", "file_name": "switch.zip", "file_size": 20,
        })
        self.assertEqual(response.status_code, 201)
        upload = response.json()["upload"]
        self.assertEqual(upload["requested_domain"], "S")
        self.assertIsNone(upload["previous_domain"])
        self.assertIsNone(upload["previous_review_domain"])
        self.assertFalse(upload["domain_changed"])
        self.assertIsNone(upload["base_run_id"])
        with self.Session() as db:
            db.get(ReviewUpload, upload["id"]).status = "validating"
            db.commit()
            task = upload_service.queue_review_task(db, upload["id"], "review-tasks/switch.zip", 20)
            self.assertEqual(task.requested_domain, "S")
            self.assertIsNone(task.previous_domain)

    def test_explicit_name_is_reserved_until_cancelled_and_frozen_on_task(self):
        payload = {**self._session_payload(20), "system_name": " 新 系统 ", "domain": "M"}
        first = self.client.post("/api/review-uploads", json=payload)
        self.assertEqual(first.status_code, 201, first.text)
        upload = first.json()["upload"]
        self.assertEqual(upload["requested_system_name"], "新 系统")
        self.assertEqual(upload["requested_review_domain"], "M")
        busy = self.client.post("/api/review-uploads", json={**payload, "system_name": "新系统"})
        self.assertEqual(busy.status_code, 409)
        self.assertEqual(busy.json()["detail"]["code"], "REVIEW_SYSTEM_NAME_BUSY")
        self.client.delete(f"/api/review-uploads/{upload['id']}")
        second = self.client.post("/api/review-uploads", json=payload).json()["upload"]
        with self.Session() as db:
            db.get(ReviewUpload, second["id"]).status = "validating"
            db.commit()
            task = upload_service.queue_review_task(db, second["id"], "review-tasks/test.zip", 20)
            self.assertEqual(task.requested_system_name, "新 系统")
        busy = self.client.post("/api/review-uploads", json=payload)
        self.assertEqual(busy.json()["detail"]["code"], "REVIEW_SYSTEM_NAME_BUSY")

    def test_name_lookup_shows_current_alias_and_requires_explicit_existing_target(self):
        system = System(system_key="original_BM", system_name="原系统", system_alias="改名系统", normalized_name="原系统", domain="BM")
        run = self._add_system_run(system, 1)
        with self.Session() as db:
            db.get(System, system.id).latest_run_id = run.id
            db.commit()
        for name in ("原 系统", "改名系统"):
            response = self.client.get("/api/systems/name-conflicts", params={"system_name": name})
            self.assertEqual(response.status_code, 200)
            candidate = response.json()["items"][0]
            self.assertEqual(candidate["display_name"], "改名系统")
            self.assertEqual(candidate["domain"], "B")
            rejected = self.client.post("/api/review-uploads", json={**self._session_payload(20), "system_name": name, "domain": "S"})
            self.assertEqual(rejected.status_code, 409)
            self.assertEqual(rejected.json()["detail"]["context"]["candidates"][0]["id"], system.id)
        with self.Session() as db:
            run_id = db.get(System, system.id).latest_run_id
        accepted = self.client.post("/api/review-uploads", json={"task_type": "existing_full", "system_id": system.id, "domain": "S-OS", "file_name": "full.zip", "file_size": 20})
        self.assertEqual(accepted.status_code, 201, accepted.text)

    def test_queue_rechecks_name_conflict_after_session_creation(self):
        payload = {**self._session_payload(20), "system_name": "并发系统", "domain": "B"}
        upload_id = self.client.post("/api/review-uploads", json=payload).json()["upload"]["id"]
        with self.Session() as db:
            db.add(System(system_key="concurrent", system_name="并发系统", normalized_name="并发系统", domain="S"))
            db.get(ReviewUpload, upload_id).status = "validating"
            db.commit()
            with self.assertRaises(upload_service.ReviewUploadError) as raised:
                upload_service.queue_review_task(db, upload_id, "test.zip", 20)
            self.assertEqual(raised.exception.code, "REVIEW_SYSTEM_NAME_CONFLICT")
            self.assertEqual(db.query(ReviewTask).count(), 0)

    def test_simultaneous_new_name_reservation_only_accepts_one(self):
        payload = {**self._session_payload(20), "system_name": "并发预约", "domain": "B"}
        with ThreadPoolExecutor(max_workers=2) as executor:
            statuses = list(executor.map(lambda _: self.client.post("/api/review-uploads", json=payload).status_code, range(2)))
        self.assertEqual(sorted(statuses), [201, 409])

    def test_invalid_explicit_name_and_recheck_category_switch_are_rejected(self):
        for name in ("", " ", 42, "bad\nname", "a" * 201):
            rejected = self.client.post("/api/review-uploads", json={**self._session_payload(20), "system_name": name})
            self.assertEqual(rejected.status_code, 400)
        system = System(system_key="os", system_name="OS", normalized_name="OS", domain="S", review_domain="S-OS")
        run = self._add_system_run(system, 1)
        with self.Session() as db:
            db.get(System, system.id).latest_run_id = run.id
            db.commit()
        with self.Session() as db:
            run_id = db.get(System, system.id).latest_run_id
        rejected = self.client.post("/api/review-uploads", json={"task_type": "recheck", "system_id": system.id, "base_run_id": run_id, "domain": "S", "file_name": "recheck.zip", "file_size": 20})
        self.assertEqual(rejected.status_code, 409)
        self.assertEqual(rejected.json()["detail"]["code"], "REVIEW_BASE_RUN_DOMAIN_MISMATCH")

    def test_explicit_existing_full_requires_baseline_and_valid_domain(self):
        with self.Session() as db:
            system = System(system_key="sample_BM", system_name="sample", normalized_name="sample", domain="BM")
            db.add(system)
            db.commit()
            system_id = system.id
        missing_base = self.client.post("/api/review-uploads", json={
            "task_type": "existing_full", "system_id": system_id, "domain": "OS",
            "file_name": "switch.zip", "file_size": 20,
        })
        invalid_domain = self.client.post("/api/review-uploads", json={
            "task_type": "new_full", "domain": "bad", "file_name": "first.zip", "file_size": 20,
        })
        self.assertEqual(missing_base.status_code, 201)
        self.assertIsNone(missing_base.json()["upload"]["base_run_id"])
        self.assertEqual(invalid_domain.status_code, 400)

    def test_expired_upload_is_failed_and_same_system_can_submit_again(self):
        system = System(system_key="expired", system_name="过期", normalized_name="过期", domain="S")
        self._add_system_run(system, 1)
        payload = {"task_type": "existing_full", "system_id": system.id, "file_name": "retry.zip", "file_size": 10}
        for status in ("created", "uploading", "validating"):
            first = self.client.post("/api/review-uploads", json=payload).json()["upload"]
            with self.Session() as db:
                upload = db.get(ReviewUpload, first["id"])
                upload.status = status
                upload.created_at = upload.started_at = upload.last_progress_at = datetime.utcnow() - timedelta(days=2)
                db.commit()
            next_upload = self.client.post("/api/review-uploads", json=payload)
            self.assertEqual(next_upload.status_code, 201)
            expired = self.client.get(f"/api/review-uploads/{first['id']}").json()["upload"]
            self.assertEqual(expired["status"], "failed")
            self.assertEqual(expired["error_code"], "UPLOAD_SESSION_EXPIRED")
            with self.Session() as db:
                upload_service.fail_upload(db, first["id"], "UPLOAD_CLIENT_DISCONNECTED", "disconnect")
            self.assertEqual(self.client.get(f"/api/review-uploads/{first['id']}").json()["upload"]["error_code"], "UPLOAD_SESSION_EXPIRED")
            self.client.delete(f"/api/review-uploads/{next_upload.json()['upload']['id']}")

    def test_idle_receiver_times_out_and_releases_shared_admission_slot(self):
        upload_id = self._create_session(10)
        application = request_runtime.RequestRuntimeMiddleware(self.app)

        async def exercise():
            async def stalled_content():
                yield b"partial"
                await asyncio.Event().wait()
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=application), base_url="http://test") as client:
                response = await client.put(f"/api/review-uploads/{upload_id}/content", content=stalled_content())
                self.assertEqual(response.status_code, 408)
                state = (await client.get(f"/api/review-uploads/{upload_id}")).json()["upload"]
                self.assertEqual(state["error_code"], "UPLOAD_IDLE_TIMEOUT")
                admitted = await client.post("/api/upload-admissions", json={"path": "/api/review/full", "method": "POST"})
                self.assertEqual(admitted.status_code, 201)
                busy = await client.post("/api/upload-admissions", json={"path": "/api/review/full", "method": "POST"})
                self.assertEqual(busy.status_code, 429)
                await client.delete("/api/upload-admissions/" + admitted.json()["token"])
                admitted = await client.post("/api/upload-admissions", json={"path": "/api/review/full", "method": "POST"})
                self.assertEqual(admitted.status_code, 201)
        with patch.object(request_runtime, "API_UPLOAD_CONCURRENCY", 1), patch.object(request_runtime, "UPLOAD_IDLE_TIMEOUT", 0.05):
            application.uploads = threading.BoundedSemaphore(1)
            asyncio.run(exercise())

    def test_cancel_upload_is_idempotent_and_removes_session_file(self):
        content = self._zip_bytes()
        created = self.client.post(
            "/api/review-uploads",
            json={
                "task_type": "new_full",
                "file_name": "cancel.zip",
                "file_size": len(content),
                "contacts": [{"email": "owner@example.com"}],
            },
        )
        upload_id = created.json()["upload"]["id"]
        with self.Session() as db:
            upload = db.get(ReviewUpload, upload_id)
            temp_path = self.upload_dir / upload.temp_file_path
        temp_path.parent.mkdir(parents=True, exist_ok=True)
        temp_path.write_bytes(b"partial content")
        cancelled = self.client.delete(f"/api/review-uploads/{upload_id}")
        self.assertEqual(cancelled.status_code, 200)
        self.assertEqual(cancelled.json()["upload"]["status"], "cancelled")
        self.assertFalse(temp_path.exists())
        repeated = self.client.delete(f"/api/review-uploads/{upload_id}")
        self.assertEqual(repeated.status_code, 200)
        self.assertEqual(repeated.json()["upload"]["status"], "cancelled")

    def test_manager_wakeup_failure_keeps_queued_task(self):
        class UnavailableManager:
            accepting = True

            def wake(self):
                raise RuntimeError("manager stopped")

        self.app.state.review_task_manager = UnavailableManager()
        content = self._zip_bytes()
        created = self.client.post(
            "/api/review-uploads",
            json={
                "task_type": "new_full",
                "file_name": "wake-failure.zip",
                "file_size": len(content),
                "contacts": [{"email": "owner@example.com"}],
            },
        )
        upload_id = created.json()["upload"]["id"]
        completed = self.client.put(f"/api/review-uploads/{upload_id}/content", content=content)
        self.assertEqual(completed.status_code, 202)
        self.assertEqual(completed.json()["upload"]["status"], "review_queued")
        self.assertEqual(completed.json()["task"]["status"], "queued")
        self.assertEqual(completed.json()["warning"]["code"], "REVIEW_TASK_MANAGER_WAKE_FAILED")

    def test_recheck_rejects_stale_base_run(self):
        system = System(
            system_key="recheck-system",
            system_name="复审系统",
            normalized_name="复审系统",
            domain="S",
        )
        first_run = self._add_system_run(system, 1)
        latest_run = self._add_system_run(system, 2)
        with self.Session() as db:
            system.latest_run_id = latest_run.id
            db.merge(system)
            db.commit()

        response = self.client.post(
            "/api/review-uploads",
            json={
                "task_type": "recheck",
                "system_id": system.id,
                "base_run_id": first_run.id,
                "file_name": "stale.zip",
                "file_size": 10,
                "contacts": [],
            },
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["detail"]["code"], "REVIEW_RECHECK_BASIS_STALE")

    def test_invalid_archive_and_short_upload_fail_without_task(self):
        for content, declared_size, error_code in (
            (b"not a zip", 9, "REVIEW_UPLOAD_ARCHIVE_INVALID"),
            (self._zip_bytes(), len(self._zip_bytes()) + 10, "REVIEW_UPLOAD_SIZE_MISMATCH"),
        ):
            with self.subTest(error_code=error_code):
                upload_id = self._create_session(declared_size)
                response = self.client.put(f"/api/review-uploads/{upload_id}/content", content=content)
                self.assertEqual(response.status_code, 400)
                upload = self.client.get(f"/api/review-uploads/{upload_id}").json()["upload"]
                self.assertEqual(upload["status"], "failed")
                self.assertEqual(upload["error_code"], error_code)
                self.assertIsNone(upload["review_task_id"])
                self.assertFalse((self.upload_dir / "review-tasks" / ".tmp" / f"{upload_id}.upload").exists())

    def test_queue_full_has_retry_header(self):
        with config.settings_scope({"REVIEW_MAX_QUEUED_TASKS": 0}):
            response = self.client.post("/api/review-uploads", json=self._session_payload(10))
        self.assertEqual(response.status_code, 429)
        self.assertEqual(response.headers["Retry-After"], "30")

    def test_session_size_survives_limit_change_before_proxy_admission_and_put(self):
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w") as archive:
            archive.writestr("material.txt", b"x" * (1024 * 1024 + 10))
        content = stream.getvalue()
        values = {"REVIEW_MAX_UPLOAD_BYTES": len(content)}
        application = request_runtime.RequestRuntimeMiddleware(self.app)
        with patch.object(config, "_settings_provider", lambda: values), TestClient(application) as client:
            created = client.post("/api/review-uploads", json=self._session_payload(len(content)))
            self.assertEqual(created.status_code, 201, created.text)
            upload_id = created.json()["upload"]["id"]
            path = f"/api/review-uploads/{upload_id}/content"
            values["REVIEW_MAX_UPLOAD_BYTES"] = 1
            rejected = client.post("/api/review-uploads", json=self._session_payload(len(content)))
            self.assertEqual(rejected.status_code, 413)
            oversized = client.post("/api/upload-admissions", json={
                "path": path, "method": "PUT", "content_length": len(content) + 1,
            })
            self.assertEqual(oversized.status_code, 413)
            admitted = client.post("/api/upload-admissions", json={
                "path": path, "method": "PUT", "content_length": len(content),
            })
            self.assertEqual(admitted.status_code, 201, admitted.text)
            completed = client.put(path, content=content, headers={"X-Upload-Admission": admitted.json()["token"]})
            self.assertEqual(completed.status_code, 202, completed.text)

    def test_multipart_request_keeps_limit_when_it_changes_during_body_read(self):
        content = self._zip_bytes()
        values = {"REVIEW_MAX_UPLOAD_BYTES": len(content)}

        async def change_limit_before_reading_body(scope, receive, send):
            async def receive_with_update():
                if scope["type"] == "http":
                    values["REVIEW_MAX_UPLOAD_BYTES"] = 1
                return await receive()

            await self.app(scope, receive_with_update, send)

        with (
            patch.object(config, "_settings_provider", lambda: values),
            TestClient(request_runtime.RequestRuntimeMiddleware(change_limit_before_reading_body)) as client,
        ):
            for expected in (202, 413):
                response = client.post(
                    "/api/review/full",
                    data={"contacts_json": '[{"email":"owner@example.com"}]'},
                    files={"file": ("test.zip", content)},
                )
                self.assertEqual(response.status_code, expected, response.text)

    def test_queue_capacity_is_rechecked_after_zip_validation(self):
        content = self._zip_bytes()
        first_id = self._create_session(len(content))
        second_id = self._create_session(len(content))
        with config.settings_scope({"REVIEW_MAX_QUEUED_TASKS": 1}):
            first = self.client.put(f"/api/review-uploads/{first_id}/content", content=content)
            second = self.client.put(f"/api/review-uploads/{second_id}/content", content=content)

        self.assertEqual(first.status_code, 202, first.text)
        self.assertEqual(second.status_code, 429, second.text)
        self.assertEqual(second.headers["Retry-After"], "30")
        with self.Session() as db:
            self.assertEqual(db.query(ReviewTask).count(), 1)
            self.assertEqual(db.get(ReviewUpload, second_id).error_code, "REVIEW_QUEUE_FULL")
        self.assertFalse((self.upload_dir / "review-tasks" / f"{second_id}.zip").exists())

    def test_malformed_identity_returns_client_error(self):
        for field, value in (("task_type", []), ("system_id", {}), ("file_size", True)):
            payload = self._session_payload(10)
            payload[field] = value
            response = self.client.post("/api/review-uploads", json=payload)
            self.assertEqual(response.status_code, 400)

    def test_only_one_receiver_can_claim_session(self):
        upload_id = self._create_session(10)

        def claim():
            with self.Session() as db:
                try:
                    return upload_service.begin_upload(db, upload_id).status
                except upload_service.ReviewUploadError as error:
                    return error.status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda unused: claim(), range(2)))
        self.assertCountEqual(results, ["uploading", 409])

    def test_queries_and_cancellation_work_during_stream(self):
        content = self._zip_bytes()
        upload_id = self._create_session(len(content))

        async def scenario():
            first_chunk_sent = asyncio.Event()
            continue_upload = asyncio.Event()

            async def stream():
                yield content[:20]
                first_chunk_sent.set()
                await continue_upload.wait()
                yield content[20:]

            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url="http://test") as client:
                receiving = asyncio.create_task(client.put(f"/api/review-uploads/{upload_id}/content", content=stream()))
                await asyncio.wait_for(first_chunk_sent.wait(), timeout=3)
                try:
                    progress = await asyncio.wait_for(client.get(f"/api/review-uploads/{upload_id}"), timeout=2)
                    self.assertEqual(progress.json()["upload"]["status"], "uploading")
                    tasks = await asyncio.wait_for(client.get("/api/review-tasks?active=true"), timeout=2)
                    self.assertEqual(tasks.status_code, 200)
                    cancelled = await client.delete(f"/api/review-uploads/{upload_id}")
                    self.assertEqual(cancelled.json()["upload"]["status"], "cancelled")
                finally:
                    continue_upload.set()
                response = await receiving
                self.assertEqual(response.status_code, 409)
                final = await client.get(f"/api/review-uploads/{upload_id}")
                self.assertEqual(final.json()["upload"]["status"], "cancelled")
                self.assertIsNone(final.json()["upload"]["review_task_id"])

        asyncio.run(scenario())
        self.assertFalse((self.upload_dir / "review-tasks" / ".tmp" / f"{upload_id}.upload").exists())

    def test_cancel_validating_and_disconnected_upload(self):
        for status in ("validating", "failed"):
            upload_id = self._create_session(10)
            with self.Session() as db:
                upload = db.get(ReviewUpload, upload_id)
                upload.status = status
                upload.error_code = "UPLOAD_CLIENT_DISCONNECTED" if status == "failed" else None
                db.commit()
            response = self.client.delete(f"/api/review-uploads/{upload_id}")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["upload"]["status"], "cancelled")
            self.assertIsNone(response.json()["upload"]["error_code"])

    def test_queued_upload_cannot_be_cancelled(self):
        content = self._zip_bytes()
        upload_id = self._create_session(len(content))
        completed = self.client.put(f"/api/review-uploads/{upload_id}/content", content=content)
        response = self.client.delete(f"/api/review-uploads/{upload_id}")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["detail"]["context"]["review_task_id"], completed.json()["task"]["id"])

    def test_disconnected_upload_allows_same_system_resubmission_without_delete(self):
        system = System(system_key="retry-upload", system_name="重传系统", normalized_name="重传系统", domain="S")
        self._add_system_run(system, 1)
        content = self._zip_bytes()
        payload = {"task_type": "existing_full", "system_id": system.id, "file_name": "retry.zip", "file_size": len(content)}
        first = self.client.post("/api/review-uploads", json=payload)
        self.assertEqual(first.status_code, 201)
        upload_id = first.json()["upload"]["id"]

        async def disconnected_content():
            yield content[:20]
            raise ConnectionError("browser refreshed")

        async def disconnect():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url="http://test") as client:
                response = await client.put(f"/api/review-uploads/{upload_id}/content", content=disconnected_content())
                self.assertEqual(response.status_code, 499)

        asyncio.run(disconnect())
        state = self.client.get(f"/api/review-uploads/{upload_id}").json()["upload"]
        self.assertEqual(state["status"], "failed")
        self.assertEqual(state["error_code"], "UPLOAD_CLIENT_DISCONNECTED")
        self.assertFalse((self.upload_dir / "review-tasks" / ".tmp" / f"{upload_id}.upload").exists())
        self.assertIsNone(state["review_task_id"])

        retried = self.client.post("/api/review-uploads", json=payload)
        self.assertEqual(retried.status_code, 201)
        new_id = retried.json()["upload"]["id"]
        completed = self.client.put(f"/api/review-uploads/{new_id}/content", content=content)
        self.assertEqual(completed.status_code, 202)
        self.assertEqual(completed.json()["upload"]["status"], "review_queued")

    def test_concurrent_creation_for_system_and_legacy_conflict(self):
        system = System(system_key="upload-system", system_name="测试", normalized_name="测试", domain="S")
        run = self._add_system_run(system, 1)
        payload = {"task_type": "existing_full", "system_id": system.id, "file_name": "test.zip", "file_size": 10}

        def create(unused):
            return self.client.post("/api/review-uploads", json=payload).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(create, range(2)))
        self.assertCountEqual(results, [201, 409])
        response = self.client.post(f"/api/systems/{run.system_id}/review/full", files={"file": ("legacy.zip", self._zip_bytes())})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["detail"]["code"], "REVIEW_UPLOAD_ALREADY_ACTIVE")

    def test_startup_recovery_cleans_incomplete_upload_without_affecting_cancelled(self):
        upload_id = self._create_session(10)
        cancelled_id = self._create_session(10)
        self.client.delete(f"/api/review-uploads/{cancelled_id}")
        with self.Session() as db:
            upload = db.get(ReviewUpload, upload_id)
            path = self.upload_dir / upload.temp_file_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"partial")
        self.assertEqual(upload_service.recover_interrupted_uploads(self.Session), 1)
        self.assertEqual(upload_service.recover_interrupted_uploads(self.Session), 0)
        self.assertFalse(path.exists())
        state = self.client.get(f"/api/review-uploads/{upload_id}").json()["upload"]
        self.assertEqual(state["error_code"], "UPLOAD_INTERRUPTED")
        self.assertEqual(self.client.get(f"/api/review-uploads/{cancelled_id}").json()["upload"]["status"], "cancelled")

    def test_slow_disk_write_does_not_block_queries(self):
        content = self._zip_bytes()
        upload_id = self._create_session(len(content))
        write_entered = threading.Event()
        release_write = threading.Event()
        original_write = router_module.anyio.AsyncFile.write

        async def slow_write(output, data):
            def wait_for_disk():
                write_entered.set()
                if not release_write.wait(5):
                    raise TimeoutError("query did not complete while writing")

            await router_module.anyio.to_thread.run_sync(wait_for_disk)
            return await original_write(output, data)

        async def scenario():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url="http://test") as client:
                receiving = asyncio.create_task(client.put(f"/api/review-uploads/{upload_id}/content", content=content))
                try:
                    entered = await asyncio.to_thread(write_entered.wait, 3)
                    self.assertTrue(entered)
                    response = await asyncio.wait_for(client.get("/api/review-tasks?active=true"), timeout=1)
                    self.assertEqual(response.status_code, 200)
                finally:
                    release_write.set()
                self.assertEqual((await receiving).status_code, 202)

        with patch.object(router_module.anyio.AsyncFile, "write", slow_write):
            asyncio.run(scenario())

    def test_raw_upload_admission_does_not_limit_queries(self):
        content = self._zip_bytes()
        first_id = self._create_session(len(content))
        second_id = self._create_session(len(content))
        app = FastAPI()
        app.state.review_task_manager = self.app.state.review_task_manager
        app.include_router(router_module.router, prefix="/api")
        app.add_middleware(request_runtime.RequestRuntimeMiddleware)

        async def scenario():
            entered = asyncio.Event()
            release = asyncio.Event()

            async def slow_stream():
                yield content[:20]
                entered.set()
                await release.wait()
                yield content[20:]

            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                receiving = asyncio.create_task(client.put(f"/api/review-uploads/{first_id}/content", content=slow_stream()))
                await asyncio.wait_for(entered.wait(), timeout=3)
                try:
                    rejected = await client.put(f"/api/review-uploads/{second_id}/content", content=content)
                    self.assertEqual(rejected.status_code, 429)
                    self.assertEqual(rejected.headers["Retry-After"], "5")
                    queried = await client.get(f"/api/review-uploads/{second_id}")
                    self.assertEqual(queried.json()["upload"]["status"], "created")
                finally:
                    release.set()
                self.assertEqual((await receiving).status_code, 202)
                self.assertEqual((await client.put(f"/api/review-uploads/{second_id}/content", content=content)).status_code, 202)

        with patch.object(request_runtime, "API_UPLOAD_CONCURRENCY", 1):
            asyncio.run(scenario())

    def _create_session(self, file_size):
        response = self.client.post("/api/review-uploads", json=self._session_payload(file_size))
        self.assertEqual(response.status_code, 201)
        return response.json()["upload"]["id"]

    @staticmethod
    def _session_payload(file_size):
        return {"task_type": "new_full", "file_name": "test.zip", "file_size": file_size, "contacts": [{"email": "owner@example.com"}]}

    def _add_system_run(self, system, run_no):
        with self.Session() as db:
            if system.id is None:
                db.add(system)
                db.flush()
            else:
                db.add(system)
            run = ReviewRun(
                system_id=system.id,
                run_no=run_no,
                review_type="full",
                status="failed",
                result_message="测试",
                domain=system.domain,
                review_domain=system.review_domain,
                system_name=system.system_name,
                merged_report_json="{}",
                raw_report_json="{}",
            )
            db.add(run)
            db.flush()
            db.commit()
            db.refresh(run)
            db.refresh(system)
            return run

    @staticmethod
    def _zip_bytes(members=None) -> bytes:
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w") as archive:
            for name, content in (members if members is not None else {"材料/说明.txt": "测试材料"}).items():
                archive.writestr(name, content)
        return stream.getvalue()


if __name__ == "__main__":
    unittest.main()
