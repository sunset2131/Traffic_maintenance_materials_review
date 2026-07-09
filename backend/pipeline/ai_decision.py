"""
第二阶段：AI 评分决策引擎
负责同义词识别、语义复核、评分依据生成、审核理由与整改建议输出。
"""
import json
import logging
import re
from copy import deepcopy

from openai import OpenAI

from config import AI_API_KEY, AI_BASE_URL, AI_MODEL, AI_TIMEOUT, AI_MAX_RETRIES, MAX_TEXT_LENGTH
from utils.time_utils import empty_time_entry, normalize_time_entry
from utils.text_utils import truncate_text

logger = logging.getLogger(__name__)

PASS_THRESHOLD = 80
SCORE_LIMITS = {
    "completeness": 40,
    "compliance": 30,
    "evidence_quality": 15,
    "defect_risk": 15,
}

_client = None


def make_decision(
    check_item: dict,
    extracted: dict,
    missing_fields: list[str],
    evidence: str,
    synonyms: dict | None = None,
) -> dict:
    """
    调用 AI 进行评分决策：同义词识别、语义复核、生成评分依据。

    Args:
        check_item: rules.json 中该检查项的配置
        extracted: AI 第一阶段提取结果
        missing_fields: 规则预判识别的缺失字段列表
        evidence: 相关材料原文摘要（证据链）
        synonyms: rules.json 的 global_synonyms（字段→同义词列表）

    Returns:
        {
            "score": 0-100,
            "pass_threshold": 80,
            "pass": True/False,
            "score_level": "excellent|pass|warning|fail",
            "score_detail": {...},
            "deductions": [...],
            "reason": "审核理由说明",
            "missing_fields": ["仍未满足的字段"],
            "suggestions": ["整改建议1", "整改建议2"],
            "fields": {...}
        }
    """
    required_fields = check_item.get("required_fields", [])
    synonyms = synonyms or {}

    fields = _prepare_required_fields(required_fields, extracted)
    _apply_rule_synonyms(fields, extracted, required_fields, synonyms)

    computed_missing = _compute_missing(required_fields, fields)
    completeness = _calc_completeness(required_fields, fields)

    try:
        ai_result = _request_ai_score(
            check_item=check_item,
            fields=fields,
            extracted=extracted,
            missing_fields=computed_missing or missing_fields,
            evidence=evidence,
            synonyms=synonyms,
        )
        _apply_ai_semantic_matches(fields, ai_result.get("semantic_matches", []), required_fields)
        computed_missing = _compute_missing(required_fields, fields)
        completeness = _calc_completeness(required_fields, fields)
        decision = _build_decision(
            fields=fields,
            required_fields=required_fields,
            completeness=completeness,
            ai_result=ai_result,
            missing_fields=computed_missing,
        )
    except Exception as e:
        logger.warning(f"AI 评分决策失败，使用规则降级评分: {check_item.get('name')} - {e}")
        decision = _fallback_decision(
            fields=fields,
            required_fields=required_fields,
            completeness=completeness,
            missing_fields=computed_missing,
            error=str(e),
        )

    return decision


def _validate_decision(raw: dict) -> dict:
    """
    校验并规范化 AI 评分输出结构。
    """
    required_keys = {"score_detail", "reason", "missing_fields", "suggestions"}
    if not required_keys.issubset(raw.keys()):
        raise ValueError(f"AI 决策输出缺少必需字段，需要: {required_keys}")

    score_detail = raw.get("score_detail")
    if not isinstance(score_detail, dict):
        raise ValueError("AI 决策 score_detail 必须是对象")

    raw["score_detail"] = {
        "compliance": _clamp_score(score_detail.get("compliance", 0), SCORE_LIMITS["compliance"]),
        "evidence_quality": _clamp_score(score_detail.get("evidence_quality", 0), SCORE_LIMITS["evidence_quality"]),
        "defect_risk": _clamp_score(score_detail.get("defect_risk", 0), SCORE_LIMITS["defect_risk"]),
    }
    raw["reason"] = _to_text(raw.get("reason")) or "AI 已完成评分决策。"
    raw["missing_fields"] = _ensure_list(raw.get("missing_fields"))
    raw["suggestions"] = _ensure_list(raw.get("suggestions"))
    raw["deductions"] = _normalize_deductions(raw.get("deductions", []))
    raw["semantic_matches"] = _ensure_list(raw.get("semantic_matches", []))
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


