"""Authoritative ledger contracts, including real isolated PostgreSQL writes."""
import json
import os
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import asset_ledger_router as api
from db.models import ReviewRun, System, WorkbookExtraction
from db.schema import upgrade_schema
from services.asset_ledger.registry import TABLES, allowed_tables, db_columns
from services.asset_ledger.sync import _audit, _headers_match, sync_run


class RegistryTests(unittest.TestCase):
    def test_domains_and_secrets(self):
        self.assertIn("k8s_service", allowed_tables("B"))
        self.assertIn("k8s_service", allowed_tables("M"))
        self.assertNotIn("k8s_service", allowed_tables("S-OS"))
        self.assertEqual(set(allowed_tables("S-OS")), {"os_device", "filesystem_plan", "user_plan", "network_mapping", "os_host_account"})
        self.assertFalse(any("password" in column or "密码" in label for item in TABLES.values() for label, column in item["fields"]))
        self.assertIn(("memory_gb_number", "NUMERIC"), db_columns("physical_host"))

    def test_header_signature(self):
        fields = TABLES["middleware"]["fields"]
        labels = [label for label, _ in fields]
        self.assertTrue(_headers_match(labels, fields))
        self.assertTrue(_headers_match(["中间件名称 "] + labels[1:], fields))
        self.assertFalse(_headers_match(labels[::-1], fields))
        self.assertFalse(_headers_match(labels + [labels[-1]], fields))

    def test_sqlite_unavailable(self):
        engine = create_engine("sqlite://")
        app = FastAPI()
        app.include_router(api.router, prefix="/api")
        with patch.object(api, "SessionLocal", sessionmaker(engine)), TestClient(app) as client:
            self.assertEqual(client.get("/api/asset-ledger/systems/1/domains/B/tables").status_code, 503)
            self.assertEqual(client.get("/api/asset-ledger/table-catalog?domain=bad").status_code, 422)
            self.assertEqual(client.get("/api/asset-ledger/table-catalog?domain=S-OS").status_code, 200)
        engine.dispose()


