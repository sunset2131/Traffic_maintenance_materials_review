"""Regression tests for read-only asset search after retiring conversations."""
import tempfile
import unittest
import sys
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from db.models import AssetIndex, Base, ReviewRun, System, WorkbookExtraction
from services.asset_common import decode, encode, scrub
from services.asset_index import build_assets, ensure_indexes
from services.asset_search import search_assets
import asset_router


class AssetTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.engine = create_engine("sqlite:///" + (Path(self.directory.name) / "test.db").as_posix(), connect_args={"check_same_thread": False})

        @event.listens_for(self.engine, "connect")
        def foreign_keys(connection, record):
            connection.execute("PRAGMA foreign_keys=ON")

        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(self.engine, expire_on_commit=False)

    def tearDown(self):
        self.engine.dispose()
        self.directory.cleanup()

    def seed(self, name="甲系统", domain="B", address="10.252.10.11", port=80, system_id=None, number=1, review_type="full", status="ready", source_id=None, command="systemctl start nginx"):
        with self.Session() as db:
            system = db.get(System, system_id) if system_id else System(system_key=uuid4().hex, system_name=name, normalized_name=name, domain=domain, review_domain=domain)
            if not system_id:
                db.add(system)
                db.flush()
            run = ReviewRun(system_id=system.id, run_no=number, domain_run_no=number, review_type=review_type, status="failed", result_message="测试", domain=domain, review_domain=domain, system_name=name, merged_report_json="{}", raw_report_json="{}")
            db.add(run)
            db.flush()
            sheets = [{"name": "云主机清单", "headers": ["名称", "业务网IPV4", "CPU", "内存"], "rows": [{"row_number": 2, "values": ["host-a", address, "8核", "16GB"]}]}, {"name": "中间件清单", "headers": ["中间件名称", "服务器", "端口", "启动命令", "日志路径", "密码"], "rows": [{"row_number": 2, "values": ["Nginx", "host-a", port, command, "/var/log/nginx", "never-return-this"]}]}]
            db.add(WorkbookExtraction(system_id=system.id, review_run_id=run.id, workbook_type="assets", status=status, source_run_id=source_id or run.id, source_file="8.1 系统资产表.xlsx", sheets_json=encode(sheets), changes_json="{}"))
            db.flush()
            ensure_indexes(db, run_ids=[run.id])
            db.flush()
            index = db.scalar(select(AssetIndex).where(AssetIndex.run_id == run.id))
            build_assets(db, index)
            index.status, index.documents_status = "ready", "ready"
            db.commit()
            return system.id, run.id, index.id

    def test_search_and_index_remain_available_without_conversations(self):
        system, run, _ = self.seed()
        app = FastAPI()
        app.include_router(asset_router.router, prefix="/api")
        self.assertEqual(set(app.openapi()["paths"]), {
            "/api/asset-search", "/api/systems/{system_id}/asset-index",
        })
        with patch.object(asset_router, "factory", return_value=self.Session), TestClient(app) as client:
            self.assertEqual(client.post("/api/asset-qa/conversations", json={}).status_code, 404)
            self.assertEqual(client.get("/api/asset-qa/questions/old").status_code, 404)
            self.assertEqual(client.get(f"/api/systems/{system}/asset-index").json()["system_id"], system)
            params = {"query": "10.252.10.11", "system_id": system, "run_id": run, "limit": 1}
            first = client.get("/api/asset-search", params=params).json()
            second = client.get("/api/asset-search", params={**params, "offset": 1}).json()
            self.assertEqual(first["total"], 2)
            self.assertEqual(len(first["items"]), 1)
            self.assertNotEqual(first["items"], second["items"])
            self.assertNotIn("never-return-this", encode([first, second]))
            self.assertEqual(client.get("/api/asset-search?query=10.252.10.1").json()["total"], 0)

    def test_secret_scrubbing_does_not_remove_ip(self):
        value = scrub({"IP": "10.252.10.11", "密码": "abc", "text": "password=abc\n正常记录"})
        self.assertEqual(value["IP"], "10.252.10.11")
        self.assertNotIn("abc", encode(value))

    def test_index_state_reports_latest_not_yet_indexed(self):
        system, run, index = self.seed()
        with self.Session() as db:
            current = db.get(ReviewRun, run)
            db.add(ReviewRun(system_id=system, run_no=2, domain_run_no=2, review_type="full", status="failed", result_message="测试", domain="B", review_domain="B", system_name="甲系统", merged_report_json="{}", raw_report_json="{}"))
            db.commit()
        with self.Session() as db:
            result = search_assets(db, "10.252.10.11")
        self.assertFalse(result["items"])
        self.assertEqual(result["index_state"][0]["assets_status"], "pending")

    def test_document_archive_overlay_and_credential_filter(self):
        import zipfile
        from services import asset_documents
        root = Path(self.directory.name)
        with zipfile.ZipFile(root / "first.zip", "w") as archive:
            archive.writestr("包装/1.部署/部署.txt", "Nginx 启动命令 old-command")
            archive.writestr("包装/1.部署/日志.txt", "Nginx 日志路径 /var/log/nginx")
            archive.writestr("包装/11.账号/账号.txt", "password=not-return")
        with zipfile.ZipFile(root / "second.zip", "w") as archive:
            archive.writestr("其他包装/1.部署/部署.txt", "Nginx 启动命令 new-command")
            archive.writestr("其他包装/1.部署/旧版说明.DOC", b"not included in this review")
        from test_document_text_service import _text_server, _values, success_response
        with patch.object(asset_documents, "UPLOAD_DIR", root), _text_server() as (url, replies, requests):
            for text in ("Nginx 启动命令 new-command", "Nginx 日志路径 /var/log/nginx"):
                replies[text.encode()] = (200, success_response(text))
            payload = asset_documents.build_document_payload([
                {"run_id": 1, "path": "first.zip"},
                {"run_id": 2, "path": "second.zip"},
            ], settings=_values(url, "test-token"), workspace=root)
        self.assertCountEqual([request[-1] for request in requests], replies.keys())
        text = encode(payload["blocks"])
        self.assertIn("new-command", text)
        self.assertNotIn("old-command", text)
        self.assertIn("/var/log/nginx", text)
        self.assertNotIn("not-return", text)
        self.assertEqual(payload["coverage"]["files"], 4)
        self.assertEqual(payload["coverage"]["errors"], [{
            "file": "其他包装/1.部署/旧版说明.DOC", "source_run_id": 2, "code": "LEGACY_OFFICE_SKIPPED",
        }])

    def test_disabled_feature_returns_503_without_database(self):
        app = FastAPI()
        app.include_router(asset_router.router, prefix="/api")
        with patch.object(asset_router, "ASSET_QA_ENABLED", False), TestClient(app) as client:
            response = client.get("/api/asset-search?query=10.252.10.11")
            self.assertEqual(response.status_code, 503)

    def test_storage_exhaustion_returns_safe_retryable_error(self):
        from sqlalchemy.exc import TimeoutError as DatabaseTimeout
        app = FastAPI()
        app.include_router(asset_router.router, prefix="/api")
        with patch.object(asset_router, "factory", side_effect=DatabaseTimeout("private-connection-details")), TestClient(app) as client:
            response = client.get("/api/asset-search?query=10.252.10.11")
            self.assertEqual(response.status_code, 503)
            self.assertEqual(response.json()["detail"]["code"], "ASSET_STORAGE_BUSY")
            self.assertEqual(response.headers["Retry-After"], "3")
            self.assertNotIn("private-connection-details", response.text)

    def test_hostname_association_uses_batched_queries(self):
        system, run, identifier = self.seed()
        with self.Session() as db:
            workbook = db.scalar(select(WorkbookExtraction))
            sheets = decode(workbook.sheets_json, [])
            for position in range(12):
                host = f"host-{position}"
                sheets[0]["rows"].append({"row_number": position + 3, "values": [host, "10.252.10.11", "8核", "16GB"]})
                sheets[1]["rows"].append({"row_number": position + 3, "values": ["Nginx", host, 80, "nginx", "/logs", ""]})
            workbook.sheets_json = encode(sheets)
            build_assets(db, db.get(AssetIndex, identifier))
            db.commit()
        statements = []

        def track_queries(connection, cursor, statement, parameters, context, executemany):
            if statement.lstrip().upper().startswith("SELECT"):
                statements.append(statement)

        event.listen(self.engine, "before_cursor_execute", track_queries)
        try:
            from services.asset_search import associated_facts
            with self.Session() as db:
                rows, warnings = associated_facts(db, "10.252.10.11", {})
            self.assertEqual(len(rows), 26)
            self.assertFalse(warnings)
            self.assertLessEqual(len(statements), 8)
        finally:
            event.remove(self.engine, "before_cursor_execute", track_queries)

    def test_projection_rebuild_preserves_document_coverage(self):
        system, run, identifier = self.seed()
        with self.Session() as db:
            index = db.get(AssetIndex, identifier)
            index.coverage_json = encode({"documents": {"files": 3, "errors": []}, "truncated": True})
            build_assets(db, index)
            coverage = decode(index.coverage_json)
            self.assertEqual(coverage["documents"]["files"], 3)
            self.assertEqual(coverage["projection_version"], 6)
            self.assertNotIn("truncated", coverage)

    def test_vendor_index_uses_real_field_not_contacts_or_notes(self):
        from services.asset_index import fact_keys
        keys = fact_keys("host", "host-a", {"OS维保厂商": "红帽软件（北京）有限公司", "OS维保厂商\n(联系人/电话)": "其他公司", "备注": "无关公司"})
        self.assertIn(("vendor", "红帽软件(北京)有限公司"), keys)
        self.assertNotIn(("vendor", "其他公司"), keys)
        self.assertNotIn(("vendor", "无关公司"), keys)
