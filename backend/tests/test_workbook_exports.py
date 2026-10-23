import copy
import json
import subprocess
import sys
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import workbook_extraction_router as router_module
from db.models import Base, ReviewRun, System, WorkbookExtraction
from services.monitor_command_service import generate_monitor_commands
from services.monitor_command_templates import build_command
from services.report_export import ReportExportLimitError
from services.workbook_export import build_extractions_xlsx, build_monitor_xlsx


def snapshot():
    return {
        "system_id": 1, "review_run_id": 5, "run_no": 2,
        "workbooks": {"assets": {
            "status": "stale", "source_run_id": 3, "source_file": "8.资产配置管理/8.1 系统资产表.xlsx",
            "error": {"code": "FAILED", "message": "新材料解析失败"},
            "summary": {"status": "ready", "source_run_id": 3, "text": "第一段。\n\n第二段。"},
            "sheets": [{"name": "物理主机清单", "headers": ["主机名", "业务网IPV4", "登录端口"],
                        "rows": [{"row_number": 4, "values": ["server", "10.0.0.1", 22]}]}],
        }},
    }


class WorkbookExportsTest(unittest.TestCase):
    def test_bash_templates_with_controlled_tools_and_powershell_syntax(self):
        bash_path = Path("C:/Program Files/Git/bin/bash.exe")
        if not bash_path.is_file():
            self.skipTest("Git Bash unavailable for controlled template execution")
        parameters = {
            "host": "192.0.2.1", "port": "443", "url": "https://example.com/",
            "process_name": "nginx", "mount_point": "/data", "context": "fixture",
            "namespace": "ops", "selector": "kubernetes.io/service-name=nginx",
        }
        fixtures = {
            "icmp_alive": ("timeout() { return 0; };", "OK"),
            "tcp_connect_status": ("timeout() { return 0; };", "OK"),
            "tcp_connect_latency_ms": ("timeout() { return 0; }; date() { echo 1000; };", "0"),
            "process_exists": ("pgrep() { return 0; };", "OK"),
            "disk_total_bytes": ("df() { printf 'Size Available\\n1000 400\\n'; };", "1000"),
            "disk_free_bytes": ("df() { printf 'Size Available\\n1000 400\\n'; };", "400"),
            "disk_used_percent": ("df() { printf 'Size Available\\n1000 400\\n'; };", "60.00"),
            "http_status": ("curl() { printf '204 0.125'; };", "OK"),
            "http_latency_ms": ("curl() { printf '200 0.125'; };", "125"),
            "k8s_service_ready": ("kubectl() { echo 10.0.0.1; };", "OK"),
        }
        parse_script = "$text=[Console]::In.ReadToEnd(); $tokens=$null; $errors=$null; [void][System.Management.Automation.Language.Parser]::ParseInput($text,[ref]$tokens,[ref]$errors); if($errors.Count){ $errors | ForEach-Object { $_.Message }; exit 1 }"
        for check_type, (fixture, expected) in fixtures.items():
            with self.subTest(check_type=check_type):
                command, _ = build_command("bash", check_type, parameters)
                success = subprocess.run([str(bash_path), "--noprofile", "--norc", "-c", fixture + command], capture_output=True, text=True, timeout=15)
                self.assertEqual(success.returncode, 0, success.stderr)
                self.assertEqual(success.stdout.strip(), expected)
                failure_fixture = "timeout() { return 1; }; pgrep() { return 1; }; df() { return 1; }; curl() { return 1; }; kubectl() { return 1; }; date() { echo 1000; };"
                failure = subprocess.run([str(bash_path), "--noprofile", "--norc", "-c", failure_fixture + command], capture_output=True, text=True, timeout=15)
                self.assertEqual(failure.returncode, 1, failure.stderr)
                self.assertEqual(failure.stdout.strip(), "ERROR")
                ps_command, _ = build_command("powershell", check_type, parameters)
                parsed = subprocess.run(["powershell.exe", "-NoProfile", "-Command", parse_script], input=ps_command, capture_output=True, text=True, timeout=15)
                self.assertEqual(parsed.returncode, 0, parsed.stdout + parsed.stderr)
        java, _ = build_command("bash", "process_exists", {"process_name": "org.apache.catalina.startup.Bootstrap"}, "java_class")
        for text, expected, code in [
            ("java java org.apache.catalina.startup.Bootstrap", "OK", 0),
            ("bash bash org.apache.catalina.startup.Bootstrap", "ERROR", 1),
            ("java java org.apache.catalina.startup.BootstrapExtra", "ERROR", 1),
        ]:
            fixture = "ps() { printf '%s\\n' '" + text + "'; };"
            result = subprocess.run([str(bash_path), "--noprofile", "--norc", "-c", fixture + java], capture_output=True, text=True, timeout=15)
            self.assertEqual((result.returncode, result.stdout.strip()), (code, expected), result.stderr)

    def test_monitor_export_contains_only_monitor_content_with_compact_borders(self):
        payload = snapshot()
        original = copy.deepcopy(payload)
        monitor = generate_monitor_commands(payload)
        items = monitor["categories"][0]["items"]
        self.assertEqual(monitor["generator_version"], "monitor-commands-v3")
        self.assertEqual(items[0]["ip_list"], ["10.0.0.1"])
        self.assertEqual((items[0]["alarm_level"], items[0]["check_interval_seconds"]), (5, 120))
        self.assertEqual((items[2]["alarm_level"], items[2]["check_interval_seconds"]), (4, 300))
        self.assertEqual(items[0]["commands"]["bash"]["execution_label"], "适用于所有机器")
        book = load_workbook(BytesIO(build_monitor_xlsx(monitor, "改名系统")))
        self.assertEqual(len(book.sheetnames), 7)
        self.assertEqual(book["主机"]["F2"].value, 2)
        self.assertEqual(book["主机"]["F4"].value, 5)
        self.assertEqual(book["主机"].max_column, 9)
        self.assertNotIn("来源轮次ID", [cell.value for cell in book["主机"][1]])
        self.assertEqual(book["主机"].max_row, 4)
        self.assertEqual(book["磁盘"].max_row, 1)
        self.assertEqual(book["导出概览"]["B1"].value, "改名系统")
        self.assert_export_style(book)
        self.assertEqual(payload, original)

    def test_raw_export_preserves_types_headers_and_text_without_formulas(self):
        payload = snapshot()
        sheets = payload["workbooks"]["assets"]["sheets"]
        long_name = "重复名称" * 12 + "[/]"
        headers = ["重复", "重复", None, "空白", "数字", "布尔", "公式对象", "恶意公式"]
        values = ["value", None, "  \n内容 ", "", 12.5, True, {"formula": "=1+1", "cached": False}, "=HYPERLINK(\"bad\")"]
        sheets[:] = [{"name": long_name, "headers": headers, "rows": [{"row_number": 9, "values": values}]} for _ in range(2)]
        payload["workbooks"]["accounts"] = {
            "status": "ready", "sheets": [{"name": "账号", "headers": ["用户名"], "rows": [{"row_number": 2, "values": ["@user"]}]}],
        }
        original = copy.deepcopy(payload)
        book = load_workbook(BytesIO(build_extractions_xlsx(payload, "系统")))
        self.assertEqual(payload, original)
        self.assertEqual(len(book.sheetnames), 4)
        self.assertTrue(all(len(name) <= 31 for name in book.sheetnames))
        self.assertEqual(len({name.casefold() for name in book.sheetnames}), 4)
        sheet = book.worksheets[1]
        self.assertEqual(sheet["A1"].value, "重复")
        self.assertEqual(sheet["B1"].value, "重复")
        self.assertIsNone(sheet["C1"].value)
        self.assertEqual(sheet["C2"].value, values[2])
        self.assertEqual(sheet["E2"].value, 12.5)
        self.assertIs(sheet["F2"].value, True)
        self.assertEqual(json.loads(sheet["G2"].value), values[6])
        self.assertEqual(sheet["H2"].value, values[7])
        self.assertEqual(sheet["H2"].data_type, "s")
        self.assertEqual(sheet.max_column, len(headers))
        self.assert_export_style(book)
        self.assertTrue(any("第一段。\n\n第二段。" == cell.value for row in book.worksheets[0] for cell in row))
        self.assertTrue(all(cell.data_type != "f" for sheet in book for row in sheet for cell in row))
        self.assertNotIn("密码", str([cell.value for row in book.worksheets[-1] for cell in row]))

    def test_empty_snapshots_and_limits(self):
        payload = {"system_id": 1, "review_run_id": 5, "run_no": 2, "workbooks": {"assets": {"status": "missing", "sheets": []}}}
        book = load_workbook(BytesIO(build_extractions_xlsx(payload, "系统")))
        self.assertEqual(book.sheetnames, ["导出概览"])
        with patch("services.workbook_export.MAX_COLUMNS", 2):
            with self.assertRaises(ReportExportLimitError):
                build_extractions_xlsx(snapshot(), "系统")
        with patch("services.workbook_export.MAX_CELL_TEXT", 5):
            with self.assertRaises(ReportExportLimitError):
                build_extractions_xlsx(snapshot(), "系统")

    def test_empty_first_header_is_preserved_without_overwriting_rows(self):
        payload = snapshot()
        payload["workbooks"]["assets"]["sheets"] = [{
            "name": "空表头", "headers": [None, "名称"],
            "rows": [{"row_number": 2, "values": [None, "value"]}],
        }]
        book = load_workbook(BytesIO(build_extractions_xlsx(payload, "系统")))
        sheet = book.worksheets[1]
        self.assertIsNone(sheet["A1"].value)
        self.assertEqual(sheet["B1"].value, "名称")
        self.assertEqual(sheet["B2"].value, "value")
        self.assert_export_style(book)

    def test_ip_scope_and_all_monitor_policies(self):
        payload = snapshot()
        payload["workbooks"]["assets"]["sheets"].extend([
            {"name": "中间件清单", "headers": ["中间件名称", "端口", "服务器"], "rows": [{"row_number": 2, "values": ["Nginx", 443, "10.0.0.2"]}]},
            {"name": "文件系统规划", "headers": ["主机名", "挂载点&目录"], "rows": [{"row_number": 2, "values": ["10.0.0.3", "/data"]}]},
        ])
        payload["workbooks"]["interfaces"] = {"status": "ready", "sheets": [{
            "name": "接口信息", "headers": ["接口名称", "URL/地址"], "rows": [
                {"row_number": 2, "values": ["IPv6", "http://[2001:db8::1]/"]},
                {"row_number": 3, "values": ["DNS", "https://api.example.com/"]},
            ],
        }]}
        monitor = generate_monitor_commands(payload)
        categories = {category["key"]: category["items"] for category in monitor["categories"]}
        self.assertEqual(categories["interface"][0]["ip_list"], ["2001:db8::1"])
        self.assertEqual(categories["interface"][2]["ip_list"], [])
        self.assertEqual(categories["disk"][0]["ip_list"], ["10.0.0.3"])
        self.assertEqual(categories["disk"][0]["commands"]["bash"]["execution_label"], "适用于本机")
        for category in monitor["categories"]:
            for item in category["items"]:
                numeric = item["commands"]["bash"]["output"]["type"] == "number"
                warning_check = numeric or item["check_type"] == "log_recently_updated"
                self.assertEqual(item["alarm_level"], 4 if warning_check else 5)
                self.assertEqual(item["check_interval_seconds"], 300 if warning_check else 120)
                self.assertTrue(item["expected_business_impact"])
                for command in item["commands"].values():
                    self.assertNotIn("\n", command["command"])
                    self.assertNotIn("\r", command["command"])

    def test_powershell_process_output_and_failure_exit_code(self):
        for marker, expected, exit_code in [("powershell.exe", "OK", 0), ("missing_monitor_fixture_5678.exe", "ERROR", 1)]:
            command, _ = build_command("powershell", "process_exists", {"process_name": marker})
            result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command], capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, exit_code, result.stderr)
            self.assertEqual(result.stdout.strip(), expected)

    def test_download_routes_history_errors_and_unchanged_storage(self):
        with tempfile.TemporaryDirectory() as temporary:
            engine = create_engine(f"sqlite:///{(Path(temporary) / 'exports.db').as_posix()}")
            Base.metadata.create_all(engine)
            factory = sessionmaker(engine, expire_on_commit=False)
            with factory() as db:
                system = System(system_key="export", system_name="旧系统", system_alias="改名系统", normalized_name="export", domain="BM")
                db.add(system)
                db.flush()
                for number in (1, 2):
                    run = ReviewRun(system_id=system.id, run_no=number, review_type="full", status="passed", result_message="ok", domain="BM", system_name="旧系统", merged_report_json="{}", raw_report_json="{}")
                    db.add(run)
                    db.flush()
                    if number == 1:
                        older_id = run.id
                    saved_json = json.dumps(snapshot()["workbooks"]["assets"]["sheets"], ensure_ascii=False)
                    db.add(WorkbookExtraction(system_id=system.id, review_run_id=run.id, workbook_type="assets", status="ready", source_run_id=run.id, sheets_json=saved_json, changes_json="{}"))
                system.latest_run_id = run.id
                db.commit()
                system_id = system.id
            app = FastAPI()
            app.include_router(router_module.router, prefix="/api")
            with patch.object(router_module, "SessionLocal", factory), TestClient(app) as client:
                for endpoint in ("extractions.xlsx", "monitor-commands.xlsx"):
                    url = f"/api/systems/{system_id}/{endpoint}"
                    response = client.get(url, params={"run_id": older_id})
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.headers["content-type"], router_module.XLSX_MIME)
                    self.assertIn("filename*=UTF-8", response.headers["content-disposition"])
                    self.assertEqual(response.headers["cache-control"], "private, no-store")
                    book = load_workbook(BytesIO(response.content))
                    self.assertEqual(book["导出概览"]["B1"].value, "改名系统")
                    self.assertNotIn("审核轮次ID", [cell.value for row in book["导出概览"] for cell in row])
                    self.assertEqual(client.get(url).status_code, 200)
                    self.assertEqual(client.get(url, params={"run_id": 999}).status_code, 404)
                    self.assertEqual(client.get(url, params={"run_id": 0}).status_code, 422)
                    self.assertEqual(client.get(f"/api/systems/999/{endpoint}").status_code, 404)
                    with patch("services.workbook_export.MAX_ROWS", 0):
                        limit = client.get(url)
                    self.assertEqual(limit.status_code, 422)
                    self.assertEqual(limit.json()["detail"]["code"], "XLSX_EXPORT_LIMIT_EXCEEDED")
            with factory() as db:
                self.assertTrue(all(row.sheets_json == saved_json for row in db.query(WorkbookExtraction).all()))
            engine.dispose()

    def assert_export_style(self, book):
        for sheet in book:
            for row in sheet:
                self.assertEqual(sheet.row_dimensions[row[0].row].height, 24)
                for cell in row:
                    for side in (cell.border.left, cell.border.right, cell.border.top, cell.border.bottom):
                        self.assertEqual(side.style, "thin")


if __name__ == "__main__":
    unittest.main()
