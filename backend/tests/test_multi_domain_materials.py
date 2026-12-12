import importlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from db.models import Base, ReviewRun, ReviewTask, System, WorkbookExtraction
from services.domain_catalog import ReviewDomainError, category_fields
from services.force_pass_service import force_pass_system
from services.milestone_timeline_service import list_milestones
from services.monitor_command_service import generate_monitor_commands
from services.recheck_service import get_recheck_basis
from services.review_store import get_system_review_summary, get_system_runs, list_system_review_items, list_systems
from services.review_task_runner import TaskInput, _persist_result, run_review_task
from services.review_task_service import ReviewTaskError, claim_next_task, create_review_task, review_task_to_dict
from services.review_upload_service import ReviewUploadError, create_upload
from services.workbook_extraction_service import _merge_workbook_sheets, list_run_extractions, stage_run_extractions
import workbook_extraction_router
from review_report_fixture import scoped_report


class MultiDomainMaterialsTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.engine = create_engine(f"sqlite:///{Path(self.temp.name).as_posix()}/multi.db", connect_args={"check_same_thread": False})
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(self.engine, expire_on_commit=False)

    def tearDown(self):
        self.engine.dispose()
        self.temp.cleanup()

    def persist(self, category, system_id=None, base_run_id=None, passed=False):
        with self.Session() as db:
            task = create_review_task(db, task_type="existing_full" if system_id else "new_full",
                                      system_id=system_id, base_run_id=base_run_id,
                                      requested_review_domain=category, system_name=None if system_id else "统一系统",
                                      source_file_name="材料.zip", source_file_path="材料.zip", source_file_size=3)
            task.status = "running"
            db.commit()
            task_input = TaskInput(task.id, task.task_type, system_id, task.base_run_id, "材料.zip", 3, Path("材料.zip"),
                                   {"contacts": [{"email": "owner@example.com"}]}, requested_domain=task.requested_domain,
                                   previous_domain=task.previous_domain, requested_review_domain=task.requested_review_domain,
                                   previous_review_domain=task.previous_review_domain, requested_system_name=task.requested_system_name,
                                   material_domain_action=task.material_domain_action)
        report = {"system_name": "ZIP中不同的名称", **category_fields(category),
                  "summary": {"total": 1, "passed": int(passed), "failed": int(not passed), "average_score": 100 if passed else 50, "coverage_rate": 1},
                  "check_results": [{"item_name": "资产配置管理", "pass": passed, "score": 100 if passed else 50}]}
        sheets = [{"name": "物理主机清单", "headers": ["主机名", "VIP"], "rows": [{"row_number": 2, "values": [category, "10.0.0.1"]}]}]
        kind = "devices" if category == "S-OS" else "assets"
        return _persist_result(self.Session, task_input, {"report": report, "extractions": {kind: {"status": "ready", "sheets": sheets}}})

    def test_four_domains_and_domain_local_update_preserve_identity_and_latest_results(self):
        first, _, system_id = self.persist("B")
        with self.Session() as db:
            db.get(System, system_id).system_alias = "修改后的名称"
            db.commit()
        for number, category in enumerate(("M", "S", "S-OS"), 2):
            self.assertEqual(self.persist(category, system_id, passed=True)[1], number)
        last, number, _ = self.persist("B", system_id, first, passed=True)
        self.assertEqual(number, 5)
        with self.Session() as db:
            system = db.get(System, system_id)
            self.assertEqual((system.system_name, system.system_alias, len(system.contacts)), ("统一系统", "修改后的名称", 1))
            resource = list_systems(db)["items"][0]
            self.assertEqual(resource["review_domains"], ["B", "M", "S", "S-OS"])
            self.assertEqual(resource["latest_runs_by_domain"]["B"], last)
            self.assertEqual(resource["overall_status"], "passed")
            self.assertEqual(get_system_runs(db, system_id, "B")["runs"][0]["domain_run_no"], 2)
            self.assertEqual([run["run_no"] for run in get_system_runs(db, system_id, "all")["runs"]], [5, 4, 3, 2, 1])
            self.assertEqual([run.domain_run_no for run in db.scalars(select(ReviewRun).order_by(ReviewRun.id))], [1, 1, 1, 1, 2])
            self.assertEqual(get_system_review_summary(db, system_id)["total"], 4)
            self.assertEqual(list_system_review_items(db, system_id)["total"], 4)
            self.assertEqual(list_system_review_items(db, system_id, status="failed")["total"], 0)
            self.assertEqual(get_recheck_basis(db, system_id, last, "B")["base_run_id"], last)
            task = db.scalar(select(ReviewTask).where(ReviewTask.review_run_id == last))
            self.assertEqual(review_task_to_dict(task, db.get(ReviewRun, last), system)["material_domain_action"], "update_domain")

    def test_overall_failure_and_progress_keep_each_domain(self):
        first, _, system_id = self.persist("B")
        second, _, _ = self.persist("S", system_id, passed=True)
        with self.Session() as db:
            resource = list_systems(db)["items"][0]
            self.assertEqual(resource["overall_status"], "failed")
            self.assertEqual(resource["domain_statuses"], {"B": "failed", "S": "passed"})
            summary = get_system_review_summary(db, system_id)
            self.assertEqual((summary["total"], summary["passed"], summary["failed"], summary["average_score"]), (2, 1, 1, 75))
            timeline = list_milestones(db, system_id=system_id, review_domain="all")
            self.assertEqual(set(timeline["current_by_domain"]), {"B", "S"})
            self.assertIn("【B】", timeline["summary_text"])
            self.assertEqual(timeline["current_by_domain"]["B"]["review_run_id"], first)
            self.assertEqual(timeline["current_by_domain"]["S"]["review_run_id"], second)
            forced = force_pass_system(db, system_id, "B")
            self.assertEqual((forced["run"]["domain_run_no"], forced["run"]["run_no"]), (2, 3))
            self.assertEqual(forced["system"]["overall_status"], "passed")
            self.assertEqual(list_systems(db)["items"][0]["domain_statuses"], {"B": "passed", "S": "passed"})

    def test_updates_require_domain_latest_baseline_and_recheck_infers_domain(self):
        first, _, system_id = self.persist("B")
        self.persist("S", system_id, passed=True)
        with self.Session() as db:
            task = create_review_task(db, task_type="recheck", system_id=system_id, base_run_id=first,
                                      source_file_name="复审.zip", source_file_path="复审.zip", source_file_size=3)
            self.assertEqual(task.requested_review_domain, "B")
            task.status = "failed"
            db.commit()
        for service, error_class in ((create_review_task, ReviewTaskError), (create_upload, ReviewUploadError)):
            with self.Session() as db:
                kwargs = {"source_file_name": "材料.zip", "source_file_path": "材料.zip", "source_file_size": 3, "requested_review_domain": "B"} if service == create_review_task else {"file_name": "材料.zip", "file_size": 3, "contacts": [], "domain": "B"}
                with self.assertRaises(error_class) as raised:
                    service(db, task_type="existing_full", system_id=system_id, base_run_id=None, **kwargs)
                self.assertEqual(raised.exception.code, "REVIEW_BASE_RUN_REQUIRED")

    def test_merge_preserves_duplicate_headers_and_extends_existing_rows(self):
        merged = []
        _merge_workbook_sheets(merged, [{"name": "清单", "headers": ["名称", None, "名称"], "rows": [{"row_number": 2, "values": ["A", "B", "C"]}]}], "B", 1)
        _merge_workbook_sheets(merged, [{"name": "清单", "headers": ["名称", "名称", "新列"], "rows": [{"row_number": 2, "values": ["D", "E", "F"]}]}], "S", 2)
        self.assertEqual(merged[0]["headers"], ["名称", None, "名称", "新列"])
        self.assertEqual([row["values"] for row in merged[0]["rows"]], [["A", "B", "C", None], ["D", None, "E", "F"]])

    def test_all_extraction_routes_and_monitor_ids_use_latest_domains_without_reports(self):
        first, _, system_id = self.persist("B")
        self.persist("S", system_id, passed=True)
        last, _, _ = self.persist("B", system_id, first)
        with self.Session() as db:
            statements = []
            def capture(_connection, _cursor, statement, _parameters, _context, _many):
                statements.append(statement)
            event.listen(self.engine, "before_cursor_execute", capture)
            try:
                merged = list_run_extractions(db, system_id, review_domain="all")
            finally:
                event.remove(self.engine, "before_cursor_execute", capture)
            self.assertFalse(any("merged_report_json" in statement or "raw_report_json" in statement for statement in statements))
            rows = merged["workbooks"]["assets"]["sheets"][0]["rows"]
            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[0]["source_run_id"], last)
            commands = generate_monitor_commands(merged)
            ids = [item["item_id"] for category in commands["categories"] for item in category["items"]]
            self.assertEqual(len(ids), len(set(ids)))
        app = FastAPI()
        app.include_router(workbook_extraction_router.router, prefix="/api")
        with patch.object(workbook_extraction_router, "SessionLocal", self.Session), TestClient(app) as client:
            base = f"/api/systems/{system_id}"
            for path in ("/extractions/metadata", "/extractions/assets-summary", "/extractions/rows?workbook_type=assets&sheet_name=物理主机清单", "/monitor-commands", "/extractions.xlsx", "/monitor-commands.xlsx"):
                response = client.get(base + path + ("&" if "?" in path else "?") + "review_domain=all")
                self.assertEqual(response.status_code, 200, response.text[:100] if response.status_code != 200 else "")
                if "xlsx" not in path:
                    self.assertEqual(response.json()["review_domain"], "all")

    def test_migration_keeps_assigned_domain_numbers_and_is_idempotent(self):
        first, _, system_id = self.persist("B")
        self.persist("S", system_id)
        last, _, _ = self.persist("B", system_id, first)
        with self.Session() as db:
            db.get(ReviewRun, last).domain_run_no = 7
            db.commit()
        initializer = importlib.import_module("db.init_db")
        with patch.object(initializer, "engine", self.engine):
            initializer._migrate_review_domains()
            initializer._migrate_review_domains()
        with self.Session() as db:
            self.assertEqual(db.get(ReviewRun, last).domain_run_no, 7)
            self.assertEqual(json.loads(db.get(System, system_id).latest_runs_by_domain_json)["B"], last)

    def test_http_summary_items_and_invalid_domain_contract(self):
        import main
        from services.authentication import Session
        first, _, system_id = self.persist("B")
        self.persist("S", system_id, passed=True)
        with (patch.object(main, "SessionLocal", self.Session),
              patch.object(workbook_extraction_router, "SessionLocal", self.Session),
              patch("auth_router.auth.read_session", return_value=Session("fixture", "101", "alice", "Alice"))):
            client = TestClient(main.app, base_url="https://testserver", cookies={"goc_review_session": "fixture"},
                                headers={"Origin": "https://testserver"})
            base = f"/api/systems/{system_id}"
            try:
                summary = client.get(base + "/review-summary?review_domain=all")
                self.assertEqual(summary.status_code, 200)
                self.assertEqual(summary.json()["total"], 2)
                items = client.get(base + "/review-items?review_domain=B&status=failed&limit=1")
                self.assertEqual(items.status_code, 200)
                self.assertEqual(items.json()["items"][0]["run_id"], first)
                item = items.json()["items"][0]
                self.assertEqual(item["review_item_id"], item["id"])
                evidence = client.get(f"/api/review-runs/{first}/items/{item['review_item_id']}/evidence")
                self.assertEqual(evidence.status_code, 200)
                for suffix in ("/review-summary", "/review-items", "/milestones", "/extractions", "/extractions/metadata", "/monitor-commands"):
                    response = client.get(base + suffix + "?review_domain=bad")
                    self.assertEqual(response.status_code, 400, suffix)
                self.assertEqual(client.post(base + "/force-pass?review_domain=bad").status_code, 400)
                self.assertEqual(client.post(base + "/force-pass?review_domain=").status_code, 400)
                self.assertEqual(client.post(base + "/force-pass?review_domain=all").status_code, 400)
                self.assertEqual(client.get(base + "/extractions", params={"run_id": first, "review_domain": "S"}).status_code, 404)
            finally:
                client.close()

    def test_source_domain_rows_filter_before_paging_and_search(self):
        first, _, system_id = self.persist("B")
        second, _, _ = self.persist("S", system_id)
        with self.Session() as db:
            for run_id, domain in ((first, "B"), (second, "S")):
                source = db.scalar(select(WorkbookExtraction).where(
                    WorkbookExtraction.review_run_id == run_id,
                    WorkbookExtraction.workbook_type == "assets",
                ))
                source.sheets_json = json.dumps([{
                    "name": "物理主机清单", "headers": ["主机名", "VIP"],
                    "rows": [{"row_number": number + 2, "values": [f"{domain}-{number:03d}", {"formula": "=MIXED_CASE"}, "outside-headers"]
                                                              if number == 1 else [f"{domain}-{number:03d}", "10.0.0.1"]}
                             for number in range(125)],
                }], ensure_ascii=False)
            db.commit()
        app = FastAPI()
        app.include_router(workbook_extraction_router.router, prefix="/api")
        with patch.object(workbook_extraction_router, "SessionLocal", self.Session), TestClient(app) as client:
            path = f"/api/systems/{system_id}/extractions/rows"
            params = {"workbook_type": "assets", "sheet_name": "物理主机清单", "review_domain": "all",
                      "source_review_domain": "S", "limit": 100}
            response = client.get(path, params=params)
            self.assertEqual(response.status_code, 200, response.text[:200])
            data = response.json()
            self.assertEqual((data["row_count"], data["total"], len(data["rows"])), (250, 125, 100))
            self.assertTrue(all(row["source_review_domain"] == "S" for row in data["rows"]))
            next_page = client.get(path, params={**params, "offset": 100}).json()
            self.assertEqual(len(next_page["rows"]), 25)
            self.assertEqual(next_page["rows"][0]["values"][0], "S-100")
            searched = client.get(path, params={**params, "q": "S-12"}).json()
            self.assertEqual((searched["total"], len(searched["rows"])), (5, 5))
            unfiltered = client.get(path, params={**params, "source_review_domain": "all"}).json()
            self.assertEqual(unfiltered["total"], 250)
            all_domains = {**params, "source_review_domain": "all", "limit": 2}
            domain_boundary = client.get(path, params={**all_domains, "offset": 124}).json()
            self.assertEqual([row["source_review_domain"] for row in domain_boundary["rows"]], ["B", "S"])
            formula = client.get(path, params={**all_domains, "q": "mixed_case", "offset": 1}).json()
            self.assertEqual((formula["row_count"], formula["total"], len(formula["rows"])), (250, 2, 1))
            self.assertEqual(formula["rows"][0]["values"], ["S-001", {"formula": "=MIXED_CASE"}])
            extra_cell = client.get(path, params={**all_domains, "q": "outside-headers"}).json()
            self.assertEqual(extra_cell["total"], 0)
            single = {**params, "run_id": first, "review_domain": "B"}
            self.assertEqual(client.get(path, params=single).json()["total"], 0)
            with self.assertRaises(ReviewDomainError):
                workbook_extraction_router._extraction_response(
                    system_id, None, "rows", "assets", "物理主机清单", 0, 100, "", "all", "bad"
                )

    def test_partial_extraction_failure_and_pending_summary_remain_visible(self):
        first, _, system_id = self.persist("B")
        second, _, _ = self.persist("S", system_id)
        with self.Session() as db:
            source = db.scalar(select(WorkbookExtraction).where(WorkbookExtraction.review_run_id == second, WorkbookExtraction.workbook_type == "assets"))
            source.status = "failed"
            source.error_code = "WORKBOOK_INVALID"
            source.error_message = "测试解析失败"
            db.commit()
            merged = list_run_extractions(db, system_id, review_domain="all")
            assets = merged["workbooks"]["assets"]
            self.assertEqual(assets["status"], "stale")
            self.assertEqual(assets["sources"][1]["error"]["code"], "WORKBOOK_INVALID")
            self.assertEqual(assets["summary"]["status"], "pending")
            self.assertEqual(assets["sheets"][0]["rows"][0]["source_extraction_status"], "ready")

    def test_domain_recheck_merges_only_domain_report_and_extractions(self):
        first, _, system_id = self.persist("B")
        second, _, _ = self.persist("S", system_id)
        with self.Session() as db:
            task = create_review_task(db, task_type="recheck", system_id=system_id, base_run_id=first,
                                      requested_review_domain="B", source_file_name="复审.zip", source_file_path="复审.zip", source_file_size=3)
            task.status = "running"
            db.commit()
            task_input = TaskInput(task.id, "recheck", system_id, first, "复审.zip", 3, Path("复审.zip"), {},
                                   requested_domain="B", previous_domain="B", requested_review_domain="B", previous_review_domain="B")
        report = {"system_name": "不同名称", **category_fields("B"), "summary": {"total": 1, "passed": 1, "failed": 0},
                  "check_results": [{"item_name": "资产配置管理", "pass": True, "score": 100}]}
        run_id, _, _ = _persist_result(self.Session, task_input, {"raw_report": report, "merged_report": report, "target_item_names": ["资产配置管理"], "extractions": {}})
        with self.Session() as db:
            current = list_run_extractions(db, system_id, run_id)
            self.assertEqual(current["workbooks"]["assets"]["source_run_id"], first)
            self.assertEqual(get_system_runs(db, system_id, "S")["runs"][0]["id"], second)
            self.assertEqual(get_system_review_summary(db, system_id)["status"], "failed")

    def test_background_execution_adds_domain_then_rechecks_original_domain(self):
        first, _, system_id = self.persist("B")
        uploads = Path(self.temp.name) / "uploads"
        uploads.mkdir()
        (uploads / "材料.zip").write_bytes(b"fixture")
        def pipeline(_content, **kwargs):
            category = kwargs["requested_domain"]
            return scoped_report({"system_name": "ZIP不同的名称", **category_fields(category),
                    "summary": {"total": 1, "passed": 1, "failed": 0},
                    "check_results": [{"item_name": "资产配置管理", "pass": True, "score": 100}]})
        for task_type, category, base in (("existing_full", "S", None), ("recheck", "B", first)):
            with self.Session() as db:
                task = create_review_task(db, task_type=task_type, system_id=system_id, base_run_id=base,
                                          requested_review_domain=category, source_file_name="材料.zip",
                                          source_file_path="材料.zip", source_file_size=7)
                task_id = task.id
            self.assertEqual(claim_next_task(self.Session), task_id)
            with patch("services.review_task_runner.UPLOAD_DIR", uploads), patch("services.review_task_runner._extract_workbooks", return_value={}):
                run_review_task(self.Session, task_id, pipeline_runner=pipeline)
            with self.Session() as db:
                task = db.get(ReviewTask, task_id)
                self.assertEqual(task.status, "succeeded", task.error_message)
                self.assertEqual(db.get(ReviewRun, task.review_run_id).review_domain, category)
        with self.Session() as db:
            self.assertEqual(get_system_review_summary(db, system_id)["status"], "passed")
            self.assertEqual(db.get(System, system_id).system_name, "统一系统")

    def test_full_startup_migrates_old_schema_and_backfills_overall_cache(self):
        first, _, system_id = self.persist("B")
        self.persist("S", system_id, passed=True)
        with self.engine.begin() as connection:
            connection.exec_driver_sql("DROP INDEX ix_review_runs_domain_run_no")
            connection.exec_driver_sql("ALTER TABLE review_runs DROP COLUMN domain_run_no")
            for column in ("review_domains_json", "latest_runs_by_domain_json", "review_summary_json"):
                connection.exec_driver_sql(f"ALTER TABLE systems DROP COLUMN {column}")
        initializer = importlib.import_module("db.init_db")
        with patch.object(initializer, "engine", self.engine), patch.object(initializer, "DATABASE_PATH", Path(self.temp.name) / "multi.db"):
            initializer.init_db()
            initializer.init_db()
        with self.Session() as db:
            system = list_systems(db)["items"][0]
            self.assertEqual(system["overall_status"], "failed")
            self.assertEqual(system["review_domains"], ["B", "S"])
            self.assertEqual(system["latest_runs_by_domain"]["B"], first)
            self.assertEqual(db.get(ReviewRun, first).domain_run_no, 1)


if __name__ == "__main__":
    unittest.main()
