"""Domain replacement contracts on temporary SQLite and isolated PostgreSQL."""
import json
import os
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, func, select, text, update
from sqlalchemy.orm import sessionmaker

import review_task_router as api
from db import handover_models as mail
from db.models import AssetConversation, AssetFact, AssetIndex, AssetQuestion, Base, ReviewItem, ReviewMilestoneSummary, ReviewRun, ReviewTask, ReviewUpload, System, SystemContact, WorkbookExtraction
from db.schema import upgrade_schema
from pipeline.orchestrator import load_rules
from services.asset_ledger.registry import TABLES
from services.asset_ledger.sync import LedgerSyncError, sync_run
from services.domain_catalog import category_fields, rule_family
from services.review_scope import attach_rule_snapshot, capture_rule_snapshot
from services.review_store import save_full_review_for_system
from services.review_task_runner import run_review_task
from services.review_task_service import ReviewTaskError, claim_next_task, create_review_task, review_task_to_dict
from services.review_upload_service import ReviewUploadError, create_upload, queue_review_task


def valid_extraction(domain):
    from services.asset_ledger.registry import UPDATED_TEMPLATE_HEADERS
    from services.workbook_extraction_service import TEMPLATES

    if domain == "S-OS":
        return {
            kind: {"status": "ready", "source_file": TEMPLATES[domain][kind],
                   "sheets": [{"name": TABLES[code]["sheet"], "headers": [label for label, _ in TABLES[code]["fields"]], "rows": []}]}
            for kind, code in (("devices", "os_device"), ("accounts", "os_host_account"))
        }
    fields = UPDATED_TEMPLATE_HEADERS["system_profile"]
    values = {"system_name": "目标系统", "business_domain": domain}
    profile = {"name": "系统信息", "headers": [label for label, _ in fields],
               "rows": [{"row_number": 2, "values": [values.get(code) for _, code in fields]}]}
    return {"assets": {"status": "ready", "source_file": TEMPLATES[domain]["assets"], "sheets": [], "comparison": [profile]}}


def full_report(category, passed=False):
    rules = load_rules()
    selected = [rule for rule in rules if rule_family(category) in rule["domains"]]
    results = [{"item_name": rule["name"], "pass": passed, "score": 100 if passed else 50} for rule in selected]
    report = {"system_name": "材料内不同名称", **category_fields(category), "review_scope": "full",
              "check_results": results, "summary": {"total": len(results), "passed": len(results) if passed else 0,
              "failed": 0 if passed else len(results), "average_score": 100 if passed else 50}}
    attach_rule_snapshot(report, capture_rule_snapshot(rules, category), review_scope="full")
    return report


