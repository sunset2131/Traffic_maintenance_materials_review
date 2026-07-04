"""
第二阶段：AI 审核决策引擎
负责同义词识别、语义判断、PASS/FAIL 结论生成、审核理由与整改建议输出。
"""
import re
import json

from config import AI_API_KEY, AI_BASE_URL, AI_MODEL, AI_TIMEOUT


def make_decision(
    check_item: dict,
    extracted: dict,
    missing_fields: list[str],
    evidence: str,
) -> dict:
    """
    调用 AI 进行审核决策：同义词识别、语义判断、生成最终结论。

    Args:
        check_item: rules.json 中该检查项的配置
        extracted: AI 第一阶段提取结果
        missing_fields: 规则预判识别的缺失字段列表
        evidence: 相关材料原文摘要（证据链）

    Returns:
        {
            "pass": True/False,
            "reason": "审核理由说明",
            "missing_fields": ["仍未满足的字段"],
            "suggestions": ["整改建议1", "整改建议2"],
        }
    """
    # TODO: Day 4-5 实现
    raise NotImplementedError("make_decision 尚未实现")


def _validate_decision(raw: dict) -> dict:
    """
    校验 AI 决策输出结构，确保包含必需字段。
    """
    required_keys = {"pass", "reason", "missing_fields", "suggestions"}
    if not required_keys.issubset(raw.keys()):
        raise ValueError(f"AI 决策输出缺少必需字段，需要: {required_keys}")
    return raw


def _parse_decision_json(raw: str) -> dict:
    """从 AI 返回值中提取 JSON（同 extractor 中的逻辑）"""
    match = re.search(r"\{[\s\S]*\}", raw)
    if not match:
        return {}
    try:
        return json.loads(match.group(0))
    except json.JSONDecodeError:
        return {}
