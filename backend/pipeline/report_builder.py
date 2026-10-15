"""
报告构建模块
汇总全部检查项审核结果 + 材料覆盖分析 → 生成最终审核报告。
"""

import re

from services.domain_catalog import category_fields


PASS_THRESHOLD = 80


# 计划书定义的 20 类材料覆盖项。第一版采用确定性关键词规则：
# 文件名/路径优先，正文内容作为补充，避免为覆盖表额外增加 AI 调用成本。
COVERAGE_RULES = {
    "干系人联系列表": ["干系人", "联系人", "联系方式", "通讯录", "相关联系人", "联系列表"],
    "相关管理办法": ["管理办法", "管理制度", "故障管理办法", "上线管理办法", "巡检管理办法", "监控管理办法"],
    "服务清单": ["服务清单", "服务目录", "服务列表"],
    "用户操作手册": ["用户手册", "操作手册", "使用手册", "用户操作", "常用操作手册"],
    "常见问题 FAQ": ["faq", "常见问题", "问题解答", "q&a"],
    "与其他系统接口资料": ["接口资料", "接口列表", "接口定义", "接口文档", "与其他系统"],
    "系统监控策略表": ["监控策略", "监控策略表", "监控配置", "告警策略"],
    "系统拓扑图": ["拓扑图", "部署图", "架构图", "网络拓扑", "业务流程图"],
    "维护手册": ["维护手册", "运维手册", "系统维护手册", "维护文档"],
    "系统集成方案": ["系统集成方案", "集成方案", "集成设计"],
    "系统架构功能介绍": ["架构功能介绍", "系统架构", "功能介绍", "架构介绍"],
    "系统详细设计书": ["详细设计", "详细设计说明书", "设计说明书"],
    "日志说明文档": ["日志说明", "应用程序日志", "日志文档", "日志说明文档"],
    "历史故障处理报告": ["历史故障", "故障记录", "故障处理报告", "故障台账", "历史故障记录"],
    "应急演练报告": ["应急演练报告", "演练报告", "高可用演练实施报告", "备份恢复演练报告"],
    "安全检查报告": ["安全检查报告", "安全检查", "安全评估", "安全扫描", "基线检查"],
    "人员信息列表": ["人员信息", "人员列表", "人员信息列表", "维护人员", "运维人员"],
    "业务资产清单": ["业务资产", "资产清单", "系统资产", "资产列表", "配置清单"],
    "性能测试报告": ["性能测试", "压力测试", "容量测试", "负载测试", "压力测试报告"],
    "后台管理账号": ["后台账号", "后台管理账号", "管理员账号", "系统后台账号", "账号权限"],
}


def build_report(
    domain_info: dict,
    decisions: list[dict],
    coverage: dict,
) -> dict:
    """
    汇总生成最终审核报告。

    Args:
        domain_info: 域识别结果 {domain, system_name}
        decisions: 各检查项审核决策结果列表
        coverage: 材料覆盖分析结果 {"文档名": True/False}

    Returns:
        完整审核报告 JSON：
        {
            "system_name": str,
            "domain": "BM" | "S" | "OS",
            "check_results": [...],
            "coverage": {...},
            "summary": { "total": int, "passed": int, "failed": int }
        }
    """
    normalized_decisions = []
    for decision in decisions:
        normalized = dict(decision)
        if normalized.get("pass") is True:
            normalized["review_status"] = "warning" if normalized.get("review_status") == "warning" else "passed"
        else:
            normalized["pass"] = False
            normalized["review_status"] = "failed"
        normalized_decisions.append(normalized)

    total = len(normalized_decisions)
    warning = sum(1 for d in normalized_decisions if d.get("review_status") == "warning")
    failed = sum(1 for d in normalized_decisions if d.get("review_status") == "failed")
    passed = sum(1 for d in normalized_decisions if d.get("pass") is True)
    unknown = 0

    scores = [
        _to_number(d.get("score"))
        for d in normalized_decisions
        if _to_number(d.get("score")) is not None
    ]
    average_score = round(sum(scores) / len(scores), 2) if scores else 0
    min_score = min(scores) if scores else 0
    max_score = max(scores) if scores else 0
    review_outcome = "failed" if failed else "passed"

    coverage_total = len(coverage)
    coverage_found = sum(1 for found in coverage.values() if found is True)

    summary = {
        "total": total,
        "passed": passed,
        "warning_count": warning,
        "failed": failed,
        "unknown": unknown,
        "pass_rate": round(passed / total, 4) if total else 0,
        "review_outcome": review_outcome,
        "average_score": average_score,
        "min_score": min_score,
        "max_score": max_score,
        "threshold": PASS_THRESHOLD,
        "score_distribution": _score_distribution(normalized_decisions),
        "coverage_total": coverage_total,
        "coverage_found": coverage_found,
        "coverage_missing": coverage_total - coverage_found,
        "coverage_rate": round(coverage_found / coverage_total, 4) if coverage_total else 0,
    }

    return {
        "system_name": domain_info.get("system_name", "未知"),
        **category_fields(domain_info.get("review_domain") or domain_info.get("domain", "未知")),
        "check_results": normalized_decisions,
        "rectification_items": build_rectification_items(normalized_decisions),
        "warning_items": [d for d in normalized_decisions if d.get("pass") is True and (d.get("review_status") == "warning" or d.get("semantic_findings"))],
        "coverage": coverage,
        "summary": summary,
    }


