import sys
import json
import threading
import time
import unittest
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pipeline import orchestrator


def _item(name: str) -> dict:
    return {
        "rule": {"name": name, "domains": ["BM"], "required_fields": ["系统名称"]},
        "dir": {"name": name, "path": f"/tmp/extract/{name}"},
    }


def _passthrough_report(domain_info, decisions, coverage):
    return {
        "system_name": domain_info.get("system_name"),
        "domain": domain_info.get("domain"),
        "check_results": decisions,
        "coverage": coverage,
    }


class ReviewPipelineConcurrencyTests(unittest.TestCase):
    def _run_pipeline(self, items, **overrides):
        defaults = {
            "extract_and_filter": "/tmp/extract",
            "build_material_index": orchestrator.MaterialIndex("/tmp/extract", [], []),
            "detect_domain": {
                "domain": "BM",
                "system_name": "测试系统",
                "check_dirs": [item["dir"] for item in items],
            },
            "load_rules": [item["rule"] for item in items],
            "load_synonyms": {},
            "match_check_items": items,
            "parse_material_directory": ([{"file_name": "a.txt", "path": "监控服务/a.txt", "content": "系统名称：测试"}], []),
            "_collect_coverage_docs": [],
            "extract_fields": {},
            "prescreen": {"missing_fields": []},
            "make_decision": {"pass": True, "score": 90},
            "analyze_coverage": {},
            "build_report": _passthrough_report,
        }
        defaults.update(overrides)
        with ExitStack() as stack:
            for name, value in defaults.items():
                behavior = {"side_effect": value} if callable(value) else {"return_value": value}
                stack.enter_context(patch.object(orchestrator, name, **behavior))
            return orchestrator.run(b"zip-bytes")

    def test_shared_index_is_used_for_review_without_entity_branch(self):
        index = orchestrator.MaterialIndex("/tmp/extract", [{"path": "监控服务/a.txt", "file_name": "a.txt", "content": "系统名称：测试"}], [])

        def extract_fields(*_args, **kwargs):
            self.assertIs(kwargs["material_index"], index)
            orchestrator.parse_material_directory.assert_not_called()
            return {}

        report = self._run_pipeline([_item("监控服务")], build_material_index=index, extract_fields=extract_fields)
        self.assertTrue(report["check_results"][0]["pass"])
        self.assertNotIn("extracted_information", report)
        self.assertFalse(hasattr(orchestrator, "extract_entity_information"))

    def test_index_failure_preserves_legacy_review_parsing(self):
        def failed_index(*_args, **_kwargs):
            raise RuntimeError("index unavailable")

        def extract_fields(*_args, **kwargs):
            self.assertIsNone(kwargs["material_index"])
            orchestrator.parse_material_directory.assert_called_once_with("/tmp/extract/监控服务", source_root="/tmp/extract")
            return {}

        report = self._run_pipeline([_item("监控服务")], build_material_index=failed_index, extract_fields=extract_fields)
        self.assertTrue(report["check_results"][0]["pass"])
        self.assertNotIn("extracted_information", report)

    def test_material_classification_remains_enabled_for_review(self):
        def build_index(*_args, **kwargs):
            self.assertTrue(kwargs["classify_ai"])
            return orchestrator.MaterialIndex("/tmp/extract", [], [])

        with patch.object(orchestrator, "MATERIAL_CLASSIFICATION_ENABLED", True):
            report = self._run_pipeline([_item("监控服务")], build_material_index=build_index)
        self.assertTrue(report["check_results"][0]["pass"])

    def test_check_items_still_run_concurrently(self):
        barrier = threading.Barrier(2)

        def fake_decision(rule, *_args, **_kwargs):
            barrier.wait(timeout=3)
            return {"pass": True, "score": 90, "reason": rule["name"]}

        with patch.object(orchestrator, "REVIEW_ITEM_CONCURRENCY", 2):
            report = self._run_pipeline([_item("检查一"), _item("检查二")], make_decision=fake_decision)
        self.assertEqual(len(report["check_results"]), 2)
        self.assertTrue(all(item["pass"] for item in report["check_results"]))

    def test_check_item_order_is_preserved_when_later_item_finishes_first(self):
        def fake_decision(rule, *_args, **_kwargs):
            if rule["name"] == "慢项":
                time.sleep(0.2)
            return {"pass": True, "score": 90, "reason": rule["name"]}

        with patch.object(orchestrator, "REVIEW_ITEM_CONCURRENCY", 3):
            report = self._run_pipeline([_item("慢项"), _item("快项")], make_decision=fake_decision)
        self.assertEqual([item["item_name"] for item in report["check_results"]], ["慢项", "快项"])

    def test_unimplemented_item_does_not_abort_others(self):
        def fake_decision(rule, *_args, **_kwargs):
            if rule["name"] == "未实现":
                raise NotImplementedError("评分模块尚未实现")
            return {"pass": True, "score": 88, "reason": rule["name"]}

        with patch.object(orchestrator, "REVIEW_ITEM_CONCURRENCY", 3):
            report = self._run_pipeline([_item("未实现"), _item("监控服务")], make_decision=fake_decision)
        by_name = {item["item_name"]: item for item in report["check_results"]}
        self.assertIn("模块尚未实现", by_name["未实现"]["reason"])
        self.assertTrue(by_name["监控服务"]["pass"])

    def test_missing_check_directory_is_included_for_failure(self):
        rule = {"name": "巡检服务", "domains": ["BM"], "required_fields": ["巡检方案"]}
        matched = orchestrator.match_check_items("BM", [], [rule])
        self.assertEqual(len(matched), 1)
        self.assertIsNone(matched[0]["dir"]["path"])

    def test_missing_optional_field_deducts_one_point_and_warns(self):
        from pipeline.ai_decision import _finalize_decision

        result = _finalize_decision(
            fields={"用户名": {"found": True, "source": "材料.xlsx", "evidence": "用户名值"}, "备注": {"found": False}},
            critical_fields=["用户名"],
            optional_fields=["备注"],
            semantic_critical_fields=["用户名"],
            semantic_findings=[],
            score_detail={"completeness": 40, "compliance": 30, "evidence_quality": 15, "defect_risk": 15},
            missing_fields=["备注"],
            deductions=[],
            reason="材料符合要求",
            suggestions=[],
        )
        self.assertTrue(result["pass"])
        self.assertEqual(result["critical_missing_fields"], [])
        self.assertEqual(result["optional_missing_fields"], ["备注"])
        self.assertEqual(result["score"], 99)
        self.assertEqual(result["review_status"], "warning")
        self.assertEqual(result["deductions"][-1]["points"], 1)

    def test_optional_missing_fields_are_capped_at_ten_points(self):
        from pipeline.ai_decision import _fallback_decision

        result = _fallback_decision(
            fields={
                "关键字段": {"found": True},
                "普通字段一": {"found": False},
                "普通字段二": {"found": False},
            },
            required_fields=["关键字段", "普通字段一", "普通字段二"],
            critical_fields=["关键字段"],
            optional_fields=["普通字段一", "普通字段二"],
            semantic_critical_fields=["关键字段"],
            completeness=40,
            missing_fields=["普通字段一", "普通字段二"],
            error="test",
        )
        passing_result = _fallback_decision(
            fields={
                "关键字段": {"found": True, "source": "清单.xlsx", "evidence": "关键字段有实际值", "confidence": "high"},
                "普通字段一": {"found": False},
                "普通字段二": {"found": False},
            },
            required_fields=["关键字段", "普通字段一", "普通字段二"],
            critical_fields=["关键字段"],
            optional_fields=["普通字段一", "普通字段二"],
            semantic_critical_fields=["关键字段"],
            completeness=40,
            missing_fields=["普通字段一", "普通字段二"],
            error="test",
        )
        self.assertEqual(result["score_detail"]["evidence_quality"], 4)
        self.assertEqual(result["optional_missing_fields"], ["普通字段一", "普通字段二"])
        self.assertTrue(passing_result["pass"])
        self.assertEqual(passing_result["review_status"], "warning")
        self.assertEqual(passing_result["score"], sum(passing_result["score_detail"].values()))

    def test_nonblocking_semantic_finding_is_advisory(self):
        from pipeline.ai_decision import _finalize_decision

        result = _finalize_decision(
            fields={"关键字段": {"found": True, "source": "材料.docx", "evidence": "关键字段内容"}},
            critical_fields=["关键字段"],
            optional_fields=[],
            semantic_critical_fields=["关键字段"],
            semantic_findings=[{"field": "普通字段", "issue": "建议补充", "blocking": False}],
            score_detail={"completeness": 40, "compliance": 30, "evidence_quality": 15, "defect_risk": 15},
            missing_fields=[],
            deductions=[],
            reason="材料符合要求",
            suggestions=[],
        )
        self.assertTrue(result["pass"])

    def test_failed_item_is_added_as_rectification(self):
        from pipeline.report_builder import build_rectification_items

        result = build_rectification_items([{
            "item_name": "接口清单",
            "pass": False,
            "review_status": "failed",
            "missing_fields": ["接口名称"],
            "critical_missing_fields": ["接口名称"],
        }])
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["item_name"], "接口清单")

    def test_report_normalizes_uncertain_items_to_failed(self):
        from pipeline.report_builder import build_report

        report = build_report(
            {"system_name": "S", "domain": "S"},
            [
                {"item_name": "ready", "pass": True, "review_status": "passed", "score": 99},
                {"item_name": "uncertain", "pass": None, "review_status": "unknown", "score": 90},
            ],
            {},
        )
        self.assertEqual(report["summary"]["review_outcome"], "failed")
        self.assertNotIn("needs_review_count", report["summary"])
        self.assertEqual(report["check_results"][1]["review_status"], "failed")
        self.assertIs(report["check_results"][1]["pass"], False)

    def test_review_rules_separate_critical_and_optional_fields(self):
        rules = orchestrator.load_rules()
        self.assertGreaterEqual(len(rules), 1)
        for rule in rules:
            required = set(rule["required_fields"])
            critical = set(rule.get("critical_fields", []))
            optional = set(rule.get("optional_fields", []))
            with self.subTest(item=rule["name"], domains=rule["domains"]):
                self.assertTrue(critical.issubset(required))
                self.assertTrue(optional.issubset(required))
                self.assertTrue(critical.isdisjoint(optional))
                self.assertTrue(set(rule.get("semantic_critical_fields", [])).issubset(critical))

    def test_optional_container_rules_reach_ai_scoring_for_both_domains(self):
        from pipeline import ai_decision
        response = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content='{"score_detail":{"compliance":30,"evidence_quality":15,"defect_risk":15},"reason":"checked","missing_fields":[],"suggestions":[]}'))])
        for domain, workbook_number in (("BM", "8.2"), ("S", "5.2")):
            with self.subTest(domain=domain):
                rule = next(rule for rule in orchestrator.load_rules() if rule["name"] == "资产配置管理" and domain in rule["domains"])
                with patch.object(ai_decision, "create_chat_completion", return_value=response) as request:
                    ai_decision._request_ai_score(rule, {}, {}, [], [], [], "部署信息", {})
                prompt = request.call_args.kwargs["messages"][1]["content"]
                payload = json.loads(prompt.split("【结构化输入】\n", 1)[1].split("\n\n【材料证据】", 1)[0])
                criteria = "\n".join(payload["semantic_criteria"])
                self.assertIn(workbook_number + " 容器K8S资产表.xlsx", criteria)
                self.assertIn("文件不存在时不得作为缺项或扣分理由", criteria)
                self.assertIn("文件存在时必须检查其实际容器部署记录", criteria)
                self.assertIn("不是实际部署证据", criteria)
                self.assertFalse(any("K8S" in field for field in payload["required_fields"]))


if __name__ == "__main__":
    unittest.main()
