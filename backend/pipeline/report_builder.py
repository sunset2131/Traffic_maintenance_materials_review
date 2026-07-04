"""
报告构建模块
汇总全部检查项审核结果 + 材料覆盖分析 → 生成最终审核报告。
"""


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
            "domain": "BM" | "S",
            "check_results": [...],
            "coverage": {...},
            "summary": { "total": int, "passed": int, "failed": int }
        }
    """
    # TODO: Day 4-5 实现
    raise NotImplementedError("build_report 尚未实现")


def analyze_coverage(all_docs: list[dict]) -> dict:
    """
    扫描全部材料内容，判断 20 类文档是否存在。

    Args:
        all_docs: 全部文档解析结果

    Returns:
        {"文档名": True/False, ...}
    """
    # TODO: Day 4-5 实现
    raise NotImplementedError("analyze_coverage 尚未实现")
