import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline.orchestrator import _certificate_review_rule, _certificate_sheet_record, _set_certificate_sheet_presence


class CertificateReviewTests(unittest.TestCase):
    def setUp(self):
        self.headers = "序号\t域名\t证书类型\t部署组件\t服务器\t证书文件路径\t私钥文件路径\t颁发机构\t签发日期\t到期日期\t剩余天数\t续期方式\t续期负责人\t备注"
        self.path = "8.资产配置管理/8.1 系统资产表.xlsx"

    def document(self, rows):
        return {"path": self.path, "content": "=== 证书清单 ===\n" + self.headers + "\n" + rows + "\n=== 填写说明 ===\n说明"}

    def test_template_example_and_placeholder_rows_do_not_count(self):
        docs = [self.document("【示例】1\txx.example.com\t单域名\tnginx\t192.0.2.13\t/etc/example.pem\t/etc/example.key\tDigiCert\t2026-03-01\t2027-03-01\t115\t手工申请\t示例负责人\t\n2\tTBD\t待填写\txxx\t\t\t\t\t\t\t\t\t\t")]
        self.assertIsNone(_certificate_sheet_record(docs))
        fields = {"证书清单": {"found": True}}
        _set_certificate_sheet_presence(fields, docs)
        self.assertFalse(fields["证书清单"]["found"])

    def test_real_certificate_row_counts(self):
        docs = [self.document("3\tapi.example.com\t单域名\tnginx\t10.0.0.5\t/etc/ssl/api.pem\t/etc/ssl/api.key\tDigiCert\t2026-03-01\t2027-03-01\t115\t手工申请\t张三\t")]
        self.assertIsNotNone(_certificate_sheet_record(docs))
        fields = {"证书清单": {"found": False}}
        _set_certificate_sheet_presence(fields, docs)
        self.assertTrue(fields["证书清单"]["found"])
        self.assertEqual(fields["证书清单"]["source"], self.path)

    def test_certificate_policy_is_normal_and_does_not_change_critical_fields(self):
        rules = json.loads((Path(__file__).resolve().parents[1] / "rules.json").read_text(encoding="utf-8"))
        for rule in (item for item in rules["check_items"] if item["name"] == "资产配置管理"):
            adjusted = _certificate_review_rule(rule)
            self.assertIn("证书清单", adjusted["optional_fields"])
            self.assertNotIn("证书清单", adjusted["critical_fields"])
            self.assertTrue(any("普通项" in criteria and "示例" in criteria for criteria in adjusted["semantic_criteria"]))
            self.assertTrue(any("兼容新旧" in criteria for criteria in adjusted["semantic_criteria"]))
            self.assertIn("系统拓扑图", adjusted["critical_fields"])
            self.assertIn("系统拓扑图", adjusted["program_verified_fields"])
            self.assertTrue(any("新增列缺失" in criteria and "旧版表头可继续使用" in criteria for criteria in adjusted["semantic_criteria"]))


if __name__ == "__main__":
    unittest.main()
