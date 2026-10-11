import sys
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pipeline import orchestrator


def _item(name: str) -> dict:
    return {
        "rule": {"name": name, "required_fields": ["系统名称"]},
        "dir": {"name": name, "path": f"/tmp/{name}"},
    }


def _entity_payload() -> dict:
    return {
        "status": "complete",
        "source_scope": "current_upload",
        "ai_called": False,
        "hosts": [],
        "interfaces": [],
        "accounts": [],
        "warnings": [],
    }


def _passthrough_report(domain_info, decisions, coverage):
    return {
        "system_name": domain_info.get("system_name"),
        "domain": domain_info.get("domain"),
        "check_results": decisions,
        "coverage": coverage,
    }


class ReviewPipelineConcurrencyTests(unittest.TestCase):
    def test_one_shared_index_is_used_by_every_branch(self):
        index = orchestrator.MaterialIndex("/tmp", [{"path": "监控服务/a.txt", "file_name": "a.txt", "content": "系统名称：测试"}], [])
        with patch.object(orchestrator, "build_material_index", return_value=index) as builder, patch.object(orchestrator, "parse_directory") as parser:
            report = self._run_pipeline([_item("监控服务")], make_decision={"pass": True, "score": 90})
            builder.assert_called_once()
            self.assertIs(orchestrator.extract_fields.call_args.kwargs["material_index"], index)
            self.assertIs(orchestrator.extract_entity_information.call_args.args[2], index)
            parser.assert_not_called()
        self.assertTrue(report["check_results"][0]["pass"])

    def test_auxiliary_entity_failure_does_not_abort_review(self):
        def broken_entity(*_args, **_kwargs):
            raise RuntimeError("failed entity branch")

        report = self._run_pipeline([_item("监控服务")], extract_entity_information=broken_entity, make_decision={"pass": True, "score": 90})
        self.assertTrue(report["check_results"][0]["pass"])
        self.assertEqual(report["extracted_information"]["status"], "failed")

    def _run_pipeline(self, items, **patches):
        defaults = {
            "extract_and_filter": "/tmp/extract",
            "detect_domain": {
                "domain": "BM",
                "system_name": "测试系统",
                "check_dirs": [{"name": item["rule"]["name"], "path": item["dir"]["path"]} for item in items],
            },
            "load_rules": [item["rule"] for item in items],
            "load_synonyms": {},
            "match_check_items": items,
            "parse_directory": [{"file_name": "a.txt", "path": "a.txt", "content": "系统名称：测试"}],
            "_collect_coverage_docs": [],
            "extract_fields": {},
            "prescreen": {"missing_fields": []},
            "analyze_coverage": {},
            "build_report": _passthrough_report,
            "extract_entity_information": _entity_payload(),
        }
        defaults.update(patches)
        started = []
        entity_gate = patch.object(orchestrator, "ENTITY_INFORMATION_ENABLED", True)
        entity_gate.start()
        started.append(entity_gate)
        for name, value in defaults.items():
            if callable(value) and not isinstance(value, (dict, list)):
                started.append(patch.object(orchestrator, name, side_effect=value).start())
            else:
                started.append(patch.object(orchestrator, name, return_value=value).start())
        self.addCleanup(lambda: [item.stop() for item in reversed(started)])
        return orchestrator.run(b"zip-bytes")

    def test_entity_extraction_overlaps_check_items(self):
        entity_started = threading.Event()
        item_started = threading.Event()
        release = threading.Event()

        def fake_entity(*_args, **_kwargs):
            entity_started.set()
            self.assertTrue(release.wait(2), "entity extraction was not released")
            return _entity_payload()

        def fake_extract(*_args, **_kwargs):
            item_started.set()
            self.assertTrue(release.wait(2), "check item was not released")
            return {}

        def fake_decision(rule, *_args, **_kwargs):
            return {
                "pass": True,
                "score": 90,
                "reason": rule["name"],
                "missing_fields": [],
                "suggestions": [],
            }

        entity_gate = patch.object(orchestrator, "ENTITY_INFORMATION_ENABLED", True)
        entity_gate.start()
        started = [
            entity_gate,
            patch.object(orchestrator, "extract_and_filter", return_value="/tmp/extract").start(),
            patch.object(
                orchestrator,
                "detect_domain",
                return_value={"domain": "BM", "system_name": "测试系统", "check_dirs": []},
            ).start(),
            patch.object(orchestrator, "load_rules", return_value=[{"name": "监控服务", "required_fields": []}]).start(),
            patch.object(orchestrator, "load_synonyms", return_value={}).start(),
            patch.object(orchestrator, "match_check_items", return_value=[_item("监控服务")]).start(),
            patch.object(orchestrator, "extract_entity_information", side_effect=fake_entity).start(),
            patch.object(
                orchestrator,
                "parse_directory",
                return_value=[{"file_name": "a.txt", "path": "a.txt", "content": "x"}],
            ).start(),
            patch.object(orchestrator, "_collect_coverage_docs", return_value=[]).start(),
            patch.object(orchestrator, "extract_fields", side_effect=fake_extract).start(),
            patch.object(orchestrator, "prescreen", return_value={"missing_fields": []}).start(),
            patch.object(orchestrator, "make_decision", side_effect=fake_decision).start(),
            patch.object(orchestrator, "analyze_coverage", return_value={}).start(),
            patch.object(orchestrator, "build_report", side_effect=_passthrough_report).start(),
        ]
        self.addCleanup(lambda: [item.stop() for item in reversed(started)])

        result_holder = {}
        error_holder = {}

        def run_pipeline():
            try:
                result_holder["report"] = orchestrator.run(b"zip-bytes")
            except Exception as exc:
                error_holder["error"] = exc

        worker = threading.Thread(target=run_pipeline)
        worker.start()
        self.assertTrue(entity_started.wait(1), "entity extraction did not start")
        self.assertTrue(item_started.wait(1), "check item waited for entity extraction to finish")
        release.set()
        worker.join(3)
        self.assertFalse(worker.is_alive())
        self.assertNotIn("error", error_holder)
        self.assertEqual(result_holder["report"]["extracted_information"]["status"], "complete")

    def test_check_item_order_is_preserved_when_later_item_finishes_first(self):
        def fake_decision(rule, *_args, **_kwargs):
            if rule["name"] == "慢项":
                time.sleep(0.2)
            return {
                "pass": True,
                "score": 90,
                "reason": rule["name"],
                "missing_fields": [],
                "suggestions": [],
            }

        with patch.object(orchestrator, "REVIEW_ITEM_CONCURRENCY", 3):
            report = self._run_pipeline(
                [_item("慢项"), _item("快项")],
                make_decision=fake_decision,
            )

        names = [item["item_name"] for item in report["check_results"]]
        self.assertEqual(names, ["慢项", "快项"])

    def test_unimplemented_item_does_not_abort_others(self):
        def fake_decision(rule, *_args, **_kwargs):
            if rule["name"] == "未实现":
                raise NotImplementedError("评分模块尚未实现")
            return {
                "pass": True,
                "score": 88,
                "reason": rule["name"],
                "missing_fields": [],
                "suggestions": [],
            }

        with patch.object(orchestrator, "REVIEW_ITEM_CONCURRENCY", 3):
            report = self._run_pipeline(
                [_item("未实现"), _item("监控服务")],
                make_decision=fake_decision,
            )

        by_name = {item["item_name"]: item for item in report["check_results"]}
        self.assertIn("模块尚未实现", by_name["未实现"]["reason"])
        self.assertTrue(by_name["监控服务"]["pass"])
