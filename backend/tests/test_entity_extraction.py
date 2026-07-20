import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pipeline import entity_extractor


class EntityExtractionTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)

    def tearDown(self):
        self.temp_dir.cleanup()

    def write_material(self, name: str, content: str) -> Path:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def test_scans_all_text_and_keeps_explicit_relations(self):
        self.write_material(
            "02-账号/账号.txt",
            "系统：订单系统 用户名：ops 主机：10.0.0.1\n",
        )
        self.write_material(
            "01-接口/接口.txt",
            "GET https://10.0.0.1/api/orders\n主机名：app.example.com\n",
        )

        result = entity_extractor.extract_entity_information(
            str(self.root),
            enabled=False,
        )

        self.assertEqual(result["status"], "complete")
        self.assertFalse(result["ai_called"])
        self.assertTrue(any("10.0.0.1" in host["ips"] for host in result["hosts"]))
        self.assertTrue(any("explicit_label" in host["extraction_methods"] for host in result["hosts"]))
        interface = result["interfaces"][0]
        self.assertEqual(interface["method"], "GET")
        self.assertEqual(interface["association_method"], "rule")
        account = result["accounts"][0]
        self.assertEqual(account["username"], "ops")
        self.assertEqual(account["association_method"], "explicit")

    def test_ai_is_called_once_and_untrusted_hosts_are_rejected(self):
        self.write_material("材料.txt", "主机名：app.example.com\n")
        calls = []

        def fake_call(text):
            calls.append(text)
            return {
                "hosts": [
                    {
                        "hostname": "app.example.com",
                        "source_file": "材料.txt",
                        "evidence": "主机名：app.example.com",
                        "system": "订单系统",
                    },
                    {
                        "hostname": "fake.example.com",
                        "source_file": "missing.txt",
                        "evidence": "伪造来源",
                    },
                    {
                        "hostname": "redis.conf",
                        "source_file": "材料.txt",
                        "evidence": "主机名：app.example.com",
                    },
                ],
                "interfaces": [],
                "accounts": [],
            }

        with patch.object(entity_extractor, "AI_API_KEY", "test-key"), patch.object(
            entity_extractor,
            "_call_ai",
            fake_call,
        ):
            result = entity_extractor.extract_entity_information(
                str(self.root),
                enabled=True,
            )

        self.assertEqual(len(calls), 1)
        self.assertTrue(result["ai_called"])
        self.assertEqual(result["status"], "complete")
        self.assertTrue(any(host.get("system") == "订单系统" for host in result["hosts"]))
        hostnames = {name for host in result["hosts"] for name in host.get("hostnames", [])}
        self.assertNotIn("fake.example.com", hostnames)
        self.assertNotIn("redis.conf", hostnames)

    def test_file_names_and_code_identifiers_are_not_hostnames(self):
        self.write_material(
            "维护.txt",
            "\n".join(
                [
                    "./redis-server ../redis.conf --daemonize yes",
                    "tail -F /logs/nohup.out",
                    "systemctl start keepalived.service",
                    "./stutdown.sh",
                    "异常 java.lang.runtimeexception",
                    "类 org.springframework.scheduling.quartz.schedulerfactorybean",
                    "主机名：server01",
                    "主机名\t用途",
                    "asset01.example.invalid\t应用服务器",
                    "接口：https://api.example.com/orders",
                    "主机 10.0.0.1 对应 lb.example.invalid",
                ]
            ),
        )

        result = entity_extractor.extract_entity_information(
            str(self.root),
            enabled=False,
        )
        hostnames = {name for host in result["hosts"] for name in host.get("hostnames", [])}

        self.assertTrue(
            {"server01", "asset01.example.invalid", "api.example.com", "lb.example.invalid"}
            <= hostnames
        )
        rejected = {
            "redis.conf",
            "nohup.out",
            "keepalived.service",
            "stutdown.sh",
            "java.lang.runtimeexception",
            "org.springframework.scheduling.quartz.schedulerfactorybean",
        }
        self.assertFalse(rejected & hostnames)

    def test_dotted_document_section_numbers_are_not_ips(self):
        self.write_material(
            "系统架构功能介绍.txt",
            "\n".join(
                [
                    "2.2.1.1 党建宣传内容管理整体介绍",
                    "2.2.1.2 功能介绍",
                    "2.2.1.3 数据表结构",
                    "2.2.2.1 web 端",
                    "2.2.2.2 小程序端",
                    "2.2.3.1 情况概览介绍",
                    "2.2.3.2 功能介绍（产业振兴为例）",
                    "2.2.3.3 数据表结构",
                    "2.2.3.4 接口功能介绍",
                    "2.2.3.5 Shipping 功能",
                ]
            ),
        )

        result = entity_extractor.extract_entity_information(
            str(self.root),
            enabled=False,
        )
        ips = {value for host in result["hosts"] for value in host.get("ips", [])}

        self.assertFalse(ips)

    def test_real_ips_with_network_context_are_preserved(self):
        self.write_material(
            "主机清单.txt",
            "\n".join(
                [
                    "主机 IP：2.2.1.1",
                    "2.2.1.2 应用服务器",
                    "2.2.1.3:8080",
                    "https://2.2.1.4/api/status",
                    "2.2.1.5",
                    "IPv6：2001:db8::1",
                ]
            ),
        )

        result = entity_extractor.extract_entity_information(
            str(self.root),
            enabled=False,
        )
        ips = {value for host in result["hosts"] for value in host.get("ips", [])}

        self.assertEqual(
            ips,
            {"2.2.1.1", "2.2.1.2", "2.2.1.3", "2.2.1.4", "2.2.1.5", "2001:db8::1"},
        )

    def test_placeholder_hostname_in_url_is_filtered_but_url_is_kept(self):
        self.write_material(
            "接口说明.txt",
            "接口地址：https://xxx.xxx.xxx.xx/api/status\n",
        )

        result = entity_extractor.extract_entity_information(
            str(self.root),
            enabled=False,
        )

        hostnames = {
            name
            for host in result["hosts"]
            for name in host.get("hostnames", [])
        }
        self.assertNotIn("xxx.xxx.xxx.xx", hostnames)
        self.assertEqual(result["interfaces"][0]["url"], "https://xxx.xxx.xxx.xx/api/status")

    def test_legacy_placeholder_hosts_are_removed_without_mutating_input(self):
        raw = {
            "status": "complete",
            "hosts": [{
                "id": "legacy-host",
                "ips": [],
                "hostnames": ["xxx.xxx.xxx.xx"],
                "extraction_methods": ["url"],
            }],
            "interfaces": [{"host_id": "legacy-host", "url": "https://xxx.xxx.xxx.xx/api"}],
            "accounts": [],
            "warnings": [],
        }

        sanitized = entity_extractor.sanitize_extracted_information(raw)

        self.assertEqual(raw["hosts"][0]["hostnames"], ["xxx.xxx.xxx.xx"])
        self.assertEqual(sanitized["hosts"], [])
        self.assertNotIn("host_id", sanitized["interfaces"][0])
        self.assertIn("已过滤历史占位主机名", sanitized["warnings"][-1])

        report = {"system_name": "测试系统", "extracted_information": raw}
        sanitized_report = entity_extractor.sanitize_report_extracted_information(report)
        self.assertEqual(sanitized_report["extracted_information"]["hosts"], [])
        self.assertEqual(report["extracted_information"]["hosts"][0]["id"], "legacy-host")


if __name__ == "__main__":
    unittest.main()
