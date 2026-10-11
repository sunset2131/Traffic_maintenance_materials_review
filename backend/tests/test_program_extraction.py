import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pipeline import entity_extractor


class ProgramExtractionTests(unittest.TestCase):
    def test_unknown_deployment_rows_have_distinct_ids(self):
        accumulator = entity_extractor._Accumulator()
        for line, port in ((1, 8080), (2, 9090)):
            accumulator._add_program("Nginx", {"ports": [port]}, {"path": "部署.txt", "block_id": f"line-{line}", "source_location": {"line": line}}, f"Nginx 端口：{port}", "rule", "high")
        result = accumulator.finalize()
        self.assertEqual(len({program["id"] for program in result["programs"]}), 2)

    def test_extension_conflict_retains_both_values_and_field_evidence(self):
        accumulator = entity_extractor._Accumulator()
        for source, workers in (("old.txt", "2"), ("new.txt", "4")):
            accumulator._add_program("Nginx", {"host": "app01", "attributes": {"worker_processes": workers}}, {"path": source}, f"Nginx 主机：app01 worker_processes：{workers}", "ai", "high")
        program = accumulator.finalize()["programs"][0]
        self.assertEqual(program["attributes"]["worker_processes"], ["2", "4"])
        self.assertEqual(program["conflicts"][0]["field"], "attributes.worker_processes")
        self.assertEqual(len(program["conflicts"][0]["alternatives"]), 2)

    def test_program_ai_does_not_take_values_from_wrong_table_columns(self):
        accumulator = entity_extractor._Accumulator()
        block = {"path": "软件.xlsx", "block_id": "row-2", "categories": ["program"], "content": "Nginx 1.24.0 /opt/nginx 8080", "source_columns": [{"header": "程序名称", "value": "Nginx"}, {"header": "版本", "value": "1.24.0"}, {"header": "安装路径", "value": "/opt/nginx"}, {"header": "端口", "value": "8080"}]}
        accumulator.merge_ai({"programs": [{"name": "Nginx", "version": "8080", "config_path": "/opt/nginx", "ports": [8080], "source_file": "软件.xlsx", "source_block_id": "row-2", "evidence": block["content"]}]}, {"软件.xlsx": [block]})
        program = accumulator.finalize()["programs"][0]
        self.assertEqual(program["version"], "")
        self.assertEqual(program["config_path"], "")
        self.assertEqual(program["ports"], [8080])

    def test_nginx_document_has_ports_paths_version_and_provenance(self):
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, "部署清单.txt").write_text("程序名称：Nginx 版本：1.24.0 安装路径：/usr/sbin/nginx 配置文件：/etc/nginx/nginx.conf 监听端口：8080 服务名：nginx.service", encoding="utf-8")
            report = entity_extractor.extract_entity_information(directory, enabled=False)
        self.assertEqual(report["status"], "complete")
        program = report["programs"][0]
        self.assertEqual(program["version"], "1.24.0")
        self.assertEqual(program["install_path"], "/usr/sbin/nginx")
        self.assertEqual(program["config_path"], "/etc/nginx/nginx.conf")
        self.assertEqual(program["ports"], [8080])
        self.assertEqual(program["service_name"], "nginx.service")
        self.assertEqual(program["source_evidence"][0]["location"]["line"], 1)
        self.assertIn("ports", program["field_provenance"])

    def test_arbitrary_program_table_and_separate_deployments(self):
        from openpyxl import Workbook

        with tempfile.TemporaryDirectory() as directory:
            workbook = Workbook()
            sheet = workbook.active
            sheet.append(["程序名称", "版本", "安装路径", "配置文件", "端口", "主机"])
            sheet.append(["OrderGateway", "2.0", "/opt/a", "/etc/a.yml", 8080, "host01"])
            sheet.append(["OrderGateway", "3.0", "/opt/b", "/etc/b.yml", 9090, "host02"])
            workbook.save(Path(directory, "软件清单.xlsx"))
            report = entity_extractor.extract_entity_information(directory, enabled=False)
        self.assertEqual(len(report["programs"]), 2)
        self.assertEqual(len({program["id"] for program in report["programs"]}), 2)
        first = next(program for program in report["programs"] if program["host"] == "host01")
        self.assertEqual(first["ports"], [8080])
        self.assertEqual(first["version"], "2.0")
        self.assertEqual(first["source_evidence"][0]["location"]["row"], 2)

    def test_intro_is_skipped_but_concrete_block_in_same_file_is_extracted(self):
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, "系统架构功能介绍.txt").write_text("系统架构使用 Nginx 提供统一入口。\n程序名称：Nginx 安装路径：/opt/nginx 端口：8080\n", encoding="utf-8")
            with patch.object(entity_extractor, "AI_API_KEY", "key"), patch.object(entity_extractor, "_call_ai", return_value={}) as client:
                report = entity_extractor.extract_entity_information(directory)
        sent = " ".join(call.args[0] for call in client.call_args_list)
        self.assertNotIn("统一入口", sent)
        self.assertIn("/opt/nginx", sent)
        self.assertEqual(report["programs"][0]["ports"], [8080])

    def test_program_ai_requires_block_evidence_and_filters_secrets(self):
        accumulator = entity_extractor._Accumulator()
        block = {"path": "部署.txt", "block_id": "line-1", "categories": ["program"], "content": "Nginx 版本：1.24.0 端口：8080 密码：SecretValue123", "source_location": {"line": 1}}
        accumulator.merge_ai({"programs": [{"name": "Nginx", "version": "1.24.0", "ports": [8080, 9999], "install_path": "/invented", "source_file": "部署.txt", "source_block_id": "line-1", "evidence": block["content"], "attributes": {"password": "SecretValue123"}}, {"name": "Tomcat", "source_file": "部署.txt", "evidence": block["content"]}]}, {"部署.txt": [block]})
        result = entity_extractor.sanitize_extracted_information(accumulator.finalize())
        self.assertEqual(len(result["programs"]), 1)
        self.assertEqual(result["programs"][0]["ports"], [8080])
        self.assertEqual(result["programs"][0]["install_path"], "")
        self.assertNotIn("SecretValue123", json.dumps(result, ensure_ascii=False))

    def test_website_is_neither_host_nor_interface_without_semantics(self):
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, "系统简介.txt").write_text("介绍：公司网站 https://www.company.com ，帮助地址 www.xxx.com。", encoding="utf-8")
            report = entity_extractor.extract_entity_information(directory, enabled=False)
        self.assertEqual(report["hosts"], [])
        self.assertEqual(report["interfaces"], [])


if __name__ == "__main__":
    unittest.main()