def _get_client() -> OpenAI:
    global _client
    if _client is None:
        _client = OpenAI(
            api_key=AI_API_KEY,
            base_url=AI_BASE_URL,
            timeout=AI_TIMEOUT,
        )
    return _client


def _request_ai_score(
    check_item: dict,
    fields: dict,
    extracted: dict,
    missing_fields: list[str],
    evidence: str,
    synonyms: dict,
) -> dict:
    """请求 AI 输出除完整性基础分外的评分依据，并允许语义补全建议。"""
    required_fields = check_item.get("required_fields", [])
    evidence_text, _ = truncate_text(evidence or "", MAX_TEXT_LENGTH)

    payload = {
        "item_name": check_item.get("name", ""),
        "required_fields": required_fields,
        "current_fields": fields,
        "missing_fields": missing_fields,
        "extra_extracted_fields": {
            k: v for k, v in extracted.items() if k not in required_fields
        },
        "synonyms": {k: synonyms.get(k, []) for k in required_fields},
    }

    user_msg = (
        "你是交维材料 AI 评分决策模块。请基于证据评分，不要臆测。\n"
        "程序已负责总分汇总、pass 判定和 score_level 判定，你不要输出 pass 或总分。\n"
        "你可以对缺失字段做语义复核：如果材料中存在等价表达，请在 semantic_matches 中说明，必须给出 source/evidence/reason。\n"
        "请只返回 JSON 对象，结构如下：\n"
        "{\n"
        '  "semantic_matches": [{"required_field": "字段名", "matched": true, "original_field": "材料字段或表达", "value": "值", "source": "来源", "evidence": "证据", "confidence": "high/medium/low", "reason": "匹配理由"}],\n'
        '  "score_detail": {"compliance": 0-30, "evidence_quality": 0-15, "defect_risk": 0-15},\n'
        '  "deductions": [{"dimension": "compliance|evidence_quality|defect_risk|completeness", "points": 0, "reason": "扣分原因"}],\n'
        '  "reason": "审核说明",\n'
        '  "missing_fields": ["仍未满足的字段"],\n'
        '  "suggestions": ["整改或优化建议"]\n'
        "}\n"
        "评分约束：合规性最高 30，证据可信度最高 15，历史缺陷风险最高 15；分数越高表示越好。\n"
        "若发现未关闭故障、遗留问题、安全风险、重大缺陷，应降低 defect_risk 分数并写入 deductions。\n\n"
        "【结构化输入】\n"
        f"{json.dumps(payload, ensure_ascii=False)}\n\n"
        "【材料证据】\n"
        f"{evidence_text}"
    )

    client = _get_client()
    last_raw = ""
    for attempt in range(AI_MAX_RETRIES):
        try:
            kwargs = {
                "model": AI_MODEL,
                "messages": [
                    {
                        "role": "system",
                        "content": "你是交维材料 AI 评分决策模块。严格返回 JSON 对象，不要输出解释文本。",
                    },
                    {"role": "user", "content": user_msg},
                ],
                "temperature": 0,
            }
            try:
                resp = client.chat.completions.create(
                    response_format={"type": "json_object"}, **kwargs
                )
            except Exception:
                resp = client.chat.completions.create(**kwargs)
            last_raw = resp.choices[0].message.content or ""
        except Exception as e:
            logger.warning(f"AI 决策调用失败 (attempt {attempt + 1}/{AI_MAX_RETRIES}): {e}")
            last_raw = ""

        parsed = _parse_decision_json(last_raw)
        if parsed:
            return _validate_decision(parsed)

    raise ValueError("AI 决策 JSON 解析失败")


def _prepare_required_fields(required_fields: list[str], extracted: dict) -> dict:
    """生成 required 字段视图，后续规则/AI 补全都落在这里。"""
    result = {}
    for field in required_fields:
        entry = deepcopy(extracted.get(field, {}))
        if not isinstance(entry, dict):
            entry = {"found": bool(entry), "value": entry}
        result[field] = _normalize_field_entry(entry)
        if result[field].get("found"):
            result[field].setdefault("matched_by", "exact")
    return result


