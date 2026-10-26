import json
import sys
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pipeline import orchestrator
from pipeline.report_builder import build_report
from services.domain_catalog import category_fields, rule_family
from services.review_scope import (
    SNAPSHOT_KEY,
    ReviewScopeError,
    attach_rule_snapshot,
    capture_rule_snapshot,
    validate_full_report,
)


def loaded_rules():
    return [
        {"name": "监控服务", "domains": ["BM", "S"]},
        {"name": "统一服务台", "domains": ["BM"]},
        {"name": "资产配置管理", "domains": ["BM", "S"]},
        {"name": "后台账号", "domains": ["OS"]},
    ]


def full_report(domain="B", rules=None):
    rules = loaded_rules() if rules is None else rules
    snapshot = capture_rule_snapshot(rules, domain)
    report = build_report(
        {"system_name": "范围测试系统", **category_fields(domain)},
        [
            {"item_name": item["item_name"], "pass": True, "score": 90}
            for item in snapshot["items"]
        ],
        {},
    )
    attach_rule_snapshot(report, snapshot, review_scope="full")
    report["review_scope"] = "full"
    report["target_item_names"] = []
    return report


class FullReviewScopeTests(unittest.TestCase):
    def assert_scope_error(self, code, report, requested_domain="B"):
        with self.assertRaises(ReviewScopeError) as raised:
            validate_full_report(report, requested_domain)
        self.assertEqual(raised.exception.code, code)
        return raised.exception

    def test_four_domains_use_loaded_rules_not_fixed_counts(self):
        for domain in ("B", "M", "S", "S-OS"):
            with self.subTest(domain=domain):
                report = full_report(domain)
                validate_full_report(report, domain)
                self.assertEqual(report[SNAPSHOT_KEY]["rule_family"], rule_family(domain))
                self.assertEqual(
                    report["expected_item_count"],
                    sum(rule_family(domain) in rule["domains"] for rule in loaded_rules()),
                )

    def test_real_rule_catalog_all_domains(self):
        rules = orchestrator.load_rules()
        for domain in ("B", "M", "S", "S-OS"):
            with self.subTest(domain=domain):
                report = full_report(domain, rules)
                validate_full_report(report, domain)
                self.assertEqual(
                    [item["item_name"] for item in report[SNAPSHOT_KEY]["items"]],
                    [rule["name"] for rule in rules if rule_family(domain) in rule["domains"]],
                )

    def test_detected_domain_without_explicit_request(self):
        validate_full_report(full_report("S-OS"), None)

    def test_legacy_domain_aliases(self):
        for domain, alias in (("B", "BM"), ("M", "BM"), ("S-OS", "OS")):
            with self.subTest(domain=domain):
                report = full_report(domain)
                report[SNAPSHOT_KEY]["original_report_category"] = {"domain": alias}
                validate_full_report(report, domain)

    def test_legacy_family_with_explicit_canonical_domain(self):
        for domain, family in (("M", "BM"), ("S-OS", "OS")):
            with self.subTest(domain=domain):
                report = full_report(domain)
                report["domain"] = family
                report[SNAPSHOT_KEY]["original_report_category"]["domain"] = family
                validate_full_report(report, domain)

    def test_legacy_family_does_not_override_explicit_wrong_domain(self):
        for declared in ("B", "BM", "S"):
            with self.subTest(declared=declared):
                report = full_report("M")
                report[SNAPSHOT_KEY]["original_report_category"] = {
                    "domain": "BM", "review_domain": declared,
                }
                self.assert_scope_error("REVIEW_FULL_DOMAIN_MISMATCH", report, "M")

    def test_b_and_m_are_not_interchangeable(self):
        self.assert_scope_error("REVIEW_FULL_DOMAIN_MISMATCH", full_report("M"))

    def test_single_result_cannot_claim_complete_report(self):
        report = full_report()
        report["check_results"] = report["check_results"][:1]
        report["summary"]["total"] = 1
        report["completed_item_count"] = 1
        error = self.assert_scope_error("REVIEW_FULL_ITEMS_MISMATCH", report)
        self.assertEqual(error.details["expected_count"], 3)
        self.assertEqual(error.details["completed_count"], 1)
        self.assertEqual(len(error.details["missing"]), 2)

    def test_duplicate_checked_before_missing_items(self):
        report = full_report()
        report["check_results"] = [report["check_results"][0]] * 2
        error = self.assert_scope_error("REVIEW_FULL_ITEMS_DUPLICATE", report)
        self.assertEqual(error.details["duplicates"], ["监控服务"])

    def test_same_count_with_unexpected_item_is_rejected(self):
        report = full_report()
        report["check_results"][0]["item_name"] = "非本域检查项"
        error = self.assert_scope_error("REVIEW_FULL_ITEMS_MISMATCH", report)
        self.assertEqual(error.details["missing"], ["监控服务"])
        self.assertEqual(error.details["unexpected"], ["非本域检查项"])

    def test_extra_item_is_rejected(self):
        report = full_report()
        report["check_results"].append({"item_name": "其他项"})
        self.assert_scope_error("REVIEW_FULL_ITEMS_MISMATCH", report)

    def test_report_order_does_not_change_identity(self):
        report = full_report()
        report["check_results"].reverse()
        validate_full_report(report, "B")

    def test_snapshot_cannot_be_inferred_from_result_count(self):
        report = full_report()
        del report[SNAPSHOT_KEY]
        self.assert_scope_error("REVIEW_FULL_SNAPSHOT_INVALID", report)

    def test_invalid_snapshot_shapes(self):
        for invalid in (None, [], {}, {"schema_version": True}):
            with self.subTest(snapshot=invalid):
                report = full_report()
                report[SNAPSHOT_KEY] = invalid
                self.assert_scope_error("REVIEW_FULL_SNAPSHOT_INVALID", report)

    def test_empty_or_duplicate_rules_are_rejected(self):
        for rules in ([], [{"name": "其他域", "domains": ["OS"]}], loaded_rules() * 2):
            with self.subTest(rules=rules):
                with self.assertRaises(ReviewScopeError) as raised:
                    capture_rule_snapshot(rules, "B")
                self.assertEqual(raised.exception.code, "REVIEW_FULL_SNAPSHOT_INVALID")

    def test_malformed_rule_configuration_fails_closed(self):
        invalid_rules = (None, [None], [{"name": "监控服务"}], [{"name": "", "domains": ["BM"]}])
        for rules in invalid_rules:
            with self.subTest(rules=rules):
                with self.assertRaises(ReviewScopeError):
                    capture_rule_snapshot(rules, "B")

    def test_original_domain_cannot_be_hidden_by_normalizing_report(self):
        report = full_report()
        report[SNAPSHOT_KEY]["original_report_category"]["review_domain"] = "S"
        report.update(category_fields("B"))
        self.assert_scope_error("REVIEW_FULL_DOMAIN_MISMATCH", report)

    def test_original_category_must_not_be_missing(self):
        report = full_report()
        del report[SNAPSHOT_KEY]["original_report_category"]
        self.assert_scope_error("REVIEW_FULL_SNAPSHOT_INVALID", report)

    def test_report_domain_and_system_type_consistency(self):
        for key, value in (("domain", "M"), ("review_domain", "S"), ("system_type", "OS纳管")):
            with self.subTest(key=key):
                report = full_report()
                report[key] = value
                self.assert_scope_error("REVIEW_FULL_DOMAIN_MISMATCH", report)

    def test_wrong_rule_family_in_snapshot_or_results(self):
        for location in ("snapshot", "snapshot_item", "report", "result", "original"):
            with self.subTest(location=location):
                report = full_report()
                if location == "snapshot":
                    report[SNAPSHOT_KEY]["rule_family"] = "S"
                elif location == "snapshot_item":
                    report[SNAPSHOT_KEY]["items"][0]["rule_family"] = "S"
                elif location == "report":
                    report["rule_family"] = "S"
                elif location == "original":
                    report[SNAPSHOT_KEY]["original_report_category"]["rule_family"] = "S"
                else:
                    report["check_results"][0]["rule_family"] = "S"
                self.assert_scope_error("REVIEW_FULL_RULE_FAMILY_MISMATCH", report)

    def test_wrong_scope_cannot_bypass_full_validator(self):
        for location in ("report", "snapshot"):
            with self.subTest(location=location):
                report = full_report()
                target = report if location == "report" else report[SNAPSHOT_KEY]
                target["review_scope"] = "partial"
                self.assert_scope_error("REVIEW_FULL_SCOPE_INVALID", report)

    def test_full_report_cannot_declare_partial_targets(self):
        for key in ("target_item_names", "missing_target_items"):
            with self.subTest(key=key):
                report = full_report()
                report[key] = ["监控服务"]
                self.assert_scope_error("REVIEW_FULL_SCOPE_INVALID", report)

    def test_invalid_result_shapes(self):
        for invalid in (None, {}, [None], [{}], [{"item_name": []}]):
            with self.subTest(results=invalid):
                report = full_report()
                report["check_results"] = invalid
                self.assert_scope_error("REVIEW_FULL_REPORT_INVALID", report)

    def test_invalid_report_shape(self):
        for report in (None, [], "report"):
            with self.subTest(report=report):
                self.assert_scope_error("REVIEW_FULL_REPORT_INVALID", report)

    def test_summary_and_scope_counts_must_match_actual_items(self):
        for key in ("expected_item_count", "completed_item_count", "total"):
            for value in (1, "3", True):
                with self.subTest(key=key, value=value):
                    report = full_report()
                    target = report["summary"] if key == "total" else report
                    target[key] = value
                    self.assert_scope_error("REVIEW_FULL_COUNTS_MISMATCH", report)

    def test_snapshot_survives_rule_mutation_and_json_roundtrip(self):
        rules = loaded_rules()
        report = full_report(rules=rules)
        rules[0]["name"] = "新规则名称"
        rules.append({"name": "新增项", "domains": ["BM"]})
        report = json.loads(json.dumps(report))
        with patch.object(orchestrator, "load_rules", side_effect=AssertionError("must not reload")):
            validate_full_report(report, "B")
        self.assertEqual(report[SNAPSHOT_KEY]["items"][0]["item_name"], "监控服务")

    def test_attached_metadata_is_a_deep_copy(self):
        report = full_report()
        snapshot = capture_rule_snapshot(loaded_rules(), "B")
        attach_rule_snapshot(report, snapshot, review_scope="full")
        snapshot["items"][0]["item_name"] = "变动项"
        validate_full_report(report, "B")

    def test_validation_does_not_mutate_report(self):
        report = full_report()
        before = json.dumps(report, ensure_ascii=False, sort_keys=True)
        validate_full_report(report, "B")
        self.assertEqual(json.dumps(report, ensure_ascii=False, sort_keys=True), before)

    def test_mock_pipeline_has_no_validation_bypass(self):
        injected_pipeline = lambda *_args, **_kwargs: full_report()
        validate_full_report(injected_pipeline(b"archive"), "B")
        incomplete = injected_pipeline(b"archive")
        incomplete["check_results"] = incomplete["check_results"][:1]
        self.assert_scope_error("REVIEW_FULL_ITEMS_MISMATCH", incomplete)


