import sys
import tempfile
import threading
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
        self.write_material("材料.txt", "系统：订单系统 主机名：app.example.com\n")
        calls = []

        def fake_call(text):
            calls.append(text)
            return {
                "hosts": [
                    {
                        "hostname": "app.example.com",
                        "source_file": "材料.txt",
                        "evidence": "系统：订单系统 主机名：app.example.com",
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
                        "evidence": "系统：订单系统 主机名：app.example.com",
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

    def test_long_material_is_split_and_tail_files_reach_ai(self):
        self.write_material("01-first.txt", "主机名：server01 用途：" + "A" * 350)
        self.write_material("99-last.txt", "tail-marker https://api.example.com/final")
        calls = []
        lock = threading.Lock()
        barrier = threading.Barrier(2)
        active = 0
        peak_active = 0

        def fake_call(text):
            nonlocal active, peak_active
            calls.append(text)
            with lock:
                active += 1
                peak_active = max(peak_active, active)
            barrier.wait(timeout=3)
            with lock:
                active -= 1
            return {"hosts": [], "interfaces": [], "accounts": []}

        with patch.object(entity_extractor, "AI_API_KEY", "test-key"), patch.object(
            entity_extractor, "ENTITY_EXTRACTION_CHUNK_SIZE", 120
        ), patch.object(entity_extractor, "ENTITY_EXTRACTION_CONCURRENCY", 3), patch.object(
            entity_extractor, "_call_ai", fake_call
        ):
            result = entity_extractor.extract_entity_information(str(self.root), enabled=True)

        self.assertGreater(len(calls), 1)
        self.assertGreaterEqual(peak_active, 2)
        self.assertTrue(any("tail-marker" in call for call in calls))
        self.assertTrue(result["ai_called"])
        self.assertTrue(any("https://api.example.com/final" == item["url"] for item in result["interfaces"]))

    def test_ai_enrichment_requires_matching_source_evidence_and_tracks_conflicts(self):
        self.write_material("hosts.txt", "host: app.example.com os: Linux\nhost: app.example.com os: Windows")

        def fake_call(text):
            os_name = "Linux" if "Linux" in text else "Windows"
            evidence = next(line for line in text.splitlines() if "os:" in line)
            return {
                "hosts": [{
                    "hostname": "app.example.com",
                    "os": os_name,
                    "environment": "",
                    "ports": [],
                    "services": [],
                    "source_file": "hosts.txt",
                    "evidence": evidence,
                    "confidence": "high",
                }, {
                    "hostname": "invented.example.com",
                    "os": "Unknown OS",
                    "source_file": "hosts.txt",
                    "evidence": "not present in source",
                }],
                "interfaces": [],
                "accounts": [],
            }

        with patch.object(entity_extractor, "AI_API_KEY", "test-key"), patch.object(
            entity_extractor, "ENTITY_EXTRACTION_CHUNK_SIZE", 80
        ), patch.object(entity_extractor, "_call_ai", fake_call):
            result = entity_extractor.extract_entity_information(str(self.root), enabled=True)

        host = next(item for item in result["hosts"] if "app.example.com" in item["hostnames"])
        self.assertEqual(host["os"], ["Linux", "Windows"])
        self.assertEqual(host["conflicts"][0]["field"], "os")
        self.assertTrue(host["source_evidence"])
        self.assertEqual(host["source_evidence"][0]["location"]["line"], 1)
        self.assertNotIn("invented.example.com", {name for item in result["hosts"] for name in item["hostnames"]})

    def test_rule_extraction_keeps_new_fields_empty_without_evidence(self):
        self.write_material("account.txt", "用户名：operator")
        result = entity_extractor.extract_entity_information(str(self.root), enabled=False)
        account = result["accounts"][0]
        self.assertEqual(account["role"], "")
        self.assertEqual(account["permissions"], [])
        self.assertEqual(account["purpose"], "")

    def test_account_identity_is_enriched_without_duplicate_for_same_source(self):
        accumulator = entity_extractor._Accumulator()
        accumulator._add_account("operator", "", "", "account.txt", "用户名：operator")
        accumulator._add_account("operator", "Order System", "", "account.txt", "用户名：operator 系统：Order System")

        accounts = accumulator.finalize()["accounts"]
        self.assertEqual(len(accounts), 1)
        self.assertEqual(accounts[0]["system"], "Order System")

    def test_failed_ai_chunk_keeps_other_results_and_marks_partial(self):
        self.write_material("01-failure.txt", "主机名：chunk-fails")
        self.write_material("02-valid.txt", "https://api.example.com/healthy")

        def fake_call(text):
            if "chunk-fails" in text:
                raise RuntimeError("temporary model failure")
            return {"hosts": [], "interfaces": [], "accounts": []}

        with patch.object(entity_extractor, "AI_API_KEY", "test-key"), patch.object(
            entity_extractor, "AI_MAX_RETRIES", 1
        ), patch.object(entity_extractor, "_call_ai", fake_call):
            result = entity_extractor.extract_entity_information(str(self.root), enabled=True)

        self.assertEqual(result["status"], "partial")
        self.assertTrue(any(item["url"] == "https://api.example.com/healthy" for item in result["interfaces"]))
        self.assertTrue(any("01-failure.txt" in warning for warning in result["warnings"]))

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
            {"server01", "asset01.example.invalid", "lb.example.invalid"}
            <= hostnames
        )
        self.assertNotIn("api.example.com", hostnames)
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

    def test_structured_rows_keep_host_attributes_local_and_do_not_pair_multiple_values(self):
        from openpyxl import Workbook

        workbook = Workbook()
        sheet = workbook.active
        sheet.append(["Hostname", "IP", "OS", "System"])
        sheet.append(["app-a.example.com", "10.0.0.1", "Linux", "Order"])
        sheet.append(["app-b.example.com", "10.0.0.2", "Windows", "Billing"])
        workbook.save(self.root / "hosts.xlsx")

        result = entity_extractor.extract_entity_information(str(self.root), enabled=False)
        hosts = {host["hostnames"][0]: host for host in result["hosts"]}

        self.assertEqual(hosts["app-a.example.com"]["ips"], ["10.0.0.1"])
        self.assertEqual(hosts["app-a.example.com"]["os"], "Linux")
        self.assertEqual(hosts["app-a.example.com"]["system"], "Order")
        self.assertEqual(hosts["app-b.example.com"]["ips"], ["10.0.0.2"])
        self.assertEqual(hosts["app-b.example.com"]["os"], "Windows")
        self.assertEqual(hosts["app-b.example.com"]["system"], "Billing")

    def test_ai_attributes_must_come_from_the_matching_table_column(self):
        accumulator = entity_extractor._Accumulator()
        block = {
            "path": "hosts.xlsx",
            "block_id": "Sheet1-row-2",
            "content": "Hostname\tEnvironment\napp.example.com\tproduction",
            "source_location": {"sheet": "Sheet1", "row": 2},
            "source_columns": [
                {"column": 1, "header": "Hostname", "value": "app.example.com"},
                {"column": 2, "header": "Environment", "value": "production"},
            ],
            "source_headers": ["Hostname", "Environment"],
        }
        accumulator.merge_ai({"hosts": [{
            "hostname": "app.example.com",
            "os": "production",
            "source_file": "hosts.xlsx",
            "source_block_id": "Sheet1-row-2",
            "evidence": block["content"],
        }]}, {"hosts.xlsx": [block]})

        hosts = accumulator.finalize()["hosts"]
        self.assertEqual(len(hosts), 1)
        self.assertEqual(hosts[0]["hostnames"], ["app.example.com"])
        self.assertEqual(hosts[0]["os"], "")

    def test_ai_invalid_host_identifier_is_skipped_without_aborting_merge(self):
        accumulator = entity_extractor._Accumulator()
        block = {
            "path": "hosts.txt",
            "block_id": "line-1",
            "content": "host value: https://app.example.com/path; fallback host: valid.example.com",
            "source_location": {"line": 1},
            "source_columns": [],
        }

        accumulator.merge_ai({"hosts": [
            {
                "hostname": "https://app.example.com/path",
                "source_file": "hosts.txt",
                "source_block_id": "line-1",
                "evidence": block["content"],
            },
            {
                "hostname": "valid.example.com",
                "source_file": "hosts.txt",
                "source_block_id": "line-1",
                "evidence": "valid.example.com",
            },
        ]}, {"hosts.txt": [block]})

        hosts = accumulator.finalize()["hosts"]
        self.assertEqual(len(hosts), 1)
        self.assertEqual(hosts[0]["hostnames"], ["valid.example.com"])

    def test_personnel_evidence_is_not_accepted_as_ai_account(self):
        accumulator = entity_extractor._Accumulator()
        block = {
            "path": "contacts.xlsx",
            "block_id": "Sheet1-row-2",
            "content": "维护人员\t陈立衡",
            "source_location": {"sheet": "Sheet1", "row": 2},
            "source_columns": [
                {"column": 1, "header": "维护人员", "value": "陈立衡"},
            ],
        }

        accumulator.merge_ai({"accounts": [{
            "username": "陈立衡",
            "source_file": "contacts.xlsx",
            "source_block_id": "Sheet1-row-2",
            "evidence": block["content"],
        }]}, {"contacts.xlsx": [block]})

        self.assertEqual(accumulator.finalize()["accounts"], [])

    def test_account_column_survives_when_same_row_has_personnel_column(self):
        accumulator = entity_extractor._Accumulator()
        block = {
            "path": "accounts.xlsx",
            "block_id": "Sheet1-row-2",
            "content": "账号\t维护人员\nsvc_openapi\t陈立衡",
            "source_location": {"sheet": "Sheet1", "row": 2},
            "source_columns": [
                {"column": 1, "header": "账号", "value": "svc_openapi"},
                {"column": 2, "header": "维护人员", "value": "陈立衡"},
            ],
        }

        accumulator.merge_ai({"accounts": [{
            "username": "svc_openapi",
            "source_file": "accounts.xlsx",
            "source_block_id": "Sheet1-row-2",
            "source_column": 1,
            "evidence": block["content"],
        }]}, {"accounts.xlsx": [block]})

        accounts = accumulator.finalize()["accounts"]
        self.assertEqual([item["username"] for item in accounts], ["svc_openapi"])

    def test_explicit_account_field_is_kept_but_personnel_phrase_is_rejected(self):
        self.write_material(
            "accounts.txt",
            "用户名：svc_openapi\n维护人员：陈立衡\n联系人：李明",
        )
        result = entity_extractor.extract_entity_information(str(self.root), enabled=False)
        usernames = {item["username"] for item in result["accounts"]}

        self.assertEqual(usernames, {"svc_openapi"})

    def test_sensitive_values_are_removed_from_entity_evidence_and_encoded_urls(self):
        evidence = entity_extractor._clean_evidence(
            "CREATE USER demo IDENTIFIED BY SecretValue123; 密码为 AnotherSecret456"
        )
        url = entity_extractor._normalize_url(
            "https://api.example.com/run?params=%3CUser%3E%3CPassword%3ESecretValue123%3C%2FPassword%3E%3C%2FUser%3E"
        )

        self.assertNotIn("SecretValue123", evidence)
        self.assertNotIn("AnotherSecret456", evidence)
        self.assertIn("[敏感凭据已移除]", evidence)
        self.assertEqual(url, "https://api.example.com/run")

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
