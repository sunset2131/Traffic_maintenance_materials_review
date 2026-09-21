import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from db.models import Base, ReviewItem, ReviewRun, ReviewTask, System, SystemContact
from services.force_pass_service import ForcePassError, force_pass_system
from services.notification_service import send_review_run_notification
from services.review_store import FORCE_PASS_MESSAGE


class ForcePassServiceTest(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(self.engine, expire_on_commit=False)

    def tearDown(self):
        self.engine.dispose()

    def test_force_pass_creates_passed_run_and_keeps_item_results(self):
        with self.Session() as db:
            system_id = self._system_with_failed_run(db)
            result = force_pass_system(db, system_id)

            self.assertEqual(result["system"]["latest_status"], "passed")
            self.assertEqual(result["run"]["review_type"], "force_pass")
            self.assertEqual(result["run"]["status"], "passed")
            self.assertEqual(result["run"]["result_message"], FORCE_PASS_MESSAGE)
            self.assertTrue(result["report"]["force_pass"])

            system = db.get(System, system_id)
            self.assertEqual(system.latest_status, "passed")
            self.assertEqual(system.latest_run_id, result["run"]["id"])

            run = db.get(ReviewRun, result["run"]["id"])
            self.assertEqual(run.run_no, 2)
            items = db.execute(select(ReviewItem).where(ReviewItem.run_id == run.id)).scalars().all()
            self.assertEqual(len(items), 1)
            self.assertFalse(items[0].passed)
            self.assertEqual(run.failed, 1)

    def test_force_pass_rejected_when_already_passed(self):
        with self.Session() as db:
            system_id = self._system_with_failed_run(db, status="passed")
            with self.assertRaises(ForcePassError) as ctx:
                force_pass_system(db, system_id)
            self.assertEqual(ctx.exception.status_code, 400)

    def test_force_pass_rejected_when_review_task_active(self):
        with self.Session() as db:
            system_id = self._system_with_failed_run(db)
            db.add(ReviewTask(
                task_type="existing_full",
                status="queued",
                system_id=system_id,
                source_file_name="a.zip",
                source_file_path="review-tasks/a.zip",
                source_file_size=12,
            ))
            db.commit()
            with self.assertRaises(ForcePassError) as ctx:
                force_pass_system(db, system_id)
            self.assertEqual(ctx.exception.status_code, 409)

    def test_force_pass_notification_bypasses_disabled_flag(self):
        with self.Session() as db:
            system_id = self._system_with_failed_run(db)
            db.add(SystemContact(
                system_id=system_id,
                name="张三",
                email="ops@example.com",
                enabled=True,
            ))
            db.commit()
            result = force_pass_system(db, system_id)

        with patch("services.notification_service.NOTIFICATION_ENABLED", False), \
             patch("services.notification_service.build_review_pdf", return_value=b"%PDF"), \
             patch("services.notification_service.send_email") as send_email:
            send_email.return_value = {"status": "sent"}
            with self.Session() as db:
                summary = send_review_run_notification(db, result["run"]["id"])
            self.assertEqual(summary["status"], "sent")
            send_email.assert_called_once()
            subject = send_email.call_args.kwargs["subject"]
            self.assertIn("强制确认", subject)

    def _system_with_failed_run(self, db, status="failed") -> int:
        system = System(
            system_key="force-pass_S",
            system_name="强制通过系统",
            normalized_name="强制通过系统",
            domain="S",
        )
        db.add(system)
        db.flush()
        report = {
            "system_name": system.system_name,
            "domain": system.domain,
            "summary": {"total": 1, "passed": 0, "failed": 1, "pass_rate": 0, "average_score": 40},
            "check_results": [{
                "item_name": "监控服务",
                "pass": False,
                "score": 40,
                "reason": "缺失字段",
                "missing_fields": ["监控联系人"],
            }],
            "coverage": {},
        }
        run = ReviewRun(
            system_id=system.id,
            run_no=1,
            review_type="full",
            status=status,
            result_message="未通过" if status != "passed" else "通过",
            domain=system.domain,
            system_name=system.system_name,
            total=1,
            passed=0 if status != "passed" else 1,
            failed=1 if status != "passed" else 0,
            pass_rate=0,
            average_score=40,
            merged_report_json=json.dumps(report, ensure_ascii=False),
            raw_report_json=json.dumps(report, ensure_ascii=False),
        )
        db.add(run)
        db.flush()
        system.latest_run_id = run.id
        system.latest_status = status
        db.commit()
        return system.id
