import sys
import tempfile
import unittest
import sqlite3
from contextlib import closing, redirect_stdout
from datetime import datetime, timedelta
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import db.handover_models
from db.models import AddressBookContact, Base, ReviewMilestoneSummary, ReviewRun, ReviewTask, ReviewUpload, System, SystemContact
from scripts.delete_review_run import delete_run, find_run, main


class DeleteReviewRunTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.engine = create_engine(f"sqlite:///{Path(self.temporary.name).as_posix()}/test.db")
        Base.metadata.create_all(self.engine)

    def tearDown(self):
        self.engine.dispose()
        self.temporary.cleanup()

    def add_run(self, db, system, number, domain):
        run = ReviewRun(
            system_id=system.id, run_no=number, review_type="full", status="passed",
            result_message="通过", domain=domain, review_domain=domain,
            system_name=system.system_name, merged_report_json="{}", raw_report_json="{}",
            total=1, passed=1, failed=0, average_score=100, coverage_rate=1,
        )
        db.add(run)
        db.flush()
        return run

    def test_delete_exact_round_refreshes_cache_and_preserves_later_round(self):
        with Session(self.engine) as db:
            db.connection().exec_driver_sql("PRAGMA foreign_keys=ON")
            system = System(system_key="test", system_name="广东移动AI应用平台", normalized_name="test", domain="S")
            db.add(system)
            db.flush()
            previous = self.add_run(db, system, 3, "B")
            target = self.add_run(db, system, 4, "S")
            later = self.add_run(db, system, 5, "B")
            system.latest_run_id = target.id
            system.review_domain = "S"
            system.review_domains_json = '["B","S"]'
            system.latest_runs_by_domain_json = '{"S":%d}' % target.id
            task = ReviewTask(task_type="existing_full", status="succeeded", system_id=system.id,
                              review_run_id=target.id, source_file_name="test.zip", source_file_path="test.zip", source_file_size=10)
            later_task = ReviewTask(task_type="recheck", status="succeeded", system_id=system.id,
                                    review_run_id=later.id, base_run_id=target.id,
                                    source_file_name="later.zip", source_file_path="later.zip", source_file_size=10)
            db.add_all([task, later_task])
            db.flush()
            upload = ReviewUpload(id="upload", task_type="existing_full", status="review_queued",
                                  system_id=system.id, review_task_id=task.id, file_name="test.zip", file_size=10)
            summary = ReviewMilestoneSummary(review_run_id=target.id, status="ready", source_report_hash="test")
            db.add_all([upload, summary])
            db.commit()
            later_task_id, target_id, later_id = later_task.id, target.id, later.id
            db.connection().exec_driver_sql("PRAGMA defer_foreign_keys=ON")
            counts = delete_run(db, find_run(db, system.system_name, 4))
            db.commit()
            db.expire_all()
            self.assertEqual(counts["review_runs"], 1)
            self.assertEqual(counts["review_uploads"], 1)
            self.assertEqual(counts["review_milestone_summaries"], 1)
            self.assertIsNone(db.get(ReviewRun, target_id))
            self.assertEqual(db.get(ReviewRun, later_id).run_no, 5)
            self.assertIsNone(db.get(ReviewTask, later_task_id).base_run_id)
            self.assertEqual(system.latest_run_id, later_id)
            self.assertEqual(system.review_domains_json, '["B"]')
            self.assertEqual(system.review_domain, "B")
            self.assertEqual(db.connection().exec_driver_sql("PRAGMA foreign_key_check").all(), [])

    def test_duplicate_name_requires_system_id(self):
        with Session(self.engine) as db:
            for key in ("first", "second"):
                system = System(system_key=key, system_name="广东移动AI应用平台", normalized_name=key, domain="B")
                db.add(system)
                db.flush()
                self.add_run(db, system, 4, "B")
            db.commit()
            with self.assertRaisesRegex(ValueError, "实际匹配 2 条"):
                find_run(db, "广东移动AI应用平台", 4)
            self.assertEqual(find_run(db, "广东移动AI应用平台", 4, system.id).system_id, system.id)
            self.assertEqual(len(db.scalars(select(ReviewRun)).all()), 2)

    def test_cli_preview_preserves_data_and_apply_creates_restorable_backup(self):
        with Session(self.engine) as db:
            system = System(system_key="test", system_name="广东移动AI应用平台", normalized_name="test", domain="S")
            db.add(system)
            db.flush()
            self.add_run(db, system, 4, "S")
            db.commit()
        arguments = ["delete_review_run.py", "--database", str(Path(self.temporary.name) / "test.db"),
                     "--system-name", "广东移动AI应用平台", "--run-no", "4"]
        with patch.object(sys, "argv", arguments), redirect_stdout(StringIO()):
            main()
        with Session(self.engine) as db:
            self.assertEqual(len(db.scalars(select(ReviewRun)).all()), 1)
        with patch.object(sys, "argv", arguments + ["--apply"]), redirect_stdout(StringIO()):
            main()
        with Session(self.engine) as db:
            self.assertEqual(db.scalars(select(ReviewRun)).all(), [])
            self.assertIsNone(db.scalar(select(System)).latest_run_id)
        backups = list(Path(self.temporary.name).glob("test-before-delete-run-*.db"))
        self.assertEqual(len(backups), 1)
        with closing(sqlite3.connect(str(backups[0]))) as backup:
            self.assertEqual(backup.execute("SELECT run_no FROM review_runs").fetchall(), [(4,)])

    def invoke_cli(self, system_name, *options):
        arguments = ["delete_review_run.py", "--database", str(Path(self.temporary.name) / "test.db"),
                     "--system-name", system_name, "--apply", *options]
        with patch.object(sys, "argv", arguments), redirect_stdout(StringIO()):
            main()

    def test_delete_s_domain_preserves_os_other_domains_and_contacts(self):
        with Session(self.engine) as db:
            system = System(system_key="test", system_name="广东移动AI应用平台", normalized_name="test", domain="S")
            db.add(system)
            db.flush()
            self.add_run(db, system, 1, "B")
            self.add_run(db, system, 2, "S")
            operating_system = self.add_run(db, system, 3, "S")
            operating_system.review_domain = "S-OS"
            legacy = self.add_run(db, system, 4, "S")
            legacy.review_domain = None
            db.add(SystemContact(system_id=system.id, email="owner@example.com"))
            db.add(ReviewTask(task_type="existing_full", status="failed", system_id=system.id,
                              requested_review_domain="S", source_file_name="failed.zip",
                              source_file_path="failed.zip", source_file_size=10))
            db.add(ReviewUpload(id="orphan", task_type="existing_full", status="failed", system_id=system.id,
                                requested_review_domain="S", file_name="failed.zip", file_size=10))
            db.commit()
        self.invoke_cli("广东移动AI应用平台", "--review-domain", "S")
        with Session(self.engine) as db:
            runs = db.scalars(select(ReviewRun).order_by(ReviewRun.run_no)).all()
            self.assertEqual([run.run_no for run in runs], [1, 3])
            self.assertEqual(db.scalar(select(System)).review_domains_json, '["B","S-OS"]')
            self.assertEqual(len(db.scalars(select(SystemContact)).all()), 1)
            self.assertEqual(db.scalars(select(ReviewTask)).all(), [])
            self.assertEqual(db.scalars(select(ReviewUpload)).all(), [])

    def test_delete_older_duplicate_removes_system_children_and_keeps_address_book(self):
        with Session(self.engine) as db:
            newer = System(system_key="new", system_name="cmtoken", normalized_name="cmtoken", domain="B",
                           created_at=datetime(2026, 10, 17))
            older = System(system_key="old", system_name="cmtoken", normalized_name="cmtoken", domain="S",
                           created_at=datetime(2026, 10, 17) - timedelta(days=1))
            db.add_all([newer, older])
            db.flush()
            self.add_run(db, newer, 1, "B")
            self.add_run(db, older, 1, "S")
            for system in (older, newer):
                db.add(SystemContact(system_id=system.id, email=f"{system.id}@example.com"))
            db.add(AddressBookContact(name="负责人", email="saved@example.com"))
            db.commit()
            newer_id, older_id = newer.id, older.id
        self.invoke_cli("cmtoken", "--older-duplicate")
        with Session(self.engine) as db:
            self.assertIsNone(db.get(System, older_id))
            self.assertIsNotNone(db.get(System, newer_id))
            self.assertEqual([run.system_id for run in db.scalars(select(ReviewRun))], [newer_id])
            self.assertEqual([contact.system_id for contact in db.scalars(select(SystemContact))], [newer_id])
            self.assertEqual(len(db.scalars(select(AddressBookContact)).all()), 1)
        with self.assertRaisesRegex(ValueError, "必须匹配到两个系统"):
            self.invoke_cli("cmtoken", "--older-duplicate")
        with Session(self.engine) as db:
            self.assertIsNotNone(db.get(System, newer_id))


if __name__ == "__main__":
    unittest.main()
