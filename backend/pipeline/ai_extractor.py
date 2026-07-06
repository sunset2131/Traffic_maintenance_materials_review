"""
第一阶段：AI 信息提取
调用 LLM 从材料文本中提取结构化字段信息，仅提取不做判断。
"""
import json
import logging
import re

from openai import OpenAI

from config import AI_API_KEY, AI_BASE_URL, AI_MODEL, AI_TIMEOUT, AI_MAX_RETRIES, MAX_TEXT_LENGTH
from utils.text_utils import truncate_text

logger = logging.getLogger(__name__)

_client = None


def _get_client() -> OpenAI:
    """OpenAI 客户端懒加载单例：构造时不校验 key，调用时才校验，故懒加载安全。"""
    global _client
    if _client is None:
        _client = OpenAI(
            api_key=AI_API_KEY,
            base_url=AI_BASE_URL,
            timeout=AI_TIMEOUT,
        )
    return _client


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
    required_fields = check_item.get("required_fields", [])

    # docs 为空：直接降级，不调 AI（让 prescreen 判全 missing）
    if not docs:
        return {f: {"found": False, "value": None} for f in required_fields}

    # 拼接全部文档（与 orchestrator 4d 的 evidence 拼法保持一致）
    joined = "\n\n".join(f"--- {d['file_name']} ---\n{d['content']}" for d in docs)
    text, _was_truncated = truncate_text(joined, MAX_TEXT_LENGTH)

    prompt = check_item.get("extract_prompt", "")
    system_msg = (
        "你是交维材料信息提取助手。"
        "严格使用提示词中列出的字段名作为 JSON 的键。"
        "每个字段的值必须是固定结构：{\"found\": true/false, \"value\": \"原始值或空字符串\"}。"
        "found 表示是否在材料中找到该字段，value 为提取到的原始内容（未找到时为空字符串）。"
        "不要使用其他键名（如\"发现\"\"原始值\"等中文键），不要嵌套子对象。"
        "只返回 JSON，不要解释。"
    )
    user_msg = prompt + "\n\n材料内容：\n" + text

    client = _get_client()
    last_raw = ""
    for attempt in range(AI_MAX_RETRIES):
        try:
            kwargs = {
                "model": AI_MODEL,
                "messages": [
                    {"role": "system", "content": system_msg},
                    {"role": "user", "content": user_msg},
                ],
                "temperature": 0,
            }
            # response_format 部分兼容接口不支持，先尝试带，失败则降级去掉该参数
            try:
                resp = client.chat.completions.create(
                    response_format={"type": "json_object"}, **kwargs
                )
            except Exception:
                resp = client.chat.completions.create(**kwargs)
            last_raw = resp.choices[0].message.content or ""
        except Exception as e:
            logger.warning(f"AI 调用失败 (attempt {attempt + 1}/{AI_MAX_RETRIES}): {e}")
            last_raw = ""

        parsed = _parse_ai_json(last_raw)
        if parsed:
            return _normalize_extracted(parsed, required_fields)

    # 重试耗尽：降级返回全 not found，不抛异常，保证管道继续
    logger.error(f"extract_fields 重试耗尽，降级全 not found: {check_item.get('name')}")
    return {f: {"found": False, "value": None} for f in required_fields}


def _to_bool(v) -> bool:
    """稳健解析 found 标志：bool 原样；字符串 'true'/'false'（不区分大小写）按字面意；其他走 truthy。"""
    if isinstance(v, bool):
        return v
    if isinstance(v, str):
        return v.strip().lower() in ("true", "1", "yes", "y", "t")
    return bool(v)


def _normalize_value(v) -> str | None:
    """将任意值归一为 str 或 None：None / 空白串 → None；str 原样；其他转 str。"""
    if v is None:
        return None
    if isinstance(v, str):
        return v if v.strip() != "" else None
    return str(v)


# found 标志键候选（按优先级，兼容 AI 中英文键名）
_FOUND_KEYS = ("found", "发现", "是否发现", "是否存在", "is_found", "exists")
# value 键候选（按优先级，兼容 AI 中英文键名）
_VALUE_KEYS = ("value", "原始值", "值", "内容", "result")


def _normalize_entry(raw) -> dict:
    """将单个字段的 AI 返回值归一为 {"found": bool, "value": str|None}。

    兼容 AI 多种返回形态：
    - dict 含 found 标志键（found/发现/是否存在…）：取 found（稳健解析）/ value
    - dict 无 found 标志但有 value 键（value/原始值/值…）：用 value 推断 found
    - dict 既无 found 也无 value（自由嵌套）：取任意非空子值作 value，found=True
    - 非 dict 值：转 str 并据此推断 found
    - None / 空串：found=False, value=None
    """
    if isinstance(raw, dict):
        found_key = next((k for k in _FOUND_KEYS if k in raw), None)
        value_key = next((k for k in _VALUE_KEYS if k in raw), None)
        if found_key is not None:
            return {
                "found": _to_bool(raw[found_key]),
                "value": _normalize_value(raw[value_key]) if value_key else None,
            }
        if value_key is not None:
            val = _normalize_value(raw[value_key])
            return {"found": val is not None, "value": val}
        # dict 既无 found 也无 value：自由嵌套，取任意非空子值兜底
        for v in raw.values():
            if v is not None and str(v).strip() != "":
                return {"found": True, "value": str(v)}
        return {"found": False, "value": None}
    if raw is None:
        return {"found": False, "value": None}
    val = _normalize_value(raw)
    return {"found": val is not None, "value": val}


def _normalize_extracted(parsed: dict, required_fields: list[str]) -> dict:
    """
    将 AI 返回的不稳定 JSON 结构规范化为统一契约：
        {"字段名": {"found": bool, "value": str|None}, ...}

    - 每个 required_field 都生成条目（缺失 → found=False）。
    - AI 额外发现的字段（不在 required 里）也以同结构保留，供 prescreen 的 extra_fields。
    """
    result = {}
    for f in required_fields:
        result[f] = _normalize_entry(parsed.get(f))
    for k, v in parsed.items():
        if k not in result:
            result[k] = _normalize_entry(v)
    return result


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
