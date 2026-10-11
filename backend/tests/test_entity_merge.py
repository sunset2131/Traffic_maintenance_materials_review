import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.entity_merge import merge_extracted_information


class EntityMergeTests(unittest.TestCase):
    def test_report_merge_keeps_historical_entities_and_review_results(self):
        from services.recheck_service import merge_recheck_report

        previous = {"system_name": "系统", "domain": "BM", "check_results": [{"item_name": "已通过", "pass": True, "score": 90}, {"item_name": "待补充", "pass": False, "score": 50}], "extracted_information": {"hosts": [], "programs": [{"name": "Nginx", "host": "h1", "version": "1.0", "sources": ["old.txt"]}]}}
        current = {"check_results": [{"item_name": "待补充", "pass": True, "score": 88}], "extracted_information": {"hosts": [], "programs": [{"name": "Nginx", "host": "h1", "version": "2.0", "sources": ["new.txt"]}]}}
        merged = merge_recheck_report(previous, current, ["待补充"])
        self.assertEqual([item["score"] for item in merged["check_results"]], [90, 88])
        self.assertEqual(merged["extracted_information"]["programs"][0]["version"], ["1.0", "2.0"])
        self.assertEqual(previous["extracted_information"]["programs"][0]["version"], "1.0")

    def test_three_round_extension_conflicts_keep_value_specific_sources(self):
        previous = {"hosts": [], "programs": [{"name": "Nginx", "host": "h1", "attributes": {"workers": "2"}, "sources": ["old"]}]}
        second = {"hosts": [], "programs": [{"name": "Nginx", "host": "h1", "attributes": {"workers": "4"}, "sources": ["second"]}]}
        third = {"hosts": [], "programs": [{"name": "Nginx", "host": "h1", "attributes": {"workers": "8"}, "sources": ["third"]}]}
        merged = merge_extracted_information(merge_extracted_information(previous, second), third)
        conflict = merged["programs"][0]["conflicts"][0]
        self.assertEqual(conflict["values"], ["2", "4", "8"])
        self.assertEqual({entry["value"]: entry["sources"] for entry in conflict["alternatives"]}, {"2": ["old"], "4": ["second"], "8": ["third"]})

    def test_recheck_preserves_entities_evidence_and_conflicts(self):
        previous = {"status": "complete", "hosts": [{"id": "h1", "hostnames": ["app01"], "ips": ["10.0.0.1"], "os": "Linux", "sources": ["old.txt"], "evidence": ["old"]}], "interfaces": [], "accounts": [], "programs": []}
        current = {"status": "complete", "hosts": [{"id": "h2", "hostnames": ["app01"], "ips": ["10.0.0.1"], "os": "Windows", "sources": ["new.txt"], "evidence": ["new"]}], "interfaces": [], "accounts": [], "programs": []}
        merged = merge_extracted_information(previous, current)
        self.assertEqual(len(merged["hosts"]), 1)
        self.assertEqual(set(merged["hosts"][0]["sources"]), {"old.txt", "new.txt"})
        self.assertIn("os", {item["field"] for item in merged["hosts"][0]["conflicts"]})

    def test_programs_are_preserved_when_new_upload_has_no_program(self):
        previous = {"status": "complete", "hosts": [], "interfaces": [], "accounts": [], "programs": [{"id": "p1", "name": "Nginx", "ports": [8080], "sources": ["old.txt"]}]}
        merged = merge_extracted_information(previous, {"status": "empty", "hosts": [], "interfaces": [], "accounts": [], "programs": []})
        self.assertEqual(merged["programs"][0]["name"], "Nginx")

    def test_distinct_methods_accounts_and_deployments_are_not_forced_together(self):
        previous = {"hosts": [], "interfaces": [{"url": "https://api.example/a", "method": "GET"}], "accounts": [{"username": "ops", "system": "A", "sources": ["x.txt"]}], "programs": [{"name": "Nginx", "host": "h1", "sources": ["x.txt"]}]}
        current = {"hosts": [], "interfaces": [{"url": "https://api.example/a", "method": "POST"}], "accounts": [{"username": "ops", "system": "B", "sources": ["x.txt"]}], "programs": [{"name": "Nginx", "host": "h2", "sources": ["x.txt"]}]}
        result = merge_extracted_information(previous, current)
        for category in ("interfaces", "accounts", "programs"):
            self.assertEqual(len(result[category]), 2)

    def test_missing_method_merges_only_unique_candidate_and_marks_uncertainty(self):
        previous = {"hosts": [], "interfaces": [{"url": "https://api.example/a", "method": ""}], "accounts": []}
        current = {"hosts": [], "interfaces": [{"url": "https://api.example/a", "method": "GET"}], "accounts": []}
        result = merge_extracted_information(previous, current)
        self.assertEqual(len(result["interfaces"]), 1)
        self.assertTrue(result["interfaces"][0]["identity_uncertain"])

    def test_extension_conflict_stays_a_mapping_and_old_inputs_are_immutable(self):
        previous = {"hosts": [], "programs": [{"name": "Nginx", "host": "h1", "attributes": {"worker_processes": "2"}, "sources": ["old"]}]}
        current = {"hosts": [], "programs": [{"name": "Nginx", "host": "h1", "attributes": {"worker_processes": "4"}, "sources": ["new"]}]}
        result = merge_extracted_information(previous, current)
        self.assertEqual(result["programs"][0]["attributes"]["worker_processes"], ["2", "4"])
        self.assertEqual(previous["programs"][0]["attributes"]["worker_processes"], "2")

    def test_failure_preserves_history_and_marks_partial(self):
        previous = {"hosts": [], "programs": [{"name": "Nginx", "sources": ["old"]}], "status": "complete"}
        result = merge_extracted_information(previous, {"status": "failed"})
        self.assertEqual(result["status"], "partial")
        self.assertEqual(len(result["programs"]), 1)


if __name__ == "__main__":
    unittest.main()
