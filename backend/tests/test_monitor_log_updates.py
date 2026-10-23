import copy
import json
import os
import subprocess
import sys
import tempfile
import time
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


def extraction(path="/var/log/app/application.log", headers=None, values=None):
    return {"system_id": 1, "review_run_id": 14, "review_domain": "B", "run_no": 2,
            "workbooks": {"assets": {"status": "ready", "source_run_id": 14, "sheets": [{
                "name": "中间件清单", "headers": headers or ["中间件名称", "服务器", "端口", "日志路径"],
                "rows": [{"row_number": 3, "values": values or ["Nginx", "10.0.0.1", 80, path]}],
            }]}}}


def log_items(payload):
    return [item for category in generate_monitor_commands(payload)["categories"]
            for item in category["items"] if item["check_type"] == "log_recently_updated"]


class MonitorLogUpdatesTest(unittest.TestCase):
    def test_log_metadata_source_and_no_snapshot_changes(self):
        payload = extraction()
        original = copy.deepcopy(payload)
        item = log_items(payload)[0]
        self.assertEqual(payload, original)
        self.assertEqual(item["target"], {"host": "10.0.0.1", "log_path": "/var/log/app/application.log"})
        self.assertEqual(item["ip_list"], ["10.0.0.1"])
        self.assertEqual((item["alarm_level"], item["check_interval_seconds"]), (4, 300))
        self.assertEqual(item["title"], "Nginx 日志更新检测")
        self.assertEqual(item["readiness"], "template")
        self.assertEqual(item["source"]["review_domain"], "B")
        self.assertEqual(item["source"]["row_number"], 3)
        self.assertIn({"name": "日志路径", "column_index": 3}, item["source"]["fields"])
        self.assertIn("LOG_ACTIVITY_NOT_HEALTH", [warning["code"] for warning in item["warnings"]])
        for command in item["commands"].values():
            self.assertEqual(command["execution"], "local")
            self.assertEqual(command["execution_label"], "适用于本机")
            self.assertEqual(command["output"], {"type": "status", "success": "OK", "failure": "ERROR"})
            self.assertIn("__FILL_MAX_IDLE_MINUTES__", command["command"])
            self.assertNotIn("\n", command["command"])
        self.assertEqual(item["commands"]["bash"]["missing_parameters"], [
            {"name": "max_idle_minutes", "placeholder": "__FILL_MAX_IDLE_MINUTES__", "reason": "missing"},
        ])
        self.assertIn("platform_mismatch", str(item["commands"]["powershell"]["missing_parameters"]))

    def test_missing_ambiguous_directory_and_windows_paths(self):
        for path in (None, "", "/var/log/app", "/var/log/app/", "/var/log/*.log", "application.log",
                     "/var/log/app.log\n/var/log/other.log", {"formula": "=A1"}):
            with self.subTest(path=path):
                item = log_items(extraction(path))[0]
                self.assertNotIn("log_path", item["target"])
                self.assertIn("__FILL_LOG_FILE__", item["commands"]["bash"]["command"])
        item = log_items(extraction(r"C:\App logs\application.log"))[0]
        self.assertNotIn("log_path", [entry["name"] for entry in item["commands"]["powershell"]["missing_parameters"]])
        self.assertIn("platform_mismatch", str(item["commands"]["bash"]["missing_parameters"]))
        conflict = log_items(extraction(headers=["中间件名称", "服务器", "日志路径", "日志文件"],
                                        values=["Nginx", "host-group", "/a.log", "/b.log"]))[0]
        self.assertIn("ambiguous", str(conflict["missing_parameters"]))
        self.assertIn("HOST_BINDING_UNRESOLVED", str(conflict["warnings"]))
        missing = log_items(extraction(headers=["中间件名称", "服务器"], values=["Nginx", "app-01"]))[0]
        self.assertIn({"name": "log_path", "placeholder": "__FILL_LOG_FILE__", "reason": "missing"},
                      missing["commands"]["bash"]["missing_parameters"])

    def test_stale_and_multidomain_row_provenance(self):
        payload = extraction()
        asset = payload["workbooks"]["assets"]
        asset["status"] = "stale"
        row = asset["sheets"][0]["rows"][0]
        row.update(source_review_domain="M", source_run_id=8, source_extraction_status="inherited")
        asset["sheets"][0]["rows"].append({"row_number": 4, "values": list(row["values"])})
        first, second = log_items(payload)
        self.assertEqual((first["review_domain"], first["source"]["source_run_id"], first["source"]["extraction_status"]),
                         ("M", 8, "inherited"))
        self.assertIn("STALE_SOURCE", str(second["warnings"]))
        self.assertNotEqual(first["item_id"], second["item_id"])

    def test_bash_status_boundary_invalid_values_and_read_errors(self):
        bash = Path("C:/Program Files/Git/bin/bash.exe")
        if not bash.is_file():
            self.skipTest("Git Bash unavailable")
        with tempfile.TemporaryDirectory() as temporary:
            log = Path(temporary) / "app.log"
            log.write_text("fixture", encoding="utf-8")
            for modified, threshold, expected in [(1000, "5", "OK"), (700, "5", "OK"), (699, "5", "ERROR"),
                                                  (1001, "5", "ERROR"), (1000, "0", "ERROR"),
                                                  (1000, "-1", "ERROR"), (1000, "1.5", "ERROR"),
                                                  (1000, "__FILL_MAX_IDLE_MINUTES__", "ERROR"),
                                                  (1000, "1+1", "ERROR"), (1000, "9999999999", "ERROR")]:
                with self.subTest(modified=modified, threshold=threshold):
                    command, _ = build_command("bash", "log_recently_updated", {"log_path": log.as_posix(), "max_idle_minutes": threshold})
                    fixture = f"stat() {{ echo {modified}; }}; date() {{ echo 1000; }}; "
                    result = subprocess.run([str(bash), "--noprofile", "--norc", "-c", fixture + command],
                                            capture_output=True, text=True, timeout=15)
                    self.assertEqual(result.stdout.strip(), expected, result.stderr)
                    self.assertEqual(result.returncode, 0 if expected == "OK" else 1, result.stderr)
            command, _ = build_command("bash", "log_recently_updated", {"log_path": log.as_posix(), "max_idle_minutes": "5"})
            for fixture in ("stat() { return 1; };", "stat() { echo bad; };", "date() { return 1; };"):
                result = subprocess.run([str(bash), "--noprofile", "--norc", "-c", fixture + command],
                                        capture_output=True, text=True, timeout=15)
                self.assertEqual((result.stdout.strip(), result.returncode), ("ERROR", 1), result.stderr)
            for path in (Path(temporary).as_posix(), (Path(temporary) / "missing.log").as_posix()):
                command, _ = build_command("bash", "log_recently_updated", {"log_path": path, "max_idle_minutes": "5"})
                result = subprocess.run([str(bash), "--noprofile", "--norc", "-c", command], capture_output=True, text=True, timeout=15)
                self.assertEqual((result.stdout.strip(), result.returncode), ("ERROR", 1), result.stderr)

    def test_powershell_real_file_checks_and_quoting(self):
        with tempfile.TemporaryDirectory() as temporary:
            log = Path(temporary) / "app's [current] $(not-run).log"
            log.write_text("fixture", encoding="utf-8")
            for age, threshold, expected in [(10, "5", "OK"), (600, "5", "ERROR"), (-600, "5", "ERROR"),
                                              (0, "0", "ERROR"), (0, "1+1", "ERROR"),
                                              (0, "__FILL_MAX_IDLE_MINUTES__", "ERROR")]:
                with self.subTest(age=age, threshold=threshold):
                    stamp = time.time() - age
                    os.utime(log, (stamp, stamp))
                    command, _ = build_command("powershell", "log_recently_updated", {"log_path": str(log), "max_idle_minutes": threshold})
                    result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
                                            capture_output=True, text=True, timeout=15)
                    self.assertEqual((result.stdout.strip(), result.returncode), (expected, 0 if expected == "OK" else 1), result.stderr)
            for path in (temporary, str(Path(temporary) / "missing.log")):
                command, _ = build_command("powershell", "log_recently_updated", {"log_path": path, "max_idle_minutes": "5"})
                result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
                                        capture_output=True, text=True, timeout=15)
                self.assertEqual((result.stdout.strip(), result.returncode), ("ERROR", 1), result.stderr)
            command, _ = build_command("powershell", "log_recently_updated", {"log_path": str(log), "max_idle_minutes": "5"})
            literal = "'" + str(log).replace("'", "''") + "'"
            fixture = f"$lock=[IO.File]::Open({literal},[IO.FileMode]::Open,[IO.FileAccess]::ReadWrite,[IO.FileShare]::None); "
            result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", fixture + command],
                                    capture_output=True, text=True, timeout=15)
            self.assertEqual((result.stdout.strip(), result.returncode), ("ERROR", 1), result.stderr)

    def test_bash_real_file_quoting_and_no_command_injection(self):
        bash = Path("C:/Program Files/Git/bin/bash.exe")
        if not bash.is_file():
            self.skipTest("Git Bash unavailable")
        with tempfile.TemporaryDirectory() as temporary:
            log = Path(temporary) / "app's $(echo injected); app.log"
            log.write_text("fixture", encoding="utf-8")
            for threshold, expected in [("5", "OK"), ("$(echo injected)", "ERROR")]:
                command, _ = build_command("bash", "log_recently_updated", {"log_path": log.as_posix(), "max_idle_minutes": threshold})
                result = subprocess.run([str(bash), "--noprofile", "--norc", "-c", command], capture_output=True, text=True, timeout=15)
                self.assertEqual((result.stdout.strip(), result.returncode), (expected, 0 if expected == "OK" else 1), result.stderr)

    def test_json_and_xlsx_routes_include_log_item_without_writes(self):
        with tempfile.TemporaryDirectory() as temporary:
            engine = create_engine(f"sqlite:///{(Path(temporary) / 'logs.db').as_posix()}")
            Base.metadata.create_all(engine)
            factory = sessionmaker(engine, expire_on_commit=False)
            sheets_json = json.dumps(extraction()["workbooks"]["assets"]["sheets"], ensure_ascii=False)
            with factory() as db:
                system = System(system_key="log-test", system_name="日志系统", normalized_name="log-test", domain="B")
                db.add(system)
                db.flush()
                run = ReviewRun(system_id=system.id, run_no=1, review_type="full", status="passed", result_message="ok",
                                domain="B", system_name="日志系统", merged_report_json="{}", raw_report_json="{}")
                db.add(run)
                db.flush()
                db.add(WorkbookExtraction(system_id=system.id, review_run_id=run.id, workbook_type="assets", status="ready",
                                          source_run_id=run.id, sheets_json=sheets_json, changes_json="{}"))
                system.latest_run_id = run.id
                db.commit()
                system_id, run_id = system.id, run.id
            app = FastAPI()
            app.include_router(router_module.router, prefix="/api")
            with patch.object(router_module, "SessionLocal", factory), TestClient(app) as client:
                with patch("services.monitor_command_service.build_command", wraps=build_command) as generator:
                    response = client.get(f"/api/systems/{system_id}/monitor-commands", params={"run_id": run_id})
                    self.assertEqual(response.status_code, 200)
                    self.assertTrue(generator.called)
                self.assertEqual(response.json()["generator_version"], "monitor-commands-v3")
                items = response.json()["categories"][3]["items"]
                self.assertEqual(len(items), 4)
                self.assertEqual(items[-1]["check_type"], "log_recently_updated")
                download = client.get(f"/api/systems/{system_id}/monitor-commands.xlsx", params={"run_id": run_id})
                self.assertEqual(download.status_code, 200)
                book = load_workbook(BytesIO(download.content))
                sheet = book["中间件业务"]
                self.assertEqual(sheet["B5"].value, "Nginx 日志更新检测")
                self.assertEqual((sheet["C5"].value, sheet["F5"].value, sheet["G5"].value), ("适用于本机", 5, 4))
                self.assertIn("__FILL_MAX_IDLE_MINUTES__", sheet["D5"].value)
                self.assertEqual(sheet.row_dimensions[5].height, 24)
                self.assertEqual(sheet["D5"].border.bottom.style, "thin")
                self.assertEqual(sheet.max_column, 9)
            with factory() as db:
                self.assertEqual(db.query(WorkbookExtraction).one().sheets_json, sheets_json)
            engine.dispose()


if __name__ == "__main__":
    unittest.main()
