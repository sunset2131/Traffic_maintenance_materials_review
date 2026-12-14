import copy
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from openpyxl import Workbook

from pipeline.ai_decision import _finalize_decision, make_decision
from pipeline import orchestrator
from pipeline.workbook_review import review_current_workbooks
from services.asset_ledger.registry import CURRENT_HEADERS
from services.asset_ledger.validation import find_sheet, inspect_table
from services.material_workbooks import TEMPLATE_VERSION
from services.recheck_service import merge_recheck_report
from services.workbook_extraction_service import extract_workbooks


ROOT = Path(__file__).resolve().parents[2] / "resources" / "material-templates"


def sheet(code, name, values, row_number=2):
    headers = CURRENT_HEADERS[code]
    return {"name": name, "headers": [label for label, _ in headers], "rows": [
        {"row_number": row_number, "values": [row.get(field) for _, field in headers]} for row in values
    ]}


class CurrentMaterialWorkbookTests(unittest.TestCase):
    def test_pipeline_publishes_only_selected_workbooks_and_caps_failure(self):
        archive = next(path for path in ROOT.glob("*.zip") if "_BM" in path.name and "容器" not in path.name)
        parsed = {}
        with (patch.object(orchestrator, "build_material_index", return_value=None),
              patch.object(orchestrator, "_fallback_documents", return_value=[]),
              patch.object(orchestrator, "extract_fields", return_value={}),
              patch("pipeline.ai_decision._request_ai_score", return_value={"score_detail": {"compliance": 30, "defect_risk": 15}})):
            report = orchestrator.run(archive.read_bytes(), target_item_names=["资产配置管理"],
                                      requested_domain="B", parsed_workbooks=parsed)
        self.assertEqual(set(parsed), {"assets", "k8s"})
        self.assertEqual(report["template_version"], TEMPLATE_VERSION)
        item, = report["check_results"]
        self.assertEqual(item["item_name"], "资产配置管理")
        self.assertEqual(item["review_status"], "failed")
        self.assertLessEqual(item["score"], 79)
        self.assertTrue(item["workbook_validation"]["required_failed"])

    def test_published_packages_find_new_sheets_and_report_blank_data(self):
        archives = sorted(ROOT.glob("*.zip"))
        self.assertEqual(len(archives), 5)
        for archive in archives:
            with self.subTest(archive=archive.name):
                domain = "S-OS" if "_OS" in archive.name else "B" if "_BM" in archive.name else "S"
                workbooks = extract_workbooks(archive.read_bytes(), domain, new_review=True)
                expected = {"devices", "accounts"} if domain == "S-OS" else {"assets", "interfaces"}
                if "容器" in archive.name:
                    expected.add("k8s")
                self.assertEqual({kind for kind, data in workbooks.items() if data["status"] == "ready"}, expected)
                review = review_current_workbooks(tuple(workbooks), workbooks, ("S" if domain == "S-OS" else domain,))
                findings = {finding["code"] for finding in review["violations"]}
                self.assertIn("NO_EFFECTIVE_HOSTS", findings)
                self.assertFalse({"SHEET_MISSING", "HEADER_MISMATCH"} & findings)
                if domain != "S-OS":
                    self.assertIn("TOPOLOGY_REQUIRED", findings)

    def test_os_new_rows_one_host_sheet_and_optional_database_source(self):
        sheets = [
            sheet("system_profile", "系统信息", [{"system_name": "实际测试系统", "business_domain": "S域"}]),
            sheet("physical_host", "物理主机清单", [{"host_name": "host-01"}]),
            sheet("cloud_host", "云主机清单", []),
            sheet("asset_overview", "设备清单总览", [{"sequence_no": 1}]),
            sheet("filesystem_plan", "文件系统规划", [{"mount_path": "/data"}]),
            sheet("user_plan", "用户规划", [{"account_name": "operator"}]),
        ]
        sheets[0]["rows"].append({"row_number": 4, "values": [label for label, _ in CURRENT_HEADERS["system_operations"]]})
        workbooks = {"devices": {"status": "ready", "comparison": sheets}}
        result = review_current_workbooks(("devices",), workbooks, ("S",))
        self.assertEqual(result["status"], "passed")
        self.assertFalse(any("系统等级" in label for label in result["ordinary_missing"]))
        sheets[1]["rows"] += sheet("physical_host", "物理主机清单", [{"management_ip": "10.1.1.1"}], 17)["rows"]
        result = review_current_workbooks(("devices",), workbooks, ("S",))
        self.assertEqual(result["required_failed"], 1)
        self.assertEqual(result["violations"][0]["row_number"], 17)

    def test_account_sanitization_and_duplicate_names(self):
        book = Workbook()
        tab = book.active
        tab.title = "后台账号"
        tab.append(["序号", "IP", "用户名", "密码＊", "路径目录", "环境变量", "用途", "备注"])
        tab.append([1, "10.1.1.1", "operator", "fake-credential-for-test", "/var", "PASSWORD=fake-env-secret", "维护", "正常"])
        stream = BytesIO()
        book.save(stream)
        book.close()
        source = "11.后台账号/11.1 测试系统-系统后台账号.xlsx"
        archive = BytesIO()
        with ZipFile(archive, "w") as bundle:
            bundle.writestr(source, stream.getvalue())
        result = extract_workbooks(archive.getvalue(), "S-OS", new_review=True)["accounts"]
        self.assertEqual(result["status"], "ready")
        self.assertNotIn("fake-", repr(result))
        found = find_sheet(result["sheets"], "os_host_account")
        self.assertEqual(inspect_table(found, "os_host_account", current=True)["rows"][0][1]["host_ip"], "10.1.1.1")
        with ZipFile(archive, "a") as bundle:
            bundle.writestr("11.后台账号/11.1 主机账号清单.xlsx", stream.getvalue())
        self.assertEqual(extract_workbooks(archive.getvalue(), "S-OS", new_review=True)["accounts"]["status"], "ambiguous")

    def test_duplicate_os_account_is_a_required_failure(self):
        accounts = sheet("os_host_account", "后台账号", [{"host_ip": "10.1.1.1", "username": "Operator"}])
        accounts["rows"] += sheet("os_host_account", "后台账号", [{"host_ip": "10.1.1.1", "username": " operator "}], 7)["rows"]
        workbooks = {"accounts": {"status": "ready", "sheets": [accounts]}}
        result = review_current_workbooks(("accounts",), workbooks, ("S",))
        self.assertEqual((result["status"], result["required_failed"]), ("failed", 1))
        issue, = result["violations"]
        self.assertEqual((issue["code"], issue["row_number"], issue["first_row_number"]), ("DUPLICATE_BUSINESS_KEY", 7, 2))

    def test_explicit_not_applicable_is_not_an_ordinary_deduction(self):
        account = {"host_ip": "10.1.1.1", "username": "operator", "purpose": "维护", "home_path": "不适用"}
        account_sheet = sheet("os_host_account", "后台账号", [account])
        account_sheet["rows"] += sheet("os_host_account", "后台账号", [{**account, "username": "service", "home_path": None}], 3)["rows"]
        result = review_current_workbooks(("accounts",), {"accounts": {"status": "ready", "sheets": [account_sheet]}}, ("S",))
        self.assertEqual(result["status"], "passed")
        self.assertEqual(result["ordinary_missing"]["后台账号·路径目录"]["rows"], [3])
        invalid_sheet = sheet("os_host_account", "后台账号", [{**account, "username": "not applicable"}])
        result = review_current_workbooks(("accounts",), {"accounts": {"status": "ready", "sheets": [invalid_sheet]}}, ("S",))
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["violations"][0]["missing_field_codes"], ["username"])

    def test_scores_apply_cap_and_report_actual_optional_deduction(self):
        details = {"completeness": 40, "compliance": 30, "evidence_quality": 15, "defect_risk": 15}
        workbook = {"required_total": 20, "required_failed": 1, "ordinary_missing": {}}
        result = _finalize_decision({}, [], [], [], [], details, [], [], None, [], workbook)
        self.assertEqual((result["score"], result["score_before_required_cap"], result["review_status"]), (79, 98, "failed"))
        self.assertEqual(result["required_cap_adjustment"], 19)
        details.update(compliance=3)
        workbook.update(required_failed=0, ordinary_missing={str(index): {} for index in range(11)})
        result = _finalize_decision({}, [], [], [], [], details, [], [], None, [], workbook)
        self.assertEqual(result["deductions"][-1]["points"], 3)
        details.update(compliance=30)
        result = _finalize_decision({}, [], [], [], [], details, [], [], None, [], workbook)
        self.assertEqual((result["score"], result["review_status"]), (90, "warning"))
        with patch("pipeline.ai_decision._request_ai_score", return_value={"score_detail":{"compliance":30,"defect_risk":15,"evidence_quality":15}}):
            result = make_decision({"name": "资产配置管理"}, {}, [], "", workbook_score={"required_total": 20, "required_failed": 1, "ordinary_missing": {}})
        self.assertEqual((result["score"], result["review_status"]), (79, "failed"))

    def test_partial_report_keeps_history_and_original_source(self):
        old = {"domain": "B", "check_results": [
            {"item_name": "接口", "score": 78, "pass": False},
            {"item_name": "监控", "score": 100, "pass": True, "inherited_from_run_no": 1},
        ]}
        original = copy.deepcopy(old)
        raw = {"template_version": TEMPLATE_VERSION, "check_results": [
            {"item_name": "接口", "score": 85, "pass": True, "template_version": TEMPLATE_VERSION},
        ]}
        result = merge_recheck_report(old, raw, ["接口"], previous_run_no=3)
        self.assertEqual(old, original)
        self.assertEqual([item["template_version"] for item in result["check_results"]], [TEMPLATE_VERSION, "legacy"])
        self.assertEqual(result["check_results"][1]["inherited_from_run_no"], 1)
