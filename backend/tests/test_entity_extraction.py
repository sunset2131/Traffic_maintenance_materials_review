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


if __name__ == "__main__":
    unittest.main()