class ReplacementCases:
    def create_system(self, domains=("M", "S")):
        with self.Session() as db:
            system = System(system_key=uuid4().hex, system_name="固定登记名", system_alias="修改后名称", normalized_name="固定登记名", domain="M", review_domain="M")
            db.add(system)
            db.flush()
            db.add(SystemContact(system_id=system.id, name="负责人", email="owner@example.invalid", enabled=True))
            ids = {}
            for category in domains:
                result = save_full_review_for_system(db, system.id, full_report(category), "旧材料.zip", 3)
                ids[category] = result["run"]["id"]
            return system.id, ids

    def create_task(self, system_id, source="M", target="B", base=None, **kwargs):
        if base is None:
            with self.Session() as db:
                base = db.scalar(select(ReviewRun.id).where(ReviewRun.system_id == system_id, ReviewRun.review_domain == source).order_by(ReviewRun.run_no.desc()).limit(1))
        (self.root / "new.zip").write_bytes(b"fixture")
        with self.Session() as db:
            task = create_review_task(db, task_type="existing_full", system_id=system_id,
                                     base_run_id=None, requested_review_domain=target,
                                     source_file_name="新完整材料.zip", source_file_path="new.zip", source_file_size=7,
                                     material_domain_action="switch_domain", source_review_domain=source,
                                     source_base_run_id=base, **kwargs)
            return task.id

    def execute(self, task_id, *, passed=False, pipeline=None, extraction=None):
        self.assertEqual(claim_next_task(self.Session), task_id)
        with self.Session() as db:
            target = db.get(ReviewTask, task_id).requested_review_domain
        parsed = valid_extraction(target) if extraction is None else extraction
        with patch("services.review_task_runner.UPLOAD_DIR", self.root), patch("services.review_task_runner._extract_workbooks", return_value=parsed):
            run_review_task(self.Session, task_id, pipeline_runner=pipeline or (lambda *_args, **_kwargs: full_report(target, passed)))
        with self.Session() as db:
            return db.get(ReviewTask, task_id)

    def test_switch_saved_failed_verdict_preserves_identity_other_domain_and_numbering(self):
        system_id, old = self.create_system()
        task_id = self.create_task(system_id)
        task = self.execute(task_id)
        self.assertEqual(task.status, "succeeded", task.error_message)
        self.assertTrue(task.domain_switch_applied)
        with self.Session() as db:
            system = db.get(System, system_id)
            self.assertEqual((system.system_name, system.system_alias, len(system.contacts)), ("固定登记名", "修改后名称", 1))
            self.assertIsNone(db.get(ReviewRun, old["M"]))
            self.assertIsNotNone(db.get(ReviewRun, old["S"]))
            run = db.get(ReviewRun, task.review_run_id)
            self.assertEqual((run.review_domain, run.run_no, run.domain_run_no, run.status), ("B", 3, 1, "failed"))
            self.assertEqual((run.source_base_run_id, run.source_review_domain), (old["M"], "M"))
            self.assertTrue(run.domain_switch_applied)
            self.assertEqual(set(json.loads(system.review_domains_json)), {"B", "S"})
            self.assertEqual(db.scalar(select(func.count()).select_from(ReviewItem).where(ReviewItem.run_id == run.id)), len(full_report("B")["check_results"]))
            resource = review_task_to_dict(task, run, system)
            self.assertEqual(resource["material_domain_action"], "switch_domain")
            self.assertEqual(resource["expected_item_count"], resource["completed_item_count"])
            self.assertEqual(resource["review_scope"], "full")

    def test_supported_switch_pairs(self):
        for source, target in (("B", "M"), ("B", "S"), ("S", "S-OS")):
            with self.subTest(source=source, target=target):
                system_id, old = self.create_system((source,))
                task = self.execute(self.create_task(system_id, source, target), passed=True)
                self.assertEqual(task.status, "succeeded", task.error_message)
                with self.Session() as db:
                    self.assertIsNone(db.get(ReviewRun, old[source]))
                    self.assertEqual(db.get(ReviewRun, task.review_run_id).review_domain, target)

    def test_invalid_intent_combinations_rejected_by_task_and_upload(self):
        system_id, old = self.create_system()
        variants = [
            ({"material_domain_action": "switch_domain", "source_review_domain": "M", "source_base_run_id": old["M"], "target": "S"}, "REVIEW_DOMAIN_ALREADY_EXISTS"),
            ({"material_domain_action": "switch_domain", "source_review_domain": "B", "source_base_run_id": old["M"]}, "REVIEW_DOMAIN_SOURCE_INVALID"),
            ({"material_domain_action": "switch_domain", "source_review_domain": "M", "source_base_run_id": 999999}, "REVIEW_SOURCE_BASE_RUN_STALE"),
            ({"material_domain_action": "switch_domain", "source_review_domain": "M"}, "REVIEW_DOMAIN_SOURCE_INVALID"),
            ({"material_domain_action": "add_domain", "source_review_domain": "M"}, "REVIEW_DOMAIN_SOURCE_INVALID"),
            ({"material_domain_action": "update_domain"}, "REVIEW_BASE_RUN_STALE"),
            ({"material_domain_action": []}, "REVIEW_DOMAIN_ACTION_INVALID"),
            ({"source_base_run_id": old["M"]}, "REVIEW_DOMAIN_ACTION_INVALID"),
        ]
        for kwargs, code in variants:
            kwargs = dict(kwargs)
            target = kwargs.pop("target", "B")
            for is_upload in (False, True):
                with self.subTest(code=code, upload=is_upload), self.Session() as db:
                    with self.assertRaises((ReviewTaskError, ReviewUploadError)) as raised:
                        if is_upload:
                            create_upload(db, task_type="existing_full", system_id=system_id, base_run_id=None, domain=target,
                                          file_name="新.zip", file_size=7, contacts=[], **kwargs)
                        else:
                            create_review_task(db, task_type="existing_full", system_id=system_id, base_run_id=None, requested_review_domain=target,
                                               source_file_name="新.zip", source_file_path="new.zip", source_file_size=7, **kwargs)
                    self.assertEqual(raised.exception.code, code)

    def test_new_and_recheck_reject_action_fields(self):
        system_id, old = self.create_system()
        for task_type, target, base in (("new_full", None, None), ("recheck", system_id, old["M"])):
            with self.Session() as db:
                with self.assertRaises(ReviewTaskError) as raised:
                    create_review_task(db, task_type=task_type, system_id=target, base_run_id=base, requested_review_domain="M",
                                       source_file_name="a.zip", source_file_path="a.zip", source_file_size=1, material_domain_action="add_domain")
                self.assertEqual(raised.exception.code, "REVIEW_DOMAIN_ACTION_INVALID")

    def test_source_stale_before_execution_preserves_all_runs(self):
        system_id, old = self.create_system()
        task_id = self.create_task(system_id)
        with self.Session() as db:
            save_full_review_for_system(db, system_id, full_report("M"))
        task = self.execute(task_id)
        self.assertEqual(task.error_code, "REVIEW_SOURCE_BASE_RUN_STALE")
        with self.Session() as db:
            self.assertIsNotNone(db.get(ReviewRun, old["M"]))
            self.assertFalse(task.domain_switch_applied)

    def test_pipeline_failure_preserves_source(self):
        system_id, old = self.create_system()
        def failed(*_args, **_kwargs):
            raise RuntimeError("fixture")
        task = self.execute(self.create_task(system_id), pipeline=failed)
        self.assertEqual(task.status, "failed")
        with self.Session() as db:
            self.assertIsNotNone(db.get(ReviewRun, old["M"]))

    def test_truncated_full_report_is_not_saved(self):
        system_id, old = self.create_system()
        def incomplete(*_args, **_kwargs):
            report = full_report("B")
            report["check_results"] = report["check_results"][:1]
            return report
        task = self.execute(self.create_task(system_id), pipeline=incomplete)
        self.assertEqual(task.error_code, "REVIEW_FULL_ITEMS_MISMATCH")
        with self.Session() as db:
            self.assertEqual(db.scalar(select(func.count()).select_from(ReviewRun).where(ReviewRun.system_id == system_id)), 2)
            self.assertIsNotNone(db.get(ReviewRun, old["M"]))

    def test_extraction_preparation_and_persistence_failures_preserve_source(self):
        for function in ("prepare_run_extractions", "stage_run_extractions"):
            with self.subTest(function=function):
                system_id, old = self.create_system()
                task_id = self.create_task(system_id)
                with patch(f"services.review_task_runner.{function}", side_effect=RuntimeError("fixture")):
                    task = self.execute(task_id)
                self.assertEqual(task.status, "failed")
                self.assertEqual(task.error_code, "EXTRACTION_PERSIST_FAILED")
                with self.Session() as db:
                    self.assertIsNotNone(db.get(ReviewRun, old["M"]))
                    self.assertEqual(db.scalar(select(func.count()).select_from(ReviewRun).where(ReviewRun.system_id == system_id)), 2)

    def test_failure_after_source_deletion_rolls_back_entire_switch(self):
        system_id, old = self.create_system()
        from services.review_domain_replacement import remove_source_domain
        def fail_after(*args, **kwargs):
            remove_source_domain(*args, **kwargs)
            raise RuntimeError("fixture")
        with patch("services.review_task_runner.remove_source_domain", side_effect=fail_after):
            task = self.execute(self.create_task(system_id))
        self.assertEqual(task.status, "failed")
        with self.Session() as db:
            self.assertIsNotNone(db.get(ReviewRun, old["M"]))
            self.assertEqual(set(json.loads(db.get(System, system_id).review_domains_json)), {"M", "S"})

    def test_dependent_data_removed_chat_and_other_domain_retained(self):
        system_id, old = self.create_system()
        with self.Session() as db:
            snapshot = WorkbookExtraction(system_id=system_id, review_run_id=old["M"], source_run_id=old["M"], workbook_type="assets", status="ready")
            index = AssetIndex(system_id=system_id, run_id=old["M"], review_domain="M")
            conversation = AssetConversation(id=uuid4().hex, token_hash="legacy", scope_json="{}", context_json="{}", expires_at=__import__("datetime").datetime(2099, 1, 1))
            db.add_all([snapshot, index, conversation])
            db.flush()
            db.add(AssetFact(index_id=index.id, source_run_id=old["M"], kind="middleware", name="nginx", data_json="{}", source_json="{}"))
            chat_id = conversation.id
            answer_id = uuid4().hex
            db.add(AssetQuestion(id=answer_id, conversation_id=chat_id, client_request_id=uuid4().hex,
                                 request_hash="test", request_json="{}", status="completed",
                                 result_json=json.dumps({"text": "保留旧答案", "source_run_id": old["M"]})))
            db.commit()
        task = self.execute(self.create_task(system_id))
        self.assertEqual(task.status, "succeeded", task.error_message)
        with self.Session() as db:
            self.assertIsNotNone(db.get(AssetConversation, chat_id))
            self.assertIn("保留旧答案", json.loads(db.get(AssetQuestion, answer_id).result_json)["text"])
            self.assertIsNone(db.scalar(select(WorkbookExtraction.id).where(WorkbookExtraction.review_run_id == old["M"])))
            self.assertIsNone(db.scalar(select(AssetIndex.id).where(AssetIndex.run_id == old["M"])))
            self.assertIsNotNone(db.scalar(select(ReviewMilestoneSummary.id).where(ReviewMilestoneSummary.review_run_id == old["S"])))

    def make_mail(self, db, run_id, content, *, status="sent", profile=None):
        if profile is None:
            profile = mail.SystemInformationProfile(review_run_id=run_id, status="ready", generation_no=1,
                                                     attempt_id=uuid4().hex, source_report_hash="test", provider_type="test")
            db.add(profile)
            db.flush()
        draft = mail.HandoverEmailDraft(review_run_id=run_id, profile_id=profile.id, template_version="v1", template_hash="test",
                                       status="active", subject="测试", html_body="测试", text_body="测试", creation_mode="test")
        db.add(draft)
        db.flush()
        delivery = mail.HandoverEmailDelivery(draft_id=draft.id, delivery_type="formal", status=status,
                                              idempotency_key=uuid4().hex, request_fingerprint="test", draft_revision=1,
                                              snapshot_json="{}", operator_json="{}")
        db.add(delivery)
        db.flush()
        db.add_all([
            mail.HandoverEmailRecipient(draft_id=draft.id, email="owner@example.invalid", normalized_email="owner@example.invalid", recipient_type="to"),
            mail.HandoverEmailAttachment(draft_id=draft.id, content_object_id=content.id, display_filename="a.txt", filename_key="a.txt", source_type="upload", scan_status="clean", scan_rule_version="v1"),
            mail.HandoverEmailDeliveryRecipient(delivery_id=delivery.id, email="owner@example.invalid", normalized_email="owner@example.invalid", recipient_type="to", result="sent"),
            mail.HandoverEmailDeliveryEvent(delivery_id=delivery.id, event_type="test", operator_json="{}"),
        ])
        return draft, delivery

    def test_email_graph_deleted_other_domain_cross_references_preserved(self):
        system_id, old = self.create_system()
        with self.Session() as db:
            content = mail.HandoverContentObject(sha256=uuid4().hex, storage_key=uuid4().hex, mime_type="text/plain", size_bytes=1)
            unused = mail.HandoverContentObject(sha256=uuid4().hex, storage_key=uuid4().hex, mime_type="text/plain", size_bytes=1)
            db.add_all([content, unused])
            db.flush()
            source, source_delivery = self.make_mail(db, old["M"], content)
            retained, retained_delivery = self.make_mail(db, old["S"], content)
            retained.source_draft_id = source.id
            retained_delivery.root_delivery_id = source_delivery.id
            retained_delivery.parent_delivery_id = source_delivery.id
            db.add(mail.HandoverEmailInlineImage(draft_id=source.id, content_object_id=unused.id,
                                                  original_url="https://example.invalid/a", source_host="example.invalid", resource_id=uuid4().hex))
            ids = source.id, source_delivery.id, retained.id, content.id, unused.id
            (self.root / unused.storage_key).write_bytes(b"a")
            unused_path = self.root / unused.storage_key
            db.commit()
        with patch("config.HANDOVER_ATTACHMENT_DIR", self.root):
            task = self.execute(self.create_task(system_id))
        self.assertEqual(task.status, "succeeded", task.error_message)
        with self.Session() as db:
            self.assertIsNone(db.get(mail.HandoverEmailDraft, ids[0]))
            self.assertIsNone(db.get(mail.HandoverEmailDelivery, ids[1]))
            self.assertIsNotNone(db.get(mail.HandoverEmailDraft, ids[2]))
            self.assertIsNone(db.get(mail.HandoverEmailDraft, ids[2]).source_draft_id)
            self.assertIsNotNone(db.get(mail.HandoverContentObject, ids[3]))
            self.assertIsNone(db.get(mail.HandoverContentObject, ids[4]))
            self.assertFalse(unused_path.exists())

    def test_pending_handover_mail_preserves_source_domain(self):
        system_id, old = self.create_system()
        with self.Session() as db:
            content = mail.HandoverContentObject(sha256=uuid4().hex, storage_key=uuid4().hex, mime_type="text/plain", size_bytes=1)
            db.add(content)
            db.flush()
            self.make_mail(db, old["M"], content, status="pending")
            db.commit()
        task = self.execute(self.create_task(system_id))
        self.assertEqual(task.error_code, "REVIEW_DOMAIN_EMAIL_BUSY")
        with self.Session() as db:
            self.assertIsNotNone(db.get(ReviewRun, old["M"]))

    def test_notification_guard_blocks_switch_and_releases_after_rollback(self):
        from services.review_domain_lock import notification_domain_guard
        system_id, old = self.create_system()
        with self.Session() as db:
            with notification_domain_guard(db, db.get(ReviewRun, old["M"])) as acquired:
                self.assertTrue(acquired)
                task = self.execute(self.create_task(system_id))
                self.assertEqual(task.error_code, "REVIEW_DOMAIN_EMAIL_BUSY")
                self.assertIsNotNone(db.get(ReviewRun, old["M"]))
        task = self.execute(self.create_task(system_id))
        self.assertEqual(task.status, "succeeded", task.error_message)

    def test_queue_propagates_switch_fields_and_cancel_preserves_source(self):
        from services.review_upload_service import cancel_upload
        system_id, old = self.create_system()
        with self.Session() as db:
            upload = create_upload(db, task_type="existing_full", system_id=system_id, base_run_id=None, domain="B", file_name="new.zip", file_size=7,
                                   contacts=[], material_domain_action="switch_domain", source_review_domain="M", source_base_run_id=old["M"])
            cancel_upload(db, upload.id)
            self.assertIsNotNone(db.get(ReviewRun, old["M"]))
            upload = create_upload(db, task_type="existing_full", system_id=system_id, base_run_id=None, domain="B", file_name="new.zip", file_size=7,
                                   contacts=[], material_domain_action="switch_domain", source_review_domain="M", source_base_run_id=old["M"])
            upload.status = "validating"
            db.commit()
            task = queue_review_task(db, upload.id, "new.zip", 7)
            self.assertEqual((task.material_domain_action, task.source_review_domain, task.source_base_run_id), ("switch_domain", "M", old["M"]))
            self.assertFalse(task.domain_switch_applied)

    def test_legacy_and_explicit_add_update_never_delete_other_domains(self):
        system_id, old = self.create_system()
        for kwargs in ({}, {"requested_review_domain": "M", "base_run_id": old["M"], "material_domain_action": "update_domain"},
                       {"requested_review_domain": "B", "material_domain_action": "add_domain"}):
            with self.Session() as db:
                args = {"base_run_id": None, **kwargs}
                task = create_review_task(db, task_type="existing_full", system_id=system_id, source_file_name="a.zip", source_file_path="new.zip", source_file_size=7, **args)
                task.status = "failed"
                db.commit()
                self.assertIsNotNone(db.get(ReviewRun, old["M"]))
                self.assertNotEqual(task.material_domain_action, "switch_domain")

    def test_upload_revalidates_source_at_queue_time(self):
        system_id, old = self.create_system()
        with self.Session() as db:
            upload = create_upload(db, task_type="existing_full", system_id=system_id, base_run_id=None, domain="B", file_name="new.zip", file_size=7,
                                   contacts=[], material_domain_action="switch_domain", source_review_domain="M", source_base_run_id=old["M"])
            upload.status = "validating"
            db.commit()
            save_full_review_for_system(db, system_id, full_report("M"))
            with self.assertRaises(ReviewUploadError) as raised:
                queue_review_task(db, upload.id, "new.zip", 7)
            self.assertEqual(raised.exception.code, "REVIEW_SOURCE_BASE_RUN_STALE")

    def test_json_and_multipart_submit_same_persisted_intent(self):
        app = FastAPI()
        app.include_router(api.router, prefix="/api")
        app.state.review_task_manager = type("Manager", (), {"accepting": True, "wake": lambda _self: None})()
        import services.review_upload_service as uploads
        with ExitStack() as stack:
            stack.enter_context(patch.object(api, "SessionLocal", self.Session))
            stack.enter_context(patch.object(api, "UPLOAD_DIR", self.root))
            stack.enter_context(patch.object(uploads, "UPLOAD_DIR", self.root))
            client = stack.enter_context(TestClient(app))
            for multipart in (False, True):
                system_id, old = self.create_system()
                payload = {"domain": "B", "material_domain_action": "switch_domain", "source_review_domain": "M", "source_base_run_id": old["M"]}
                if multipart:
                    response = client.post(f"/api/systems/{system_id}/review/full", data=payload, files={"file": ("new.zip", b"fixture", "application/zip")})
                    self.assertEqual(response.status_code, 202, response.text)
                    resource = response.json()["task"]
                    self.assertFalse(resource["domain_switch_applied"])
                else:
                    response = client.post("/api/review-uploads", json={**payload, "task_type": "existing_full", "system_id": system_id, "file_name": "new.zip", "file_size": 7})
                    self.assertEqual(response.status_code, 201, response.text)
                    resource = response.json()["upload"]
                self.assertEqual(resource["source_base_run_id"], old["M"])
                self.assertEqual(resource["material_domain_action"], "switch_domain")


