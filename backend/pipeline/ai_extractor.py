"""
第一阶段：AI 信息提取
调用 LLM 从材料文本中提取结构化字段信息，仅提取不做判断。
"""
import json
import re

from config import AI_API_KEY, AI_BASE_URL, AI_MODEL, AI_TIMEOUT, AI_MAX_RETRIES


def extract_fields(check_item: dict, docs: list[dict]) -> dict:
    """
    将检查项的全部材料文本发送给 AI，提取指定字段信息。

    Args:
        check_item: rules.json 中该检查项的配置（含 extract_prompt、required_fields 等）
        docs: 该检查项目录下全部文档的解析结果列表

    Returns:
        {
            "字段名": {"found": True/False, "value": "原始值" or None},
            ...
        }
    """
    # TODO: Day 3-4 实现
    raise NotImplementedError("extract_fields 尚未实现")


def _parse_ai_json(raw: str) -> dict:
    """
    从 AI 返回值中提取 JSON：去掉 markdown 代码块标记 → json.loads。
    失败返回空 dict，由上层重试。
    """
    # 去掉 ```json ... ``` 包裹
    match = re.search(r"\{[\s\S]*\}", raw)
    if not match:
        return {}
    try:
        return json.loads(match.group(0))
    except json.JSONDecodeError:
        return {}