def _apply_rule_synonyms(
    fields: dict,
    extracted: dict,
    required_fields: list[str],
    synonyms: dict,
) -> None:
    """用 rules.json 同义词表对缺失字段做确定性补全。"""
    for field in required_fields:
        if fields.get(field, {}).get("found") is True:
            continue
        candidates = [field] + list(synonyms.get(field, []))
        for raw_name, raw_entry in extracted.items():
            if raw_name in required_fields:
                continue
            if not _entry_found(raw_entry):
                continue
            if _matches_any(raw_name, candidates):
                patched = _normalize_field_entry(raw_entry)
                patched["found"] = True
                patched["matched_by"] = "synonym_rule"
                patched["original_field"] = raw_name
                fields[field] = patched
                break


def _apply_ai_semantic_matches(
    fields: dict,
    semantic_matches: list,
    required_fields: list[str],
) -> None:
    """采纳 AI 给出的语义补全建议，但只允许补 required 字段。"""
    required_set = set(required_fields)
    for match in semantic_matches:
        if not isinstance(match, dict):
            continue
        field = _to_text(match.get("required_field"))
        if field not in required_set or match.get("matched") is not True:
            continue
        if fields.get(field, {}).get("found") is True:
            continue
        value = _to_text(match.get("value"))
        evidence = _to_text(match.get("evidence"))
        source = _to_text(match.get("source"))
        if not (value or evidence or source):
            continue
        fields[field] = {
            "found": True,
            "value": value,
            "source": source,
            "evidence": evidence,
            "confidence": _to_text(match.get("confidence")) or "medium",
            "time": empty_time_entry(),
            "matched_by": "ai_semantic",
            "original_field": _to_text(match.get("original_field")),
            "match_reason": _to_text(match.get("reason")),
        }


def _build_decision(
    fields: dict,
    required_fields: list[str],
    completeness: int,
    ai_result: dict,
    missing_fields: list[str],
) -> dict:
    score_detail = {
        "completeness": completeness,
        "compliance": ai_result["score_detail"]["compliance"],
        "evidence_quality": ai_result["score_detail"]["evidence_quality"],
        "defect_risk": ai_result["score_detail"]["defect_risk"],
    }
    return _finalize_decision(
        fields=fields,
        score_detail=score_detail,
        missing_fields=missing_fields,
        deductions=ai_result.get("deductions", []),
        reason=ai_result.get("reason"),
        suggestions=ai_result.get("suggestions", []),
    )


def _fallback_decision(
    fields: dict,
    required_fields: list[str],
    completeness: int,
    missing_fields: list[str],
    error: str,
) -> dict:
    ratio = (completeness / SCORE_LIMITS["completeness"]) if SCORE_LIMITS["completeness"] else 0
    score_detail = {
        "completeness": completeness,
        "compliance": _clamp_score(round(ratio * SCORE_LIMITS["compliance"]), SCORE_LIMITS["compliance"]),
        "evidence_quality": _estimate_evidence_quality(fields, required_fields),
        "defect_risk": 10,
    }
    deductions = []
    if missing_fields:
        deductions.append({
            "dimension": "completeness",
            "points": SCORE_LIMITS["completeness"] - completeness,
            "reason": f"仍缺失字段: {'、'.join(missing_fields)}",
        })
    return _finalize_decision(
        fields=fields,
        score_detail=score_detail,
        missing_fields=missing_fields,
        deductions=deductions,
        reason=f"AI 评分决策失败，已按规则降级评分。错误信息: {error}",
        suggestions=[f"补充或完善字段: {f}" for f in missing_fields],
    )


