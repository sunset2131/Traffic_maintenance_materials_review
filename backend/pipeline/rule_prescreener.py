"""
规则预判模块
比对 AI 提取结果与 rules.json 中的必需字段，识别缺失字段。
不涉及语义判断——同义词匹配交给第二阶段 AI 审核决策。
"""
from typing import Optional


def prescreen(check_item: dict, extracted: dict) -> dict:
    """
    根据 rules.json 中定义的必需字段，检查 AI 提取结果是否完整。

    Args:
        check_item: rules.json 中该检查项的配置（含 required_fields）
        extracted: AI 提取结果 {"字段名": {"found": bool, "value": str|None}}

    Returns:
        {
            "missing_fields": ["字段A", "字段B"],   # AI 未提取到的必需字段
            "found_fields": ["字段C", "字段D"],      # 已提取到的必需字段
            "extra_fields": ["字段E"],                # AI 额外发现的字段
        }
    """
    # TODO: Day 3-4 实现
    raise NotImplementedError("prescreen 尚未实现")
