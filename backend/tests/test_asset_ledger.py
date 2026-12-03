"""Authoritative ledger contracts, including real isolated PostgreSQL writes."""
import json
import os
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from alembic import command
from fastapi import FastAPI
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import create_engine, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import asset_ledger_router as api
from db.models import ReviewRun, System, WorkbookExtraction
from db.schema import migration_config, upgrade_schema
from services.asset_ledger.registry import CURRENT_HEADERS, HEADER_VARIANTS, NEW_OS_TABLES, REGISTRY_VERSION, TABLES, UPDATED_TEMPLATE_HEADERS, allowed_tables, db_columns
from services.asset_ledger.validation import header_fields
from services.material_workbooks import TEMPLATE_VERSION
from services.asset_ledger.sync import _audit, _headers_match, _is_certificate_example, sync_run


class RegistryTests(unittest.TestCase):
    def test_domains_and_secrets(self):
        self.assertIn("k8s_service", allowed_tables("B"))
        self.assertIn("k8s_service", allowed_tables("M"))
        self.assertNotIn("k8s_service", allowed_tables("S-OS"))
        self.assertEqual(set(allowed_tables("S-OS")), set(NEW_OS_TABLES) | {"os_device", "network_mapping", "os_host_account"})
        self.assertFalse(any("password" in column or "密码" in label for item in TABLES.values() for label, column in item["fields"]))
        self.assertIn(("memory_gb_number", "NUMERIC"), db_columns("physical_host"))

    def test_header_signature(self):
        fields = TABLES["middleware"]["fields"]
        labels = [label for label, _ in fields]
        self.assertTrue(_headers_match(labels, fields))
        self.assertTrue(_headers_match(["中间件名称 "] + labels[1:], fields))
        self.assertFalse(_headers_match(labels[::-1], fields))
        self.assertFalse(_headers_match(labels + [labels[-1]], fields))

    def test_asset_template_headers_keep_legacy_variants(self):
        self.assertEqual(REGISTRY_VERSION, 5)
        for code, expected_count in (("physical_host", 5), ("cloud_host", 5), ("middleware", 2)):
            variants = HEADER_VARIANTS[code]
            self.assertEqual(len(variants), expected_count)
            self.assertTrue(all(_headers_match([label for label, _ in variant], variant) for variant in variants))
        self.assertIn(("交维情况", "handover_status"), TABLES["physical_host"]["fields"])
        self.assertIn(("交维情况", "handover_status"), TABLES["cloud_host"]["fields"])
        self.assertIn(("映射IP", "mapped_ip"), TABLES["physical_host"]["fields"])
        self.assertIn(("映射IP", "mapped_ip"), TABLES["cloud_host"]["fields"])
        self.assertIn(("中间件路径", "middleware_path"), TABLES["middleware"]["fields"])
        from material_template_router import TEMPLATE_DIR, TEMPLATES
        from services.workbook_extraction_service import extract_workbooks

        for template in TEMPLATES.values():
            archive = template["filename"]
            if "BM域" not in archive and "S域" not in archive:
                continue
            domain = "B" if "BM域" in archive else "S"
            with self.subTest(archive=archive):
                assets = extract_workbooks((TEMPLATE_DIR / archive).read_bytes(), domain)["assets"]
                self.assertEqual(assets["status"], "ready")
                self.assertNotIn("系统信息", {sheet["name"] for sheet in assets["sheets"]})
                self.assertIn("数据库版本", assets["summary_input"])
                comparison = {sheet["name"]: sheet["headers"] for sheet in assets["comparison"]}
                for code in UPDATED_TEMPLATE_HEADERS:
                    self.assertIsNotNone(header_fields(code, comparison[TABLES[code]["sheet"]], current=True), code)

    def test_certificate_sheet_registry_matches_both_templates(self):
        item = TABLES["certificate"]
        self.assertEqual(item["table"], "asset_certificates")
        self.assertEqual(item["sheet"], "证书清单")
        self.assertEqual(item["keys"], ("domain_name", "server_name", "certificate_file_path"))
        self.assertIn(("remaining_days_number", "NUMERIC"), db_columns("certificate"))
        self.assertIn(("expiry_date_parsed", "TIMESTAMPTZ"), db_columns("certificate"))
        templates = Path(__file__).resolve().parents[2] / "resources" / "material-templates"
        for template_path in sorted(templates.glob("*.xlsx")):
            if not template_path.name.startswith(("5.1", "8.1")):
                continue
            workbook = load_workbook(template_path, read_only=True, data_only=True)
            try:
                self.assertIn("证书清单", workbook.sheetnames)
                headers = next(workbook["证书清单"].iter_rows(min_row=1, max_row=1, values_only=True))
                self.assertTrue(_headers_match(headers, item["fields"]))
            finally:
                workbook.close()

    def test_asset_rule_field_severity(self):
        rules_path = Path(__file__).resolve().parents[1] / "rules.json"
        rules = json.loads(rules_path.read_text(encoding="utf-8"))
        for rule in (item for item in rules["check_items"] if item["name"] == "资产配置管理"):
            self.assertIn("中间件路径", rule["critical_fields"])
            self.assertIn("中间件路径", rule["required_fields"])
            self.assertNotIn("中间件路径", rule["optional_fields"])
            self.assertIn("主机交维情况", rule["optional_fields"])
            self.assertIn("映射IP", rule["optional_fields"])
            self.assertNotIn("主机交维情况", rule["critical_fields"])
            self.assertIn("证书清单", rule["optional_fields"])
            self.assertIn("证书清单", rule["required_fields"])
            self.assertNotIn("证书清单", rule["critical_fields"])

    def test_certificate_placeholder_rows_are_not_real_records(self):
        self.assertTrue(_is_certificate_example(["1", "xx.example.com", "TBD", None, None, None, None, None, None, None, None, None, None, None]))
        self.assertTrue(_is_certificate_example(["2", "待填写", "待补充", None, None, None, None, None, None, None, None, None, None, None]))
        self.assertFalse(_is_certificate_example(["3", "api.example.com", "单域名", "nginx", "10.0.0.1", "/etc/ssl/site.pem", "/etc/ssl/site.key", "DigiCert", None, "2027-03-01", None, None, None, None]))

    def test_private_key_file_path_is_not_treated_as_key_material(self):
        from services.asset_common import secret_key
        self.assertFalse(secret_key("私钥文件路径"))
        self.assertFalse(secret_key("private_key_file_path"))
        self.assertTrue(secret_key("private_key"))

    def test_sqlite_unavailable(self):
        engine = create_engine("sqlite://")
        app = FastAPI()
        app.include_router(api.router, prefix="/api")
        with patch.object(api, "SessionLocal", sessionmaker(engine)), TestClient(app) as client:
            self.assertEqual(client.get("/api/asset-ledger/systems/1/domains/B/tables").status_code, 503)
            self.assertEqual(client.get("/api/asset-ledger/table-catalog?domain=bad").status_code, 422)
            self.assertEqual(client.get("/api/asset-ledger/table-catalog?domain=S-OS").status_code, 200)
            response = client.get("/api/asset-ledger/history", params={"system_id": 1})
            self.assertEqual(response.status_code, 503)
            self.assertEqual(response.json()["detail"]["code"], "ASSET_LEDGER_REQUIRES_POSTGRESQL")
        engine.dispose()

    def test_history_parameter_validation_without_database(self):
        app = FastAPI()
        app.include_router(api.router, prefix="/api")
        with patch.object(api, "SessionLocal") as factory, TestClient(app) as client:
            for params in (
                {"source_type": "api,direct"}, {"source_type": "unknown"},
                {"operation": "update"}, {"operation": "api_delete;DROP TABLE"},
                {"request_id": "a" * 201}, {"limit": 501}, {"offset": -1},
                {"from": "invalid"},
            ):
                with self.subTest(params=params):
                    response = client.get("/api/asset-ledger/history", params=params)
                    self.assertEqual(response.status_code, 422, response.text)
                    self.assertIsInstance(response.json()["detail"], list)
            factory.assert_not_called()

    def test_history_time_normalization(self):
        naive = datetime(2026, 10, 25, 12)
        aware = naive.replace(tzinfo=timezone(timedelta(hours=8)))
        self.assertEqual(api._history_time(naive), naive.replace(tzinfo=timezone.utc))
        self.assertIs(api._history_time(aware), aware)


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

    def profile(self, domain):
        fields = UPDATED_TEMPLATE_HEADERS["system_profile"]
        record = {"system_name": "隔离台账系统", "business_domain": domain}
        return {"name": "系统信息", "headers": [label for label, _ in fields],
                "rows": [{"row_number": 2, "values": [record.get(code) for _, code in fields]}]}

    def make_run(self, rows, number=1, status="ready", headers=None, domain="B"):
        with self.Session() as db:
            run = ReviewRun(system_id=self.system.id, run_no=number, domain_run_no=number, review_type="full", status="failed", result_message="测试", domain=domain, review_domain=domain, system_name="材料原始名", merged_report_json="{}", raw_report_json="{}")
            db.add(run)
            db.flush()
            legacy_headers = [label for label, _ in HEADER_VARIANTS["middleware"][1]]
            table = {"name": "中间件清单", "headers": headers or legacy_headers, "rows": [{"row_number": index + 2, "values": values} for index, values in enumerate(rows)]}
            snapshot = WorkbookExtraction(system_id=self.system.id, review_run_id=run.id, workbook_type="assets", status=status, source_run_id=run.id, source_file="8.资产配置管理/8.1 系统资产表.xlsx", sheets_json=json.dumps([table]), comparison_json=json.dumps([self.profile(domain), table]))
            db.add(snapshot)
            db.commit()
            return run.id

    def sync(self, run_id):
        with self.Session() as db:
            result = sync_run(db, run_id)
            db.commit()
            return result

    def make_current_os_run(self, number, hostnames, review_type="full"):
        with self.Session() as db:
            run = ReviewRun(system_id=self.system.id, run_no=number, domain_run_no=number, review_type=review_type,
                            status="passed", result_message="测试", domain="S", review_domain="S-OS",
                            system_name="隔离台账系统", merged_report_json="{}",
                            raw_report_json=json.dumps({"template_version": TEMPLATE_VERSION}))
            db.add(run)
            db.flush()
            headers = CURRENT_HEADERS["physical_host"]
            host = {"name": "物理主机清单", "headers": [label for label, _ in headers], "rows": []}
            for index, name in enumerate(hostnames, 2):
                record = {"host_name": name, "business_ipv4": f"10.0.3.{ord(name[0])}",
                          "management_ip": "10.0.2.3", "hardware_vendor": "测试维保"}
                host["rows"].append({"row_number": index, "values": [record.get(code) for _, code in headers]})
            db.add(WorkbookExtraction(system_id=self.system.id, review_run_id=run.id, workbook_type="devices", status="ready",
                                      source_run_id=run.id, source_file="1.交维设备清单/1.1 交维设备清单.xlsx",
                                      sheets_json=json.dumps([host]), comparison_json=json.dumps([self.profile("S"), host])))
            db.commit()
            return run.id

    def test_current_os_hosts_sync_and_empty_sheet_keeps_rows(self):
        first = self.make_current_os_run(1, ["os-host-1"])
        self.assertEqual(next(row for row in self.sync(first)["tables"] if row["table_code"] == "physical_host")["status"], "ready")
        second = self.make_current_os_run(2, [])
        self.assertEqual(next(row for row in self.sync(second)["tables"] if row["table_code"] == "physical_host")["status"], "absent")
        with self.Session() as db:
            row = db.execute(text("SELECT management_ip, hardware_vendor, record_status, source_run_id FROM asset.asset_physical_hosts WHERE system_id=:system"), {"system": self.system.id}).one()
            self.assertEqual(tuple(row), ("10.0.2.3", "测试维保", "active", first))

    def test_current_recheck_preserves_unsubmitted_hosts(self):
        def host_statuses():
            with self.Session() as db:
                rows = db.execute(text("SELECT host_name, record_status FROM asset.asset_physical_hosts WHERE system_id=:system"),
                                  {"system": self.system.id}).all()
                statuses = dict(rows)
                self.assertEqual(len(rows), len(statuses))
                return statuses

        self.sync(self.make_current_os_run(1, ["A", "B"]))
        self.sync(self.make_current_os_run(2, ["A", "C"], review_type="recheck"))
        self.assertEqual(host_statuses(), {"A": "active", "B": "active", "C": "active"})
        self.sync(self.make_current_os_run(3, ["D", "A"], review_type="recheck"))
        self.assertEqual(host_statuses(), {"A": "active", "B": "active", "C": "active", "D": "active"})
        self.sync(self.make_current_os_run(4, ["A"]))
        self.assertEqual(host_statuses(), {"A": "active", "B": "inactive", "C": "inactive", "D": "inactive"})

    def test_invalid_sheet_keeps_history_and_returns_row_error(self):
        valid = ["Nginx", None, None, "80", None, None, None, None, "host01"]
        self.sync(self.make_run([valid]))
        invalid = [None, None, None, "8080", None, None, None, None, None]
        self.sync(self.make_run([valid, invalid], 2))
        self.assertEqual(self.client.get(self.path).json()["total"], 1)
        response = self.client.get(f"/api/asset-ledger/sync-status/{self.system.id}/B")
        middleware = next(item for item in response.json()["items"] if item["table_code"] == "middleware")
        self.assertEqual(middleware["instance_status"], "validation_failed")
        finding = middleware["error_detail"]["violations"][0]
        self.assertEqual((finding["row_number"], finding["code"]), (3, "ANY_OF_FIELD_MISSING"))

    def test_api_checks_merged_row_and_preserves_version_on_failure(self):
        invalid = self.client.post(self.path, json=self.payload({"listen_port": "80"}))
        self.assertEqual(invalid.status_code, 422)
        self.assertEqual(invalid.json()["detail"]["code"], "ASSET_RECORD_VALIDATION_FAILED")
        record = self.insert()
        path = f"{self.path}/{record['id']}"
        invalid = self.client.patch(path, json=self.payload({"middleware_name": None, "server_name": "无"}, record["version"]))
        self.assertEqual(invalid.status_code, 422)
        self.assertEqual(self.client.get(self.path).json()["items"][0]["version"], record["version"])

    def test_k8s_conflict_or_inherited_source_does_not_clear_active_records(self):
        from db.models import K8SWorkbookExtraction
        from services.workbook_extraction_service import TEMPLATES

        fields = TABLES["k8s_service"]["fields"]
        headers = [label for label, _ in fields]

        def container(name, service):
            record = {"cluster_name": "prod", "namespace_name": "orders", "service_name": service}
            return {"name": name, "headers": headers,
                    "rows": [{"row_number": 3, "values": [record.get(code) for _, code in fields]}] if service else []}

        def attach(run_id, embedded, standalone, source_run_id=None):
            with self.Session() as db:
                if embedded is not None:
                    row = db.scalar(select(WorkbookExtraction).where(WorkbookExtraction.review_run_id == run_id))
                    row.sheets_json = json.dumps([container("容器资产清单", embedded)])
                if standalone:
                    db.add(K8SWorkbookExtraction(
                        system_id=self.system.id, review_run_id=run_id,
                        source_run_id=source_run_id or run_id, source_file=TEMPLATES["B"]["k8s"],
                        status="inherited" if source_run_id else "ready",
                        sheets_json=json.dumps([container("容器K8S资产清单", standalone)]),
                    ))
                db.commit()

        def state(run_id):
            return next(item for item in self.sync(run_id)["tables"] if item["table_code"] == "k8s_service")

        path = self.path.replace("middleware", "k8s_service")
        first = self.make_run([])
        attach(first, None, "old")
        self.assertEqual(state(first)["status"], "ready")
        conflict = self.make_run([], 2)
        attach(conflict, "embedded", "standalone")
        self.assertEqual(state(conflict)["error_code"], "DUPLICATE_K8S_SOURCE")
        inherited = self.make_run([], 3)
        attach(inherited, "", "old", source_run_id=first)
        self.assertEqual(state(inherited)["status"], "stale")
        self.assertEqual([row["service_name"] for row in self.client.get(path).json()["items"]], ["old"])
        current = self.make_run([], 4)
        attach(current, "new", None)
        self.assertEqual(state(current)["status"], "ready")
        self.assertEqual([row["service_name"] for row in self.client.get(path).json()["items"]], ["new"])

    def seed_history(self, entries):
        defaults = {
            "system_id": self.system.id, "system_name": "操作时系统名", "review_domain": "B",
            "table_code": "middleware", "record_id": 41, "record_key": "test-key",
            "operation": "api_update", "field_code": "listen_port", "field_label": "端口",
            "old_value": "80", "new_value": "8080", "source_type": "api",
            "operator": "张三", "source_system": "测试平台", "reason": "隔离测试",
            "database_role": "fixture", "request_id": uuid4().hex, "version": 2,
            "created_at": datetime(2026, 10, 25, 12, tzinfo=timezone.utc),
        }
        columns = ",".join(defaults)
        values = ",".join(":" + column for column in defaults)
        with self.engine.begin() as connection:
            connection.execute(text(f"INSERT INTO asset.asset_change_history ({columns}) VALUES ({values})"), [{**defaults, **entry} for entry in entries])

    def test_history_filters_pagination_and_legacy_scope(self):
        long_request = "直连" + "x" * 198
        self.seed_history([
            {"request_id": "first", "source_type": "import", "operation": "import_insert"},
            {"request_id": long_request, "source_type": "direct", "operation": "direct_update"},
            {"request_id": "third", "source_type": "api", "operation": "api_update", "field_code": "log_path"},
            {"request_id": "other-domain", "review_domain": "S"},
            {"request_id": "other-table", "table_code": "cloud_host", "field_code": "host_name"},
            {"request_id": "other-system", "system_id": self.system.id + 100000},
        ])
        path = "/api/asset-ledger/history"
        base = [("system_id", self.system.id), ("review_domain", "B"), ("table_code", "middleware")]
        response = self.client.get(path, params=base + [("source_type", "api"), ("source_type", "direct"), ("limit", 1)]).json()
        self.assertEqual(response["total"], 2)
        self.assertEqual(len(response["items"]), 1)
        self.assertEqual(response["items"][0]["request_id"], "third")
        self.assertEqual(response["items"][0]["table_name"], "中间件清单")
        second = self.client.get(path, params=base + [("source_type", "api"), ("source_type", "direct"), ("limit", 1), ("offset", 1)]).json()
        self.assertEqual(second["total"], 2)
        self.assertEqual(second["items"][0]["request_id"], long_request)
        combined = self.client.get(path, params=base + [("source_type", "api"), ("source_type", "direct"), ("operation", "api_update"), ("operation", "direct_update"), ("request_id", long_request)]).json()
        self.assertEqual(combined["total"], 1)
        for extra in ([('source_type', 'api'), ('operation', 'import_update')], [('operator', '张')], [('request_id', "' OR 1=1 --")]):
            self.assertEqual(self.client.get(path, params=base + extra).json()["total"], 0)
        self.assertEqual(self.client.get(path, params=base + [("source_type", "direct"), ("source_type", "direct")]).json()["total"], 1)
        self.assertEqual(self.client.get(path, params={"system_id": self.system.id, "field_code": "listen_port"}).status_code, 200)
        self.assertEqual(self.client.get(path, params={"system_id": self.system.id + 999999}).json()["total"], 0)
        self.assertEqual(self.client.get(path, params={"request_id": long_request}).json()["total"], 1)
        for params in ({"review_domain": "bad"}, {"table_code": "bad"}, {"review_domain": "S-OS", "table_code": "middleware"}):
            response = self.client.get(path, params=params)
            self.assertEqual(response.status_code, 422)
            self.assertIsInstance(response.json()["detail"], dict)

    def test_history_all_operations_and_request_limits(self):
        from typing import get_args
        operations = get_args(api.HistoryOperation)
        self.assertEqual(len(operations), 12)
        self.seed_history([{"operation": operation, "source_type": operation.split("_", 1)[0], "request_id": operation} for operation in operations])
        self.seed_history([{"request_id": "z" * 201}])
        for operation in operations:
            result = self.client.get("/api/asset-ledger/history", params={"system_id": self.system.id, "operation": operation}).json()
            self.assertEqual(result["total"], 2 if operation == "api_update" else 1)
            self.assertEqual(result["items"][0]["operation"], operation)
        self.assertEqual(self.client.get("/api/asset-ledger/history", params={"system_id": self.system.id}).json()["total"], 13)
        self.assertEqual(self.client.get("/api/asset-ledger/history", params={"request_id": "z" * 201}).status_code, 422)
        self.assertEqual(self.client.post(self.path, json=self.payload({"listen_port": "80"}, request="z" * 129)).status_code, 422)

    def test_history_time_boundaries_independent_of_session_timezone(self):
        self.seed_history([
            {"request_id": "before", "created_at": "2026-10-24T15:59:59.999999Z"},
            {"request_id": "start", "created_at": "2026-10-24T16:00:00Z"},
            {"request_id": "last", "created_at": "2026-10-25T15:59:59.999500Z"},
            {"request_id": "end", "created_at": "2026-10-25T15:59:59.999999Z"},
            {"request_id": "after", "created_at": "2026-10-25T16:00:00Z"},
        ])
        def non_utc_session():
            db = self.Session()
            db.execute(text("SET LOCAL TIME ZONE 'America/New_York'"))
            return db
        with patch.object(api, "SessionLocal", non_utc_session):
            for lower, upper in (
                ("2026-10-24T16:00:00", "2026-10-25T15:59:59.999999"),
                ("2026-10-25T00:00:00+08:00", "2026-10-25T23:59:59.999999+08:00"),
                ("2026-10-24T16:00:00", "2026-10-25T23:59:59.999999+08:00"),
                ("2026-10-25T00:00:00+08:00", "2026-10-25T15:59:59.999999"),
            ):
                result = self.client.get("/api/asset-ledger/history", params={"system_id": self.system.id, "from": lower, "to": upper}).json()
                self.assertEqual([row["request_id"] for row in result["items"]], ["end", "last", "start"], result)
                self.assertTrue(all(row["created_at"].endswith(("Z", "+00:00")) for row in result["items"]))

    def test_history_schema_not_ready(self):
        connection = self.engine.connect()
        transaction = connection.begin()
        try:
            connection.execute(text("ALTER TABLE asset.asset_ledger_workbook_instances RENAME TO test_missing_instances"))
            factory = sessionmaker(bind=connection, join_transaction_mode="create_savepoint")
            with patch.object(api, "SessionLocal", factory):
                response = self.client.get("/api/asset-ledger/history")
                self.assertEqual(response.status_code, 503)
                self.assertEqual(response.json()["detail"]["code"], "ASSET_LEDGER_SCHEMA_NOT_READY")
        finally:
            transaction.rollback()
            connection.close()

    def test_history_filters_actual_import_api_and_direct_changes(self):
        row = self.insert()
        run_id = self.make_run([["Nginx", "1.24", None, "80", None, None, None, None, "host01"]])
        self.sync(run_id)
        current = self.client.get(self.path).json()["items"][0]
        changed = self.client.patch(self.path + f'/{row["id"]}', json=self.payload({"listen_port": "8080", "log_path": "/var/log/nginx"}, current["version"]))
        self.assertEqual(changed.status_code, 200)
        with self.engine.begin() as connection:
            for key, value in {"app.operator": "直连维护", "app.source_system": "外部平台", "app.reason": "清理测试登记", "app.expected_version": str(changed.json()["version"]), "app.source_type": "direct"}.items():
                connection.execute(text("SELECT set_config(:key,:value,true)"), {"key": key, "value": value})
            connection.execute(text("DELETE FROM asset.asset_middlewares WHERE id=:id"), {"id": row["id"]})
        for source, operation in (("import", "import_update"), ("api", "api_update"), ("direct", "direct_delete")):
            result = self.client.get("/api/asset-ledger/history", params={"system_id": self.system.id, "table_code": "middleware", "record_id": row["id"], "source_type": source, "operation": operation}).json()
            self.assertGreater(result["total"], 0, result)
            self.assertTrue(all(item["source_type"] == source and item["operation"] == operation for item in result["items"]))
            self.assertTrue(all(item["table_name"] == "中间件清单" for item in result["items"]))
            if source == "direct":
                self.assertTrue(all(item["new_value"] is None for item in result["items"]))

    def test_history_query_plans_at_scale(self):
        with self.engine.begin() as connection:
            connection.execute(text("""
                INSERT INTO asset.asset_change_history
                (system_id,system_name,review_domain,table_code,record_id,record_key,operation,
                 field_code,field_label,old_value,new_value,source_type,operator,source_system,
                 reason,database_role,request_id,version,created_at)
                SELECT :system + ((entry-1)/20000), '性能测试',
                  (ARRAY['B','M','S','S-OS'])[(entry%4)+1],
                  (ARRAY['middleware','cloud_host','os_device'])[(entry%3)+1],
                  entry,'fixture','api_update','listen_port','端口','80','81',
                  (ARRAY['import','api','direct'])[((entry/4)%3)+1],
                  '测试人','性能测试','隔离造数','fixture','load-' || entry,2,
                  timestamptz '2026-01-01 00:00:00Z' + entry * interval '1 second'
                FROM generate_series(1,100000) entry
            """), {"system": self.system.id + 200000})
            connection.execute(text("ANALYZE asset.asset_change_history"))
            predicates = {
                "system_all_domains": "system_id=:system",
                "system_domain_sources": "system_id=:system AND review_domain='B' AND source_type IN ('api','direct')",
                "system_sources": "system_id=:system AND source_type IN ('api','direct')",
                "system_domain_table": "system_id=:system AND review_domain='B' AND table_code='middleware'",
            }
            for label, predicate in predicates.items():
                for kind, query in (("count", "SELECT count(*)"), ("page", "SELECT *")):
                    suffix = "" if kind == "count" else " ORDER BY created_at DESC,id DESC LIMIT 100 OFFSET 0"
                    plan = connection.execute(text(f"EXPLAIN (ANALYZE,BUFFERS,FORMAT JSON) {query} FROM asset.asset_change_history WHERE {predicate}{suffix}"), {"system": self.system.id + 200000}).scalar_one()[0]
                    self.assertGreater(plan["Plan"]["Actual Rows"], 0)
                    print(f'ledger_history_plan case={label} query={kind} rows=100000 execution_ms={plan["Execution Time"]} node={plan["Plan"]["Node Type"]}')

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

    def test_certificate_snapshot_syncs_to_searchable_fixed_table(self):
        headers = [label for label, _ in TABLES["certificate"]["fields"]]
        example = ["【示例】1", "xx.example.com", "单域名", "nginx", "192.0.2.13", "/example/cert.pem", "/example/private.key", "DigiCert", "2026-03-01", "2027-03-01", 115, "手工申请", "示例负责人", None]
        placeholder = ["2", "TBD", "待填写", "xxx", None, None, None, None, None, None, None, None, None, None]
        actual = ["3", "api.example.com", "单域名", "nginx", "10.0.0.5", "/etc/ssl/api.pem", "/etc/ssl/api.key", "DigiCert", "2026-03-01", "2027-03-01", 115, "手工申请", "张三", None]
        with self.Session() as db:
            run = ReviewRun(system_id=self.system.id, run_no=1, domain_run_no=1, review_type="full", status="failed", result_message="测试", domain="B", review_domain="B", system_name="材料原始名", merged_report_json="{}", raw_report_json="{}")
            db.add(run)
            db.flush()
            sheet = {"name": "证书清单", "headers": headers, "rows": [
                {"row_number": 2, "values": example},
                {"row_number": 3, "values": placeholder},
                {"row_number": 4, "values": actual},
            ]}
            snapshot = WorkbookExtraction(system_id=self.system.id, review_run_id=run.id, workbook_type="assets", status="ready", source_run_id=run.id, source_file="8.资产配置管理/8.1 系统资产表.xlsx", sheets_json=json.dumps([sheet]), comparison_json=json.dumps([self.profile("B"), sheet]))
            db.add(snapshot)
            db.commit()
            run_id = run.id
        result = self.sync(run_id)
        certificate_result = next(item for item in result["tables"] if item["table_code"] == "certificate")
        self.assertEqual(certificate_result["status"], "ready")
        self.assertEqual(certificate_result["row_count"], 1)
        path = f"/api/asset-ledger/systems/{self.system.id}/domains/B/tables/certificate/records"
        response = self.client.get(path, params={"keyword": "api.example.com"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["total"], 1)
        record = response.json()["items"][0]
        self.assertEqual(record["domain_name"], "api.example.com")
        self.assertEqual(record["private_key_file_path"], "/etc/ssl/api.key")
        catalog = self.client.get("/api/asset-ledger/table-catalog", params={"domain": "B"}).json()
        table = next(item for item in catalog["tables"] if item["table_code"] == "certificate")
        self.assertTrue(next(field for field in table["fields"] if field["field_code"] == "private_key_file_path")["sensitive"] is False)

    def test_updated_template_fields_sync_to_ledger(self):
        def sheet(code, row_values):
            fields = UPDATED_TEMPLATE_HEADERS.get(code, TABLES[code]["fields"])
            return {"name": TABLES[code]["sheet"], "headers": [label for label, _ in fields],
                    "rows": [{"row_number": 2, "values": [row_values.get(column) for _, column in fields]}]}

        row_values = {
            "system_profile": {"system_name": "隔离台账系统", "business_domain": "B", "architecture": "分层架构", "database_version": "15"},
            "physical_host": {"host_name": "physical-1", "business_ipv4": "10.10.0.1", "mapped_ip": "203.0.113.1",
                              "handover_status": "已交维", "os_kernel_version": "5.14", "disk_type_brand": "SSD"},
            "cloud_host": {"host_name": "cloud-1", "business_ipv4": "10.10.0.2", "mapped_ip": "203.0.113.2",
                           "handover_status": "待交维", "cpu_cores": 8, "memory_gb": 32, "internal_disk_gb": 120},
            "filesystem_plan": {"host_or_group": "physical-1", "mount_path": "/data", "ip_address": "10.10.0.1"},
            "user_plan": {"host_or_group": "cloud-1", "account_name": "app", "ip_address": "10.10.0.2"},
            "middleware": {"middleware_name": "Nginx", "server_name": "10.10.0.1", "listen_port": "80", "middleware_path": "/opt/nginx"},
        }
        with self.Session() as db:
            run = ReviewRun(system_id=self.system.id, run_no=1, domain_run_no=1, review_type="full", status="failed", result_message="测试", domain="B", review_domain="B", system_name="材料原始名", merged_report_json="{}", raw_report_json="{}")
            db.add(run)
            db.flush()
            sheets = [sheet(code, values) for code, values in row_values.items() if code != "system_profile"]
            comparison = [*sheets, sheet("system_profile", row_values["system_profile"])]
            snapshot = WorkbookExtraction(system_id=self.system.id, review_run_id=run.id, workbook_type="assets", status="ready", source_run_id=run.id,
                source_file="8.资产配置管理/8.1 系统资产表.xlsx", sheets_json=json.dumps(sheets), comparison_json=json.dumps(comparison))
            db.add(snapshot)
            db.commit()
            run_id = run.id

        result = self.sync(run_id)
        statuses = {item["table_code"]: item["status"] for item in result["tables"]}
        for code, expected in row_values.items():
            with self.subTest(table=code):
                self.assertEqual(statuses[code], "ready")
                response = self.client.get(self.path.replace("middleware", code))
                self.assertEqual(response.status_code, 200, response.text)
                records = response.json()["items"]
                self.assertEqual(len(records), 1)
                for column, value in expected.items():
                    self.assertEqual(records[0][column], str(value))
                if code == "cloud_host":
                    self.assertEqual(float(records[0]["memory_gb_number"]), 32)
                    self.assertIsNone(records[0]["specification"])

    def test_old_template_middleware_sheet_still_syncs_with_empty_path(self):
        run_id = self.make_run([["Nginx", "1.2", None, "80", None, "systemctl start nginx", None, "/var/log/nginx", "host01"]])
        result = self.sync(run_id)
        state = next(item for item in result["tables"] if item["table_code"] == "middleware")
        self.assertEqual(state["status"], "ready")
        row = self.client.get(self.path).json()["items"][0]
        self.assertIsNone(row["middleware_path"])
        self.assertEqual(row["log_path"], "/var/log/nginx")

    def test_asset_columns_and_catalog_migration(self):
        database = "review_test_ledger_upgrade_" + uuid4().hex
        with self.admin.connect() as connection:
            connection.exec_driver_sql(f'CREATE DATABASE "{database}"')

        def drop_database():
            with self.admin.connect() as connection:
                connection.exec_driver_sql(f'DROP DATABASE "{database}"')

        self.addCleanup(drop_database)
        engine = create_engine(self.admin.url.set(database=database), hide_parameters=True)
        self.addCleanup(engine.dispose)
        with engine.begin() as connection:
            migration = migration_config()
            migration.attributes["connection"] = connection
            command.upgrade(migration, "20261026_01")
        upgrade_schema(engine)
        with engine.connect() as connection:
            columns = set(connection.execute(text("SELECT table_name,column_name FROM information_schema.columns WHERE table_schema='asset' AND table_name IN ('asset_physical_hosts','asset_cloud_hosts','asset_middlewares')")).all())
            catalog = set(connection.execute(text("SELECT table_code,field_code,field_label FROM asset.asset_field_catalog WHERE (table_code,field_code) IN (('physical_host','handover_status'),('physical_host','mapped_ip'),('cloud_host','handover_status'),('cloud_host','mapped_ip'),('middleware','middleware_path'))")).all())
        self.assertIn(("asset_physical_hosts", "handover_status"), columns)
        self.assertIn(("asset_physical_hosts", "mapped_ip"), columns)
        self.assertIn(("asset_cloud_hosts", "handover_status"), columns)
        self.assertIn(("asset_cloud_hosts", "mapped_ip"), columns)
        self.assertIn(("asset_middlewares", "middleware_path"), columns)
        self.assertIn(("asset_cloud_hosts", "memory_gb"), columns)
        self.assertIn(("asset_cloud_hosts", "memory_gb_number"), columns)
        self.assertEqual(catalog, {("physical_host", "handover_status", "交维情况"), ("physical_host", "mapped_ip", "映射IP"), ("cloud_host", "handover_status", "交维情况"), ("cloud_host", "mapped_ip", "映射IP"), ("middleware", "middleware_path", "中间件路径")})
        with engine.connect() as connection:
            newer_fields = set(connection.execute(text("SELECT table_code,field_code FROM asset.asset_field_catalog WHERE (table_code,field_code) IN (('system_profile','architecture'),('cloud_host','memory_gb'),('filesystem_plan','ip_address'))")).all())
        self.assertEqual(newer_fields, {("system_profile", "architecture"), ("cloud_host", "memory_gb"), ("filesystem_plan", "ip_address")})

    def test_legacy_host_headers_import_without_handover_status(self):
        sheets = []
        for code, name, ip in (("physical_host", "旧物理机", "10.20.0.1"), ("cloud_host", "旧云主机", "10.20.0.2")):
            fields = next(variant for variant in HEADER_VARIANTS[code] if all(column not in {"handover_status", "mapped_ip"} for _, column in variant))
            data = {"host_name": name, "business_ipv4": ip}
            sheets.append({"name": TABLES[code]["sheet"], "headers": [label for label, _ in fields],
                           "rows": [{"row_number": 2, "values": [data.get(column) for _, column in fields]}]})
        with self.Session() as db:
            run = ReviewRun(system_id=self.system.id, run_no=1, domain_run_no=1, review_type="full", status="failed", result_message="测试", domain="B", review_domain="B", system_name="材料原始名", merged_report_json="{}", raw_report_json="{}")
            db.add(run)
            db.flush()
            snapshot = WorkbookExtraction(system_id=self.system.id, review_run_id=run.id, workbook_type="assets", status="ready", source_run_id=run.id,
                source_file="8.资产配置管理/8.1 系统资产表.xlsx", sheets_json=json.dumps(sheets), comparison_json=json.dumps([self.profile("B"), *sheets]))
            db.add(snapshot)
            db.commit()
            run_id = run.id

        self.sync(run_id)
        for code in ("physical_host", "cloud_host"):
            response = self.client.get(f"/api/asset-ledger/systems/{self.system.id}/domains/B/tables/{code}/records")
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()["items"][0]["handover_status"], None)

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
            profile_headers = [label for label, _ in HEADER_VARIANTS["system_profile"][0]]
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
            with self.assertRaises(DBAPIError) as rejected:
                with external_engine.begin() as connection:
                    self.assertTrue(connection.execute(text("SELECT has_schema_privilege(current_user,'asset','USAGE')")).scalar_one())
                    connection.execute(text("INSERT INTO asset.asset_change_history DEFAULT VALUES"))
            self.assertEqual(rejected.exception.orig.sqlstate, "42501")
            self.assertIn("asset_change_history", str(rejected.exception.orig))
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
