import sys
import threading
import time
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pipeline import orchestrator


def _item(name: str) -> dict:
    return {
        "rule": {"name": name, "required_fields": ["系统名称"]},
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
            "parse_directory": [{"file_name": "a.txt", "path": "a.txt", "content": "系统名称：测试"}],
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
            orchestrator.parse_directory.assert_not_called()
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
            orchestrator.parse_directory.assert_called_once()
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


if __name__ == "__main__":
    unittest.main()
