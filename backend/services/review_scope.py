"""Execution-time rule snapshots and fail-closed full-review validation."""
from collections import Counter
from copy import deepcopy

from services.domain_catalog import category_fields, normalize_review_domain, rule_family


SNAPSHOT_KEY = "_review_scope_snapshot"
SNAPSHOT_VERSION = 1


class ReviewScopeError(ValueError):
    def __init__(self, code: str, message: str, **details):
        super().__init__(message)
        self.code = code
        self.details = details


def _domain(value, code="REVIEW_FULL_SNAPSHOT_INVALID"):
    try:
        return normalize_review_domain(value)
    except ValueError as error:
        raise ReviewScopeError(code, "完整审核缺少有效的审核域。") from error


def capture_rule_snapshot(rules: list[dict], review_domain: str) -> dict:
    """Capture all applicable identities from loaded rules, before target filtering."""
    selected_domain = _domain(review_domain)
    family = rule_family(selected_domain)
    if not isinstance(rules, list) or any(not isinstance(rule, dict) for rule in rules):
        raise ReviewScopeError("REVIEW_FULL_SNAPSHOT_INVALID", "审核规则配置格式无效。")
    items = []
    for rule in rules:
        domains = rule.get("domains")
        if not isinstance(domains, list) or not all(isinstance(domain, str) for domain in domains):
            raise ReviewScopeError("REVIEW_FULL_SNAPSHOT_INVALID", "审核规则缺少有效的规则族配置。")
        if family in domains:
            items.append({"rule_family": family, "item_name": rule.get("name")})
    snapshot = {
        "schema_version": SNAPSHOT_VERSION,
        "review_domain": selected_domain,
        "rule_family": family,
        "items": items,
    }
    _snapshot_items(snapshot)
    return deepcopy(snapshot)


def _snapshot_items(snapshot):
    if not isinstance(snapshot, dict) or type(snapshot.get("schema_version")) is not int or snapshot["schema_version"] != SNAPSHOT_VERSION:
        raise ReviewScopeError("REVIEW_FULL_SNAPSHOT_INVALID", "完整审核缺少有效的执行时规则快照。")
    family = rule_family(_domain(snapshot.get("review_domain")))
    if snapshot.get("rule_family") != family:
        raise ReviewScopeError("REVIEW_FULL_RULE_FAMILY_MISMATCH", "执行时规则快照与审核域的规则族不一致。")
    items = snapshot.get("items")
    if not isinstance(items, list) or not items:
        raise ReviewScopeError("REVIEW_FULL_SNAPSHOT_INVALID", "执行时完整规则集合不能为空。")
    names = []
    for item in items:
        if not isinstance(item, dict):
            raise ReviewScopeError("REVIEW_FULL_SNAPSHOT_INVALID", "执行时检查项身份格式无效。")
        name = item.get("item_name")
        if not isinstance(name, str) or not name.strip() or name != name.strip():
            raise ReviewScopeError("REVIEW_FULL_SNAPSHOT_INVALID", "执行时检查项名称无效。")
        if item.get("rule_family") != family:
            raise ReviewScopeError("REVIEW_FULL_RULE_FAMILY_MISMATCH", "执行时检查项混入其他规则族。")
        names.append(name)
    if len(set(names)) != len(names):
        raise ReviewScopeError("REVIEW_FULL_SNAPSHOT_INVALID", "执行时规则配置包含重复检查项。")
    return names


def attach_rule_snapshot(report: dict, snapshot: dict, *, review_scope: str) -> None:
    """Preserve original report declarations before category normalization."""
    if not isinstance(report, dict):
        raise ReviewScopeError("REVIEW_FULL_REPORT_INVALID", "审核管道未返回有效报告。")
    names = _snapshot_items(snapshot)
    metadata = deepcopy(snapshot)
    metadata["review_scope"] = review_scope
    metadata["original_report_category"] = {
        key: deepcopy(report[key])
        for key in ("domain", "review_domain", "system_type", "rule_family")
        if key in report
    }
    report[SNAPSHOT_KEY] = metadata
    report["expected_item_count"] = len(names)
    results = report.get("check_results")
    report["completed_item_count"] = len(results) if isinstance(results, list) else 0