def build_rectification_items(decisions: list[dict]) -> list[dict]:
    """
    Build a deterministic rectification checklist from failed check results.

    Passed items are excluded by default to keep the checklist focused on
    work that blocks acceptance.
    """
    items = []
    for decision in decisions:
        if decision.get("pass") is True:
            continue

        missing_fields = _ensure_list(decision.get("missing_fields"))
        blocking_missing_fields = _ensure_list(decision.get("critical_missing_fields"))
        blocking_semantic_findings = [
            *_ensure_list(decision.get("critical_semantic_findings")),
            *[
                finding for finding in _ensure_list(decision.get("semantic_findings"))
                if isinstance(finding, dict) and finding.get("blocking") is True
            ],
        ]
        score = _to_number(decision.get("score"))
        item = {
            "item_name": str(decision.get("item_name") or "未命名检查项"),
            "priority": _rectification_priority(
                score,
                blocking_missing_fields,
                bool(blocking_semantic_findings),
            ),
            "score": score,
            "missing_fields": missing_fields,
            "critical_missing_fields": _ensure_list(decision.get("critical_missing_fields")),
            "optional_missing_fields": _ensure_list(decision.get("optional_missing_fields")),
            "semantic_findings": _ensure_list(decision.get("semantic_findings")),
            "critical_semantic_findings": blocking_semantic_findings,
            "suggestions": _dedupe_text_list(_ensure_list(decision.get("suggestions"))),
            "deductions": _ensure_list(decision.get("deductions")),
            "reason": str(decision.get("reason") or ""),
        }
        items.append(item)

    items.sort(key=_rectification_sort_key)
    return items


def analyze_coverage(all_docs: list[dict]) -> dict:
    """
    扫描全部材料内容，判断 20 类文档是否存在。

    Args:
        all_docs: 全部文档解析结果

    Returns:
        {"文档名": True/False, ...}
    """
    coverage = {name: False for name in COVERAGE_RULES}

    for doc in all_docs:
        haystack = _doc_search_text(doc)
        for name, keywords in COVERAGE_RULES.items():
            if coverage[name]:
                continue
            if any(_contains_keyword(haystack, keyword) for keyword in keywords):
                coverage[name] = True

    return coverage


def _score_distribution(decisions: list[dict]) -> dict:
    distribution = {
        "excellent": 0,
        "pass": 0,
        "warning": 0,
        "fail": 0,
        "unknown": 0,
    }
    for decision in decisions:
        level = decision.get("score_level")
        if level not in distribution:
            score = _to_number(decision.get("score"))
            level = _score_level(score) if score is not None else "unknown"
        distribution[level] += 1
    return distribution


def _score_level(score: int | float | None) -> str:
    if score is None:
        return "unknown"
    if score >= 90:
        return "excellent"
    if score >= 80:
        return "pass"
    if score >= 60:
        return "warning"
    return "fail"


def _to_number(value):
    if isinstance(value, bool) or value is None:
        return None
    try:
        return round(float(value), 2)
    except (TypeError, ValueError):
        return None


def _rectification_priority(
    score: int | float | None,
    blocking_missing_fields: list,
    has_blocking_semantic_findings: bool = False,
) -> str:
    if score is None or score < 60 or len(blocking_missing_fields) >= 3:
        return "high"
    if score < PASS_THRESHOLD or blocking_missing_fields or has_blocking_semantic_findings:
        return "medium"
    return "low"


def _rectification_sort_key(item: dict) -> tuple:
    priority_order = {"high": 0, "medium": 1, "low": 2}
    score = item.get("score")
    score_sort = score if score is not None else -1
    return (
        priority_order.get(item.get("priority"), 3),
        score_sort,
        -len(item.get("missing_fields") or []),
        str(item.get("item_name") or ""),
    )


def _ensure_list(value) -> list:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [value]


def _dedupe_text_list(values: list) -> list[str]:
    result = []
    seen = set()
    for value in values:
        text = str(value or "").strip()
        if not text or text in seen:
            continue
        seen.add(text)
        result.append(text)
    return result


def _doc_search_text(doc: dict) -> str:
    parts = [
        str(doc.get("file_name", "")),
        str(doc.get("path", "")),
        str(doc.get("content", "")),
    ]
    return _normalize_text("\n".join(parts))


def _contains_keyword(text: str, keyword: str) -> bool:
    return _normalize_text(keyword) in text


def _normalize_text(value: str) -> str:
    value = str(value or "").lower()
    return re.sub(r"[\s_\-—/\\（）()【】\[\]<>《》:：.。]+", "", value)
