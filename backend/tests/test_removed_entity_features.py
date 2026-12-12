import copy
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import main
from db.models import Base, ReviewRun
from pipeline.report_builder import build_report
from services import review_store
from services.recheck_service import merge_recheck_report


def _report(passed=False):
    return build_report(
        {"system_name": "测试系统", "domain": "BM"},
        [{
            "item_name": "资产配置管理",
            "pass": passed,
            "score": 90 if passed else 60,
            "reason": "材料齐全" if passed else "需要补充材料",
            "missing_fields": [] if passed else ["账号权限"],
            "fields": {"主机信息": {"found": True, "value": "app01", "evidence": "主机名：app01"}},
        }],
        {"业务资产清单": True},
    )


class RemovedEntityFeaturesTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(self.engine, expire_on_commit=False)
        self.addCleanup(self.engine.dispose)

    def _legacy_run(self):
        with self.Session() as db:
            result = review_store.save_full_review(db, _report())
            run = db.get(ReviewRun, result["run"]["id"])
            legacy = json.loads(run.merged_report_json)
            legacy["extracted_information"] = {"hosts": [{"hostnames": ["legacy-host"]}]}
            stored = json.dumps(legacy, ensure_ascii=False)
            run.merged_report_json = stored
            run.raw_report_json = stored
            db.commit()
            return run.id, stored

    def test_report_and_raw_apis_omit_legacy_entities_without_changing_storage(self):
        from services.authentication import Session

        run_id, stored = self._legacy_run()
        client = TestClient(main.app, base_url="https://testserver", cookies={"goc_review_session": "fixture"})
        self.addCleanup(client.close)
        with (patch.object(main, "SessionLocal", self.Session),
              patch("auth_router.auth.read_session", return_value=Session("fixture", "101", "alice", "Alice"))):
            for enabled in (True, False):
                with self.subTest(legacy_flag=enabled), patch.dict("os.environ", {"MATERIAL_PRIVACY_REDACTION_ENABLED": str(enabled)}):
                    detail = client.get(f"/api/review-runs/{run_id}")
                    raw = client.get(f"/api/review-runs/{run_id}/raw")
                    self.assertEqual(detail.status_code, 200)
                    self.assertEqual(raw.status_code, 200)
                    self.assertNotIn("extracted_information", detail.json()["report"])
                    self.assertNotIn("extracted_information", raw.json()["raw_report"])
                    self.assertNotIn("extracted_information", raw.json()["merged_report"])
                    self.assertEqual(detail.json()["report"]["summary"]["average_score"], 60)
                    self.assertEqual(detail.json()["items"][0]["fields"]["主机信息"]["value"], "app01")
        with self.Session() as db:
            run = db.get(ReviewRun, run_id)
            self.assertEqual(run.merged_report_json, stored)
            self.assertEqual(run.raw_report_json, stored)

    def test_new_review_storage_and_response_have_no_entity_section(self):
        report = _report()
        report["extracted_information"] = {"hosts": [{"hostnames": ["legacy-host"]}]}
        with self.Session() as db:
            result = review_store.save_full_review(db, report)
            run = db.get(ReviewRun, result["run"]["id"])
            self.assertNotIn("extracted_information", result["report"])
            self.assertNotIn("extracted_information", json.loads(run.merged_report_json))
            self.assertNotIn("extracted_information", json.loads(run.raw_report_json))
            self.assertEqual(result["report"]["check_results"][0]["score"], 60)
        self.assertIn("extracted_information", report)

    def test_recheck_preserves_other_items_and_merges_scores_without_entities(self):
        previous = _report()
        previous["check_results"].append({"item_name": "监控服务", "pass": True, "score": 85, "reason": "已有监控"})
        previous["extracted_information"] = {"hosts": [{"hostnames": ["legacy-host"]}]}
        unchanged = copy.deepcopy(previous)
        merged = merge_recheck_report(previous, _report(passed=True), ["资产配置管理"])
        self.assertNotIn("extracted_information", merged)
        self.assertEqual(merged["summary"]["passed"], 2)
        self.assertEqual(merged["summary"]["average_score"], 87.5)
        self.assertEqual(merged["check_results"][1]["item_name"], "监控服务")
        self.assertTrue(merged["check_results"][1]["pass"])
        self.assertEqual(merged["check_results"][1]["review_status"], "passed")
        self.assertEqual(merged["check_results"][1]["reason"], previous["check_results"][1]["reason"])
        self.assertEqual(previous, unchanged)

    def test_export_source_omits_legacy_entities(self):
        run_id, stored = self._legacy_run()
        with self.Session() as db:
            run, _system, report = main._load_review_export(db, run_id)
            self.assertNotIn("extracted_information", report)
            self.assertEqual(report["summary"]["average_score"], 60)
            self.assertEqual(run.merged_report_json, stored)

    def test_review_routes_remain_without_entity_extraction_routes(self):
        paths = set(main.app.openapi()["paths"])
        self.assertIn("/api/review/full", paths)
        self.assertIn("/api/systems/{system_id}/recheck", paths)
        self.assertIn("/api/review-runs/{run_id}/items/{item_id}/evidence", paths)
        self.assertFalse(any("entity" in path for path in paths))
        self.assertNotIn("/api/systems/{system_id}/entity-information", paths)


if __name__ == "__main__":
    unittest.main()
