import json
import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

import workbook_extraction_router as router_module
from db.models import Base, ReviewRun, System, WorkbookExtraction
from db.schema import upgrade_schema
from services import workbook_extraction_service as extraction


class InterfaceOverviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.engine = create_engine(f"sqlite:///{Path(self.temp.name).as_posix()}/test.db")
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(self.engine, expire_on_commit=False)

    def tearDown(self):
        self.engine.dispose()
        self.temp.cleanup()

    def make_run(self, domain="B", asset_status="missing", *, stage=True, rows=None, prepared=False):
        with self.Session() as db:
            system = System(system_key=f"overview-{domain}-{datetime.now().timestamp()}", system_name="接口测试系统", normalized_name="接口测试系统", domain="S" if domain == "S-OS" else domain, review_domain=domain)
            db.add(system)
            db.flush()
            run = ReviewRun(system_id=system.id, run_no=1, domain_run_no=1, review_type="full", domain=system.domain, review_domain=domain, system_name=system.system_name, status="failed", result_message="test", merged_report_json="{}", raw_report_json="{}")
            parsed = {"interfaces": {"status": "ready", "source_file": "接口表.xlsx", "sheets": [{"name": "接口信息", "headers": ["接口名称", "用途", "URL"], "rows": rows if rows is not None else [{"row_number": 2, "values": ["任务下发接口", "下发任务", "https://tasks.example.invalid/submit"]}]}]}, "assets": {"status": asset_status}}
            if asset_status == "ready":
                parsed["assets"].update(sheets=[], summary_input='[{"section":"system","headers":["系统名称"],"rows":[["订单系统"]]}]')
            pending = extraction.prepare_run_extractions(db, run, parsed) if prepared else None
            db.add(run)
            db.flush()
            if stage:
                extraction.stage_run_extractions(db, run, parsed, prepared=pending)
            system.latest_run_id = run.id
            db.commit()
            return system.id, run.id

    def assets(self, db, run_id):
        return db.scalar(select(WorkbookExtraction).where(WorkbookExtraction.review_run_id == run_id, WorkbookExtraction.workbook_type == "assets"))

    def generate(self, content="接口清单登记了任务下发接口，用于下发任务。"):
        identifier = extraction.claim_summary(self.Session)
        self.assertIsNotNone(identifier)
        response = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])
        with patch("pipeline.ai_client.create_chat_completion", return_value=response) as request:
            extraction.process_summary(self.Session, identifier)
        return identifier.row_id, request

    def test_application_domains_queue_interface_only_and_preserve_asset_status(self):
        for domain in ("B", "M", "S"):
            with self.subTest(domain=domain):
                _system, run_id = self.make_run(domain, prepared=True)
                with self.Session() as db:
                    row = self.assets(db, run_id)
                    self.assertEqual(row.status, "missing")
                    self.assertIsNone(row.source_run_id)
                    self.assertEqual(row.summary_source_run_id, run_id)
                    self.assertEqual(row.summary_status, "pending")
                    self.assertIn("任务下发", row.summary_input_json)
                identifier, request = self.generate()
                with self.Session() as db:
                    row = db.get(WorkbookExtraction, identifier)
                    self.assertEqual(row.summary_status, "ready")
                    self.assertIn("当前未提供系统资产表", row.summary_text)
                    self.assertEqual(len(row.summary_text.split("\n\n")), 2)
                    self.assertEqual(row.status, "missing")
                self.assertIn("不从URL", request.call_args.kwargs["messages"][1]["content"])

    def test_failed_and_ambiguous_assets_do_not_claim_not_submitted(self):
        for status in ("failed", "ambiguous"):
            _system, run_id = self.make_run(asset_status=status)
            self.generate()
            with self.Session() as db:
                row = self.assets(db, run_id)
                self.assertIn("系统资产表未能成功解析", row.summary_text)
                self.assertNotIn("当前未提供", row.summary_text)
                self.assertEqual(row.status, status)

    def test_missing_empty_and_example_only_interfaces_do_not_call_ai(self):
        for rows in ([], [{"row_number": 2, "values": [None, "", None]}], [{"row_number": 2, "values": ["获取用户信息接口", "示例", "api.systema.com"]}]):
            _system, run_id = self.make_run(rows=rows)
            with self.Session() as db:
                row = self.assets(db, run_id)
                self.assertEqual(row.summary_status, "unavailable")
                self.assertIn("暂无可用于生成", row.summary_text)
            self.assertIsNone(extraction.claim_summary(self.Session))
        _system, run_id = self.make_run(stage=False)
        with self.Session() as db:
            extraction.stage_run_extractions(db, db.get(ReviewRun, run_id), {})
            db.commit()
            self.assertEqual(self.assets(db, run_id).summary_status, "unavailable")

    def test_existing_asset_summary_path_is_not_replaced(self):
        _system, run_id = self.make_run(asset_status="ready")
        self.generate("系统为订单系统。\n\n系统基本信息来自资产表。")
        with self.Session() as db:
            row = self.assets(db, run_id)
            self.assertEqual(row.status, "ready")
            self.assertNotIn("summary_context", row.summary_input_json)
            self.assertNotIn("未提供", row.summary_text)

    def test_history_backfill_is_idempotent_and_preserves_completed_summaries(self):
        _system, first = self.make_run()
        _system, second = self.make_run()
        with self.Session() as db:
            row = self.assets(db, first)
            row.summary_status = row.summary_input_json = row.summary_input_hash = None
            row.summary_text = None
            keep = self.assets(db, second)
            keep.summary_status, keep.summary_text = "ready", "已保存概述"
            db.commit()
        extraction.backfill_interface_summaries(self.Session)
        with self.Session() as db:
            row = self.assets(db, first)
            self.assertEqual(row.summary_status, "pending")
            self.assertEqual(self.assets(db, second).summary_text, "已保存概述")
        self.assertEqual(extraction.backfill_interface_summaries(self.Session), 0)
        self.generate()

    def test_history_without_asset_snapshot_and_pagination(self):
        ids = []
        for _index in range(3):
            _system, run_id = self.make_run()
            ids.append(run_id)
            with self.Session() as db:
                db.delete(self.assets(db, run_id))
                db.commit()
        cursor = 0
        for _index in range(3):
            cursor = extraction.backfill_interface_summaries(self.Session, cursor, limit=1)
            self.assertGreater(cursor, 0)
        with self.Session() as db:
            for run_id in ids:
                self.assertEqual(self.assets(db, run_id).summary_status, "pending")

    def test_inherited_quarantined_interface_never_enters_new_summary_or_backfill(self):
        system_id, old_id = self.make_run()
        with self.Session() as db:
            old = db.get(ReviewRun, old_id)
            old.ai_quarantined = True
            new = ReviewRun(system_id=system_id, domain=old.domain, run_no=2, review_type="full",
                            status="failed", system_name=old.system_name, result_message="failed",
                            merged_report_json="{}", raw_report_json="{}")
            db.add(new)
            db.flush()
            extraction.stage_inherited_extractions(db, old_id, new)
            db.commit()
            new_id = new.id
            for _ in range(2):
                assets = self.assets(db, new_id)
                self.assertEqual(assets.summary_error_code, "SUMMARY_SOURCE_QUARANTINED")
                self.assertEqual(assets.summary_status, "unavailable")
                self.assertIsNone(assets.summary_input_json)
                self.assertIsNone(extraction.claim_summary(self.Session))
                db.expire_all()
                extraction.backfill_interface_summaries(self.Session)

    def test_interface_retry_and_existing_summary_endpoint(self):
        system_id, run_id = self.make_run()
        identifier, _request = self.generate()
        with self.Session() as db:
            retried = extraction.enqueue_summary_retry(db, system_id, run_id)
            self.assertEqual(retried.summary_status, "pending")
            self.assertEqual(retried.id, identifier)
        app = FastAPI()
        app.include_router(router_module.router, prefix="/api")
        with patch.object(router_module, "SessionLocal", self.Session), TestClient(app) as client:
            result = client.get(f"/api/systems/{system_id}/extractions?run_id={run_id}")
            self.assertEqual(result.status_code, 200)
            workbook = result.json()["workbooks"]["assets"]
            self.assertEqual(workbook["status"], "missing")
            self.assertEqual(workbook["sheets"], [])
            self.assertEqual(workbook["summary"]["status"], "pending")

    def test_truncated_interface_input_and_privacy_redaction(self):
        _system, run_id = self.make_run(rows=[{"row_number": number + 2, "values": ["任务接口", "user@example.invalid", "/tasks/" + str(number)]} for number in range(150)])
        with self.Session() as db:
            row = self.assets(db, run_id)
            self.assertTrue(row.summary_input_truncated)
            sections = json.loads(row.summary_input_json)
            self.assertEqual(len(sections[1]["rows"]), 100)
            safe = extraction._redacted_summary_input(row.summary_input_json)
            self.assertNotIn("user@example.invalid", safe)

    def test_ai_failure_and_heading_only_do_not_publish_success(self):
        for content in ("系统资产概述", "系统资产概述\n未知内容", '[{"接口":"任务下发"}]', "1. 任务下发\n2. 状态查询", "一、任务下发"):
            _system, run_id = self.make_run()
            identifier, _request = self.generate(content)
            with self.Session() as db:
                row = db.get(WorkbookExtraction, identifier)
                self.assertNotEqual(row.summary_status, "ready")
                row.summary_status = "failed"
                db.commit()

    def test_actual_ai_messages_never_include_credentials_with_privacy_on_or_off(self):
        for privacy in (False, True):
            _system, run_id = self.make_run(stage=False)
            secrets = ["raw-bearer-123", "raw-query-123", "raw-json-123", "raw-column-123", "raw-cookie-123", "raw-nested-key-123", "raw-url-key-123", "raw-encoded-123", "raw-inline-cookie-123", "raw-set-cookie-123"]
            sheet = {"name": "接口信息", "headers": ["接口名称", "输入参数", "URL", "输出参数", "Authorization", "Cookie"],
                     "rows": [{"row_number": 2, "values": ["任务下发", "Authorization: Bearer " + secrets[0] + "\nCookie: SESSIONID=" + secrets[8] + "\nSet-Cookie: SESSIONID=" + secrets[9],
                                "https://tasks.example.invalid/run?token=" + secrets[1] + "&api_key=" + secrets[6] + "&access%5Ftoken=" + secrets[7], json.dumps({"password": secrets[2], "task_id": "123", "nested": {"api_key": secrets[5]}}), secrets[3], secrets[4]]}]}
            with self.Session() as db:
                extraction.stage_run_extractions(db, db.get(ReviewRun, run_id), {"interfaces": {"status": "ready", "sheets": [sheet]}})
                db.commit()
            with patch.dict("os.environ", {"MATERIAL_PRIVACY_REDACTION_ENABLED": str(privacy)}):
                _identifier, request = self.generate()
            outbound = json.dumps(request.call_args.kwargs["messages"], ensure_ascii=False)
            for secret in secrets:
                self.assertNotIn(secret, outbound)
            self.assertIn("任务下发", outbound)
            self.assertIn("task_id", outbound)

    def test_os_domain_unchanged(self):
        _system, run_id = self.make_run("S-OS")
        with self.Session() as db:
            self.assertIsNone(self.assets(db, run_id))
        self.assertEqual(extraction.backfill_interface_summaries(self.Session), 0)

    def test_stale_or_orphaned_interface_does_not_become_current_summary(self):
        for status in ("stale", "inherited"):
            _system, run_id = self.make_run()
            with self.Session() as db:
                assets = self.assets(db, run_id)
                assets.summary_input_json = assets.summary_text = assets.summary_status = None
                interface = db.scalar(select(WorkbookExtraction).where(WorkbookExtraction.review_run_id == run_id, WorkbookExtraction.workbook_type == "interfaces"))
                interface.status, interface.source_run_id = status, None
                self.assertFalse(extraction._prepare_interface_summary(db, assets, interface, db.get(ReviewRun, run_id)))
                db.commit()
                self.assertEqual(assets.summary_status, "unavailable")

    def test_inherited_interface_is_explicitly_identified_and_summary_is_round_specific(self):
        _system, run_id = self.make_run()
        with self.Session() as db:
            assets = self.assets(db, run_id)
            assets.summary_input_json = assets.summary_text = assets.summary_status = None
            interface = db.scalar(select(WorkbookExtraction).where(WorkbookExtraction.review_run_id == run_id, WorkbookExtraction.workbook_type == "interfaces"))
            interface.status = "inherited"
            self.assertTrue(extraction._prepare_interface_summary(db, assets, interface, db.get(ReviewRun, run_id)))
            self.assertFalse(assets.summary_inherited)
            self.assertEqual(assets.summary_source_run_id, run_id)
            self.assertEqual(json.loads(assets.summary_input_json)[1]["source_status"], "inherited")
            db.commit()


@unittest.skipUnless(os.environ.get("POSTGRES_TEST_ADMIN_URL"), "POSTGRES_TEST_ADMIN_URL 未配置")
class PostgreSQLInterfaceOverviewTests(InterfaceOverviewTests):
    def setUp(self):
        self.database = "review_test_interface_overview_" + uuid4().hex
        self.admin = create_engine(os.environ["POSTGRES_TEST_ADMIN_URL"], isolation_level="AUTOCOMMIT", hide_parameters=True)
        with self.admin.connect() as connection:
            connection.exec_driver_sql(f'CREATE DATABASE "{self.database}"')
        self.engine = create_engine(self.admin.url.set(database=self.database), hide_parameters=True)
        try:
            upgrade_schema(self.engine)
        except Exception:
            self.tearDown()
            raise
        self.Session = sessionmaker(self.engine, expire_on_commit=False)

    def tearDown(self):
        self.engine.dispose()
        with self.admin.connect() as connection:
            connection.exec_driver_sql(f'DROP DATABASE "{self.database}"')
        self.admin.dispose()


if __name__ == "__main__":
    unittest.main()
