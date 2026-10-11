import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.material_privacy import redact_material_report


class MaterialPrivacyTests(unittest.TestCase):
    def test_redacts_material_values_but_keeps_system_identity(self):
        report = {
            "system_name": "demo-system",
            "domain": "BM",
            "reason": "contact zhangsan@example.com at 13812345678 from 192.168.1.10",
            "check_results": [{"fields": {
                "主机信息": {"value": "192.168.1.10"},
                "联系信息": {"email": "zhangsan@example.com", "phone": "13812345678"},
            }}],
        }

        result = redact_material_report(report)

        self.assertEqual(result["system_name"], "demo-system")
        self.assertIn("z******n@example.com", result["reason"])
        self.assertIn("138****5678", result["reason"])
        self.assertIn("192.*.*.10", result["reason"])
        fields = result["check_results"][0]["fields"]
        self.assertEqual(fields["主机信息"]["value"], "192.*.*.10")
        self.assertEqual(fields["联系信息"]["email"], "z******n@example.com")
        self.assertEqual(fields["联系信息"]["phone"], "138****5678")

    def test_always_omits_legacy_entity_information_without_mutating_report(self):
        report = {"system_name": "demo", "extracted_information": {"hosts": []}}
        for enabled in (True, False):
            with self.subTest(redaction=enabled):
                result = redact_material_report(report, redact_sensitive_values=enabled)
                self.assertNotIn("extracted_information", result)
                self.assertIn("extracted_information", report)

    def test_can_disable_material_redaction(self):
        report = {
            "reason": "contact zhangsan@example.com at 13812345678 from 192.168.1.10",
            "check_results": [{"fields": {"主机信息": {"value": "192.168.1.10"}}}],
        }

        result = redact_material_report(report, redact_sensitive_values=False)

        self.assertEqual(result, report)

    def test_masks_nested_contact_field_values(self):
        report = {
            "check_results": [{
                "fields": {
                    "联系人": {
                        "value": "张三",
                        "name": "张三",
                        "evidence": "联系人：张三，电话：13812345678",
                    },
                    "接口名称": {"value": "查询接口"},
                },
            }],
        }

        result = redact_material_report(report)
        contact = result["check_results"][0]["fields"]["联系人"]
        self.assertEqual(contact["value"], "张*")
        self.assertEqual(contact["name"], "张*")
        self.assertIn("联系人：张*", contact["evidence"])
        self.assertIn("138****5678", contact["evidence"])
        self.assertEqual(result["check_results"][0]["fields"]["接口名称"]["value"], "查询接口")


if __name__ == "__main__":
    unittest.main()