@unittest.skipUnless(os.environ.get("POSTGRES_TEST_ADMIN_URL"), "POSTGRES_TEST_ADMIN_URL 未配置")
class LedgerPostgreSQLTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.name = "review_test_ledger_" + uuid4().hex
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
        with self.Session() as db:
            self.system = System(system_key=uuid4().hex, system_name="隔离台账系统", system_alias="新显示名", normalized_name="隔离台账系统", domain="B", review_domain="B")
            db.add(self.system)
            db.commit()
        self.path = f"/api/asset-ledger/systems/{self.system.id}/domains/B/tables/middleware/records"
        app = FastAPI()
        app.include_router(api.router, prefix="/api")
        self.patcher = patch.object(api, "SessionLocal", self.Session)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def payload(self, changes=None, version=0, request=None):
        return {"expected_version": version, "operator": "张三", "source_system": "测试资产平台", "reason": "核实资产登记", "request_id": request or uuid4().hex, "changes": changes or {}}

    def insert(self):
        response = self.client.post(self.path, json=self.payload({"middleware_name": "Nginx", "server_name": "host01", "listen_port": "80"}))
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def make_run(self, rows, number=1, status="ready", headers=None, domain="B"):
        with self.Session() as db:
            run = ReviewRun(system_id=self.system.id, run_no=number, domain_run_no=number, review_type="full", status="failed", result_message="测试", domain=domain, review_domain=domain, system_name="材料原始名", merged_report_json="{}", raw_report_json="{}")
            db.add(run)
            db.flush()
            table = {"name": "中间件清单", "headers": headers or [label for label, _ in TABLES["middleware"]["fields"]], "rows": [{"row_number": index + 2, "values": values} for index, values in enumerate(rows)]}
            snapshot = WorkbookExtraction(system_id=self.system.id, review_run_id=run.id, workbook_type="assets", status=status, source_run_id=run.id, source_file="8.资产配置管理/8.1 系统资产表.xlsx", sheets_json=json.dumps([table]), comparison_json=json.dumps([table]))
            db.add(snapshot)
            db.commit()
            return run.id

    def sync(self, run_id):
        with self.Session() as db:
            result = sync_run(db, run_id)
            db.commit()
            return result

    def test_api_history_version_idempotency(self):
        request = self.payload({"middleware_name": "Nginx", "server_name": "host01", "listen_port": "80"})
        first = self.client.post(self.path, json=request)
        self.assertEqual(first.status_code, 201, first.text)
        self.assertEqual(self.client.post(self.path, json=request).json(), first.json())
        row = first.json()
        request["changes"]["listen_port"] = "81"
        self.assertEqual(self.client.post(self.path, json=request).status_code, 409)
        updated = self.client.patch(self.path + f'/{row["id"]}', json=self.payload({"listen_port": "8080"}, 1))
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertEqual(updated.json()["version"], 2)
        stale = self.client.patch(self.path + f'/{row["id"]}', json=self.payload({"listen_port": "9999"}, 1))
        self.assertEqual(stale.status_code, 409)
        history = self.client.get("/api/asset-ledger/history", params={"system_id": self.system.id, "field_code": "listen_port"}).json()["items"]
        self.assertEqual(history[0]["old_value"], "80")
        self.assertEqual(history[0]["new_value"], "8080")
        self.assertEqual(history[0]["system_name"], "新显示名")

    def test_inactivate_and_read(self):
        row = self.insert()
        response = self.client.post(self.path + f'/{row["id"]}/inactivate', json=self.payload(version=1))
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["record_status"], "inactive")
        self.assertEqual(self.client.get(self.path).json()["total"], 0)
        self.assertEqual(self.client.get(self.path, params={"include_inactive": True, "keyword": "Nginx"}).json()["total"], 1)

    def test_protected_field_and_input(self):
        self.assertEqual(self.client.post(self.path, json=self.payload({"source_run_id": "9"})).status_code, 422)
        self.assertEqual(self.client.post(self.path, json=self.payload({"密码": "secret"})).status_code, 422)
        path = self.path.replace("middleware", "system_profile")
        self.assertEqual(self.client.post(path, json=self.payload({"system_name": "修改身份"})).status_code, 422)
        request = self.payload({"listen_port": "80"})
        request["operator"] = " "
        self.assertEqual(self.client.post(self.path, json=request).status_code, 422)

    def test_concurrent_version(self):
        row = self.insert()
        def update(port):
            return self.client.patch(self.path + f'/{row["id"]}', json=self.payload({"listen_port": port}, 1)).status_code
        with ThreadPoolExecutor(max_workers=2) as executor:
            self.assertEqual(sorted(executor.map(update, ["81", "82"])), [200, 409])

    def test_full_snapshot_overwrites_and_invalidates(self):
        row = self.insert()
        run_id = self.make_run([["Nginx", "1.2", None, "80", None, "systemctl start nginx", None, None, "host01"]])
        self.sync(run_id)
        rows = self.client.get(self.path).json()["items"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["id"], row["id"])
        self.assertEqual(rows[0]["source_run_id"], run_id)
        self.assertEqual(rows[0]["start_command"], "systemctl start nginx")
        self.sync(self.make_run([], 2))
        self.assertEqual(self.client.get(self.path).json()["total"], 0)

    def test_invalid_snapshots_never_clear(self):
        self.insert()
        for number, status in enumerate(["missing", "inherited", "stale", "failed", "ambiguous"], 1):
            self.sync(self.make_run([], number, status))
            self.assertEqual(self.client.get(self.path).json()["total"], 1)
        self.sync(self.make_run([], 6, headers=["中间件名称", "中间件名称"]))
        self.assertEqual(self.client.get(self.path).json()["total"], 1)

    def test_duplicate_business_key_preserves_previous(self):
        self.insert()
        values = ["Redis", None, None, "6379", None, None, None, None, "host01"]
        result = self.sync(self.make_run([values, values]))
        state = next(row for row in result["tables"] if row["table_code"] == "middleware")
        self.assertEqual(state["error_code"], "DUPLICATE_BUSINESS_KEY")
        self.assertEqual(self.client.get(self.path).json()["items"][0]["middleware_name"], "Nginx")

    def test_domain_isolation_and_old_run_not_rollback(self):
        first = self.make_run([["Nginx", None, None, "80", None, None, None, None, "host01"]])
        self.sync(first)
        self.sync(self.make_run([["Redis", None, None, "6379", None, None, None, None, "host01"]], 2))
        self.sync(first)
        self.assertEqual(self.client.get(self.path).json()["items"][0]["middleware_name"], "Redis")
        self.sync(self.make_run([], 3, domain="S"))
        self.assertEqual(self.client.get(self.path).json()["total"], 1)

    def test_direct_requires_context_version_and_audits_delete(self):
        row = self.insert()
        with self.assertRaises(Exception), self.engine.begin() as connection:
            connection.execute(text("UPDATE asset.asset_middlewares SET listen_port='81' WHERE id=:id"), {"id": row["id"]})
        with self.assertRaises(Exception), self.engine.begin() as connection:
            for key, value in {"app.operator": "外部维护人", "app.source_system": "外部系统", "app.reason": "修正端口"}.items():
                connection.execute(text("SELECT set_config(:key,:value,true)"), {"key": key, "value": value})
            connection.execute(text("UPDATE asset.asset_middlewares SET listen_port='81' WHERE id=:id"), {"id": row["id"]})
        with self.engine.begin() as connection:
            for key, value in {"app.operator": "外部维护人", "app.source_system": "外部系统", "app.reason": "删除测试", "app.expected_version": "1"}.items():
                connection.execute(text("SELECT set_config(:key,:value,true)"), {"key": key, "value": value})
            connection.execute(text("DELETE FROM asset.asset_middlewares WHERE id=:id AND version=1"), {"id": row["id"]})
        history = self.client.get("/api/asset-ledger/history", params={"system_id": self.system.id}).json()["items"]
        self.assertTrue(any(item["operation"] == "direct_delete" and item["old_value"] == "Nginx" for item in history))
        with self.assertRaises(Exception), self.engine.begin() as connection:
            connection.execute(text("DELETE FROM asset.asset_change_history WHERE system_id=:id"), {"id": self.system.id})

    def test_worker_claim_and_sync_job_lifecycle(self):
        from services.asset_ledger.sync import claim_sync_job, enqueue_sync, run_sync_job
        run_id = self.make_run([["Nginx", None, None, "80", None, None, None, None, "host01"]])
        with self.Session() as db:
            db.execute(text("UPDATE asset.asset_ledger_sync_jobs SET status='failed', error_code='TEST_ISOLATION' WHERE status='pending'"))
            snapshot = db.scalar(select(WorkbookExtraction).where(WorkbookExtraction.review_run_id == run_id, WorkbookExtraction.workbook_type == "assets"))
            profile_headers = [label for label, _ in TABLES["system_profile"]["fields"]]
            operation_headers = [label for label, _ in TABLES["system_operations"]["fields"]]
            sheets = json.loads(snapshot.sheets_json)
            sheets.append({"name": "系统信息", "headers": profile_headers, "rows": [
                {"row_number": 2, "values": ["隔离台账系统", "B", "", "", "", "", "", "", ""]},
                {"row_number": 4, "values": operation_headers},
                {"row_number": 5, "values": ["应用", "", "", "", "", "", ""]},
            ]})
            snapshot.sheets_json = json.dumps(sheets, ensure_ascii=False)
            snapshot.comparison_json = snapshot.sheets_json
            db.commit()
            diagnostic = sync_run(db, run_id)
            db.rollback()
        self.assertEqual(next(item for item in diagnostic["tables"] if item["table_code"] == "middleware")["status"], "ready", diagnostic)
        with self.Session() as db:
            run = db.get(ReviewRun, run_id)
            queued = enqueue_sync(db, run)
            db.commit()
        claimed = claim_sync_job(self.Session)
        self.assertEqual(claimed, (queued["id"], run_id))
        run_sync_job(self.Session, *claimed)
        with self.Session() as db:
            state = db.execute(text("SELECT status,attempt_count,error_code FROM asset.asset_ledger_sync_jobs WHERE id=:id"), {"id": queued["id"]}).one()
            self.assertEqual((state.status, state.attempt_count, state.error_code), ("succeeded", 1, None))
            self.assertEqual(db.execute(text("SELECT count(*) FROM asset.asset_middlewares WHERE system_id=:id AND record_status='active'"), {"id": self.system.id}).scalar_one(), 1)

    def test_manual_force_pass_enqueues_ledger_sync(self):
        from services.force_pass_service import force_pass_system
        with self.Session() as db:
            base = ReviewRun(system_id=self.system.id, run_no=1, domain_run_no=1, review_type="full", status="failed", result_message="测试", domain="B", review_domain="B", system_name="材料原始名", merged_report_json=json.dumps({"summary": {"total": 1, "passed": 0, "failed": 1, "average_score": 30}, "check_results": [{"item_name": "台账测试", "pass": False, "score": 30}]}), raw_report_json="{}")
            db.add(base)
            db.flush()
            self.system.latest_run_id = base.id
            db.commit()
            result = force_pass_system(db, self.system.id, "B")
            new_run_id = result["run"]["id"]
            queued = db.execute(text("SELECT status FROM asset.asset_ledger_sync_jobs WHERE run_id=:run"), {"run": new_run_id}).scalar_one()
            self.assertEqual(queued, "pending")

    def test_untrusted_role_cannot_spoof_import_source(self):
        from sqlalchemy import create_engine
        role = "asset_external_" + uuid4().hex[:12]
        password = uuid4().hex
        with self.admin.connect() as connection:
            connection.exec_driver_sql(f"CREATE ROLE \"{role}\" LOGIN PASSWORD '{password}'")
        with self.engine.begin() as connection:
            connection.exec_driver_sql(f'GRANT USAGE ON SCHEMA asset TO "{role}"')
            connection.exec_driver_sql(f'GRANT SELECT,INSERT ON asset.asset_middlewares TO "{role}"')
            connection.exec_driver_sql(f'GRANT USAGE,SELECT ON SEQUENCE asset.asset_middlewares_id_seq TO "{role}"')
        external_engine = create_engine(self.admin.url.set(database=self.name, username=role, password=password), hide_parameters=True)
        try:
            with self.assertRaises(Exception), external_engine.begin() as connection:
                for key, value in {"app.operator": "外部用户", "app.source_system": "外部系统", "app.reason": "测试伪造", "app.source_type": "import"}.items():
                    connection.execute(text("SELECT set_config(:key,:value,true)"), {"key": key, "value": value})
                connection.execute(text("INSERT INTO asset.asset_middlewares(system_id,review_domain,middleware_name,source_run_id) VALUES (:system,'B','Redis',99)"), {"system": self.system.id})
        finally:
            external_engine.dispose()
        with self.engine.begin() as connection:
            connection.exec_driver_sql(f'REVOKE ALL ON SCHEMA asset FROM "{role}"')
            connection.exec_driver_sql(f'REVOKE ALL ON asset.asset_middlewares FROM "{role}"')
            connection.exec_driver_sql(f'REVOKE ALL ON SEQUENCE asset.asset_middlewares_id_seq FROM "{role}"')
        with self.admin.connect() as connection:
            connection.exec_driver_sql(f'DROP ROLE "{role}"')


if __name__ == "__main__":
    unittest.main()
