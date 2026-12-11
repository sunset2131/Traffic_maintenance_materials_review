import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from config import settings_scope
from pipeline.material_index import MaterialIndex, classify_block
from pipeline import material_index, ai_extractor


class MaterialIndexTests(unittest.TestCase):
    def test_flat_text_survives_structured_parse_failure(self):
        index = MaterialIndex("/tmp", [{"path": "资产.txt", "content": "主机名：app01"}], [{"path": "资产.txt", "parse_error": "failure", "content": ""}])
        results = index.retrieve({"required_fields": ["主机名"]}, {})
        self.assertEqual(results[0]["content"], "主机名：app01")
        self.assertTrue(index.warnings)

    def test_ai_labels_update_both_block_and_file_labels(self):
        index = MaterialIndex("/tmp", [], [{"path": "其他.txt", "content": "gateway listens on 8080", "block_id": "line-1"}])
        response = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content='{"blocks":[{"id":0,"categories":["program"],"concrete":true}]}'))])
        with patch.object(material_index, "AI_API_KEY", "key"), patch.object(material_index, "create_chat_completion", return_value=response):
            index.classify_with_ai()
        self.assertIn("program", index.blocks[0]["file_categories"])
        self.assertIn("program", index.files["其他.txt"]["categories"])

    def test_retrieval_failure_falls_back_to_legacy_documents(self):
        index = MaterialIndex("/tmp", [], [])
        docs = [{"path": "资产.txt", "content": "主机名：app01"}]
        expected = {"主机信息": {"found": True, "value": "app01"}}
        with patch.object(index, "retrieve", side_effect=RuntimeError("broken index")), patch.object(ai_extractor, "_extract_fields_once", return_value=expected) as extractor:
            result = ai_extractor.extract_fields({"required_fields": ["主机信息"]}, docs, material_index=index)
        self.assertEqual(result, expected)
        extractor.assert_called_once_with({"required_fields": ["主机信息"]}, docs, None)

    def test_intro_block_keeps_intro_classification(self):
        block = classify_block({"path": "系统架构功能介绍.txt", "content": "本系统采用微服务架构，介绍系统功能与系统集成。"})
        self.assertEqual(block["categories"], ["intro"])

    def test_mixed_table_block_keeps_multiple_categories(self):
        block = classify_block({
            "path": "资产配置管理.xlsx",
            "content": "主机名\t账号\t程序\t端口\napp01\tappuser\tNginx\t8080",
            "source_columns": [{"header": "主机名", "value": "app01"}],
        })
        self.assertTrue({"asset_host", "account", "program"} <= set(block["categories"]))

    def test_retrieve_expands_without_hard_filtering(self):
        index = MaterialIndex("/tmp", [{"path": "a.txt", "content": "接口地址 https://a.example/api"}], [{"path": "a.txt", "file_name": "a.txt", "block_id": "line-1", "content": "接口地址 https://a.example/api", "source_location": {}}])
        result = index.retrieve({"name": "接口审核", "required_fields": ["接口地址"]}, {}, directory="/tmp")
        self.assertEqual(len(result), 1)
        self.assertIn("block_id=line-1", result[0]["file_name"])

    def test_coordinate_metadata_does_not_crowd_out_evidence(self):
        path = "演练记录.xlsx"
        quote = "恢复时间：30 分钟"
        blocks = [
            {"path": path, "block_id": f"row-{row}", "content": "已核对演练步骤。" * 8,
             "source_location": {"sheet": "演练", "row": row}}
            for row in range(1, 9)
        ]
        blocks[-1]["content"] = quote
        enriched = [
            {**block, "source_location": {**block["source_location"], "origin": "original",
                                         "merge_ranges": [f"{column}{row}:{column}{row + 1}"
                                                          for column in "ABCDEFGHIJKLMNOPQRST"]}}
            for row, block in enumerate(blocks, 1)
        ]
        rule = {"required_fields": []}
        ordinary = MaterialIndex("/tmp", [], blocks).retrieve(rule, {}, level=2)
        expanded = MaterialIndex("/tmp", [], enriched).retrieve(rule, {}, level=2)

        with settings_scope({"MAX_TEXT_LENGTH": 2000}):
            expected = ai_extractor._build_evidence_text(ordinary, [], {})
            context = ai_extractor._build_evidence_text(expanded, [], {})

        self.assertEqual(context, expected)
        self.assertIn(quote, context)
        result = ai_extractor._normalize_extracted({"恢复时间": {
            "found": True, "value": "30 分钟", "source": expanded[-1]["file_name"], "evidence": quote,
        }}, ["恢复时间"], expanded)["恢复时间"]
        self.assertEqual(result["source"], path)
        self.assertEqual(result["source_block_id"], "row-8")
        self.assertEqual(result["source_location"], enriched[-1]["source_location"])

    def test_classification_failure_preserves_rule_labels_with_location_warning(self):
        index = MaterialIndex("/tmp", [], [{"path": "资产.txt", "content": "主机名：app01", "block_id": "line-1"}])
        with patch.object(material_index, "AI_API_KEY", "key"), patch.object(material_index, "AI_MAX_RETRIES", 1), patch.object(material_index, "create_chat_completion", side_effect=RuntimeError("failure")):
            index.classify_with_ai()
        self.assertIn("asset_host", index.blocks[0]["categories"])
        self.assertIn("资产.txt", index.warnings[0])

    def test_classification_preview_scrubs_encoded_password_and_plain_secrets(self):
        index = MaterialIndex("/tmp", [], [{"path": "部署.txt", "content": "Nginx 端口：8080 密码：SecretValue123 https://api.example/a?password=EncodedSecret999", "block_id": "line-1"}])
        response = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content='{"blocks":[{"id":0,"categories":["program"],"concrete":true}]}'))])
        with patch.object(material_index, "AI_API_KEY", "key"), patch.object(material_index, "create_chat_completion", return_value=response) as client:
            index.classify_with_ai()
        sent = str(client.call_args.kwargs["messages"])
        self.assertNotIn("SecretValue123", sent)
        self.assertNotIn("EncodedSecret999", sent)

    def test_review_expands_after_missing_fields_and_retains_found_fields(self):
        index = MaterialIndex("/tmp", [{"path": "other.txt", "content": "其他信息"}], [
            {"path": "selected/a.txt", "content": "接口名称：A", "block_id": "1"},
            {"path": "outside/b.txt", "content": "接口参数：limit", "block_id": "2"},
        ])
        outputs = [
            {"接口名称": {"found": True, "value": "A"}, "接口参数": {"found": False}},
            {"接口参数": {"found": True, "value": "limit"}},
        ]
        with patch.object(ai_extractor, "_extract_fields_once", side_effect=outputs) as extract:
            result = ai_extractor.extract_fields({"name": "接口检查", "required_fields": ["接口名称", "接口参数"]}, index.docs, material_index=index, directory="/tmp/selected")
        self.assertEqual(extract.call_count, 2)
        self.assertTrue(result["接口名称"]["found"])
        self.assertTrue(result["接口参数"]["found"])
        self.assertTrue(any(doc["path"] == "outside/b.txt" for doc in extract.call_args.args[1]))


if __name__ == "__main__":
    unittest.main()
