import json
import asyncio
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from db.models import Base, ReviewMilestoneSummary, ReviewRun, ReviewTask, System
from services import milestone_summary_service as summary_service
from services.milestone_summary_manager import MilestoneSummaryManager
from services.milestone_timeline_service import list_milestones
import main as main_module


class MilestoneSummaryTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        database = Path(self.temp_dir.name) / "milestones.db"
        self.engine = create_engine(
            f"sqlite:///{database.as_posix()}",
            connect_args={"check_same_thread": False},
        )
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(self.engine, expire_on_commit=False)
        with self.Session() as db:
            self.system = System(
                system_key="订单系统_BM",
                system_name="订单系统",
                normalized_name="订单系统",
                domain="BM",
            )
            db.add(self.system)
            db.commit()
            self.system_id = self.system.id

    def tearDown(self):
        self.engine.dispose()
        self.temp_dir.cleanup()

    def _run(self, *, review_type="full", status="failed", report=None):
        report = report or {
            "system_name": "订单系统",
            "domain": "BM",
            "check_results": [
                {
                    "item_name": "接口清单",
                    "pass": False,
                    "reason": "缺少调用方信息，联系邮箱 user@example.com",
                    "missing_fields": ["调用方"],
                    "suggestions": ["补充接口调用方"],
                    "fields": {"证据": {"value": "private.example.com", "evidence": "secret evidence"}},
                },
                {"item_name": "系统架构", "pass": True, "reason": "材料齐全"},
            ],
            "summary": {"total": 2, "passed": 1, "failed": 1},
        }
        with self.Session() as db:
            run = ReviewRun(
                system_id=self.system_id,
                run_no=1,
                review_type=review_type,
                source_file_name="订单材料.zip",
                source_file_size=123,
                status=status,
                result_message="审核完成",
                domain="BM",
                system_name="订单系统",
                total=2,
                passed=1,
                failed=1,
                pass_rate=0.5,
                average_score=70,
                min_score=40,
                max_score=100,
                coverage_rate=1,
                merged_report_json=json.dumps(report, ensure_ascii=False),
                raw_report_json=json.dumps(report, ensure_ascii=False),
            )
            db.add(run)
            db.commit()
            db.refresh(run)
            return run.id

    def test_ensure_summary_is_idempotent_and_claimed_once(self):
        run_id = self._run()
        with self.Session() as db:
            run = db.get(ReviewRun, run_id)
            first = summary_service.ensure_milestone_summary(db, run)
            second = summary_service.ensure_milestone_summary(db, run)
            db.commit()
            self.assertEqual(first.id, second.id)
        claimed_id = summary_service.claim_next_summary(self.Session)
        self.assertEqual(claimed_id, first.id)
        self.assertIsNone(summary_service.claim_next_summary(self.Session))

    def test_ai_receives_only_redacted_structured_facts(self):
        run_id = self._run()
        with self.Session() as db:
            run = db.get(ReviewRun, run_id)
            captured = {}
            response = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="本次提交订单材料，系统架构已通过。接口清单仍未通过，缺少调用方，请补充接口调用方。"))])
            with patch.object(summary_service, "AI_API_KEY", "test-key"), patch.object(
                summary_service, "create_chat_completion", return_value=response
            ) as completion:
                summary, model = summary_service.generate_milestone_summary(run)
            captured["messages"] = completion.call_args.kwargs["messages"]
            prompt = " ".join(message["content"] for message in captured["messages"])
            self.assertIn("接口清单", prompt)
            self.assertIn("u**r@example.com", prompt)
            self.assertNotIn("user@example.com", prompt)
            self.assertNotIn("secret evidence", prompt)
            self.assertNotIn("private.example.com", prompt)
            self.assertNotIn("\"fields\"", prompt)
            self.assertEqual(model, summary_service.AI_MODEL)
            self.assertIn("接口清单", summary)

    def test_incomplete_ai_summary_is_rejected(self):
        run_id = self._run()
        with self.Session() as db:
            run = db.get(ReviewRun, run_id)
            response = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="本轮需要整改。"))])
            with patch.object(summary_service, "AI_API_KEY", "test-key"), patch.object(
                summary_service, "create_chat_completion", return_value=response
            ):
                with self.assertRaises(summary_service.MilestoneSummaryError) as caught:
                    summary_service.generate_milestone_summary(run)
            self.assertEqual(caught.exception.code, "MILESTONE_AI_RESPONSE_INCOMPLETE")

    def test_process_summary_persists_ready_state_without_touching_review(self):
        run_id = self._run()
        with self.Session() as db:
            row = summary_service.ensure_milestone_summary(db, db.get(ReviewRun, run_id))
            summary_id = row.id
            db.commit()
        summary_service.claim_next_summary(self.Session)
        response = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="本次提交订单材料，系统架构已通过。接口清单仍未通过，缺少调用方，请补充接口调用方。"))])
        with patch.object(summary_service, "AI_API_KEY", "test-key"), patch.object(
            summary_service, "create_chat_completion", return_value=response
        ):
            summary_service.process_milestone_summary(self.Session, summary_id)
        with self.Session() as db:
            row = db.get(ReviewMilestoneSummary, summary_id)
            run = db.get(ReviewRun, run_id)
            self.assertEqual(row.status, "ready")
            self.assertEqual(run.status, "failed")
            self.assertIn("接口清单", row.summary_text)

    def test_failed_ai_attempt_is_retried_and_ultimately_marked_failed(self):
        run_id = self._run()
        with self.Session() as db:
            row = summary_service.ensure_milestone_summary(db, db.get(ReviewRun, run_id))
            summary_id = row.id
            db.commit()
        with patch.object(summary_service, "AI_API_KEY", "test-key"), patch.object(
            summary_service, "create_chat_completion", side_effect=RuntimeError("provider detail")
        ):
            for attempt in range(summary_service.MAX_ATTEMPTS):
                self.assertEqual(summary_service.claim_next_summary(self.Session), summary_id)
                summary_service.process_milestone_summary(self.Session, summary_id)
                with self.Session() as db:
                    row = db.get(ReviewMilestoneSummary, summary_id)
                    if attempt + 1 < summary_service.MAX_ATTEMPTS:
                        row.next_attempt_at = summary_service.datetime.utcnow()
                        db.commit()
        with self.Session() as db:
            row = db.get(ReviewMilestoneSummary, summary_id)
            self.assertEqual(row.status, "failed")
            self.assertEqual(row.attempt_count, summary_service.MAX_ATTEMPTS)
            self.assertNotIn("provider detail", row.error_summary)

    def test_backfill_is_idempotent_and_timeline_merges_task_with_run(self):
        run_id = self._run()
        with self.Session() as db:
            run = db.get(ReviewRun, run_id)
            task = ReviewTask(
                task_type="new_full",
                status="succeeded",
                system_id=self.system_id,
                review_run_id=run_id,
                source_file_name="订单材料.zip",
                source_file_path="review-tasks/test.zip",
                source_file_size=123,
            )
            db.add(task)
            db.commit()
            task_id = task.id
        manager = MilestoneSummaryManager(self.Session)
        manager._backfill_batch()
        manager._backfill_batch()
        with self.Session() as db:
            summaries = db.execute(select(ReviewMilestoneSummary)).scalars().all()
            self.assertEqual(len(summaries), 1)
            result = list_milestones(db, system_id=self.system_id)
            self.assertEqual(result["total"], 1)
            self.assertEqual(result["items"][0]["task_id"], task_id)
            self.assertEqual(result["items"][0]["review_run_id"], run_id)
            self.assertEqual(result["items"][0]["review_status"], "failed")
            self.assertEqual(result["current"]["event_id"], f"run:{run_id}")

    def test_failed_task_without_report_appears_without_review_items(self):
        with self.Session() as db:
            task = ReviewTask(
                task_type="new_full",
                status="failed",
                system_id=None,
                source_file_name="新系统材料.zip",
                source_file_path="review-tasks/missing.zip",
                source_file_size=1,
                error_code="REVIEW_SOURCE_FILE_MISSING",
                error_message="审核材料文件不存在。",
            )
            db.add(task)
            db.commit()
            events = list_milestones(db)["items"]
            event = next(item for item in events if item["task_id"] == task.id)
            self.assertIsNone(event["review_status"])
            self.assertEqual(event["failed_items"], [])
            self.assertEqual(event["error"]["code"], "REVIEW_SOURCE_FILE_MISSING")

    def test_api_routes_expose_global_system_and_retry_endpoints(self):
        paths = main_module.app.openapi()["paths"]
        self.assertIn("/api/milestones", paths)
        self.assertIn("/api/systems/{system_id}/milestones", paths)
        self.assertIn("/api/review-runs/{run_id}/milestone-summary/retry", paths)

    def test_existing_database_initialization_adds_summary_table_without_data_loss(self):
        from sqlalchemy import inspect, text
        import db.init_db as init_db_module

        run_id = self._run()
        with self.engine.begin() as connection:
            connection.execute(text("DROP TABLE review_milestone_summaries"))
        with patch.object(init_db_module, "engine", self.engine), patch.object(
            init_db_module, "DATABASE_PATH", Path(self.temp_dir.name) / "milestones.db"
        ):
            init_db_module.init_db()
        self.assertIn("review_milestone_summaries", inspect(self.engine).get_table_names())
        with self.Session() as db:
            self.assertIsNotNone(db.get(ReviewRun, run_id))
            self.assertEqual(len(db.execute(select(ReviewRun)).scalars().all()), 1)

    def test_retry_api_requeues_failed_summary(self):
        run_id = self._run()
        with self.Session() as db:
            run = db.get(ReviewRun, run_id)
            summary = summary_service.ensure_milestone_summary(db, run)
            summary.status = "failed"
            summary.error_code = "MILESTONE_AI_REQUEST_FAILED"
            summary.error_summary = "暂不可用"
            db.commit()

        class Manager:
            ready = True

            def __init__(self):
                self.woken = False

            def wake(self):
                self.woken = True

        manager = Manager()
        request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(milestone_summary_manager=manager)))
        with patch.object(main_module, "SessionLocal", self.Session):
            result = asyncio.run(main_module.retry_review_milestone_summary(run_id, request))
        self.assertEqual(result, {"review_run_id": run_id, "summary_status": "pending"})
        self.assertTrue(manager.woken)
        with self.Session() as db:
            self.assertEqual(db.execute(select(ReviewMilestoneSummary)).scalar_one().status, "pending")

    def test_system_timeline_api_returns_current_and_structured_failures(self):
        run_id = self._run()
        with patch.object(main_module, "SessionLocal", self.Session):
            result = asyncio.run(
                main_module.get_system_milestone_timeline(
                    self.system_id,
                    limit=10,
                    offset=0,
                    processing_status=None,
                    status="failed",
                    summary_status="pending",
                )
            )
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["current"]["review_run_id"], run_id)
        self.assertEqual(result["current"]["failed_items"][0]["item_name"], "接口清单")
        self.assertIsNone(result["current"]["summary_text"])

    def test_application_lifespan_starts_and_stops_milestone_worker(self):
        from fastapi import FastAPI

        root = Path(self.temp_dir.name)
        app = FastAPI()
        disposable = SimpleNamespace(dispose=lambda: None)

        async def run_lifespan():
            with patch.object(main_module, "UPLOAD_DIR", root / "uploads"), patch.object(
                main_module, "OUTPUT_DIR", root / "outputs"
            ), patch.object(main_module, "init_db"), patch.object(
                main_module, "cleanup_stale_review_uploads", return_value=0
            ), patch.object(main_module, "SessionLocal", self.Session), patch.object(
                main_module, "engine", disposable
            ):
                async with main_module.lifespan(app):
                    self.assertTrue(app.state.milestone_summary_manager.ready)

        asyncio.run(run_lifespan())
        self.assertFalse(app.state.milestone_summary_manager.ready)


if __name__ == "__main__":
    unittest.main()
