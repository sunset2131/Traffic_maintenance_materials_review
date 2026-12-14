import json
import asyncio
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from datetime import datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from db.models import Base, ReviewMilestoneSummary, ReviewRun, ReviewTask, System
from services import milestone_summary_service as summary_service
from services.milestone_summary_manager import MilestoneSummaryManager
from services.milestone_timeline_service import list_milestones
import main as main_module


VALID_SUMMARY = "当前材料：本次提交订单材料。\n\n已通过项：系统架构材料完整，已通过。\n\n未通过项：接口清单未通过，缺少调用方。\n\n整改要求：请补充接口清单的调用方。"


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

    def test_restricted_start_and_old_run_quarantine_survive_activation(self):
        from services.summary_lease import recover_abandoned
        from services.milestone_summary_manager import discard_pending_notifications
        saved = self._run()
        absent = self._run()
        with self.Session() as db:
            run = db.get(ReviewRun, saved)
            old = summary_service.ensure_milestone_summary(db, run, notification_requested=True)
            old.status = "generating"
            old.summary_text = "historical"
            old.lease_expires_at = datetime.utcnow() - timedelta(minutes=5)
            run.ai_quarantined = True
            db.get(ReviewRun, absent).ai_quarantined = True
            db.commit()

        async def restricted_boot():
            from fastapi import FastAPI
            with patch.dict("os.environ", REVIEW_ACTIVATION_MODE="restricted"), patch.object(
                    main_module, "init_db"), patch.object(main_module, "SettingsRuntime") as settings, patch.object(
                    main_module,"recover_interrupted_tasks") as tasks, patch.object(
                    main_module,"recover_interrupted_uploads") as uploads, patch.object(
                    main_module,"SessionLocal",self.Session), patch("services.process_control.DATABASE_URL","test"):
                async with main_module.lifespan(FastAPI()):
                    self.assertTrue(main_module.restricted())
                    settings.assert_not_called()
                    tasks.assert_not_called()
                    uploads.assert_not_called()

        asyncio.run(restricted_boot())
        manager = MilestoneSummaryManager(self.Session)
        for _ in range(2):
            recover_abandoned(self.Session)
            manager._recover_expired_claims()
            manager._upgrade_legacy_batch()
            manager._backfill_batch()
            with self.Session() as db:
                discard_pending_notifications(db)
                db.commit()
                self.assertIsNone(summary_service.retry_milestone_summary(db, saved))
                only = db.scalars(select(ReviewMilestoneSummary)).one()
                self.assertEqual((only.status,only.summary_text,only.notification_dispatched),
                                 ("generating","historical",False))
            self.assertIsNone(summary_service.claim_next_summary(self.Session))
        fresh = self._run()
        manager._backfill_batch()
        claim = summary_service.claim_next_summary(self.Session)
        with self.Session() as db:
            self.assertEqual(db.get(ReviewMilestoneSummary,claim.row_id).review_run_id, fresh)
        recover_abandoned(self.Session)
        self.assertIsNone(summary_service.claim_next_summary(self.Session))
        with patch.object(summary_service, "generate_milestone_summary") as request:
            summary_service.process_milestone_summary(self.Session, claim)
            request.assert_not_called()

    def test_ensure_summary_is_idempotent_and_claimed_once(self):
        run_id = self._run()
        with self.Session() as db:
            run = db.get(ReviewRun, run_id)
            first = summary_service.ensure_milestone_summary(db, run)
            second = summary_service.ensure_milestone_summary(db, run)
            db.commit()
            self.assertEqual(first.id, second.id)
        claimed_id = summary_service.claim_next_summary(self.Session)
        self.assertEqual(claimed_id.row_id, first.id)
        self.assertIsNone(summary_service.claim_next_summary(self.Session))

    def test_ai_receives_only_redacted_structured_facts(self):
        run_id = self._run()
        with self.Session() as db:
            run = db.get(ReviewRun, run_id)
            captured = {}
            response = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=VALID_SUMMARY))])
            with patch.object(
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
            self.assertEqual(model, "aios")
            self.assertIn("接口清单", summary)

    def test_incomplete_ai_summary_is_rejected(self):
        run_id = self._run()
        with self.Session() as db:
            run = db.get(ReviewRun, run_id)
            response = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=VALID_SUMMARY.replace("接口清单", "某检查项")))])
            with patch.object(
                summary_service, "create_chat_completion", return_value=response
            ):
                with self.assertRaises(summary_service.MilestoneSummaryError) as caught:
                    summary_service.generate_milestone_summary(run)
            self.assertEqual(caught.exception.code, "MILESTONE_AI_RESPONSE_INCOMPLETE")

    def test_summary_prompt_uses_plain_workplace_language_without_relaxing_facts(self):
        natural_summary = (
            "当前材料：这次交的是订单材料.zip，完整审核已经跑完。\n\n"
            "已通过项：系统架构材料齐全，这项通过了。\n\n"
            "未通过项：接口清单还没通过，调用方没写清楚。\n\n"
            "整改要求：接口清单把调用方补上后再提交。"
        )
        run_id = self._run()
        response = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=natural_summary))])
        with self.Session() as db, patch.object(
            summary_service, "create_chat_completion", return_value=response
        ) as completion:
            summary, _ = summary_service.generate_milestone_summary(db.get(ReviewRun, run_id))
        prompt = " ".join(message["content"] for message in completion.call_args.kwargs["messages"])
        self.assertIn("自然、平实的工作口语", prompt)
        self.assertIn("不要刻意倒装、制造语病", prompt)
        self.assertIn("每个目录独占一行", prompt)
        self.assertIn("相邻编号项之间均使用一个换行符，不插入空行", prompt)
        self.assertIn("已通过项：\n1. 统一服务台：……\n2. 监控服务：……", prompt)
        self.assertIn("每个 failed_items 检查项名称必须同时出现在未通过项和整改要求段落中", prompt)
        self.assertEqual(summary, natural_summary)

    def test_numbered_check_items_are_accepted_inside_four_sections(self):
        summary = (
            "当前材料：提交订单材料.zip，完整审核。\n\n"
            "已通过项：\n1. 统一服务台：系统架构材料齐全。\n2. 监控服务：监控内容齐全。\n\n"
            "未通过项：\n1. 统一服务台：接口清单缺少调用方。\n\n"
            "整改要求：\n1. 统一服务台：接口清单补充调用方后再提交。"
        )
        run_id = self._run()
        response = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=summary))])
        with self.Session() as db, patch.object(
            summary_service, "create_chat_completion", return_value=response
        ):
            generated, _ = summary_service.generate_milestone_summary(db.get(ReviewRun, run_id))
        self.assertEqual(generated, summary)

    def test_warning_name_omission_does_not_fail_summary_generation(self):
        run_id = self._run(
            status="passed",
            report={
                "system_name": "订单系统",
                "domain": "BM",
                "check_results": [{
                    "item_name": "资产配置管理",
                    "pass": True,
                    "review_status": "warning",
                    "reason": "缺少普通字段资产ID",
                    "optional_missing_fields": ["资产ID"],
                    "suggestions": ["补充资产ID"],
                }],
                "summary": {"total": 1, "passed": 1, "failed": 0},
            },
        )
        summary_without_warning_name = (
            "当前材料：已提交订单系统材料。\n\n"
            "已通过项：本轮检查通过，存在普通字段预警。\n\n"
            "未通过项：无。\n\n"
            "整改要求：无强制整改项。"
        )
        with self.Session() as db, patch.object(
            summary_service,
            "create_chat_completion",
            return_value=SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=summary_without_warning_name))]),
        ):
            summary, _ = summary_service.generate_milestone_summary(db.get(ReviewRun, run_id))
        self.assertIn("未通过项：无", summary)

    def test_process_summary_persists_ready_state_without_touching_review(self):
        run_id = self._run()
        with self.Session() as db:
            row = summary_service.ensure_milestone_summary(db, db.get(ReviewRun, run_id))
            summary_id = row.id
            db.commit()
        claim = summary_service.claim_next_summary(self.Session)
        response = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=VALID_SUMMARY))])
        with patch.object(
            summary_service, "create_chat_completion", return_value=response
        ):
            summary_service.process_milestone_summary(self.Session, claim)
        with self.Session() as db:
            row = db.get(ReviewMilestoneSummary, summary_id)
            run = db.get(ReviewRun, run_id)
            self.assertEqual(row.status, "ready")
            self.assertEqual(run.status, "failed")
            self.assertIn("接口清单", row.summary_text)

    def test_failed_ai_attempt_needs_explicit_retry(self):
        run_id = self._run()
        with self.Session() as db:
            row = summary_service.ensure_milestone_summary(db, db.get(ReviewRun, run_id))
            summary_id = row.id
            db.commit()
        with patch.object(
            summary_service, "create_chat_completion", side_effect=RuntimeError("provider detail")
        ):
            claim = summary_service.claim_next_summary(self.Session)
            summary_service.process_milestone_summary(self.Session, claim)
            self.assertIsNone(summary_service.claim_next_summary(self.Session))
        with self.Session() as db:
            row = db.get(ReviewMilestoneSummary, summary_id)
            self.assertEqual(row.status, "failed")
            self.assertEqual(row.attempt_count, 1)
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

    def test_feed_cursor_keeps_tied_events_and_searches_failure_names(self):
        from services.authentication import Session

        first, second = self._run(), self._run()
        with self.Session.begin() as db:
            for run_id in (first, second):
                db.get(ReviewRun, run_id).created_at = datetime(2026, 1, 1)
        client = TestClient(main_module.app, base_url="https://test", cookies={"goc_review_session": "fixture"})
        with patch.object(main_module, "SessionLocal", self.Session), patch("auth_router.auth.read_session", return_value=Session("fixture", "101", "alice", "Alice")):
            params = {"view": "feed", "limit": 1, "q": "接口清单"}
            initial = client.get("/api/milestones", params=params).json()
            self.assertEqual(initial["total"], 2)
            self.assertTrue(initial["has_more"])
            self.assertEqual(initial["items"][0]["review_run_id"], second)
            self.assertTrue(initial["items"][0]["has_details"])
            self.assertFalse(initial["items"][0].get("failed_items"))
            self.assertEqual(initial["stats"]["total"], 2)
            cursor = initial["next_cursor"]
            page = client.get("/api/milestones", params={**params, "cursor": cursor}).json()
            self.assertEqual(page["items"][0]["review_run_id"], first)
            self.assertFalse(page["has_more"])
            self.assertEqual(client.get("/api/milestones", params={**params, "cursor": cursor, "q": "different"}).status_code, 400)
            detail = client.get(f"/api/milestones/events/run:{first}").json()
            self.assertEqual(detail["failed_items"][0]["item_name"], "接口清单")
            compact = client.get(f"/api/review-runs/{first}", params={"view": "compact"}).json()
            self.assertIn("report", compact)
            self.assertNotIn("items", compact)
            self.assertIn("items", client.get(f"/api/review-runs/{first}").json())
            with self.Session.begin() as db:
                db.get(ReviewRun, first).created_at = datetime(2026, 1, 1, microsecond=500_000)
            results = client.get("/api/milestones", params={"view": "feed", "limit": 2}).json()["items"]
            self.assertEqual([item["review_run_id"] for item in results], [first, second])

    def test_feed_updates_replace_finished_task_with_run(self):
        from services.authentication import Session

        with self.Session.begin() as db:
            task = ReviewTask(task_type="new_full", status="running", source_file_name="test.zip",
                              source_file_path="review-tasks/test.zip", source_file_size=123)
            db.add(task)
            db.flush()
            task_id = task.id
        run_id = self._run()
        with self.Session.begin() as db:
            task = db.get(ReviewTask, task_id)
            task.review_run_id = run_id
            task.system_id = self.system_id
            task.status = "succeeded"
        client = TestClient(main_module.app, base_url="https://test", cookies={"goc_review_session": "fixture"})
        with patch.object(main_module, "SessionLocal", self.Session), patch("auth_router.auth.read_session", return_value=Session("fixture", "101", "alice", "Alice")):
            response = client.get("/api/milestones", params=[("view", "feed"), ("event_id", f"task:{task_id}"), ("event_id", "run:99999")])
            self.assertEqual(response.status_code, 200, response.text)
            body = response.json()
            self.assertEqual({event["event_id"] for event in body["items"]}, {f"run:{run_id}"})
            self.assertEqual(set(body["removed_event_ids"]), {f"task:{task_id}", "run:99999"})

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
                    review_domain=None,
                )
            )
        result = json.loads(result.body)
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["current"]["review_run_id"], run_id)
        self.assertEqual(result["current"]["failed_items"][0]["item_name"], "接口清单")
        self.assertIsNone(result["current"]["summary_text"])

    def test_timeline_returns_warning_array_even_when_no_report_available(self):
        self._run(report={"check_results": [{"item_name": "资产配置管理", "pass": True, "review_status": "warning", "optional_missing_fields": ["环境"]}]})
        with self.Session() as db:
            result = list_milestones(db, system_id=self.system_id)
            self.assertEqual(result["items"][0]["warning_items"][0]["item_name"], "资产配置管理")
            self.assertEqual(result["current"]["warning_items"][0]["optional_missing_fields"], ["环境"])

    def test_milestone_facts_categorize_failed_items_without_needs_review(self):
        run_id = self._run(
            report={
                "system_name": "订单系统",
                "domain": "BM",
                "check_results": [{
                    "item_name": "安全检查",
                    "pass": False,
                    "review_status": "failed",
                    "reason": "AI 服务暂不可用",
                    "missing_fields": [],
                    "critical_missing_fields": [],
                    "optional_missing_fields": ["检查报告"],
                    "suggestions": [],
                }],
            },
        )
        with self.Session() as db:
            facts = summary_service.build_milestone_facts(db.get(ReviewRun, run_id))
        self.assertEqual(len(facts["failed_items"]), 1)
        self.assertEqual(facts["failed_items"][0]["item_name"], "安全检查")
        self.assertNotIn("needs_review_items", facts)

    def test_application_lifespan_starts_and_stops_milestone_worker(self):
        from fastapi import FastAPI

        root = Path(self.temp_dir.name)
        app = FastAPI()
        disposable = SimpleNamespace(dispose=lambda: None, dialect=self.engine.dialect)

        async def run_lifespan():
            with patch.object(main_module, "UPLOAD_DIR", root / "uploads"), patch.object(
                main_module, "OUTPUT_DIR", root / "outputs"
            ), patch.object(main_module, "init_db"), patch.object(
                main_module, "cleanup_stale_review_uploads", return_value=0
            ), patch.object(main_module, "SessionLocal", self.Session), patch.object(
                main_module, "engine", disposable
            ), patch.object(
                main_module, "SettingsRuntime", return_value=SimpleNamespace(live=dict, refresh=lambda: None)
            ), patch("services.process_control.DATABASE_URL", str(root / "isolated.db")):
                async with main_module.lifespan(app):
                    self.assertTrue(app.state.milestone_summary_manager.ready)

        asyncio.run(run_lifespan())
        self.assertFalse(app.state.milestone_summary_manager.ready)

    def test_terminal_summary_dispatches_one_notification_for_requested_runs_only(self):
        requested_run_id = self._run()
        historical_run_id = self._run()
        with self.Session() as db:
            requested = summary_service.ensure_milestone_summary(
                db, db.get(ReviewRun, requested_run_id), notification_requested=True
            )
            requested.status = "ready"
            requested.summary_text = VALID_SUMMARY
            historical = summary_service.ensure_milestone_summary(db, db.get(ReviewRun, historical_run_id))
            historical.status = "failed"
            db.commit()
            requested_summary_id = requested.id
            historical_summary_id = historical.id

        scheduler = unittest.mock.Mock()
        manager = MilestoneSummaryManager(self.Session)
        with patch("services.milestone_summary_manager.send_review_run_notification") as send_notification:
            send_notification.side_effect = lambda db, run_id: scheduler(run_id)
            with patch("services.milestone_summary_manager.NOTIFICATION_ENABLED", True):
                manager._dispatch_terminal_notification(requested_summary_id)
                manager._dispatch_pending_notifications()
                manager._dispatch_terminal_notification(historical_summary_id)

        scheduler.assert_called_once_with(requested_run_id)
        with self.Session() as db:
            self.assertTrue(db.get(ReviewMilestoneSummary, requested_summary_id).notification_dispatched)
            self.assertFalse(db.get(ReviewMilestoneSummary, historical_summary_id).notification_dispatched)

    def test_busy_domain_notification_remains_pending_until_retried(self):
        run_id = self._run()
        with self.Session() as db:
            row = summary_service.ensure_milestone_summary(db, db.get(ReviewRun, run_id), notification_requested=True)
            row.status = "ready"
            db.commit()
            summary_id = row.id
        manager = MilestoneSummaryManager(self.Session)
        with patch("services.milestone_summary_manager.NOTIFICATION_ENABLED", True), patch(
            "services.milestone_summary_manager.send_review_run_notification",
            side_effect=[{"status": "skipped", "reason": "domain_busy"}, {"status": "sent"}],
        ) as sender:
            manager._dispatch_terminal_notification(summary_id)
            with self.Session() as db:
                self.assertFalse(db.get(ReviewMilestoneSummary, summary_id).notification_dispatched)
            manager._dispatch_pending_notifications()
            self.assertEqual(sender.call_count, 2)
        with self.Session() as db:
            self.assertTrue(db.get(ReviewMilestoneSummary, summary_id).notification_dispatched)

    def test_repeating_summary_does_not_repeat_notification(self):
        run_id = self._run()
        with self.Session() as db:
            row = summary_service.ensure_milestone_summary(db, db.get(ReviewRun, run_id), notification_requested=True)
            row.status = "failed"
            row.notification_dispatched = True
            db.commit()
            row = summary_service.retry_milestone_summary(db, run_id)
            self.assertTrue(row.notification_dispatched)
            self.assertEqual(row.status, "pending")

    def test_four_paragraph_format_and_failed_item_coverage_are_enforced(self):
        run_id = self._run()
        invalid = [
            "本次提交材料，接口清单未通过。",
            VALID_SUMMARY.replace("当前材料：本次提交订单材料。", "当前材料："),
            VALID_SUMMARY.replace("已通过项：", "当前材料："),
            VALID_SUMMARY.replace("\n\n", "\n"),
            VALID_SUMMARY + "\n\n其他：说明。",
            VALID_SUMMARY.replace("系统架构材料完整", "\n- 系统架构材料完整"),
            VALID_SUMMARY.replace("整改要求：请补充接口清单的调用方。", "整改要求：请补充调用方。"),
            VALID_SUMMARY.replace("未通过项：接口清单", "未通过项：某项"),
        ]
        with self.Session() as db:
            run = db.get(ReviewRun, run_id)
            for content in invalid:
                response = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])
                with self.subTest(content=content), patch.object(
                    summary_service, "create_chat_completion", return_value=response
                ):
                    with self.assertRaises(summary_service.MilestoneSummaryError):
                        summary_service.generate_milestone_summary(run)

    def test_legacy_upgrade_replaces_old_text_and_does_not_reset_failed_v2_on_restart(self):
        run_id = self._run(review_type="recheck")
        generated_at = datetime(2026, 10, 1)
        with self.Session() as db:
            row = summary_service.ensure_milestone_summary(db, db.get(ReviewRun, run_id))
            row.prompt_version = "milestone-progress-v1"
            row.requested_prompt_version = None
            row.status = "ready"
            row.summary_text = "旧版进度正文"
            row.model_name = "old-model"
            row.generated_at = generated_at
            db.commit()
            summary_id = row.id
        manager = MilestoneSummaryManager(self.Session)
        manager._upgrade_legacy_batch()
        manager._upgrade_legacy_batch()
        with self.Session() as db:
            row = db.get(ReviewMilestoneSummary, summary_id)
            self.assertEqual(row.status, "pending")
            self.assertEqual(row.requested_prompt_version, summary_service.PROMPT_VERSION)
            self.assertIsNone(row.summary_text)
            self.assertIsNone(row.model_name)
            self.assertIsNone(row.generated_at)
            self.assertEqual(row.prompt_version, "milestone-progress-v1")
            self.assertIsNone(list_milestones(db)["items"][0]["summary_text"])
        claim = summary_service.claim_next_summary(self.Session)
        with patch.object(summary_service, "create_chat_completion", side_effect=RuntimeError()):
            summary_service.process_milestone_summary(self.Session, claim)
        MilestoneSummaryManager(self.Session)._upgrade_legacy_batch()
        with self.Session() as db:
            row = db.get(ReviewMilestoneSummary, summary_id)
            self.assertEqual(row.status, "failed")
            self.assertEqual(row.attempt_count, 1)
            self.assertIsNone(list_milestones(db)["items"][0]["summary_text"])
            summary_service.retry_milestone_summary(db, run_id)
            self.assertEqual(row.status, "pending")
            self.assertIsNone(row.summary_text)
        claim = summary_service.claim_next_summary(self.Session)
        with patch.object(summary_service, "generate_milestone_summary", return_value=(VALID_SUMMARY, "new-model")):
            summary_service.process_milestone_summary(self.Session, claim)
        with self.Session() as db:
            row = db.get(ReviewMilestoneSummary, summary_id)
            self.assertEqual(row.status, "ready")
            self.assertEqual(row.summary_text, VALID_SUMMARY)
            self.assertEqual(row.prompt_version, summary_service.PROMPT_VERSION)

    def test_legacy_upgrade_is_batched_and_skips_active_claims(self):
        summary_ids = []
        for index in range(4):
            run_id = self._run()
            with self.Session() as db:
                row = summary_service.ensure_milestone_summary(db, db.get(ReviewRun, run_id))
                row.prompt_version = None
                row.requested_prompt_version = None
                row.status = "ready"
                if index == 0:
                    row.status = "generating"
                    row.lease_expires_at = datetime.utcnow() + timedelta(minutes=5)
                db.commit()
                summary_ids.append(row.id)
        manager = MilestoneSummaryManager(self.Session)
        manager._upgrade_legacy_batch(limit=2)
        with self.Session() as db:
            versions = [db.get(ReviewMilestoneSummary, summary_id).requested_prompt_version for summary_id in summary_ids]
            self.assertEqual(versions, [None, summary_service.PROMPT_VERSION, summary_service.PROMPT_VERSION, None])
            row = db.get(ReviewMilestoneSummary, summary_ids[0])
            row.lease_expires_at = datetime.utcnow() - timedelta(seconds=1)
            db.commit()
        manager._upgrade_legacy_batch()
        with self.Session() as db:
            self.assertTrue(all(db.get(ReviewMilestoneSummary, summary_id).requested_prompt_version == summary_service.PROMPT_VERSION
                                for summary_id in summary_ids[1:]))
            self.assertEqual(db.get(ReviewMilestoneSummary, summary_ids[0]).status, "generating")
        manager._recover_expired_claims()
        manager._upgrade_legacy_batch()
        with self.Session() as db:
            self.assertEqual(db.get(ReviewMilestoneSummary, summary_ids[0]).status, "failed")

    def test_stale_success_and_failure_do_not_overwrite_reclaimed_work(self):
        for raises_error in (False, True):
            with self.subTest(raises_error=raises_error):
                run_id = self._run()
                with self.Session() as db:
                    row = summary_service.ensure_milestone_summary(db, db.get(ReviewRun, run_id))
                    db.commit()
                    summary_id = row.id
                claim = summary_service.claim_next_summary(self.Session)
                self.assertEqual(claim.row_id, summary_id)

                def reclaim(run):
                    with self.Session() as db:
                        row = db.get(ReviewMilestoneSummary, summary_id)
                        row.lease_expires_at = datetime.utcnow() - timedelta(seconds=1)
                        db.commit()
                    self.assertIsNone(summary_service.claim_next_summary(self.Session))
                    MilestoneSummaryManager(self.Session)._recover_expired_claims()
                    with self.Session() as db:
                        summary_service.retry_milestone_summary(db, run_id)
                    fresh = summary_service.claim_next_summary(self.Session)
                    self.assertNotEqual(fresh.token, claim.token)
                    with self.Session() as db:
                        row = db.get(ReviewMilestoneSummary, summary_id)
                        row.summary_text = "保留的旧说明"
                        db.commit()
                    if raises_error:
                        raise summary_service.MilestoneSummaryError("MILESTONE_AI_REQUEST_FAILED", "旧请求失败")
                    return VALID_SUMMARY, "old-worker"

                with patch.object(summary_service, "generate_milestone_summary", side_effect=reclaim):
                    summary_service.process_milestone_summary(self.Session, claim)
                with self.Session() as db:
                    row = db.get(ReviewMilestoneSummary, summary_id)
                    self.assertEqual(row.status, "generating")
                    self.assertEqual(row.attempt_count, 1)
                    self.assertEqual(row.summary_text, "保留的旧说明")
                    self.assertIsNone(row.error_code)
                    row.status = "ready"
                    db.commit()

    def test_target_version_or_source_change_prevents_old_completion(self):
        for change in ("version", "source", "expiry"):
            with self.subTest(change=change):
                run_id = self._run()
                with self.Session() as db:
                    row = summary_service.ensure_milestone_summary(db, db.get(ReviewRun, run_id))
                    db.commit()
                    summary_id = row.id
                claim = summary_service.claim_next_summary(self.Session)

                def change_during_generation(run):
                    with self.Session() as db:
                        row = db.get(ReviewMilestoneSummary, summary_id)
                        if change == "version":
                            row.requested_prompt_version = "future-version"
                        elif change == "source":
                            db.get(ReviewRun, run_id).merged_report_json = "{}"
                        else:
                            row.lease_expires_at = datetime.utcnow() - timedelta(seconds=1)
                        db.commit()
                    return VALID_SUMMARY, "old-worker"

                with patch.object(summary_service, "generate_milestone_summary", side_effect=change_during_generation):
                    summary_service.process_milestone_summary(self.Session, claim)
                with self.Session() as db:
                    row = db.get(ReviewMilestoneSummary, summary_id)
                    self.assertIsNone(row.summary_text)
                    if change == "source":
                        self.assertEqual(row.error_code, "MILESTONE_SOURCE_CHANGED")
                    row.status = "ready"
                    db.commit()

    def test_existing_summary_column_migration_preserves_legacy_data_until_regeneration(self):
        from sqlalchemy import inspect
        import db.init_db as init_db_module

        run_id = self._run()
        with self.Session() as db:
            row = summary_service.ensure_milestone_summary(db, db.get(ReviewRun, run_id))
            row.prompt_version = "milestone-progress-v1"
            row.summary_text = "历史正文"
            db.commit()
        with self.engine.begin() as connection:
            connection.exec_driver_sql("ALTER TABLE review_milestone_summaries DROP COLUMN requested_prompt_version")
        with patch.object(init_db_module, "engine", self.engine), patch.object(
            init_db_module, "DATABASE_PATH", Path(self.temp_dir.name) / "milestones.db"
        ):
            init_db_module.init_db()
            init_db_module.init_db()
        self.assertIn("requested_prompt_version", {column["name"] for column in inspect(self.engine).get_columns("review_milestone_summaries")})
        with self.Session() as db:
            row = db.scalars(select(ReviewMilestoneSummary)).one()
            self.assertEqual(row.summary_text, "历史正文")
            self.assertIsNone(row.requested_prompt_version)
        MilestoneSummaryManager(self.Session)._upgrade_legacy_batch()
        with self.Session() as db:
            self.assertEqual(db.scalars(select(ReviewMilestoneSummary)).one().summary_text, "历史正文")


if __name__ == "__main__":
    unittest.main()
