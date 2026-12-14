import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pipeline.ai_decision import (
    _apply_ai_semantic_matches, _build_decision, _has_reference,
    _verified_semantic_findings, make_decision, scoring_evidence,
)
from pipeline.report_builder import build_report


class SemanticSeverityTests(unittest.TestCase):
    def setUp(self):
        content = "接口地址：https://service.example/api/213121231；恢复步骤：待补充；地址单元格：213121231"
        self.evidence = scoring_evidence([{"file_name": "材料.xlsx", "content": content}])
        self.fields = {"URL地址": {"found": True, "value": "https://service.example/api/213121231", "source": "材料.xlsx", "evidence": content, "confidence": "high"}}

    def finding(self, **changes):
        return {"field": "URL地址", "adequate": False, "source": "材料.xlsx", "evidence": "https://service.example/api/213121231", "issue": "数字路径疑似测试地址，建议核实", "certainty": "uncertain", "impact": "", **changes}

    def decide(self, findings, fields=None, score=30):
        return _build_decision(
            fields=self.fields if fields is None else fields, required_fields=["URL地址"],
            critical_fields=["URL地址"], optional_fields=[], semantic_critical_fields=["URL地址"],
            completeness=40, ai_result={"semantic_findings": findings, "score_detail": {"compliance": score, "defect_risk": 15}, "reason": "仅普通提醒，但审核不通过", "suggestions": []},
            evidence=self.evidence, missing_fields=[],
        )

    def test_suspected_numeric_url_is_warning_at_full_score(self):
        result = self.decide([self.finding()])
        self.assertTrue(result["pass"])
        self.assertEqual(result["score"], 100)
        self.assertEqual(result["review_status"], "warning")
        self.assertEqual(result["critical_semantic_findings"], [])
        self.assertNotIn("审核不通过", result["reason"])
        self.assertNotIn("缺失 0 项", result["reason"])
        self.assertIn("疑似", result["reason"])

    def test_uncertain_language_overrides_claimed_confirmation(self):
        for issue in ["疑似测试地址", "可能未配置", "建议核实地址", "无法确认是否有效", "possibly invalid"]:
            with self.subTest(issue=issue):
                result = self.decide([self.finding(issue=issue, certainty="confirmed", impact="无法据此定位服务")])
                self.assertTrue(result["pass"])
                self.assertEqual(result["semantic_findings"][0]["certainty"], "uncertain")

    def test_confirmed_issue_requires_concrete_impact(self):
        for impact in ["", "无", "无影响", "不影响交维", "unknown", "N/A"]:
            with self.subTest(impact=impact):
                self.assertTrue(self.decide([self.finding(issue="地址信息不足", certainty="confirmed", impact=impact)])["pass"])

    def test_numeric_only_address_with_confirmed_impact_blocks(self):
        result = self.decide([self.finding(evidence="地址单元格：213121231", issue="地址只有数字，缺少主机和服务地址", certainty="confirmed", impact="无法依据清单定位接口调用地址")])
        self.assertFalse(result["pass"])
        self.assertEqual(result["score"], 100)
        self.assertEqual(len(result["critical_semantic_findings"]), 1)
        self.assertIn("明确影响交维", result["reason"])
        self.assertNotIn("仅普通提醒", result["reason"])

    def test_confirmed_recovery_template_still_blocks(self):
        finding = self.finding(field="故障处理流程", evidence="恢复步骤：待补充", issue="恢复步骤未完成", certainty="confirmed", impact="没有可执行恢复步骤，无法指导故障恢复")
        result = _verified_semantic_findings([finding], self.evidence, ["故障处理流程"])
        self.assertTrue(result[0]["blocking"])

    def test_optional_field_cannot_block_even_with_confirmed_impact(self):
        result = self.decide([self.finding(field="接口用途", issue="描述不完整", certainty="confirmed", impact="无法明确接口用途")])
        self.assertTrue(result["pass"])
        self.assertEqual(result["review_status"], "warning")

    def test_legacy_finding_without_certainty_remains_warning(self):
        finding = self.finding(issue="地址需完善")
        del finding["certainty"]
        del finding["impact"]
        self.assertTrue(self.decide([finding])["pass"])

    def test_unverified_and_adequate_findings_are_ignored(self):
        for finding in [self.finding(evidence="原文不存在"), self.finding(adequate=True), self.finding(source="")]:
            with self.subTest(finding=finding):
                self.assertEqual(_verified_semantic_findings([finding], self.evidence, ["URL地址"]), [])

    def test_reference_accepts_formatting_but_preserves_signed_numbers(self):
        body = scoring_evidence([{"file_name": "a.txt", "content":
            "api address: https://x\r\n接口地址:h (生产)\r\n欠款 −10 元，余额 20 元，余量 0.10 千克"}])
        for text in ("API Address: https://X", "接口地址：h", "（生产）", "—10元", "-10 元", "20元"):
            with self.subTest(text=text):
                self.assertTrue(_has_reference("a.txt", text, body))
        for text in ("10 元", "+10 元", "-20元", "10 千克", "0 元", "-1", "0.1"):
            with self.subTest(text=text):
                self.assertFalse(_has_reference("a.txt", text, body))

    def test_all_semantic_consumers_enforce_source_and_sign(self):
        self.evidence = scoring_evidence([
            {"file_name": "a.txt", "content": "正常\r\n--- b.txt ---\r\n示例"},
            {"file_name": "b.txt", "content": "-10 严重缺陷"},
        ])
        for source, quote, valid in (
            ("a.txt", "-10 严重缺陷", False), ("b.txt", "10 严重缺陷", False),
            ("b.txt", "--- b.txt ---", False), ("b.txt", "示例", False),
            ("b.txt", "－10 严重缺陷", True),
        ):
            with self.subTest(source=source, quote=quote):
                finding = self.finding(source=source, evidence=quote, issue="严重缺陷",
                                       certainty="confirmed", impact="导致服务不可用")
                self.assertEqual(bool(self.decide([finding])["critical_semantic_findings"]), valid)
                fields = {}
                match = dict(source=source, evidence=quote, required_field="URL地址", matched=True, value="x")
                _apply_ai_semantic_matches(fields, [match], ["URL地址"], self.evidence, set())
                self.assertEqual("URL地址" in fields, valid)

    def test_quote_must_not_split_a_numeric_token_or_change_a_range_to_a_negative(self):
        for sign in "-‐‑﹣－−—–":
            body = scoring_evidence([{"file_name": "a", "content": f"欠款 {sign} 10 元"}])
            with self.subTest(sign=sign):
                self.assertTrue(_has_reference("a", "-10 元", body))
                self.assertFalse(_has_reference("a", "10 元", body))
        for value, incorrect in (
            ("-0.10", ".10"), ("-.10", ".10"), ("10,000", "10"), ("10,000", "000"),
            ("10.5", "10."), ("10,000.50", "000.50"), ("-1.2e-3", "-3"), ("10—20", "-20"),
        ):
            body = scoring_evidence([{"file_name": "a", "content": f"金额 {value} 元"}])
            with self.subTest(value=value, incorrect=incorrect):
                self.assertTrue(_has_reference("a", value, body))
                self.assertFalse(_has_reference("a", incorrect, body))
        for dash in "-—–":
            body = scoring_evidence([{"file_name": "a", "content": f"余量 10 {dash} 20 千克"}])
            self.assertTrue(_has_reference("a", "20 千克", body))
            self.assertFalse(_has_reference("a", "-20 千克", body))

    def test_missing_critical_field_still_fails(self):
        result = self.decide([self.finding()], fields={"URL地址": {"found": False}})
        self.assertFalse(result["pass"])
        self.assertIn("URL地址", result["critical_missing_fields"])

    def test_low_score_is_not_overridden_by_warning(self):
        result = self.decide([self.finding()], score=0)
        self.assertFalse(result["pass"])
        self.assertLess(result["score"], 80)
        self.assertIn("低于通过线", result["reason"])

    def test_mixed_warning_and_blocker_have_consistent_reason(self):
        result = self.decide([self.finding(), self.finding(evidence="地址单元格：213121231", issue="缺少完整地址", certainty="confirmed", impact="无法定位接口调用地址")])
        self.assertFalse(result["pass"])
        self.assertIn("明确影响交维", result["reason"])
        self.assertIn("语义检查预警", result["reason"])

    def test_report_accepts_warning_but_rejects_confirmed_blocker(self):
        warning = self.decide([self.finding()])
        warning["item_name"] = "统一服务台"
        report = build_report({"system_name": "测试系统", "domain": "B"}, [warning], {"统一服务台": True})
        self.assertEqual(report["summary"]["review_outcome"], "passed")
        self.assertEqual(report["summary"]["warning_count"], 1)
        self.assertEqual(report["rectification_items"], [])
        blocker = self.decide([self.finding(issue="缺少完整地址", certainty="confirmed", impact="无法定位接口调用地址")])
        blocker["item_name"] = "统一服务台"
        report = build_report({"system_name": "测试系统", "domain": "B"}, [blocker], {})
        self.assertEqual(report["summary"]["review_outcome"], "failed")
        self.assertEqual(len(report["rectification_items"]), 1)

    def test_bm_rule_real_decision_and_ai_prompt(self):
        rules = json.loads((Path(__file__).resolve().parents[1] / "rules.json").read_text(encoding="utf-8"))
        rule = next(item for item in rules["check_items"] if item["name"] == "统一服务台")
        extracted = {field: {**self.fields["URL地址"], "value": field} for field in rule["required_fields"]}
        raw = json.dumps({"score_detail": {"compliance": 30, "evidence_quality": 15, "defect_risk": 15}, "reason": "仅普通提醒", "missing_fields": [], "suggestions": [], "semantic_findings": [self.finding()]}, ensure_ascii=False)
        response = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=raw))])
        with patch("pipeline.ai_decision.create_chat_completion", return_value=response) as request:
            result = make_decision(rule, extracted, [], self.evidence)
        self.assertTrue(result["pass"])
        self.assertEqual(result["review_status"], "warning")
        self.assertEqual(result["score"], 100)
        self.assertEqual(request.call_count, 1)
        self.assertEqual(len(result["semantic_findings"]), 1)
        self.assertIn("certainty", str(request.call_args))
        self.assertIn("数字URL路径", str(request.call_args))


if __name__ == "__main__":
    unittest.main()
