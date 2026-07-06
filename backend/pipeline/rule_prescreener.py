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
    required_fields = check_item.get("required_fields", [])

    found_fields = []
    missing_fields = []
    for f in required_fields:
        entry = extracted.get(f)
        if isinstance(entry, dict) and entry.get("found") is True:
            found_fields.append(f)
        else:
            missing_fields.append(f)

    extra_fields = [k for k in extracted.keys() if k not in required_fields]

    return {
        "missing_fields": missing_fields,
        "found_fields": found_fields,
        "extra_fields": extra_fields,
    }