class SQLiteReplacementTests(ReplacementCases, unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.engine = create_engine(f"sqlite:///{self.root.as_posix()}/test.db", connect_args={"check_same_thread": False})
        @event.listens_for(self.engine, "connect")
        def foreign_keys(connection, _record):
            connection.execute("PRAGMA foreign_keys=ON")
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(self.engine, expire_on_commit=False)

    def tearDown(self):
        self.engine.dispose()
        self.temp.cleanup()

    def test_legacy_sqlite_columns_added_idempotently(self):
        from sqlalchemy import inspect
        from db import init_db as initializer
        with self.engine.begin() as connection:
            for table in ("review_tasks", "review_uploads", "review_runs"):
                for column in ("material_domain_action", "source_review_domain", "source_base_run_id"):
                    connection.exec_driver_sql(f'ALTER TABLE "{table}" DROP COLUMN "{column}"')
                if table != "review_uploads":
                    connection.exec_driver_sql(f'ALTER TABLE "{table}" DROP COLUMN domain_switch_applied')
        with patch.object(initializer, "engine", self.engine):
            initializer._migrate_domain_replacement()
            initializer._migrate_domain_replacement()
        for table in ("review_tasks", "review_uploads", "review_runs"):
            columns = {column["name"] for column in inspect(self.engine).get_columns(table)}
            self.assertTrue({"material_domain_action", "source_review_domain", "source_base_run_id"}.issubset(columns))


@unittest.skipUnless(os.environ.get("POSTGRES_TEST_ADMIN_URL"), "POSTGRES_TEST_ADMIN_URL 未配置")
class PostgreSQLReplacementTests(ReplacementCases, unittest.TestCase):
    def test_invalid_target_workbook_preserves_source_domain_and_ledger(self):
        from services.asset_ledger.registry import UPDATED_TEMPLATE_HEADERS
        from services.workbook_extraction_service import TEMPLATES

        system_id, old = self.create_system()
        with self.Session() as db:
            source = db.get(ReviewRun, old["M"])
            from services.asset_ledger.sync import _audit
            _audit(db, source)
            db.execute(text("INSERT INTO asset.asset_middlewares(system_id,review_domain,middleware_name,server_name) "
                            "VALUES (:system,'M','Nginx','source-host')"), {"system": system_id})
            db.commit()
        fields = UPDATED_TEMPLATE_HEADERS["system_profile"]
        record = {"system_name": "目标系统", "business_domain": "M域OA类"}
        info = {"name": "系统信息", "headers": [name for name, _ in fields],
                "rows": [{"row_number": 2, "values": [record.get(code) for _, code in fields]}]}
        task = self.execute(self.create_task(system_id), extraction={
            "assets": {"status": "ready", "source_file": TEMPLATES["B"]["assets"],
                       "sheets": [{"name": "中间件清单", "headers": [], "rows": []}], "comparison": [info]},
        })
        self.assertEqual(task.error_code, "TARGET_ASSET_VALIDATION_FAILED")
        self.assertFalse(task.domain_switch_applied)
        with self.Session() as db:
            self.assertIsNotNone(db.get(ReviewRun, old["M"]))
            self.assertIsNone(db.scalar(select(ReviewRun.id).where(ReviewRun.system_id == system_id, ReviewRun.review_domain == "B")))
            self.assertEqual(db.scalar(text("SELECT count(*) FROM asset.asset_middlewares WHERE system_id=:system AND review_domain='M'"),
                                       {"system": system_id}), 1)

    @classmethod
    def setUpClass(cls):
        cls.name = "review_test_switch_" + uuid4().hex
        cls.admin = create_engine(os.environ["POSTGRES_TEST_ADMIN_URL"], isolation_level="AUTOCOMMIT", hide_parameters=True)
        with cls.admin.connect() as connection:
            connection.exec_driver_sql(f'CREATE DATABASE "{cls.name}"')
        cls.engine = create_engine(cls.admin.url.set(database=cls.name), hide_parameters=True)
        try:
            upgrade_schema(cls.engine)
        except Exception:
            cls.engine.dispose()
            with cls.admin.connect() as connection:
                connection.exec_driver_sql(f'DROP DATABASE "{cls.name}"')
            cls.admin.dispose()
            raise
        cls.Session = sessionmaker(cls.engine, expire_on_commit=False)

    @classmethod
    def tearDownClass(cls):
        cls.engine.dispose()
        with cls.admin.connect() as connection:
            connection.exec_driver_sql(f'DROP DATABASE "{cls.name}"')
        cls.admin.dispose()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        with self.Session() as db:
            db.execute(update(ReviewTask).where(ReviewTask.status.in_(("queued", "running"))).values(status="failed"))
            db.commit()
        self.temp.cleanup()

    def test_ledger_deletion_is_audited_and_late_sync_cannot_restore_source(self):
        system_id, old = self.create_system()
        with self.Session() as db:
            for key, value in {"app.operator": "测试", "app.source_system": "隔离测试", "app.reason": "建立测试台账", "app.source_type": "import"}.items():
                db.execute(text("SELECT set_config(:key,:value,true)"), {"key": key, "value": value})
            table = TABLES["middleware"]["table"]
            db.execute(text(f'INSERT INTO asset."{table}" (system_id,review_domain,record_key,middleware_name,server_name,listen_port) VALUES (:system,\'M\',\'\',\'nginx\',\'h1\',\'80\')'), {"system": system_id})
            db.commit()
        task = self.execute(self.create_task(system_id))
        self.assertEqual(task.status, "succeeded", task.error_message)
        with self.Session() as db:
            self.assertEqual(db.execute(text(f'SELECT count(*) FROM asset."{table}" WHERE system_id=:system AND review_domain=\'M\''), {"system": system_id}).scalar_one(), 0)
            self.assertGreater(db.execute(text("SELECT count(*) FROM asset.asset_change_history WHERE system_id=:system AND operation='import_delete'"), {"system": system_id}).scalar_one(), 0)
            with self.assertRaises(LedgerSyncError):
                sync_run(db, old["M"])

    def test_inflight_notification_rejects_switch_without_waiting(self):
        system_id, old = self.create_system()
        task_id = self.create_task(system_id)
        scope = f"domain-mail:{system_id}:M"
        with self.engine.connect() as connection:
            connection.execute(text("SELECT pg_advisory_lock(hashtextextended(:scope,0))"), {"scope": scope})
            connection.commit()
            try:
                task = self.execute(task_id)
            finally:
                connection.execute(text("SELECT pg_advisory_unlock(hashtextextended(:scope,0))"), {"scope": scope})
                connection.commit()
        self.assertEqual(task.error_code, "REVIEW_DOMAIN_EMAIL_BUSY")
        with self.Session() as db:
            self.assertIsNotNone(db.get(ReviewRun, old["M"]))

    def test_late_index_rechecks_after_domain_lock(self):
        from services.asset_runtime import _locked_index
        from services.review_domain_lock import lock_domain
        system_id, old = self.create_system()
        with self.Session() as db:
            index = AssetIndex(system_id=system_id, run_id=old["M"], review_domain="M", status="building", lease_token="test")
            db.add(index)
            db.commit()
            index_id = index.id
        entered, release = threading.Event(), threading.Event()
        def gated(db, system, domain):
            entered.set()
            if not release.wait(10):
                raise TimeoutError()
            lock_domain(db, system, domain)
        def late_worker():
            with self.Session() as db:
                return _locked_index(db, index_id, "test")
        with patch("services.asset_runtime.lock_domain", side_effect=gated), ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(late_worker)
            self.assertTrue(entered.wait(5))
            try:
                task = self.execute(self.create_task(system_id))
                self.assertEqual(task.status, "succeeded", task.error_message)
            finally:
                release.set()
            self.assertIsNone(future.result(timeout=10))

    def test_late_sync_rechecks_cached_run_after_domain_lock(self):
        from services.review_domain_lock import lock_domain
        system_id, old = self.create_system()
        entered, release = threading.Event(), threading.Event()
        def gated(db, system, domain):
            entered.set()
            if not release.wait(10):
                raise TimeoutError()
            lock_domain(db, system, domain)
        def late_worker():
            with self.Session() as db:
                try:
                    sync_run(db, old["M"])
                except LedgerSyncError as error:
                    return error.code
        with patch("services.asset_ledger.sync.lock_domain", side_effect=gated), ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(late_worker)
            self.assertTrue(entered.wait(5))
            try:
                task = self.execute(self.create_task(system_id))
                self.assertEqual(task.status, "succeeded", task.error_message)
            finally:
                release.set()
            self.assertEqual(future.result(timeout=10), "REVIEW_RUN_NOT_FOUND")

    def test_late_projection_does_not_recreate_removed_queue(self):
        from services.asset_ledger.projection import refresh_projection
        from services.review_domain_lock import lock_domain
        system_id, _old = self.create_system()
        with self.Session() as db:
            db.execute(text("INSERT INTO asset.asset_projection_jobs(system_id,review_domain,updated_at) VALUES (:system,'M','1970-01-01') "
                            "ON CONFLICT (system_id,review_domain) DO UPDATE SET updated_at=EXCLUDED.updated_at"), {"system": system_id})
            db.commit()
        entered, release = threading.Event(), threading.Event()
        def gated(db, system, domain):
            entered.set()
            if not release.wait(10):
                raise TimeoutError()
            lock_domain(db, system, domain)
        with patch("services.asset_ledger.projection.lock_domain", side_effect=gated), ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(refresh_projection, self.Session)
            self.assertTrue(entered.wait(5))
            try:
                task = self.execute(self.create_task(system_id))
                self.assertEqual(task.status, "succeeded", task.error_message)
            finally:
                release.set()
            self.assertFalse(future.result(timeout=10))

    def test_external_write_waits_for_domain_lock_and_rejects_removed_domain(self):
        import asset_ledger_router as ledger_api
        from services.review_domain_lock import lock_domain
        system_id, _old = self.create_system()
        entered, release = threading.Event(), threading.Event()
        def gated(db, system, domain):
            entered.set()
            if not release.wait(10):
                raise TimeoutError()
            lock_domain(db, system, domain)
        payload = ledger_api.WriteInput(expected_version=0, operator="测试", source_system="隔离测试", reason="并发修正", changes={"middleware_name": "nginx", "server_name": "h1", "listen_port": "80"})
        def late_writer():
            from fastapi import HTTPException
            try:
                return ledger_api._write(system_id, "M", "middleware", None, payload, "insert")
            except HTTPException as error:
                return error.detail
        with patch.object(ledger_api, "SessionLocal", self.Session), patch("services.review_domain_lock.lock_domain", side_effect=gated), ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(late_writer)
            self.assertTrue(entered.wait(5))
            try:
                task = self.execute(self.create_task(system_id))
                self.assertEqual(task.status, "succeeded", task.error_message)
            finally:
                release.set()
            self.assertEqual(future.result(timeout=10)["code"], "ASSET_REVIEW_DOMAIN_INACTIVE")

    def test_upgrade_preserves_legacy_rows_and_defaults_to_not_switched(self):
        from alembic import command
        from db.schema import migration_config
        name = "review_test_switch_migration_" + uuid4().hex
        with self.admin.connect() as connection:
            connection.exec_driver_sql(f'CREATE DATABASE "{name}"')
        engine = create_engine(self.admin.url.set(database=name), hide_parameters=True)
        try:
            with engine.begin() as connection:
                config = migration_config()
                config.attributes["connection"] = connection
                command.upgrade(config, "20261023_01")
                connection.execute(text("INSERT INTO systems(system_key,system_name,normalized_name,domain,created_at,updated_at) VALUES ('legacy','旧系统','旧系统','B',now(),now())"))
                connection.execute(text("INSERT INTO review_tasks(task_type,status,source_file_name,source_file_path,source_file_size,created_at) VALUES ('new_full','failed','a.zip','a.zip',7,now())"))
            upgrade_schema(engine)
            with engine.connect() as connection:
                self.assertEqual(connection.execute(text("SELECT system_name FROM systems")).scalar_one(), "旧系统")
                row = connection.execute(text("SELECT material_domain_action,domain_switch_applied FROM review_tasks")).one()
                self.assertIsNone(row.material_domain_action)
                self.assertFalse(row.domain_switch_applied)
        finally:
            engine.dispose()
            with self.admin.connect() as connection:
                connection.exec_driver_sql(f'DROP DATABASE "{name}"')


if __name__ == "__main__":
    unittest.main()