def _validate_category(category, selected_domain, family):
    if not isinstance(category, dict):
        raise ReviewScopeError("REVIEW_FULL_SNAPSHOT_INVALID", "缺少原始报告的审核域声明。")
    if "review_domain" not in category and category.get("domain") == "BM" and family == "BM":
        declared_domain = selected_domain
    else:
        declared_domain = _domain(
            category.get("review_domain", category.get("domain")),
            "REVIEW_FULL_DOMAIN_MISMATCH",
        )
    if declared_domain != selected_domain:
        raise ReviewScopeError("REVIEW_FULL_DOMAIN_MISMATCH", "原始报告审核域与本次完整审核域不一致。")
    expected = category_fields(selected_domain)
    if "domain" in category:
        business = category["domain"]
        allowed_domains = {expected["domain"]}
        if family in {"BM", "OS"}:
            allowed_domains.add(family)
        if not isinstance(business, str) or business not in allowed_domains:
            raise ReviewScopeError("REVIEW_FULL_DOMAIN_MISMATCH", "报告业务域与本次审核类别不一致。")
    if "system_type" in category and category["system_type"] != expected["system_type"]:
        raise ReviewScopeError("REVIEW_FULL_DOMAIN_MISMATCH", "报告系统类型与本次审核类别不一致。")
    if "rule_family" in category and category["rule_family"] != family:
        raise ReviewScopeError("REVIEW_FULL_RULE_FAMILY_MISMATCH", "原始报告声明了错误的规则族。")


def validate_full_report(report: dict, requested_domain: str | None) -> None:
    """Validate full runs before runner normalization, extraction or persistence.

    This never reloads rules or exempts injected/mock pipelines. Recheck callers
    must not invoke it; a report claiming partial scope is rejected here.
    """
    if not isinstance(report, dict):
        raise ReviewScopeError("REVIEW_FULL_REPORT_INVALID", "审核管道未返回有效报告。")
    snapshot = report.get(SNAPSHOT_KEY)
    expected_names = _snapshot_items(snapshot)
    if snapshot.get("review_scope") != "full" or report.get("review_scope") != "full":
        raise ReviewScopeError("REVIEW_FULL_SCOPE_INVALID", "完整审核不能使用部分复审报告。")
    if report.get("target_item_names") or report.get("missing_target_items"):
        raise ReviewScopeError("REVIEW_FULL_SCOPE_INVALID", "完整审核不能声明部分复审目标项。")
    selected_domain = _domain(snapshot.get("review_domain"))
    if requested_domain is not None and _domain(requested_domain, "REVIEW_FULL_DOMAIN_MISMATCH") != selected_domain:
        raise ReviewScopeError("REVIEW_FULL_DOMAIN_MISMATCH", "执行时审核域与请求域不一致。")
    family = snapshot["rule_family"]
    _validate_category(snapshot.get("original_report_category"), selected_domain, family)
    _validate_category(report, selected_domain, family)
    results = report.get("check_results")
    if not isinstance(results, list) or any(not isinstance(item, dict) for item in results):
        raise ReviewScopeError("REVIEW_FULL_REPORT_INVALID", "完整审核检查项结果格式无效。")
    names = [item.get("item_name") for item in results]
    if any(not isinstance(name, str) or not name.strip() for name in names):
        raise ReviewScopeError("REVIEW_FULL_REPORT_INVALID", "完整审核结果缺少有效的检查项身份。")
    duplicates = sorted(name for name, count in Counter(names).items() if count > 1)
    if duplicates:
        raise ReviewScopeError("REVIEW_FULL_ITEMS_DUPLICATE", "完整审核结果包含重复检查项。", duplicates=duplicates)
    for item in results:
        if "rule_family" in item and item["rule_family"] != family:
            raise ReviewScopeError("REVIEW_FULL_RULE_FAMILY_MISMATCH", "完整审核结果混入其他规则族。")
    expected = set(expected_names)
    actual = set(names)
    if expected != actual:
        raise ReviewScopeError(
            "REVIEW_FULL_ITEMS_MISMATCH", "完整审核结果未覆盖执行时的完整规则集合。",
            missing=sorted(expected - actual), unexpected=sorted(actual - expected),
            expected_count=len(expected_names), completed_count=len(results),
        )
    counts = {
        "expected_item_count": len(expected_names),
        "completed_item_count": len(results),
    }
    for key, expected_count in counts.items():
        if type(report.get(key)) is not int or report[key] != expected_count:
            raise ReviewScopeError("REVIEW_FULL_COUNTS_MISMATCH", "完整审核范围统计与实际检查项集合不一致。")
    summary = report.get("summary")
    if isinstance(summary, dict) and "total" in summary:
        if type(summary["total"]) is not int or summary["total"] != len(results):
            raise ReviewScopeError("REVIEW_FULL_COUNTS_MISMATCH", "报告汇总项数与实际检查项集合不一致。")
