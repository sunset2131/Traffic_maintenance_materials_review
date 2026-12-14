"""Opt-in real PostgreSQL tests; only generated test databases are modified."""
import json
import os
import sys
import tempfile
import threading
import unittest
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.orm import sessionmaker
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from db.models import AddressBookContact, Base, ReviewItem, ReviewMilestoneSummary, ReviewRun, ReviewTask, ReviewUpload, System, WorkbookExtraction
from db.schema import require_current_schema, upgrade_schema
from db.sqlite_transfer import TransferError, transfer
from db.transactions import begin_write
from services.milestone_summary_service import claim_next_summary, ensure_milestone_summary
from services.review_store import list_system_review_items, save_full_review
from services.review_task_service import claim_next_task
from services.review_upload_service import begin_upload, cancel_upload, create_upload, queue_review_task, set_validating, update_progress
import services.review_upload_service as upload_service


@unittest.skipUnless(os.environ.get("POSTGRES_TEST_ADMIN_URL"), "POSTGRES_TEST_ADMIN_URL 未配置")
class PostgreSQLTests(unittest.TestCase):
    def setUp(self):
        self.name = "review_test_" + uuid4().hex
        self.admin = create_engine(os.environ["POSTGRES_TEST_ADMIN_URL"], isolation_level="AUTOCOMMIT", hide_parameters=True)
        with self.admin.connect() as connection:
            connection.exec_driver_sql(f'CREATE DATABASE "{self.name}"')
        self.engine = create_engine(self.admin.url.set(database=self.name), hide_parameters=True, connect_args={"options": "-c lock_timeout=1500"})
        upgrade_schema(self.engine)
        self.Session = sessionmaker(self.engine, expire_on_commit=False)
        self.directory = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.engine.dispose()
        with self.admin.connect() as connection:
            connection.exec_driver_sql(f'DROP DATABASE "{self.name}"')
        self.admin.dispose()
        self.directory.cleanup()

    def make_run(self, db):
        system = System(system_key=uuid4().hex, system_name="隔离测试系统", normalized_name="隔离测试系统", domain="B", review_domain="B")
        db.add(system)
        db.flush()
        run = ReviewRun(system_id=system.id, run_no=1, domain_run_no=1, review_type="full", status="failed", result_message="测试", domain="B", review_domain="B", system_name=system.system_name, merged_report_json='{"summary":{},"check_results":[]}', raw_report_json="{}")
        db.add(run)
        db.flush()
        system.latest_run_id = run.id
        db.commit()
        return system, run

    def test_schema_frozen_matches_models(self):
        require_current_schema(self.engine)
        upgrade_schema(self.engine)
        with self.engine.connect() as connection:
            differences = compare_metadata(MigrationContext.configure(connection), Base.metadata)
        self.assertEqual([], differences)

    def test_workbook_sheet_projection_and_invalid_legacy_json(self):
        from services.workbook_extraction_service import list_run_extractions

        expected = {"name": "目标表", "headers": ["IP"], "rows": [{"row_number": 2, "values": ["192.0.2.1"]}]}
        with self.Session() as db:
            system, run = self.make_run(db)
            snapshot = WorkbookExtraction(system_id=system.id, review_run_id=run.id, status="ready", workbook_type="assets",
                sheets_json=json.dumps([{"name": "参考表", "headers": [], "rows": []}, expected]),
                metadata_json=json.dumps([{"name": "参考表"}, {"name": "目标表"}]))
            db.add(snapshot)
            db.commit()
            options = {"workbook_type": "assets", "header_sheet_name": "目标表", "sheet_filter": lambda kind, sheet: sheet["name"] == "目标表"}
            result = list_run_extractions(db, system.id, run.id, **options)
            self.assertEqual(result["workbooks"]["assets"]["sheets"], [expected])
            snapshot.sheets_json = "[invalid"
            db.commit()
            result = list_run_extractions(db, system.id, run.id, **options)
            self.assertEqual(result["workbooks"]["assets"]["sheets"], [])
            self.assertEqual(db.scalar(text("SELECT 1")), 1)

    def test_revision_failure_does_not_create_tables(self):
        with self.engine.begin() as connection:
            connection.exec_driver_sql("DROP TABLE alembic_version")
        with self.assertRaises(RuntimeError):
            require_current_schema(self.engine)
        self.assertNotIn("alembic_version", inspect(self.engine).get_table_names())

    def test_upload_to_queue_and_claim(self):
        with self.Session() as db:
            upload = create_upload(db, task_type="new_full", system_id=None, base_run_id=None, file_name="test.zip", file_size=128, contacts=[], review_domain="B", system_name="上传测试")
            upload_id = upload.id
            begin_upload(db, upload_id)
            db.rollback()
            update_progress(db, upload_id, 128)
            set_validating(db, upload_id, 128)
            db.rollback()
            task = queue_review_task(db, upload_id, "review-tasks/test.zip", 128)
            task_id = task.id
        self.assertEqual(task_id, claim_next_task(self.Session))
        self.assertIsNone(claim_next_task(self.Session))

    def test_pending_confirmation_and_cancellation_serialize(self):
        root = Path(self.directory.name)
        with patch.object(upload_service, "UPLOAD_DIR", root):
            with self.Session() as db:
                upload = create_upload(db, task_type="new_full", system_id=None, base_run_id=None,
                                       file_name="test.zip", file_size=128, contacts=[])
                upload_id = upload.id
                begin_upload(db, upload_id)
                db.rollback()
                set_validating(db, upload_id, 128)
                db.rollback()
                relative = f"review-tasks/{upload_id}.zip"
                original = root / relative
                original.parent.mkdir()
                original.write_bytes(b"a" * 128)
                upload_service.stage_upload_confirmation(
                    db, upload_id, relative, 128, upload_service.UploadPreflight(["旧表.xls"], True),
                )

            barrier = threading.Barrier(2)

            def change(confirm):
                with self.Session() as db:
                    barrier.wait(timeout=5)
                    try:
                        if confirm:
                            queue_review_task(db, upload_id, confirmed=True)
                            return "review_queued"
                        cancel_upload(db, upload_id)
                        return "cancelled"
                    except upload_service.ReviewUploadError as exc:
                        self.assertEqual(exc.status_code, 409)
                        return "conflict"

            with ThreadPoolExecutor(max_workers=2) as pool:
                outcomes = list(pool.map(change, [True, False]))
            self.assertEqual(outcomes.count("conflict"), 1)
            with self.Session() as db:
                upload = db.get(ReviewUpload, upload_id)
                self.assertIn(upload.status, outcomes)
                self.assertEqual(original.is_file(), upload.status == "review_queued")
                self.assertEqual(upload.review_task_id is not None, upload.status == "review_queued")

    def test_duplicate_name_concurrent_submission(self):
        barrier = threading.Barrier(2)
        def create():
            from services.review_upload_service import ReviewUploadError
            with self.Session() as db:
                barrier.wait(timeout=5)
                try:
                    create_upload(db, task_type="new_full", system_id=None, base_run_id=None, file_name="test.zip", file_size=128, contacts=[], review_domain="B", system_name="同名并发")
                    return "created"
                except ReviewUploadError:
                    return "conflict"
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(lambda _: create(), range(2)))
        self.assertCountEqual(["created", "conflict"], results)

    def test_cancel_does_not_allow_progress(self):
        from services.review_upload_service import ReviewUploadError
        with self.Session() as db:
            upload = create_upload(db, task_type="new_full", system_id=None, base_run_id=None, file_name="test.zip", file_size=128, contacts=[], review_domain="B", system_name="取消测试")
            upload_id = upload.id
            cancel_upload(db, upload_id)
            db.rollback()
            with self.assertRaises(ReviewUploadError):
                update_progress(db, upload_id, 64)

    def test_summary_upsert_and_concurrent_claim(self):
        with self.Session() as db:
            system, run = self.make_run(db)
            first = ensure_milestone_summary(db, run)
            second = ensure_milestone_summary(db, run)
            self.assertEqual(first.id, second.id)
            db.commit()
        with ThreadPoolExecutor(max_workers=2) as executor:
            claimed = list(executor.map(lambda _: claim_next_summary(self.Session), range(2)))
        self.assertEqual(1, sum(value is not None for value in claimed))

    def test_full_review_save_and_force_pass(self):
        from services.force_pass_service import force_pass_system
        from services.workbook_extraction_service import list_run_extractions
        report = {"system_name": "保存测试", "domain": "B", "review_domain": "B", "summary": {"total": 1, "passed": 0, "failed": 1, "average_score": 40}, "check_results": [{"item_name": "统一服务台", "pass": False, "score": 40}], "coverage": {}}
        with self.Session() as db:
            result = save_full_review(db, report, "test.zip", 10)
            system_id = result["system"]["id"]
            forced = force_pass_system(db, system_id, "B")
            self.assertEqual(2, forced["run"]["run_no"])
            self.assertEqual("passed", forced["run"]["status"])
            self.assertIsNotNone(list_run_extractions(db, system_id, review_domain="all"))

    def test_summary_processing(self):
        from services.milestone_summary_service import process_milestone_summary
        from services import workbook_extraction_service as workbooks
        from types import SimpleNamespace
        with self.Session() as db:
            system, run = self.make_run(db)
            ensure_milestone_summary(db, run)
            db.add(WorkbookExtraction(system_id=system.id, review_run_id=run.id, workbook_type="assets", status="ready", summary_status="pending", summary_input_json="[]", summary_input_hash=__import__("hashlib").sha256(b"[]").hexdigest()))
            db.commit()
        summary_id = claim_next_summary(self.Session)
        with patch("services.milestone_summary_service.generate_milestone_summary", return_value=("当前材料：测试。\n\n已通过项：无。\n\n未通过项：无。\n\n整改要求：无。", "test")):
            process_milestone_summary(self.Session, summary_id)
        extraction_id = workbooks.claim_summary(self.Session)
        response = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="第一段资产。\n\n第二段环境。"))])
        with patch("pipeline.ai_client.create_chat_completion", return_value=response):
            workbooks.process_summary(self.Session, extraction_id)
        with self.Session() as db:
            self.assertEqual("ready", db.get(ReviewMilestoneSummary, summary_id.row_id).status)
            self.assertEqual("ready", db.get(WorkbookExtraction, extraction_id.row_id).summary_status)

    def test_review_worker_persists_result_without_real_ai(self):
        from review_report_fixture import scoped_report
        from services.review_task_service import create_review_task
        from services.review_task_runner import run_review_task
        root = Path(self.directory.name)
        with zipfile.ZipFile(root / "test.zip", "w") as archive:
            archive.writestr("test.txt", "隔离验证")
        with self.Session() as db:
            task = create_review_task(db, task_type="new_full", system_id=None, base_run_id=None, source_file_name="test.zip", source_file_path="test.zip", source_file_size=128, request_payload={"contacts": [{"name": "测试负责人", "email": "owner@example.invalid", "enabled": True}]}, requested_review_domain="B", system_name="后台流程测试")
            task_id = task.id
        self.assertEqual(task_id, claim_next_task(self.Session))
        report = {"system_name": "后台流程测试", "domain": "B", "review_domain": "B", "summary": {"total": 1, "passed": 1, "failed": 0, "average_score": 90}, "check_results": [{"item_name": "统一服务台", "pass": True, "score": 90}], "coverage": {}}
        with patch("services.review_task_runner.UPLOAD_DIR", root):
            run_review_task(self.Session, task_id, pipeline_runner=lambda *args, **kwargs: scoped_report(report))
        with self.Session() as db:
            task = db.get(ReviewTask, task_id)
            self.assertEqual("succeeded", task.status)
            self.assertIsNotNone(task.review_run_id)
            self.assertEqual("owner@example.invalid", db.get(System, task.system_id).contacts[0].email)

    def test_warning_filter(self):
        with self.Session() as db:
            system, run = self.make_run(db)
            db.add(ReviewItem(run_id=run.id, system_id=system.id, item_name="预警", passed=True, raw_item_json='{"review_status":"warning"}'))
            db.add(ReviewItem(run_id=run.id, system_id=system.id, item_name="通过", passed=True, raw_item_json="{}"))
            db.commit()
            self.assertEqual(1, list_system_review_items(db, system.id, status="warning")["total"])
            self.assertEqual(1, list_system_review_items(db, system.id, status="passed")["total"])

    def sqlite_source(self):
        path = Path(self.directory.name) / "source.db"
        source = create_engine(f"sqlite:///{path.as_posix()}")
        Base.metadata.create_all(source)
        with sessionmaker(source, expire_on_commit=False)() as db:
            system, run = self.make_run(db)
            contact = AddressBookContact(id=37, name="迁移负责人", email="test@example.invalid", role="负责人", phone="", enabled=True)
            db.add(contact)
            db.add(WorkbookExtraction(system_id=system.id, review_run_id=run.id, workbook_type="assets", status="ready", sheets_json='[{"name":"主机","headers":["IP地址"],"rows":[{"values":["192.0.2.1"]}]}]', summary_status="ready", summary_text="第一段。\n\n第二段。"))
            db.commit()
        source.dispose()
        return path

    def test_migration_read_only_source_and_sequences(self):
        path = self.sqlite_source()
        original = path.read_bytes()
        preview = transfer(path, self.engine)
        self.assertEqual("dry_run", preview["mode"])
        backup = Path(self.directory.name) / "backup.db"
        result = transfer(path, self.engine, apply=True, backup_path=backup)
        self.assertEqual("apply", result["mode"])
        self.assertEqual(original, path.read_bytes())
        with self.Session() as db:
            contact = AddressBookContact(name="新负责人", email="new@example.invalid", role="", phone="", enabled=True)
            db.add(contact)
            db.commit()
            self.assertEqual(38, contact.id)
            self.assertIn("第一段", db.scalar(select(WorkbookExtraction.summary_text)))

    def test_migration_rejects_nonempty_target(self):
        path = self.sqlite_source()
        with self.Session() as db:
            self.make_run(db)
        with self.assertRaisesRegex(TransferError, "非空"):
            transfer(path, self.engine, apply=True, backup_path=Path(self.directory.name) / "backup.db")

    def test_legacy_missing_summary_reference_requires_explicit_repair(self):
        self.check_missing_summary_repair(legacy=True)

    def test_declared_missing_summary_reference_can_be_repaired(self):
        self.check_missing_summary_repair(legacy=False)

    def check_missing_summary_repair(self, *, legacy):
        path = self.sqlite_source()
        source = create_engine(f"sqlite:///{path.as_posix()}")
        with source.begin() as connection:
            if legacy:
                connection.exec_driver_sql("CREATE TABLE legacy_workbook_extractions AS SELECT * FROM workbook_extractions")
                connection.exec_driver_sql("DROP TABLE workbook_extractions")
                connection.exec_driver_sql("ALTER TABLE legacy_workbook_extractions RENAME TO workbook_extractions")
            connection.exec_driver_sql("UPDATE workbook_extractions SET summary_source_run_id = 999999")
        source.dispose()
        original = path.read_bytes()
        with self.assertRaises(TransferError):
            transfer(path, self.engine)
        preview = transfer(path, self.engine, repair_missing_summary_source=True)
        self.assertEqual(999999, preview["repairs"][0]["old_value"])
        with self.Session() as db:
            self.assertIsNone(db.scalar(select(System.id)))
        backup = Path(self.directory.name) / "repair-backup.db"
        result = transfer(path, self.engine, apply=True, backup_path=backup, repair_missing_summary_source=True)
        self.assertEqual(preview["repairs"], result["repairs"])
        self.assertEqual(original, path.read_bytes())
        backup_engine = create_engine(f"sqlite:///{backup.as_posix()}")
        with backup_engine.connect() as connection:
            self.assertEqual(999999, connection.scalar(text("SELECT summary_source_run_id FROM workbook_extractions")))
        backup_engine.dispose()
        with self.Session() as db:
            extraction = db.scalar(select(WorkbookExtraction))
            self.assertIsNone(extraction.summary_source_run_id)
            self.assertEqual("第一段。\n\n第二段。", extraction.summary_text)

    def test_summary_repair_does_not_allow_other_orphan_references(self):
        path = self.sqlite_source()
        source = create_engine(f"sqlite:///{path.as_posix()}")
        with source.begin() as connection:
            connection.exec_driver_sql("UPDATE workbook_extractions SET source_run_id = 999999")
        source.dispose()
        with self.assertRaisesRegex(TransferError, "孤立外键"):
            transfer(path, self.engine, repair_missing_summary_source=True)

    def test_migration_failure_rolls_back_and_retries(self):
        path = self.sqlite_source()
        with self.engine.begin() as connection:
            connection.exec_driver_sql("ALTER TABLE review_runs ADD CONSTRAINT reject_import CHECK (run_no > 10)")
        with self.assertRaises(Exception):
            transfer(path, self.engine, apply=True, backup_path=Path(self.directory.name) / "backup-fail.db")
        with self.engine.begin() as connection:
            self.assertEqual(0, connection.scalar(select(text("count(*)")).select_from(System)))
            self.assertEqual(0, connection.scalar(select(text("count(*)")).select_from(AddressBookContact)))
            connection.exec_driver_sql("ALTER TABLE review_runs DROP CONSTRAINT reject_import")
        transfer(path, self.engine, apply=True, backup_path=Path(self.directory.name) / "backup-retry.db")

    def test_invalid_source_data_rejected_without_writes(self):
        path = self.sqlite_source()
        source = create_engine(f"sqlite:///{path.as_posix()}")
        with source.begin() as connection:
            connection.exec_driver_sql("UPDATE address_book_contacts SET phone = ?", ("x" * 65,))
        source.dispose()
        with self.assertRaisesRegex(TransferError, "address_book_contacts id=37"):
            transfer(path, self.engine)

    def test_migration_integrity_error_identifies_row_without_content(self):
        path = self.sqlite_source()
        original = path.read_bytes()
        with self.engine.begin() as connection:
            connection.exec_driver_sql("ALTER TABLE workbook_extractions ADD CONSTRAINT reject_assets CHECK (workbook_type <> 'assets')")
        with self.assertRaises(TransferError) as raised:
            transfer(path, self.engine, apply=True, backup_path=Path(self.directory.name) / "rejected.db")
        message = str(raised.exception)
        self.assertIn("table=workbook_extractions id=1", message)
        self.assertIn("constraint=reject_assets SQLSTATE=23514", message)
        self.assertNotIn("第一段", message)
        self.assertNotIn("192.0.2.1", message)
        self.assertEqual(original, path.read_bytes())
        with self.engine.begin() as connection:
            self.assertEqual(0, connection.scalar(select(text("count(*)")).select_from(System)))
            self.assertEqual(0, connection.scalar(select(text("count(*)")).select_from(WorkbookExtraction)))
            connection.exec_driver_sql("ALTER TABLE workbook_extractions DROP CONSTRAINT reject_assets")
        transfer(path, self.engine, apply=True, backup_path=Path(self.directory.name) / "retry.db")

    def test_source_activity_and_unmapped_tables_require_action(self):
        path = self.sqlite_source()
        source = create_engine(f"sqlite:///{path.as_posix()}")
        with source.begin() as connection:
            connection.exec_driver_sql("CREATE TABLE old_prototype (id INTEGER PRIMARY KEY, content TEXT)")
        source.dispose()
        self.assertIn("old_prototype", transfer(path, self.engine)["unmapped_tables"])
        with self.assertRaisesRegex(TransferError, "未映射"):
            transfer(path, self.engine, apply=True, backup_path=Path(self.directory.name) / "blocked.db")
        transfer(path, self.engine, apply=True, backup_path=Path(self.directory.name) / "allowed.db", allow_unmapped_tables=True)

    def test_active_source_is_rejected(self):
        path = self.sqlite_source()
        source = create_engine(f"sqlite:///{path.as_posix()}")
        with sessionmaker(source)() as db:
            db.add(ReviewTask(task_type="new_full", status="queued", source_file_name="test.zip", source_file_path="test.zip", source_file_size=128))
            db.commit()
        source.dispose()
        with self.assertRaisesRegex(TransferError, "活动记录"):
            transfer(path, self.engine)

    def test_legacy_sqlite_columns_upgrade_on_copy(self):
        path = self.sqlite_source()
        source = create_engine(f"sqlite:///{path.as_posix()}")
        with source.begin() as connection:
            connection.exec_driver_sql("ALTER TABLE workbook_extractions DROP COLUMN comparison_json")
            connection.exec_driver_sql("ALTER TABLE review_runs DROP COLUMN summary_cache_json")
            connection.exec_driver_sql("ALTER TABLE review_uploads DROP COLUMN preflight_json")
            connection.exec_driver_sql(
                "INSERT INTO review_uploads (id, task_type, status, file_name, file_size, received_bytes, created_at) "
                "VALUES ('legacy-upload', 'new_full', 'cancelled', 'legacy.zip', 128, 0, CURRENT_TIMESTAMP)"
            )
        source.dispose()
        before = path.read_bytes()
        transfer(path, self.engine, apply=True, backup_path=Path(self.directory.name) / "legacy.db")
        self.assertEqual(before, path.read_bytes())
        with self.Session() as db:
            self.assertEqual("[]", db.scalar(select(WorkbookExtraction.comparison_json)))
            upload = db.get(ReviewUpload, "legacy-upload")
            self.assertEqual("cancelled", upload.status)
            self.assertIsNone(upload.preflight_json)

    def test_write_lock_blocks_other_writer_not_reader(self):
        with self.Session() as first, self.Session() as second:
            begin_write(first)
            self.assertEqual(1, second.scalar(text("SELECT 1")))
            with self.assertRaises(Exception):
                begin_write(second)
            first.rollback()
            begin_write(second)

    def test_postgresql_coordinator_lock(self):
        import services.process_control as control
        with patch.object(control, "DATABASE_URL", str(self.engine.url)), patch.object(control, "engine", self.engine):
            first, second = control.InstanceLock("coordinator"), control.InstanceLock("coordinator")
            self.assertTrue(first.acquire())
            with patch.object(control, "_local_locks", set()):
                self.assertFalse(second.acquire())
            first.close()
            self.assertTrue(second.acquire())
            second.close()


if __name__ == "__main__":
    unittest.main()
