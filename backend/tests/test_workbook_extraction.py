import io
import asyncio
import threading
import time
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook
from sqlalchemy import create_engine, event
import httpx
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from db.models import Base, K8SWorkbookExtraction, ReviewRun, System, WorkbookExtraction
from services import workbook_extraction_service as extraction
from services.asset_ledger.registry import CURRENT_HEADERS
from services.material_workbooks import TEMPLATE_VERSION
import workbook_extraction_router as router_module
from services.monitor_command_service import generate_monitor_commands, monitor_sheet_candidate
from services.workbook_export import build_extractions_xlsx
from pipeline.domain_detector import DomainStructureError, validate_requested_domain


class WorkbookExtractionTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.engine = create_engine(f"sqlite:///{(Path(self.temp.name) / 'extract.db').as_posix()}")
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(self.engine, expire_on_commit=False)

    def tearDown(self):
        self.engine.dispose()
        self.temp.cleanup()

    def test_extracts_fixed_workbook_and_keeps_duplicates(self):
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "接口信息"
        sheet.append(["序号", "接口名称", "接口名称"])
        sheet.append([1, "查询", "查询"])
        sheet.append([1, "查询", "查询"])
        result = extraction.extract_workbooks(self._archive({"1.统一服务台/1.2与其他系统的接口列表.xlsx": self._xlsx(workbook)}), "BM")
        self.assertEqual(result["interfaces"]["status"], "ready")
        self.assertEqual(result["interfaces"]["sheets"][0]["headers"], ["序号", "接口名称", "接口名称"])
        self.assertEqual(len(result["interfaces"]["sheets"][0]["rows"]), 2)
        self.assertEqual(result["assets"]["status"], "missing")
        self.assertEqual(result["k8s"]["status"], "missing")

    def test_filtered_monitor_keeps_sheet_positions_and_legacy_metadata_fallback(self):
        irrelevant = {"name": "参考资料", "headers": ["备注"], "rows": [{"row_number": 2, "values": ["reference"]}]}
        hosts = {"name": "物理主机清单", "headers": ["主机名", "IP地址", "登录端口"],
                 "rows": [{"row_number": 2, "values": ["host", "192.0.2.1", 22]}]}
        with self.Session.begin() as db:
            system = System(system_key="monitor", system_name="monitor", normalized_name="monitor", domain="BM")
            db.add(system)
            db.flush()
            run = self._domain_run(db, system, 1, domain="BM")
            extraction.stage_run_extractions(db, run, {"assets": {"status": "ready", "sheets": [irrelevant, hosts]}})
            system_id, run_id = system.id, run.id
        with self.Session() as db:
            complete = extraction.list_run_extractions(db, system_id, run_id)
            expected = generate_monitor_commands(complete)
        self.assertTrue(any(category["items"] for category in expected["categories"]))
        for metadata in (True, False):
            with self.subTest(has_metadata=metadata), self.Session.begin() as db:
                if not metadata:
                    snapshot = db.query(WorkbookExtraction).filter_by(review_run_id=run_id, workbook_type="assets").one()
                    snapshot.metadata_json = "[]"
                    db.flush()
                filtered = extraction.list_run_extractions(db, system_id, run_id,
                    sheet_filter=monitor_sheet_candidate, keep_sheet_positions=True)
                self.assertEqual(generate_monitor_commands(filtered), expected)
                self.assertFalse(filtered["workbooks"]["assets"]["sheets"][0].get("rows"))
                rows = extraction.list_run_extractions(db, system_id, run_id, workbook_type="assets",
                    sheet_filter=lambda kind, sheet: sheet["name"] == hosts["name"])
                self.assertEqual(rows["workbooks"]["assets"]["sheets"], [complete["workbooks"]["assets"]["sheets"][1]])

    def test_same_domain_retains_snapshot_after_another_domain_is_added(self):
        with self.Session() as db:
            system = System(system_key="sample_BM", system_name="sample", normalized_name="sample", domain="BM")
            db.add(system)
            db.flush()
            bm = self._domain_run(db, system, 1, domain="BM")
            bm_assets = {"assets": {"status": "ready", "sheets": [{"name": "BM主机", "headers": ["主机"], "rows": [{"row_number": 2, "values": ["10.0.0.1"]}]}]}}
            extraction.stage_run_extractions(db, bm, bm_assets)
            db.flush()
            s = self._domain_run(db, system, 2, domain="S")
            extraction.stage_run_extractions(db, s, {"assets": {"status": "missing"}})
            db.flush()
            bm_again = self._domain_run(db, system, 3, domain="BM")
            extraction.stage_run_extractions(db, bm_again, {"assets": {"status": "missing"}})
            db.flush()
            snapshot = extraction.list_run_extractions(db, system.id, bm_again.id)
            self.assertEqual(snapshot["workbooks"]["assets"]["status"], "inherited")

    def test_business_domain_same_but_review_category_changed_has_no_inheritance(self):
        with self.Session() as db:
            system = System(system_key="category", system_name="category", normalized_name="category", domain="S", review_domain="S")
            db.add(system)
            db.flush()
            for number, category in enumerate(("S-OS", "S", "S-OS"), 1):
                run = self._domain_run(db, system, number, domain="S")
                run.review_domain = category
                parsed = {"devices": {"status": "ready", "sheets": [{"name": "设备", "headers": ["IP"], "rows": [{"row_number": 2, "values": ["10.1.2.3"]}]}]}} if number == 1 else {}
                extraction.stage_run_extractions(db, run, parsed)
                db.flush()
            result = extraction.list_run_extractions(db, system.id, run.id)
            self.assertEqual(result["review_domain"], "S-OS")
            self.assertEqual(result["workbooks"]["devices"]["status"], "inherited")

    def test_explicit_inheritance_cannot_cross_category_boundary_or_load_reports(self):
        with self.Session() as db:
            system = System(system_key="boundary", system_name="boundary", normalized_name="boundary", domain="B", review_domain="B")
            db.add(system)
            db.flush()
            first = self._domain_run(db, system, 1, domain="B")
            first.review_domain = "B"
            extraction.stage_run_extractions(db, first, {"assets": {"status": "ready", "sheets": [{"name": "主机", "headers": ["IP"], "rows": [{"row_number": 2, "values": ["10.0.0.1"]}]}]}})
            middle = self._domain_run(db, system, 2, domain="M")
            middle.review_domain = "M"
            current = self._domain_run(db, system, 3, domain="B")
            current.review_domain = "B"
            db.commit()
            system_id, first_id, current_id = system.id, first.id, current.id
        statements = []

        def capture(_connection, _cursor, statement, _parameters, _context, _many):
            statements.append(statement)

        with self.Session() as db:
            current = db.get(ReviewRun, current_id)
            event.listen(self.engine, "before_cursor_execute", capture)
            try:
                extraction.stage_inherited_extractions(db, first_id, current)
                db.flush()
            finally:
                event.remove(self.engine, "before_cursor_execute", capture)
            self.assertFalse(any("raw_report_json" in statement or "merged_report_json" in statement for statement in statements))
            result = extraction.list_run_extractions(db, system_id, current_id)
            self.assertEqual(result["workbooks"]["assets"]["status"], "inherited")

    def test_explicit_domain_validation_uses_only_exclusive_workbook_evidence(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "package"
            (root / "5.资产配置管理").mkdir(parents=True)
            (root / "5.资产配置管理" / "5.1 系统资产表.xlsx").write_bytes(b"fixture")
            (root / "4.工程管理").mkdir()
            self.assertEqual(validate_requested_domain(directory, "s")["domain"], "S")
            with self.assertRaises(DomainStructureError) as raised:
                validate_requested_domain(directory, "BM")
            self.assertEqual(raised.exception.code, "REVIEW_DOMAIN_MISMATCH")

    def test_bm_system_asset_inventory_name_is_rejected_for_s_domain(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "广东移动AI应用平台"
            assets_dir = root / "8.资产配置管理"
            assets_dir.mkdir(parents=True)
            (assets_dir / "8.1系统资产清单.xlsx").write_bytes(b"fixture")
            (root / "1.统一服务台").mkdir()

            with self.assertRaises(DomainStructureError) as raised:
                validate_requested_domain(directory, "S")

            self.assertEqual(raised.exception.code, "REVIEW_DOMAIN_MISMATCH")

    def test_bm_directory_signatures_reject_s_domain_with_renamed_workbooks(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "广东移动AI应用平台"
            (root / "1.统一服务台").mkdir(parents=True)
            (root / "3.巡检服务").mkdir()
            (root / "8.资产配置管理").mkdir()
            (root / "8.资产配置管理" / "资产表-新版本.xlsx").write_bytes(b"fixture")

            with self.assertRaises(DomainStructureError) as raised:
                validate_requested_domain(directory, "S")

            self.assertEqual(raised.exception.code, "REVIEW_DOMAIN_MISMATCH")

    def test_unrecognized_legacy_structure_is_not_rejected_as_s_domain(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "legacy-system"
            (root / "服务材料").mkdir(parents=True)
            (root / "服务材料" / "资产清单-旧版.xlsx").write_bytes(b"fixture")

            self.assertEqual(validate_requested_domain(directory, "S")["domain"], "S")

    def test_explicit_domain_validation_rejects_mixed_markers(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "package"
            (root / "5.资产配置管理").mkdir(parents=True)
            (root / "5.资产配置管理" / "5.1 系统资产表.xlsx").write_bytes(b"fixture")
            (root / "11.后台账号").mkdir()
            (root / "11.后台账号" / "11.1 主机账号清单.xlsx").write_bytes(b"fixture")
            with self.assertRaises(DomainStructureError) as raised:
                validate_requested_domain(directory, "S")
            self.assertEqual(raised.exception.code, "REVIEW_DOMAIN_AMBIGUOUS")

    def _domain_run(self, db, system, run_no, domain):
        run = ReviewRun(system_id=system.id, run_no=run_no, domain=domain, system_name=system.system_name, review_type="full", status="failed", result_message="failed", merged_report_json="{}", raw_report_json="{}")
        db.add(run)
        db.flush()
        return run

    def test_extracts_optional_k8s_workbook_with_group_headers_and_examples(self):
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "容器K8S资产清单"
        sheet.append(["环境状态", "集群信息", None, "K8S服务详细信息"])
        sheet.append([None, "集群名称", "命名空间", "服务名称"])
        sheet.append([None, None, None, None])
        sheet.append(["【示例】正式环境", "prod-cluster-01", "business", "example-service"])
        sheet.append(["正式环境", "prod-cluster-02", "orders", "orders-api"])
        for domain in ("BM", "S"):
            with self.subTest(domain=domain):
                path = extraction.TEMPLATES[domain]["k8s"]
                result = extraction.extract_workbooks(self._archive({"system/" + path: self._xlsx(workbook)}), domain)
                self.assertEqual(result["k8s"]["status"], "ready")
                self.assertEqual(result["k8s"]["sheets"][0]["headers"], [None, "集群名称", "命名空间", "服务名称"])
                self.assertEqual(result["k8s"]["sheets"][0]["rows"], [{"row_number": 5, "values": ["正式环境", "prod-cluster-02", "orders", "orders-api"]}])
                self.assertEqual(extraction.extract_workbooks(self._archive({}), domain)["k8s"]["status"], "missing")
        self.assertNotIn("k8s", extraction.extract_workbooks(self._archive({}), "OS"))

    def test_s_k8s_round_snapshots_metadata_rows_export_and_monitor(self):
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "容器K8S资产清单"
        sheet.append(["环境状态", "集群信息", None, "K8S服务详细信息"])
        sheet.append([None, "集群名称", "命名空间", "服务名称"])
        sheet.append(["正式环境", "prod", "orders", "orders-api"])
        path = extraction.TEMPLATES["S"]["k8s"]
        first_parsed = extraction.extract_workbooks(self._archive({path: self._xlsx(workbook)}), "S")
        sheet["D3"] = "orders-api-v2"
        second_parsed = extraction.extract_workbooks(self._archive({path: self._xlsx(workbook)}), "S")
        with self.Session() as db:
            system = System(system_key="k8s_S", system_name="orders", normalized_name="orders", domain="S")
            db.add(system)
            db.flush()
            first = self._run(db, system, 1)
            extraction.stage_run_extractions(db, first, first_parsed)
            db.flush()
            second = self._run(db, system, 2)
            extraction.stage_run_extractions(db, second, second_parsed, first.id)
            db.flush()
            snapshot = extraction.list_run_extractions(db, system.id, second.id)
            self.assertEqual(snapshot["workbooks"]["k8s"]["changes"]["changed"], [sheet.title])
            original = extraction.list_run_extractions(db, system.id, first.id)
            self.assertEqual(original["workbooks"]["k8s"]["sheets"][0]["rows"][0]["values"][-1], "orders-api")
            third = self._run(db, system, 3)
            extraction.stage_run_extractions(db, third, extraction.extract_workbooks(self._archive({}), "S"), second.id)
            db.flush()
            self.assertNotIn("k8s", extraction.list_run_extractions(db, system.id, third.id)["workbooks"])
            fourth = self._run(db, system, 4)
            extraction.stage_inherited_extractions(db, second.id, fourth)
            db.flush()
            self.assertEqual(extraction.list_run_extractions(db, system.id, fourth.id)["workbooks"]["k8s"]["status"], "inherited")
            system.latest_run_id = second.id
            db.commit()
            system_id, run_id = system.id, second.id
        app = FastAPI()
        app.include_router(router_module.router, prefix="/api")
        with patch.object(router_module, "SessionLocal", self.Session), TestClient(app) as client:
            prefix = f"/api/systems/{system_id}/extractions"
            metadata = client.get(prefix + "/metadata").json()["workbooks"]["k8s"]
            self.assertEqual(metadata["source_file"], path)
            self.assertEqual(metadata["sheets"][0]["row_count"], 1)
            self.assertNotIn("rows", metadata["sheets"][0])
            response = client.get(prefix + "/rows", params={"run_id": run_id, "workbook_type": "k8s", "sheet_name": sheet.title, "q": "v2"})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["rows"][0]["values"][-1], "orders-api-v2")
        exported = load_workbook(io.BytesIO(build_extractions_xlsx(snapshot, "orders")))
        self.assertEqual(exported["容器K8S_" + sheet.title]["D2"].value, "orders-api-v2")
        exported.close()
        monitors = generate_monitor_commands(snapshot)
        container = next(category for category in monitors["categories"] if category["key"] == "container")
        self.assertEqual(container["items"][0]["target"]["service_name"], "orders-api-v2")

    def test_archive_size_limits_accept_large_docs_and_keep_safety_bounds(self):
        workbook = Workbook()
        workbook.active.title = "接口信息"
        workbook.active.append(["接口名称", "URL/地址"])
        workbook.active.append(["健康检查", "https://example.com/health"])
        files = {extraction.TEMPLATES["S"]["interfaces"]: self._xlsx(workbook)}
        files.update({f"document-{number}.docx": b"fixture" for number in range(6)})
        archive_bytes = self._archive(files)
        original_infolist = zipfile.ZipFile.infolist

        def sized_members(archive):
            members = original_infolist(archive)
            for member in members:
                if member.filename.endswith(".docx"):
                    member.file_size = document_sizes[int(member.filename[9:-5])]
            return members

        self.assertEqual(extraction.MAX_MEMBER_BYTES, 100 * 1024 * 1024)
        self.assertEqual(extraction.MAX_TOTAL_BYTES, 500 * 1024 * 1024)
        for document_sizes, expected in (
            ([70 * 1024 * 1024] * 6, "ready"),
            ([101 * 1024 * 1024] + [1] * 5, "failed"),
            ([90 * 1024 * 1024] * 6, "failed"),
        ):
            with self.subTest(document_sizes=document_sizes), patch.object(
                zipfile.ZipFile, "infolist", sized_members
            ):
                result = extraction.extract_workbooks(archive_bytes, "S")
            self.assertEqual(result["interfaces"]["status"], expected)
            if expected == "failed":
                self.assertEqual(result["interfaces"]["error_code"], "ARCHIVE_EXPANSION_LIMIT")

    def test_asset_system_info_is_summary_input_not_render_sheet(self):
        workbook = Workbook()
        info = workbook.active
        info.title = "系统信息"
        info.append(["系统名称", "系统概述"])
        info.append(["订单系统", "订单处理"])
        info.append([])
        info.append(["层级", "负责人"])
        info.append(["应用层", "张三"])
        table = workbook.create_sheet("中间件清单")
        table.append(["中间件名称", "端口"])
        table.append(["Nginx", 443])
        guide = workbook.create_sheet("填写说明")
        guide.append(["说明"])
        guide.append(["这是模板描述"])
        parsed = extraction.parse_workbook(self._xlsx(workbook), "assets", "asset.xlsx")
        self.assertEqual([sheet["name"] for sheet in parsed["sheets"]], ["中间件清单", "填写说明"])
        summary = json.loads(parsed["summary_input"])
        self.assertEqual(summary[0]["section"], "system")
        self.assertEqual(summary[1]["section"], "operations")
        self.assertNotIn("填写说明", [section.get("sheet") for section in summary])

    def test_asset_example_rows_are_extracted_but_not_summarized(self):
        workbook = Workbook()
        info = workbook.active
        info.title = "系统信息"
        info.append(["系统名称"])
        info.append(["订单"])
        assets = workbook.create_sheet("物理主机清单")
        assets.append(["主机名", "用途"])
        assets.append(["【示例】主机名", "示例用途"])
        assets.append(["real-host", "生产业务"])
        parsed = extraction.parse_workbook(self._xlsx(workbook), "assets", "asset.xlsx")
        self.assertEqual(len(parsed["sheets"][0]["rows"]), 2)
        summary = json.loads(parsed["summary_input"])
        host_section = next(section for section in summary if section.get("sheet") == "物理主机清单")
        self.assertEqual(host_section["rows"], [["real-host", "生产业务"]])

    def test_diff_ignores_order_but_counts_duplicate_changes(self):
        previous = [{"name": "接口", "headers": ["name"], "rows": [{"values": ["A"]}, {"values": ["B"]}]}]
        reordered = [{"name": "接口", "headers": ["name"], "rows": [{"values": ["B"]}, {"values": ["A"]}]}]
        self.assertEqual(extraction.compare_sheets(previous, reordered, 1)["status"], "unchanged")
        duplicated = [{"name": "接口", "headers": ["name"], "rows": [{"values": ["A"]}, {"values": ["A"]}]}]
        self.assertEqual(extraction.compare_sheets(previous, duplicated, 1)["changed"], ["接口"])

    def test_stages_new_snapshot_and_inherits_omitted_workbook(self):
        with self.Session() as db:
            system = System(system_key="w_BM", system_name="w", normalized_name="w", domain="BM")
            db.add(system)
            db.flush()
            first = self._run(db, system, 1)
            parsed = {"interfaces": {"status": "ready", "source_file": "i.xlsx", "sheets": [{"name": "接口", "headers": ["name"], "rows": [{"row_number": 2, "values": ["A"]}]}]}, "assets": {"status": "missing"}}
            extraction.stage_run_extractions(db, first, parsed)
            db.flush()
            second = self._run(db, system, 2)
            extraction.stage_run_extractions(db, second, {"interfaces": {"status": "missing"}, "assets": {"status": "missing"}}, first.id)
            db.flush()
            inherited = db.query(WorkbookExtraction).filter_by(review_run_id=second.id, workbook_type="interfaces").one()
            self.assertEqual(inherited.status, "inherited")
            self.assertEqual(inherited.source_run_id, first.id)
            self.assertEqual(json.loads(inherited.sheets_json)[0]["rows"][0]["values"], ["A"])

    def test_optional_k8s_is_not_returned_when_absent_but_is_inherited_for_recheck(self):
        with self.Session() as db:
            system = System(system_key="k8s_BM", system_name="k8s", normalized_name="k8s", domain="BM")
            db.add(system)
            db.flush()
            first = self._run(db, system, 1)
            parsed = {"k8s": {"status": "ready", "source_file": "8.2 容器K8S资产表.xlsx", "sheets": [{"name": "容器", "headers": ["服务名称"], "rows": [{"row_number": 3, "values": ["api"]}]}]}}
            extraction.stage_run_extractions(db, first, parsed)
            db.flush()
            second = self._run(db, system, 2)
            extraction.stage_run_extractions(db, second, {"k8s": {"status": "missing"}})
            db.flush()
            self.assertNotIn("k8s", extraction.list_run_extractions(db, system.id, second.id)["workbooks"])
            explicit_missing_run = self._run(db, system, 3)
            extraction.stage_run_extractions(db, explicit_missing_run, {"k8s": {"status": "missing"}}, inherit_from_run_id=first.id)
            db.flush()
            self.assertNotIn("k8s", extraction.list_run_extractions(db, system.id, explicit_missing_run.id)["workbooks"])
            third = self._run(db, system, 4)
            extraction.stage_run_extractions(db, third, {}, inherit_from_run_id=first.id)
            db.flush()
            inherited = db.query(K8SWorkbookExtraction).filter_by(review_run_id=third.id).one()
            self.assertEqual(inherited.status, "inherited")
            self.assertEqual(inherited.source_run_id, first.id)

    def test_current_recheck_does_not_use_old_target_as_evidence(self):
        with self.Session() as db:
            system = System(system_key="current_partial_B", system_name="current", normalized_name="current", domain="B")
            db.add(system)
            db.flush()
            first = self._run(db, system, 1)
            ready = {"status": "ready", "sheets": []}
            extraction.stage_run_extractions(db, first, {"interfaces": ready, "assets": ready})
            db.flush()
            second = self._run(db, system, 2)
            prepared = extraction.prepare_run_extractions(db, second, {"interfaces": {"status": "missing"}},
                                                          first.id, template_version=extraction.TEMPLATE_VERSION)
            snapshot = {item.workbook_type: item for item in prepared}
            self.assertEqual(snapshot["interfaces"].status, "missing")
            self.assertIsNone(snapshot["interfaces"].source_run_id)
            self.assertEqual(snapshot["assets"].status, "inherited")
            self.assertEqual(snapshot["assets"].source_run_id, first.id)

    def test_api_hides_cross_system_run(self):
        with self.Session() as db:
            first = System(system_key="one_BM", system_name="one", normalized_name="one", domain="BM")
            second = System(system_key="two_BM", system_name="two", normalized_name="two", domain="BM")
            db.add_all([first, second])
            db.flush()
            run = self._run(db, first, 1)
            second_id, run_id = second.id, run.id
            db.commit()
        app = FastAPI()
        app.include_router(router_module.router, prefix="/api")
        with patch.object(router_module, "SessionLocal", self.Session), TestClient(app) as client:
            response = client.get(f"/api/systems/{second_id}/extractions", params={"run_id": run_id})
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["detail"]["code"], "REVIEW_RUN_NOT_FOUND")

    def test_paged_snapshot_preserves_rows_search_and_light_summary_queries(self):
        with self.Session() as db:
            system = System(system_key="paged", system_name="paged", normalized_name="paged", domain="BM")
            db.add(system)
            db.flush()
            run = self._run(db, system, 1)
            rows = [{"row_number": number + 2, "values": ["重复接口" if number < 2 else f"host-{number}", {"formula": "=SUM(1,2)"}]} for number in range(250)]
            parsed = {"interfaces": {"status": "ready", "sheets": [{"name": "接口/清单", "headers": ["名称", "值"], "rows": rows}]}, "assets": {"status": "ready", "sheets": [], "summary_input": "[]"}}
            extraction.stage_run_extractions(db, run, parsed)
            system.latest_run_id = run.id
            db.commit()
            system_id, run_id = system.id, run.id
        app = FastAPI()
        app.include_router(router_module.router, prefix="/api")
        statements = []

        @event.listens_for(self.engine, "after_cursor_execute")
        def collect(connection, cursor, statement, parameters, context, executemany):
            statements.append(statement)

        with patch.object(router_module, "SessionLocal", self.Session), TestClient(app) as client:
            prefix = f"/api/systems/{system_id}/extractions"
            metadata = client.get(prefix + "/metadata").json()
            sheet = metadata["workbooks"]["interfaces"]["sheets"][0]
            self.assertEqual(sheet["row_count"], 250)
            self.assertNotIn("rows", sheet)
            self.assertNotIn("k8s", metadata["workbooks"])
            params = {"run_id": run_id, "workbook_type": "interfaces", "sheet_name": "接口/清单", "offset": 100, "limit": 100}
            page = client.get(prefix + "/rows", params=params).json()
            self.assertEqual(page["rows"], rows[100:200])
            self.assertEqual(page["total"], 250)
            filtered = client.get(prefix + "/rows", params={**params, "offset": 0, "q": "重复接口"}).json()
            self.assertEqual(filtered["rows"], rows[:2])
            formula = client.get(prefix + "/rows", params={**params, "q": "sum"}).json()
            self.assertEqual(formula["total"], 250)
            self.assertEqual(client.get(prefix + "/rows", params={**params, "limit": 201}).status_code, 422)
            self.assertEqual(client.get(prefix + "/rows", params={**params, "sheet_name": "不存在"}).status_code, 404)
            statements.clear()
            summary = client.get(prefix + "/assets-summary").json()
            self.assertEqual(summary["review_run_id"], run_id)
            self.assertEqual(summary["summary"]["status"], "pending")
            self.assertFalse(any("sheets_json" in statement or "comparison_json" in statement or "summary_input_json" in statement for statement in statements))
            full = client.get(prefix).json()
            self.assertEqual(full["workbooks"]["interfaces"]["sheets"][0]["rows"], rows)

    def test_legacy_header_view_aligns_metadata_rows_and_preserves_original(self):
        old_headers = ["名称", "规格", "交维情况", "登录端口", "业务网IPV4"]
        formula = {"formula": "=A2", "cached": False}
        rows = [
            {"row_number": 2, "values": ["cloud-1", "8C16G", False, 0, formula]},
            {"row_number": 3, "values": ["sample", "【示例】", None, None, None]},
        ]
        with self.Session() as db:
            system = System(system_key="legacy-columns", system_name="旧表头", normalized_name="旧表头", domain="B")
            db.add(system)
            db.flush()
            run = self._domain_run(db, system, 1, "B")
            extraction.stage_run_extractions(db, run, {"assets": {"status": "ready", "sheets": [
                {"name": "云主机清单", "headers": old_headers, "rows": rows},
                {"name": "物理主机清单", "headers": ["主机名", "物理机"], "rows": []},
            ]}})
            db.commit()
            system_id, run_id = system.id, run.id
        app = FastAPI()
        app.include_router(router_module.router, prefix="/api")
        statements = []

        @event.listens_for(self.engine, "after_cursor_execute")
        def collect(connection, cursor, statement, parameters, context, executemany):
            statements.append(statement)

        with patch.object(router_module, "SessionLocal", self.Session), TestClient(app) as client:
            prefix = f"/api/systems/{system_id}/extractions"
            params = {"run_id": run_id, "header_view": "current"}
            metadata = client.get(prefix + "/metadata", params=params).json()
            self.assertFalse(any("sheets_json" in sql or "comparison_json" in sql for sql in statements))
            cloud, physical = metadata["workbooks"]["assets"]["sheets"]
            self.assertEqual(physical["row_count"], 0)
            self.assertIn("物理机型号", physical["headers"])
            params.update(workbook_type="assets", sheet_name="云主机清单")
            formatted = client.get(prefix + "/rows", params=params).json()
            self.assertTrue(cloud["headers_projected"] and formatted["headers_projected"])
            self.assertEqual(cloud["headers"], formatted["headers"])
            self.assertEqual(formatted["rows"][0]["row_number"], 2)
            values = dict(zip(formatted["headers"], formatted["rows"][0]["values"]))
            self.assertEqual(values["名称"], "cloud-1")
            self.assertEqual(values["业务网IPV4"], formula)
            self.assertIs(values["交维情况"], False)
            self.assertEqual(values["登录端口"], 0)
            self.assertIsNone(values["资源池"])
            self.assertTrue(formatted["rows"][1]["is_sample"])
            self.assertEqual(client.get(prefix + "/rows", params={**params, "q": "8C16G"}).json()["total"], 0)
            params.pop("header_view")
            original = client.get(prefix + "/rows", params=params).json()
            self.assertEqual(original["headers"], old_headers)
            self.assertEqual(original["rows"], rows)
            self.assertEqual(client.get(prefix + "/rows", params={**params, "header_view": "unknown"}).status_code, 422)
            export = client.get(prefix + ".xlsx", params={"run_id": run_id})
            with io.BytesIO(export.content) as data:
                workbook = load_workbook(data, read_only=True)
                self.assertEqual(list(next(workbook.worksheets[1].values)), old_headers)
                workbook.close()

    def test_legacy_header_view_aligns_multi_domain_groups_before_paging(self):
        current = list(reversed(CURRENT_HEADERS["physical_host"]))
        with self.Session() as db:
            system = System(system_key="merged-legacy-columns", system_name="多域表头", normalized_name="多域表头", domain="B")
            db.add(system)
            db.flush()
            b_run = self._domain_run(db, system, 1, "B")
            extraction.stage_run_extractions(db, b_run, prepared=extraction.prepare_run_extractions(db, b_run, {
                "assets": {"status": "ready", "sheets": [
                    {"name": "物理主机清单", "headers": [label for label, _ in current], "rows": [
                        {"row_number": 5, "values": [{"physical_machine": "型号 B", "resource_pool": "资源池 B"}.get(field) for _, field in current]},
                    ]},
                    {"name": "云主机清单", "headers": ["名称", "无法确认的列"], "rows": [{"row_number": 2, "values": ["B", "原值"]}]},
                ]},
            }, template_version=TEMPLATE_VERSION))
            db.flush()
            s_run = self._domain_run(db, system, 2, "S")
            extraction.stage_run_extractions(db, s_run, {"assets": {"status": "ready", "sheets": [
                {"name": "物理主机清单", "headers": ["主机名", "物理机"], "rows": [{"row_number": 8, "values": ["S", "型号 S"]}]},
                {"name": "云主机清单", "headers": ["名称", "规格"], "rows": [{"row_number": 2, "values": ["S", "旧规格"]}]},
            ]}})
            db.commit()
            system_id, b_id, s_id = system.id, b_run.id, s_run.id
        app = FastAPI()
        app.include_router(router_module.router, prefix="/api")
        with patch.object(router_module, "SessionLocal", self.Session), TestClient(app) as client:
            prefix = f"/api/systems/{system_id}/extractions"
            scope = {"review_domain": "all", "header_view": "current"}
            metadata = client.get(prefix + "/metadata", params=scope).json()
            physical, cloud = metadata["workbooks"]["assets"]["sheets"]
            params = {**scope, "workbook_type": "assets", "sheet_name": "物理主机清单"}
            merged = client.get(prefix + "/rows", params=params).json()
            self.assertEqual(physical["headers"], merged["headers"])
            self.assertEqual([row["source_run_id"] for row in merged["rows"]], [b_id, s_id])
            self.assertEqual([row["row_number"] for row in merged["rows"]], [5, 8])
            self.assertEqual([row["values"][merged["headers"].index("物理机型号")] for row in merged["rows"]], ["型号 B", "型号 S"])
            filtered = client.get(prefix + "/rows", params={**params, "source_review_domain": "S", "q": "型号 S", "limit": 1}).json()
            self.assertEqual(filtered["rows"], merged["rows"][1:])
            self.assertEqual(cloud["headers"], ["名称", "无法确认的列", "规格"])
            self.assertNotIn("headers_projected", cloud)
            params = {key: value for key, value in params.items() if key != "review_domain"}
            single = client.get(prefix + "/rows", params={**params, "run_id": b_id}).json()
            self.assertEqual(single["headers"], [label for label, _ in current])
            self.assertNotIn("headers_projected", single)

    def test_legacy_header_view_keeps_os_devices_and_ambiguous_columns(self):
        legacy_device = {"name": "交维设备清单", "headers": ["主机名", "业务IP"], "rows": [{"row_number": 2, "values": ["os-1", "10.0.0.1"]}]}
        account = {"name": "主机账号清单", "headers": ["主机IP", "用户名", "用途"], "rows": [{"row_number": 2, "values": ["10.0.0.1", "ops", "巡检"]}]}
        duplicate = {"name": "文件系统规划", "headers": ["主机名/主机组", "挂载点&目录", "挂载点&目录"], "rows": []}
        with self.Session() as db:
            system = System(system_key="os-legacy-columns", system_name="旧 OS 清单", normalized_name="旧 OS 清单", domain="S", review_domain="S-OS")
            db.add(system)
            db.flush()
            run = self._domain_run(db, system, 1, "S")
            run.review_domain = "S-OS"
            extraction.stage_run_extractions(db, run, {
                "devices": {"status": "ready", "sheets": [legacy_device, duplicate]},
                "accounts": {"status": "ready", "sheets": [account]},
            })
            db.flush()
            result = extraction.list_run_extractions(db, system.id, run.id, header_view="current")["workbooks"]
        self.assertEqual(result["devices"]["sheets"], [legacy_device, duplicate])
        accounts, = result["accounts"]["sheets"]
        values = dict(zip(accounts["headers"], accounts["rows"][0]["values"]))
        self.assertEqual((values["IP"], values["用户名"], values["路径目录"]), ("10.0.0.1", "ops", None))

    def test_large_snapshot_serializes_in_worker_while_queries_respond(self):
        from contextlib import nullcontext
        from fastapi.responses import JSONResponse
        snapshot = {"system_id": 1, "review_run_id": 1, "run_no": 1, "workbooks": {"interfaces": {"sheets": [{"name": "接口", "headers": [f"column-{number}" for number in range(10)], "rows": [{"row_number": number + 2, "values": [f"value-{number}" for column in range(10)]} for number in range(50000)]}]}}}
        app = FastAPI()
        app.include_router(router_module.router, prefix="/api")

        @app.get("/query")
        async def query():
            return {"ok": True}

        serialization_threads = []

        def response(content, **kwargs):
            serialization_threads.append(threading.current_thread().name)
            return JSONResponse(content, **kwargs)

        async def exercise():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                full = asyncio.create_task(client.get("/api/systems/1/extractions"))
                latencies = []
                while not full.done():
                    started = time.monotonic()
                    result = await client.get("/query")
                    latencies.append(time.monotonic() - started)
                    self.assertEqual(result.status_code, 200)
                    await asyncio.sleep(0.005)
                result = await full
                self.assertEqual(result.status_code, 200)
                self.assertGreater(len(result.content), 5000000)
                self.assertLess(max(latencies), 0.5)
                print(f"large_snapshot_bytes={len(result.content)} max_query_ms={max(latencies) * 1000:.1f}")

        snapshot.update(domain="B", review_domain="B", system_type="应用系统")
        with patch.object(router_module, "SessionLocal", return_value=nullcontext(None)), patch.object(router_module, "list_run_extractions", return_value=snapshot), patch.object(router_module, "JSONResponse", side_effect=response):
            asyncio.run(exercise())
        self.assertTrue(all(name.startswith("api-heavy") for name in serialization_threads))

    def test_k8s_metadata_query_does_not_read_full_workbook(self):
        with self.Session() as db:
            system = System(system_key="metadata-k8s", system_name="metadata-k8s", normalized_name="metadata-k8s", domain="B", review_domain="B")
            db.add(system)
            db.flush()
            run = self._run(db, system, 1)
            extraction.stage_run_extractions(db, run, {"k8s": {"status": "ready", "sheets": [{"name": "容器", "headers": ["名称"], "rows": [{"row_number": 3, "values": ["api"]}]}]}})
            system.latest_run_id = run.id
            db.commit()
            system_id = system.id
        statements = []

        def capture(_connection, _cursor, statement, _parameters, _context, _many):
            statements.append(statement)

        with self.Session() as db:
            event.listen(self.engine, "before_cursor_execute", capture)
            try:
                result = extraction.list_run_extractions(db, system_id, metadata_only=True)
            finally:
                event.remove(self.engine, "before_cursor_execute", capture)
            self.assertEqual(result["workbooks"]["k8s"]["sheets"][0]["row_count"], 1)
            self.assertFalse(any("sheets_json" in statement or "comparison_json" in statement or "changes_json" in statement for statement in statements))

    def test_existing_database_initialization_creates_snapshot_tables(self):
        from sqlalchemy import inspect
        import db.init_db as init_db_module

        with self.engine.begin() as connection:
            connection.exec_driver_sql("DROP TABLE workbook_extractions")
        with patch.object(init_db_module, "engine", self.engine), patch.object(init_db_module, "DATABASE_PATH", Path(self.temp.name) / "extract.db"):
            init_db_module.init_db()
            init_db_module.init_db()
        tables = inspect(self.engine).get_table_names()
        self.assertIn("workbook_extractions", tables)
        self.assertIn("systems", tables)

    def test_existing_snapshot_table_gets_new_columns_without_data_loss(self):
        from sqlalchemy import inspect, text
        import db.init_db as init_db_module

        with self.engine.begin() as connection:
            connection.execute(text("DROP TABLE workbook_extractions"))
            connection.execute(text("CREATE TABLE workbook_extractions (id INTEGER PRIMARY KEY, system_id INTEGER NOT NULL, review_run_id INTEGER NOT NULL, workbook_type VARCHAR(16) NOT NULL, status VARCHAR(16) NOT NULL, source_run_id INTEGER, source_file VARCHAR(1024), sheets_json TEXT NOT NULL DEFAULT '[]', changes_json TEXT NOT NULL DEFAULT '{}', error_code VARCHAR(64), error_message VARCHAR(500), summary_status VARCHAR(16), summary_text TEXT, summary_input_json TEXT, summary_input_truncated BOOLEAN NOT NULL DEFAULT 0, summary_input_hash VARCHAR(64), summary_model VARCHAR(255), summary_prompt_version VARCHAR(64), summary_attempt_count INTEGER NOT NULL DEFAULT 0, summary_next_attempt_at DATETIME, summary_lease_expires_at DATETIME, summary_error_code VARCHAR(64), summary_error VARCHAR(500), summary_generated_at DATETIME, created_at DATETIME NOT NULL)"))
        with self.Session() as db:
            system = System(system_key="migrate_BM", system_name="migrate", normalized_name="migrate", domain="BM")
            db.add(system)
            db.flush()
            run = self._run(db, system, 1)
            db.execute(text("INSERT INTO workbook_extractions (system_id, review_run_id, workbook_type, status, sheets_json, changes_json, summary_input_truncated, summary_attempt_count, created_at) VALUES (:system_id, :run_id, 'interfaces', 'ready', :sheets, '{}', 0, 0, CURRENT_TIMESTAMP)"), {"system_id": system.id, "run_id": run.id, "sheets": "[{\"name\":\"接口\"}]"})
            db.commit()
            run_id = run.id
        with patch.object(init_db_module, "engine", self.engine), patch.object(init_db_module, "DATABASE_PATH", Path(self.temp.name) / "extract.db"):
            init_db_module.init_db()
            init_db_module.init_db()
        columns = {column["name"] for column in inspect(self.engine).get_columns("workbook_extractions")}
        self.assertTrue({"comparison_json", "summary_inherited", "summary_source_run_id"}.issubset(columns))
        with self.Session() as db:
            row = db.query(WorkbookExtraction).filter_by(review_run_id=run_id).one()
            self.assertEqual(row.sheets_json, "[{\"name\":\"接口\"}]")
            self.assertEqual(row.comparison_json, "[]")
        self.assertIsNone(extraction.claim_summary(self.Session))

    @staticmethod
    def _run(db, system, run_no):
        run = ReviewRun(system_id=system.id, run_no=run_no, review_type="full", status="failed", result_message="failed", domain=system.domain, system_name=system.system_name, merged_report_json="{}", raw_report_json="{}")
        db.add(run)
        db.flush()
        return run

    def test_errors_preserve_previous_data_as_stale(self):
        with self.Session() as db:
            system = System(system_key="stale_BM", system_name="stale", normalized_name="stale", domain="BM")
            db.add(system)
            db.flush()
            first = self._run(db, system, 1)
            parsed = {"interfaces": {"status": "ready", "sheets": [{"name": "接口", "headers": ["name"], "rows": [{"values": ["A"]}]}]}}
            extraction.stage_run_extractions(db, first, parsed)
            db.flush()
            second = self._run(db, system, 2)
            extraction.stage_run_extractions(db, second, {"interfaces": {"status": "failed", "error_code": "WORKBOOK_INVALID", "error_message": "损坏"}}, first.id)
            db.flush()
            stale = db.query(WorkbookExtraction).filter_by(review_run_id=second.id, workbook_type="interfaces").one()
            self.assertEqual(stale.status, "stale")
            self.assertEqual(stale.error_code, "WORKBOOK_INVALID")
            self.assertEqual(json.loads(stale.sheets_json)[0]["rows"][0]["values"], ["A"])

    def test_sheet_system_info_changes_are_detected(self):
        workbook = Workbook()
        workbook.active.title = "系统信息"
        workbook.active.append(["系统名称"])
        workbook.active.append(["first"])
        workbook.create_sheet("中间件清单").append(["程序"])
        first = extraction.parse_workbook(self._xlsx(workbook), "assets", "asset.xlsx")
        workbook.active["A2"] = "second"
        second = extraction.parse_workbook(self._xlsx(workbook), "assets", "asset.xlsx")
        self.assertEqual(extraction.compare_sheets(first["comparison"], second["comparison"], 1)["changed"], ["系统信息"])

    def test_zero_bool_empty_cells_and_uncached_formula(self):
        workbook = Workbook()
        workbook.active.append(["zero", "bool", "empty", "formula"])
        workbook.active.append([0, False, None, "=1+2"])
        parsed = extraction.parse_workbook(self._xlsx(workbook), "interfaces", "interface.xlsx")
        self.assertEqual(parsed["sheets"][0]["rows"][0]["values"], [0, False, None, {"formula": "=1+2", "cached": False}])

    def test_wrong_domain_unsafe_paths_and_duplicate_files(self):
        workbook = Workbook()
        workbook.active.append(["name"])
        data = self._xlsx(workbook)
        path = extraction.TEMPLATES["BM"]["interfaces"]
        self.assertEqual(extraction.extract_workbooks(self._archive({path: data}), "S")["interfaces"]["status"], "missing")
        self.assertEqual(extraction.extract_workbooks(self._archive({"../" + path: data}), "BM")["interfaces"]["status"], "missing")
        self.assertEqual(extraction.extract_workbooks(self._archive({"first/" + path: data, "second/" + path: data}), "BM")["interfaces"]["status"], "ambiguous")
        spaced_path = path.replace("1.2", "1.2 ")
        self.assertEqual(extraction.extract_workbooks(self._archive({spaced_path: data}), "BM")["interfaces"]["status"], "ready")
        self.assertEqual(extraction.extract_workbooks(self._archive({path: data, spaced_path: data}), "BM")["interfaces"]["status"], "ambiguous")

    def test_dimension_limit(self):
        workbook = Workbook()
        workbook.active.append(["name"])
        workbook.active.append(["row"])
        with patch.object(extraction, "MAX_ROWS", 1):
            with self.assertRaises(extraction.WorkbookExtractionError):
                extraction.parse_workbook(self._xlsx(workbook), "interfaces", "test.xlsx")

    def test_real_bm_and_s_templates(self):
        from material_template_router import TEMPLATE_DIR, TEMPLATES

        for template_id, domain in (("bm-v2.1", "BM"), ("s-v2.1", "S")):
            archive = (TEMPLATE_DIR / TEMPLATES[template_id]["filename"]).read_bytes()
            result = extraction.extract_workbooks(archive, domain, new_review=True)
            self.assertEqual(result["interfaces"]["status"], "ready")
            self.assertEqual(result["assets"]["status"], "ready")
            self.assertEqual(len(result["interfaces"]["sheets"][0]["headers"]), 10)
            names = [sheet["name"] for sheet in result["assets"]["sheets"]]
            self.assertEqual(len(names), 11)
            self.assertIn("设备清单总览", names)
            self.assertNotIn("系统信息", names)
            self.assertEqual(result["k8s"]["status"], "missing")

    def test_downloadable_container_templates(self):
        from material_template_router import TEMPLATE_DIR, TEMPLATES
        for template_id, domain in (("container-v1.2", "BM"), ("s-container-v2.1", "S")):
            with self.subTest(domain=domain):
                archive = (TEMPLATE_DIR / TEMPLATES[template_id]["filename"]).read_bytes()
                result = extraction.extract_workbooks(archive, domain)
                self.assertEqual(result["interfaces"]["status"], "ready")
                self.assertEqual(result["assets"]["status"], "ready")
                self.assertEqual(result["k8s"]["status"], "ready")
                self.assertEqual(result["k8s"]["source_file"], extraction.NEW_FILENAMES[domain]["k8s"])
                self.assertEqual(len(result["k8s"]["sheets"][0]["headers"]), 19)

    def test_retry_endpoint_is_idempotent_and_keeps_table_data(self):
        with self.Session() as db:
            system = System(system_key="retry_BM", system_name="retry", normalized_name="retry", domain="BM")
            db.add(system)
            db.flush()
            run = self._run(db, system, 1)
            extraction.stage_run_extractions(db, run, {"assets": {"status": "ready", "sheets": [], "summary_input": "[]"}})
            system.latest_run_id = run.id
            db.commit()
            system_id, run_id = system.id, run.id
        manager = SimpleNamespace(ready=True, wake=lambda: None)
        app = FastAPI()
        app.state.workbook_summary_manager = manager
        app.include_router(router_module.router, prefix="/api")
        with patch.object(router_module, "SessionLocal", self.Session), TestClient(app) as client:
            path = f"/api/systems/{system_id}/runs/{run_id}/extractions/assets-summary/retry"
            self.assertEqual(client.post(path).json()["status"], "pending")
            self.assertEqual(client.post(path).status_code, 202)
            result = client.get(f"/api/systems/{system_id}/extractions")
            self.assertEqual(result.json()["workbooks"]["assets"]["summary"]["status"], "pending")
            self.assertEqual(result.headers["cache-control"], "no-store")

    def test_summary_retry_is_independent_and_recovers_expired_lease(self):
        with self.Session() as db:
            system = System(system_key="summary_BM", system_name="summary", normalized_name="summary", domain="BM")
            db.add(system)
            db.flush()
            run = self._run(db, system, 1)
            extraction.stage_run_extractions(db, run, {"assets": {"status": "ready", "sheets": [], "summary_input": "[]"}})
            db.commit()
            system_id, run_id = system.id, run.id
        summary_id = extraction.claim_summary(self.Session)
        self.assertIsNotNone(summary_id)
        response = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="系统为订单系统。\n\n系统部署了 Nginx。"))])
        with patch("pipeline.ai_client.create_chat_completion", return_value=response):
            extraction.process_summary(self.Session, summary_id)
        with self.Session() as db:
            row = db.get(WorkbookExtraction, summary_id.row_id)
            self.assertEqual(row.summary_status, "ready")
            self.assertEqual(row.summary_text, "系统为订单系统。\n\n系统部署了 Nginx。")
            self.assertEqual(row.summary_prompt_version, extraction.PROMPT_VERSION)
            self.assertEqual(extraction.enqueue_summary_retry(db, system_id, run_id).summary_status, "pending")
        fresh = extraction.claim_summary(self.Session)
        self.assertNotEqual(fresh.token, summary_id.token)
        with self.Session() as db:
            row = db.get(WorkbookExtraction, summary_id.row_id)
            row.summary_lease_expires_at = datetime.utcnow() - timedelta(seconds=1)
            db.commit()
        self.assertIsNone(extraction.claim_summary(self.Session))
        with self.Session() as db:
            self.assertEqual(db.get(WorkbookExtraction, summary_id.row_id).summary_status, "failed")
            extraction.enqueue_summary_retry(db, system_id, run_id)
        newest = extraction.claim_summary(self.Session)
        self.assertNotEqual(fresh.token, newest.token)
        with patch("pipeline.ai_client.create_chat_completion") as request:
            extraction.process_summary(self.Session, fresh)
            request.assert_not_called()

    def test_current_os_overview_is_generated_inherited_exposed_and_retryable(self):
        workbook = Workbook()
        info = workbook.active
        info.title = "系统信息"
        headers = CURRENT_HEADERS["system_profile"]
        info.append([label for label, _ in headers])
        profile = {"system_name": "运维测试系统", "business_domain": "S域"}
        info.append([profile.get(key) for _, key in headers])
        source = extraction.TEMPLATES["OS"]["devices"]
        parsed = extraction.extract_workbooks(self._archive({source: self._xlsx(workbook)}), "S-OS", new_review=True)
        self.assertEqual(parsed["devices"]["sheets"], [])
        self.assertIn("运维测试系统", parsed["devices"]["summary_input"])
        for cell in info[2]:
            cell.value = "待填写"
        self.assertIsNone(extraction.parse_workbook(self._xlsx(workbook), "devices", source, new_review=True)["summary_input"])
        with self.Session() as db:
            system = System(system_key="os_overview", system_name="运维测试系统", normalized_name="运维测试系统", domain="S", review_domain="S-OS")
            db.add(system)
            db.flush()
            b_run = self._domain_run(db, system, 1, "B")
            b_run.review_domain = "B"
            extraction.stage_run_extractions(db, b_run, {"assets": {"status": "ready", "sheets": [], "summary_input": "[]"}})
            db.flush()
            b_row = db.query(WorkbookExtraction).filter_by(review_run_id=b_run.id, workbook_type="assets").one()
            b_row.summary_status, b_row.summary_text = "ready", "B 域概述。"
            run = self._domain_run(db, system, 2, "S")
            run.review_domain = "S-OS"
            prepared = extraction.prepare_run_extractions(db, run, parsed, template_version=TEMPLATE_VERSION)
            extraction.stage_run_extractions(db, run, prepared=prepared)
            db.flush()
            inherited = self._domain_run(db, system, 3, "S")
            inherited.review_domain = "S-OS"
            extraction.stage_inherited_extractions(db, run.id, inherited)
            db.commit()
            system_id, run_id, inherited_id = system.id, run.id, inherited.id
        summary_id = extraction.claim_summary(self.Session)
        self.assertIsNotNone(summary_id)
        response = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="系统名称为运维测试系统。"))])
        with patch("pipeline.ai_client.create_chat_completion", return_value=response) as ai:
            extraction.process_summary(self.Session, summary_id)
        self.assertIn("运维测试系统", ai.call_args.kwargs["messages"][-1]["content"])

        app = FastAPI()
        app.include_router(router_module.router, prefix="/api")
        app.state.workbook_summary_manager = SimpleNamespace(ready=True, wake=lambda: None)
        path = f"/api/systems/{system_id}/extractions"
        with patch.object(router_module, "SessionLocal", self.Session), TestClient(app) as client:
            for suffix in ("", "/metadata", "/assets-summary"):
                with self.subTest(suffix=suffix):
                    data = client.get(path + suffix, params={"run_id": inherited_id}).json()
                    self.assertEqual(data["summary"]["text"], "系统名称为运维测试系统。")
                    self.assertEqual(data["summary"]["source_run_id"], run_id)
            merged = client.get(path + "/assets-summary", params={"review_domain": "all"}).json()
            summaries = merged["summary"]["domain_summaries"]
            self.assertEqual({item["review_domain"]: item["status"] for item in summaries}, {"B": "ready", "S-OS": "ready"})
            retry = client.post(f"/api/systems/{system_id}/runs/{inherited_id}/extractions/assets-summary/retry")
            self.assertEqual(retry.status_code, 202)
            self.assertEqual(retry.json()["status"], "pending")
        with self.Session() as db:
            self.assertEqual(db.get(WorkbookExtraction, summary_id.row_id).summary_status, "ready")
        self.assertIsNotNone(extraction.claim_summary(self.Session))

    def test_quarantined_summary_is_read_only_even_when_inherited(self):
        with self.Session() as db:
            system = System(system_key="isolated_BM", system_name="isolated", normalized_name="isolated", domain="BM")
            db.add(system)
            db.flush()
            old = self._run(db, system, 1)
            extraction.stage_run_extractions(db, old, {"assets": {"status": "ready", "sheets": [], "summary_input": "[]"}})
            old.ai_quarantined = True
            db.flush()
            source = db.query(WorkbookExtraction).filter_by(review_run_id=old.id, workbook_type="assets").one()
            source.summary_status = "generating"
            new = self._run(db, system, 2)
            extraction.stage_inherited_extractions(db, old.id, new)
            db.commit()
            system_id, old_id, new_id = system.id, old.id, new.id
        app = FastAPI()
        app.include_router(router_module.router, prefix="/api")
        app.state.workbook_summary_manager = SimpleNamespace(ready=True, wake=lambda: self.fail("must not enqueue"))
        root = f"/api/systems/{system_id}"
        with patch.object(router_module, "SessionLocal", self.Session), TestClient(app) as client:
            def read(run_id):
                return client.get(root + "/extractions/assets-summary", params={"run_id": run_id}).json()["summary"]
            def blocked(run_id, code):
                summary = read(run_id)
                self.assertEqual(summary["status"], "unavailable")
                self.assertEqual(summary["error"]["code"], code)
                self.assertIn("重新提交", summary["error"]["message"])
                response = client.post(f"{root}/runs/{run_id}/extractions/assets-summary/retry")
                self.assertEqual(response.status_code, 409)
                self.assertEqual(response.json()["detail"], summary["error"])
                self.assertIsNone(extraction.claim_summary(self.Session))
            for run_id in (old_id, new_id):
                blocked(run_id, "SUMMARY_SOURCE_QUARANTINED")
            with self.Session() as db:
                row = db.query(WorkbookExtraction).filter_by(review_run_id=new_id, workbook_type="assets").one()
                self.assertTrue(row.summary_inherited)
                self.assertEqual(row.summary_status, "generating")
                row.summary_status = "failed"
                db.commit()
                blocked(new_id, "SUMMARY_SOURCE_QUARANTINED")
                row.summary_source_run_id = None
                db.commit()
                blocked(new_id, "SUMMARY_SOURCE_MISSING")
                row.summary_source_run_id = old_id
                row.summary_status, row.summary_text = "ready", "历史概述"
                db.commit()
            self.assertEqual(read(new_id)["text"], "历史概述")
            self.assertEqual(read(new_id)["status"], "ready")

    def test_summary_input_redaction_uses_asset_column_names(self):
        raw = json.dumps([{"sheet": "用户规划", "headers": ["帐号名", "用户ID", "用途"], "rows": [["root", 1000, "运维联系 user@example.com"]]}, {"section": "system", "headers": ["系统名称"], "rows": [["订单"]]}], ensure_ascii=False)
        safe = json.loads(extraction._redacted_summary_input(raw))
        self.assertNotEqual(safe[0]["rows"][0][0], "root")
        self.assertEqual(safe[0]["rows"][0][1], 1000)
        self.assertNotIn("user@example.com", safe[0]["rows"][0][2])

    def test_prompt_upgrade_requeues_legacy_summary_and_preserves_v2_result(self):
        with self.Session() as db:
            system = System(system_key="upgrade_BM", system_name="upgrade", normalized_name="upgrade", domain="BM")
            db.add(system)
            db.flush()
            legacy_run = self._run(db, system, 1)
            current_run = self._run(db, system, 2)
            extraction.stage_run_extractions(db, legacy_run, {"assets": {"status": "ready", "sheets": [], "summary_input": "[]"}})
            extraction.stage_run_extractions(db, current_run, {"assets": {"status": "ready", "sheets": [], "summary_input": "[]"}})
            db.flush()
            legacy = db.query(WorkbookExtraction).filter_by(review_run_id=legacy_run.id, workbook_type="assets").one()
            current = db.query(WorkbookExtraction).filter_by(review_run_id=current_run.id, workbook_type="assets").one()
            legacy.summary_status = "ready"
            legacy.summary_text = "旧版单段概述"
            legacy.summary_prompt_version = "asset-workbook-summary-v1"
            current.summary_status = "failed"
            current.summary_text = "新版失败记录"
            current.summary_prompt_version = extraction.PROMPT_VERSION
            db.commit()
            legacy_id, current_id = legacy.id, current.id

        extraction.upgrade_legacy_summaries(self.Session)
        with self.Session() as db:
            legacy = db.get(WorkbookExtraction, legacy_id)
            current = db.get(WorkbookExtraction, current_id)
            self.assertEqual(legacy.summary_status, "pending")
            self.assertIsNone(legacy.summary_text)
            self.assertEqual(legacy.summary_prompt_version, extraction.PROMPT_VERSION)
            self.assertEqual(current.summary_status, "failed")
            self.assertEqual(current.summary_text, "新版失败记录")

    @staticmethod
    def _xlsx(workbook):
        output = io.BytesIO()
        workbook.save(output)
        return output.getvalue()

    @staticmethod
    def _archive(files):
        output = io.BytesIO()
        with zipfile.ZipFile(output, "w") as archive:
            for name, data in files.items():
                archive.writestr(name, data)
        return output.getvalue()