class OrchestratorScopeTests(unittest.TestCase):
    def run_pipeline(self, domain="B", targets=None, rules=None, outcomes=None, builder=None, matcher=None):
        rules = loaded_rules() if rules is None else rules
        info = {"system_name": "范围测试系统", **category_fields(domain), "check_dirs": []}
        with ExitStack() as stack:
            for name, value in {
                "extract_and_filter": "unused",
                "validate_requested_domain": info,
                "load_rules": rules,
                "load_synonyms": {},
                "build_material_index": None,
                "sanitize_os_account_workbooks": None,
                "analyze_coverage": {},
                "progress": None,
            }.items():
                stack.enter_context(patch.object(orchestrator, name, return_value=value))
            stack.enter_context(patch.object(orchestrator, "REVIEW_ITEM_CONCURRENCY", 1))
            if outcomes is not None:
                stack.enter_context(patch.object(orchestrator, "_run_check_items", return_value=(outcomes, [], [])))
            if builder is not None:
                stack.enter_context(patch.object(orchestrator, "build_report", side_effect=builder))
            if matcher is not None:
                stack.enter_context(patch.object(orchestrator, "match_check_items", side_effect=matcher))
            return orchestrator.run(b"mock archive", target_item_names=targets, requested_domain=domain)

    def test_missing_directories_still_produce_all_failed_items(self):
        for domain in ("B", "M", "S", "S-OS"):
            with self.subTest(domain=domain):
                report = self.run_pipeline(domain)
                validate_full_report(report, domain)
                self.assertTrue(all(item["pass"] is False for item in report["check_results"]))
                self.assertEqual(report["completed_item_count"], report["expected_item_count"])

    def test_partial_review_captures_full_rules_but_does_not_validate_full(self):
        with patch.object(orchestrator, "validate_full_report", side_effect=AssertionError("must not validate recheck")):
            report = self.run_pipeline(targets=["监控服务"])
        self.assertEqual(report["review_scope"], "partial")
        self.assertEqual(report["expected_item_count"], 3)
        self.assertEqual(report["completed_item_count"], 1)
        self.assertEqual(report["target_item_names"], ["监控服务"])
        self.assertEqual(len(report[SNAPSHOT_KEY]["items"]), 3)

    def test_empty_partial_target_is_not_treated_as_full(self):
        report = self.run_pipeline(targets=[])
        self.assertEqual(report["review_scope"], "partial")
        self.assertEqual(report["check_results"], [])
        self.assertEqual(report["expected_item_count"], 3)

    def test_unknown_partial_target_keeps_missing_target_information(self):
        report = self.run_pipeline(targets=["未知检查项"])
        self.assertEqual(report["missing_target_items"], ["未知检查项"])
        self.assertEqual(report["check_results"], [])

    def test_filtered_matcher_cannot_shrink_execution_snapshot(self):
        def one_match(family, directories, rules):
            return [{"rule": rules[0], "dir": {"name": rules[0]["name"], "path": None}}]
        with self.assertRaises(ReviewScopeError) as raised:
            self.run_pipeline(matcher=one_match)
        self.assertEqual(raised.exception.code, "REVIEW_FULL_ITEMS_MISMATCH")

    def test_builder_cannot_hide_original_wrong_domain(self):
        def wrong_domain(info, decisions, coverage):
            report = build_report(info, decisions, coverage)
            report.update(category_fields("S"))
            return report
        with self.assertRaises(ReviewScopeError) as raised:
            self.run_pipeline(builder=wrong_domain)
        self.assertEqual(raised.exception.code, "REVIEW_FULL_DOMAIN_MISMATCH")

    def test_builder_dropped_result_is_rejected(self):
        def incomplete(info, decisions, coverage):
            return build_report(info, decisions[:1], coverage)
        with self.assertRaises(ReviewScopeError) as raised:
            self.run_pipeline(builder=incomplete)
        self.assertEqual(raised.exception.code, "REVIEW_FULL_ITEMS_MISMATCH")

    def test_legacy_builder_family_only_declarations_are_preserved(self):
        def legacy_builder(info, decisions, coverage):
            report = build_report(info, decisions, coverage)
            report["domain"] = rule_family(info["review_domain"])
            del report["review_domain"]
            del report["system_type"]
            return report

        for domain in ("B", "M", "S", "S-OS"):
            with self.subTest(domain=domain):
                report = self.run_pipeline(domain, builder=legacy_builder)
                validate_full_report(report, domain)
                self.assertEqual(report["review_domain"], domain)
                self.assertEqual(
                    report[SNAPSHOT_KEY]["original_report_category"],
                    {"domain": rule_family(domain)},
                )

    def test_duplicate_results_from_execution_are_rejected(self):
        with self.assertRaises(ReviewScopeError) as raised:
            self.run_pipeline(outcomes=[{"item_name": "监控服务"}] * 2)
        self.assertEqual(raised.exception.code, "REVIEW_FULL_ITEMS_DUPLICATE")

    def test_report_builder_fallback_still_has_scope_validation(self):
        report = self.run_pipeline(builder=NotImplementedError("not implemented"))
        validate_full_report(report, "B")
        self.assertEqual(report["summary"]["total"], 3)

    def test_rule_snapshot_is_taken_before_matcher_mutates_rules(self):
        original_matcher = orchestrator.match_check_items
        def shrink_rules(family, directories, rules):
            rules.pop(1)
            return original_matcher(family, directories, rules)
        with self.assertRaises(ReviewScopeError) as raised:
            self.run_pipeline(matcher=shrink_rules)
        self.assertEqual(raised.exception.code, "REVIEW_FULL_ITEMS_MISMATCH")


if __name__ == "__main__":
    unittest.main()
