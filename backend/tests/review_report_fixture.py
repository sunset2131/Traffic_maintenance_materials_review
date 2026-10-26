"""Scope metadata for deliberately small pipeline unit-test fixtures."""
from services.domain_catalog import category_fields, rule_family
from services.review_scope import attach_rule_snapshot, capture_rule_snapshot


def scoped_report(report, domain=None):
    category = domain or report.get("review_domain") or report.get("domain")
    if category == "未知":
        category = "S"
    report.update(category_fields(category))
    report["review_scope"] = "full"
    rules = [{"name": item["item_name"], "domains": [rule_family(category)]} for item in report["check_results"]]
    attach_rule_snapshot(report, capture_rule_snapshot(rules, category), review_scope="full")
    return report