def _finalize_decision(
    fields: dict,
    score_detail: dict,
    missing_fields: list[str],
    deductions: list,
    reason: str | None,
    suggestions: list,
) -> dict:
    score_detail = {
        "completeness": _clamp_score(score_detail.get("completeness", 0), SCORE_LIMITS["completeness"]),
        "compliance": _clamp_score(score_detail.get("compliance", 0), SCORE_LIMITS["compliance"]),
        "evidence_quality": _clamp_score(score_detail.get("evidence_quality", 0), SCORE_LIMITS["evidence_quality"]),
        "defect_risk": _clamp_score(score_detail.get("defect_risk", 0), SCORE_LIMITS["defect_risk"]),
    }
    score = min(100, sum(score_detail.values()))
    return {
        "score": score,
        "pass_threshold": PASS_THRESHOLD,
        "pass": score >= PASS_THRESHOLD,
        "score_level": _score_level(score),
        "score_detail": score_detail,
        "deductions": _normalize_deductions(deductions),
        "reason": reason or _default_reason(score, missing_fields),
        "missing_fields": missing_fields,
        "suggestions": _ensure_list(suggestions),
        "fields": fields,
    }


def _calc_completeness(required_fields: list[str], fields: dict) -> int:
    if not required_fields:
        return SCORE_LIMITS["completeness"]
    found_count = sum(1 for field in required_fields if fields.get(field, {}).get("found") is True)
    return _clamp_score(round(found_count / len(required_fields) * SCORE_LIMITS["completeness"]), SCORE_LIMITS["completeness"])


def _compute_missing(required_fields: list[str], fields: dict) -> list[str]:
    return [field for field in required_fields if fields.get(field, {}).get("found") is not True]


def _estimate_evidence_quality(fields: dict, required_fields: list[str]) -> int:
    if not required_fields:
        return SCORE_LIMITS["evidence_quality"]
    total = 0
    for field in required_fields:
        entry = fields.get(field, {})
        if entry.get("found") is not True:
            continue
        points = 1
        if entry.get("source"):
            points += 1
        if entry.get("evidence"):
            points += 1
        if str(entry.get("confidence", "")).lower() == "high":
            points += 1
        total += points / 4
    return _clamp_score(round(total / len(required_fields) * SCORE_LIMITS["evidence_quality"]), SCORE_LIMITS["evidence_quality"])


def _score_level(score: int) -> str:
    if score >= 90:
        return "excellent"
    if score >= 80:
        return "pass"
    if score >= 60:
        return "warning"
    return "fail"


def _default_reason(score: int, missing_fields: list[str]) -> str:
    if missing_fields:
        return f"总分 {score}，仍缺失字段: {'、'.join(missing_fields)}。"
    return f"总分 {score}，材料达到当前评分要求。"


def _normalize_field_entry(entry) -> dict:
    if not isinstance(entry, dict):
        return {
            "found": bool(entry),
            "value": entry,
            "source": None,
            "evidence": None,
            "confidence": None,
            "time": empty_time_entry(),
        }
    found = entry.get("found") is True
    return {
        "found": found,
        "value": entry.get("value"),
        "source": entry.get("source"),
        "evidence": entry.get("evidence"),
        "confidence": entry.get("confidence"),
        "time": normalize_time_entry(entry.get("time")),
        **{k: v for k, v in entry.items() if k not in {"found", "value", "source", "evidence", "confidence", "time"}},
    }


def _entry_found(entry) -> bool:
    return isinstance(entry, dict) and entry.get("found") is True


def _matches_any(name: str, candidates: list[str]) -> bool:
    norm_name = _norm(name)
    return any(norm_name == _norm(candidate) for candidate in candidates if candidate)


def _norm(value: str) -> str:
    return re.sub(r"[\s:：_\-—（）()【】\[\]<>《》/\\]+", "", str(value or "")).lower()


def _clamp_score(value, max_value: int) -> int:
    try:
        value = round(float(value))
    except (TypeError, ValueError):
        value = 0
    return max(0, min(max_value, int(value)))


def _ensure_list(value) -> list:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [value]


def _normalize_deductions(value) -> list[dict]:
    result = []
    for item in _ensure_list(value):
        if not isinstance(item, dict):
            continue
        result.append({
            "dimension": _to_text(item.get("dimension")) or "unknown",
            "points": _clamp_score(item.get("points", 0), 100),
            "reason": _to_text(item.get("reason")) or "未说明扣分原因",
        })
    return result


def _to_text(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        value = value.strip()
        return value or None
    return str(value)
