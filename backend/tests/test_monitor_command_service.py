import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from db.models import Base, ReviewRun, System, WorkbookExtraction
from services.monitor_command_service import generate_monitor_commands
from services.monitor_command_templates import build_command
from services.monitor_command_service import _process_mapping
import workbook_extraction_router as router_module


def workbook(status, sheets, source_run_id=14):
    return {"status": status, "source_run_id": source_run_id, "sheets": sheets, "error": None}


def sheet(name, headers, rows):
    return {"name": name, "headers": headers, "rows": [
        {"row_number": number, "values": values} for number, values in rows
    ]}


def categories(result):
    return {category["key"]: category["items"] for category in result["categories"]}


class MonitorCommandServiceTest(unittest.TestCase):
    def test_bm_generates_six_categories_with_duplicate_rows_and_sources(self):
        extraction = {
            "system_id": 5, "review_run_id": 14, "run_no": 3,
            "workbooks": {
                "assets": workbook("ready", [
                    sheet("物理主机清单", ["主机名", "业务网IPV4", "登录端口"], [
                        (2, ["app-01", "10.0.0.1", 22]), (3, ["app-01", "10.0.0.1", 22]),
                    ]),
                    sheet("数据库及特殊服务器", ["名称", "业务网IPV4", "端口", "登录端口"], [
                        (2, ["db-01", "10.0.0.2", 5432, 22]),
                    ]),
                    sheet("中间件清单", ["中间件名称", "端口", "服务器", "启动命令"], [
                        (2, ["Nginx", 443, "10.0.0.3", "touch /tmp/should-not-run"]),
                        (3, ["未知BES版本", None, "host-group", "rm -rf /"]),
                    ]),
                    sheet("文件系统规划", ["主机名/主机组", "挂载点&目录"], [
                        (2, ["app-01", "/var/lib/app"]),
                    ]),
                ]),
                "interfaces": workbook("ready", [
                    sheet("接口信息", ["接口名称", "URL/地址", "请求方法"], [
                        (2, ["health", "https://api.example.com/health", "POST"]),
                        (3, ["bad", "www.example.com", "GET"]),
                    ])
                ]),
            },
        }
        result = generate_monitor_commands(extraction)
        found = categories(result)
        self.assertEqual([category["key"] for category in result["categories"]], [
            "host", "disk", "database", "middleware_business", "interface", "container",
        ])
        self.assertEqual(len(found["host"]), 9)
        self.assertEqual(len(found["database"]), 2)
        self.assertEqual(len(found["disk"]), 3)
        self.assertEqual(len(found["middleware_business"]), 6)
        self.assertEqual(len(found["interface"]), 4)
        self.assertTrue(all("source_run_id" in item["source"] for items in found.values() for item in items))
        self.assertEqual(len({item["item_id"] for items in found.values() for item in items}),
                         sum(map(len, found.values())))
        self.assertEqual(found["host"][0]["source"]["row_number"], 2)
        self.assertEqual(found["host"][3]["source"]["row_number"], 3)
        self.assertIn("HTTP_METHOD_NOT_TESTED", [warning["code"] for warning in found["interface"][0]["warnings"]])
        self.assertEqual(found["interface"][2]["readiness"], "template")
        self.assertIn({"name": "url", "placeholder": "__FILL_URL__", "reason": "invalid"},
                      found["interface"][2]["missing_parameters"])
        middleware_commands = "\n".join(item["commands"]["bash"]["command"] for item in found["middleware_business"])
        self.assertNotIn("touch /tmp/should-not-run", middleware_commands)
        self.assertNotIn("rm -rf /", middleware_commands)
        self.assertTrue(all(set(item["commands"]) == {"bash", "powershell"} for items in found.values() for item in items))

    def test_os_uses_only_device_workbook_and_stale_items_are_marked(self):
        result = generate_monitor_commands({
            "system_id": 8, "review_run_id": 32, "run_no": 2,
            "workbooks": {
                "devices": workbook("stale", [
                    sheet("交维设备清单", ["业务IP", "管理IP（如有）", "存储网IP", "登陆端口", "外接存储IP（如有使用需填写）"], [
                        (2, ["10.2.0.8", None, "192.0.2.4", 2202, "198.51.100.9"]),
                    ]),
                    sheet("文件系统规划", ["主机名/主机组", "挂载点&目录"], [
                        (2, ["server-group", "/data"]),
                    ]),
                ]),
                "accounts": workbook("ready", [
                    sheet("主机账号清单", ["主机名", "主机IP", "密码"], [(2, ["ignored", "10.2.0.99", "secret"])])
                ]),
            },
        })
        found = categories(result)
        self.assertEqual(len(found["host"]), 6)
        self.assertIn("192.0.2.4", str(result))
        self.assertNotIn("198.51.100.9", str(result))
        self.assertNotIn("10.2.0.99", str(result))
        self.assertNotIn("secret", str(result))
        self.assertIn("STALE_SOURCE", [warning["code"] for warning in found["host"][0]["warnings"]])
        self.assertIn("HOST_BINDING_UNRESOLVED", [warning["code"] for warning in found["disk"][0]["warnings"]])
        self.assertEqual(found["disk"][0]["commands"]["powershell"]["readiness"], "template")
        self.assertEqual(found["disk"][0]["commands"]["bash"]["readiness"], "template")
        self.assertNotIn("mount_point", [entry["name"] for entry in found["disk"][0]["commands"]["bash"]["missing_parameters"]])

    def test_optional_k8s_uses_explicit_context_placeholder_and_skips_disabled(self):
        result = generate_monitor_commands({
            "system_id": 1, "review_run_id": 2, "run_no": 1,
            "workbooks": {"k8s": workbook("ready", [sheet(
                "容器", ["集群名称", "命名空间", "服务名称", "是否启用"], [
                    (3, ["prod", "ops", "nginx", "是"]),
                    (4, ["prod", "ops", "disabled", "否"]),
                ])])},
        })
        items = categories(result)["container"]
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["target"], {"namespace": "ops", "service_name": "nginx", "cluster_name": "prod"})
        self.assertEqual(items[0]["readiness"], "template")
        self.assertEqual(items[0]["missing_parameters"][0]["name"], "context")
        self.assertIn("__FILL_KUBECONFIG_CONTEXT__", items[0]["commands"]["bash"]["command"])

    def test_no_usable_snapshot_returns_empty_fixed_categories(self):
        result = generate_monitor_commands({
            "system_id": 1, "review_run_id": 4, "run_no": 2,
            "workbooks": {"assets": workbook("missing", [])},
        })
        self.assertTrue(all(not category["items"] for category in result["categories"]))
        self.assertEqual(result["workbook_states"]["assets"]["status"], "missing")

    def test_invalid_explicit_ip_does_not_override_valid_host_name(self):
        result = generate_monitor_commands({
            "system_id": 1, "review_run_id": 4, "run_no": 2,
            "workbooks": {"assets": workbook("ready", [sheet(
                "物理主机清单", ["主机名", "业务网IPV4", "登录端口"], [
                    (2, ["safe-host.example", "10.0.0.1;touch /tmp/nope", 22]),
                ])])},
        })
        items = categories(result)["host"]
        self.assertEqual(len(items), 3)
        self.assertTrue(all("touch" not in str(item["commands"]) for item in items))
        self.assertNotIn("10.0.0.1;touch /tmp/nope", str(result))
        self.assertTrue(all(item["target"]["host"] == "safe-host.example" for item in items))

    def test_invalid_secondary_ip_generates_template_without_raw_input(self):
        result = generate_monitor_commands({
            "system_id": 1, "review_run_id": 4, "run_no": 2,
            "workbooks": {"devices": workbook("ready", [sheet(
                "交维设备清单", ["业务IP", "管理IP", "登陆端口"], [
                    (2, ["10.2.0.8", "192.0.2.4;touch /tmp/nope", 2202]),
                ])])},
        })
        items = categories(result)["host"]
        self.assertEqual(len(items), 6)
        self.assertTrue(any(item["readiness"] == "template" and
                            {"name": "host", "placeholder": "__FILL_HOST__", "reason": "ambiguous"} in item["missing_parameters"]
                            for item in items))
        self.assertNotIn("touch /tmp/nope", str(result))

    def test_untrusted_values_are_quoted_and_templates_are_deterministic(self):
        bash, _ = build_command("bash", "http_status", {"url": "https://example.com/$(touch /tmp/pwn);x"})
        powershell, _ = build_command("powershell", "http_status", {"url": "https://example.com/$(touch /tmp/pwn);x"})
        self.assertIn("-- 'https://example.com/$(touch /tmp/pwn);x'", bash)
        self.assertIn("'https://example.com/$(touch /tmp/pwn);x'", powershell)
        self.assertEqual(bash, build_command("bash", "http_status", {"url": "https://example.com/$(touch /tmp/pwn);x"})[0])

    def test_bash_tcp_latency_validates_date_output(self):
        command, dependencies = build_command(
            "bash", "tcp_connect_latency_ms", {"host": "192.0.2.1", "port": "22"}
        )
        self.assertEqual(dependencies, ["bash", "timeout", "GNU date"])
        self.assertEqual(command.count("[[ $start =~ ^[0-9]+$ ]]"), 1)
        self.assertIn("[[ $end =~ ^[0-9]+$ ]]", command)
        self.assertIn("(( end >= start ))", command)

    def test_static_process_mappings_require_product_roles(self):
        self.assertEqual(_process_mapping("Apache HTTP Server 2.4")["bash"], ("httpd|apache2", "executable"))
        self.assertEqual(_process_mapping("OpenResty")["powershell"], ("nginx.exe|openresty.exe", "executable"))
        self.assertEqual(_process_mapping("Codis Proxy")["powershell"], ("codis-proxy.exe", "executable"))
        self.assertIn("NameNode", _process_mapping("Hadoop 3.3 NameNode")["bash"][0])
        self.assertEqual(_process_mapping("Storm"), {})
        self.assertEqual(_process_mapping("Keepalive")["bash"], ("keepalived", "executable"))
        self.assertEqual(_process_mapping("BES 3.0"), {})

    def test_route_reads_selected_run_sets_no_store_and_keeps_existing_api(self):
        with tempfile.TemporaryDirectory() as temporary:
            engine = create_engine(f"sqlite:///{(Path(temporary) / 'monitor.db').as_posix()}")
            Base.metadata.create_all(engine)
            session_factory = sessionmaker(engine, expire_on_commit=False)
            with session_factory() as db:
                system = System(system_key="monitor_BM", system_name="monitor", normalized_name="monitor", domain="BM")
                db.add(system)
                db.flush()
                run = ReviewRun(system_id=system.id, run_no=1, review_type="full", status="passed",
                                result_message="ok", domain="BM", system_name="monitor",
                                merged_report_json="{}", raw_report_json="{}")
                db.add(run)
                db.flush()
                snapshot_json = json.dumps([{
                    "name": "接口信息", "headers": ["接口名称", "URL/地址", "请求方法"],
                    "rows": [{"row_number": 2, "values": ["health", "https://api.example.com/health", "GET"]}],
                }], ensure_ascii=False)
                db.add(WorkbookExtraction(
                    system_id=system.id, review_run_id=run.id, workbook_type="interfaces", status="ready",
                    source_run_id=run.id, sheets_json=snapshot_json, changes_json="{}",
                ))
                system.latest_run_id = run.id
                db.commit()
                system_id, run_id = system.id, run.id
            app = FastAPI()
            app.include_router(router_module.router, prefix="/api")
            with patch.object(router_module, "SessionLocal", session_factory), TestClient(app) as client:
                response = client.get(f"/api/systems/{system_id}/monitor-commands", params={"run_id": run_id})
                extraction_response = client.get(f"/api/systems/{system_id}/extractions", params={"run_id": run_id})
                latest_response = client.get(f"/api/systems/{system_id}/monitor-commands")
                missing_system = client.get("/api/systems/999/monitor-commands")
                missing_run = client.get(f"/api/systems/{system_id}/monitor-commands", params={"run_id": 999})
                invalid_run = client.get(f"/api/systems/{system_id}/monitor-commands", params={"run_id": 0})
            with session_factory() as db:
                saved = db.query(WorkbookExtraction).filter_by(review_run_id=run_id, workbook_type="interfaces").one()
                unchanged_snapshot = saved.sheets_json == snapshot_json
            engine.dispose()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(response.json()["review_run_id"], run_id)
        self.assertEqual(len(response.json()["categories"]), 6)
        self.assertEqual(len(categories(response.json())["interface"]), 2)
        self.assertEqual(extraction_response.status_code, 200)
        self.assertEqual(extraction_response.json()["review_run_id"], run_id)
        self.assertEqual(latest_response.status_code, 200)
        self.assertEqual(missing_system.status_code, 404)
        self.assertEqual(missing_system.json()["detail"]["code"], "SYSTEM_NOT_FOUND")
        self.assertEqual(missing_run.status_code, 404)
        self.assertEqual(missing_run.json()["detail"]["code"], "REVIEW_RUN_NOT_FOUND")
        self.assertEqual(invalid_run.status_code, 422)
        self.assertTrue(unchanged_snapshot)


if __name__ == "__main__":
    unittest.main()
