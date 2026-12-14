"""
第二阶段：AI 评分决策引擎
负责同义词识别、语义复核、评分依据生成、审核理由与整改建议输出。
"""
import json
import logging
import re
from copy import deepcopy

from config import AI_MAX_RETRIES, MAX_TEXT_LENGTH, setting, settings_scope
from utils.time_utils import empty_time_entry, normalize_time_entry
from utils.text_utils import truncate_text

from .ai_client import create_chat_completion, validated_request
from .material_security import scrub_classification_text

logger = logging.getLogger(__name__)

PASS_THRESHOLD = 80
OPTIONAL_MISSING_DEDUCTION = 1
OPTIONAL_MISSING_DEDUCTION_CAP = 10
SCORE_LIMITS = {
    "completeness": 40,
    "compliance": 30,
    "evidence_quality": 15,
    "defect_risk": 15,
}


@settings_scope()
def make_decision(
    check_item: dict,
    extracted: dict,
    missing_fields: list[str],
    evidence: str,
    synonyms: dict | None = None,
    *,
    program_findings: list[dict] | None = None,
    not_applicable: set[str] | None = None,
    workbook_score: dict | None = None,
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
    required_fields = list(dict.fromkeys([
        *check_item.get("required_fields", []),
        *check_item.get("critical_fields", []),
        *check_item.get("optional_fields", []),
    ]))
    critical_fields = check_item.get("critical_fields", required_fields)
    optional_fields = check_item.get("optional_fields", [])
    excluded = not_applicable or set()
    program_fields = set(check_item.get("program_verified_fields", [])) | excluded
    semantic_critical_fields = [
        field for field in check_item.get("semantic_critical_fields", critical_fields) if field not in program_fields
    ]
    synonyms = synonyms or {}

    fields = _prepare_required_fields(required_fields, extracted)
    _apply_rule_synonyms(fields, extracted, required_fields, synonyms, program_fields)
    for field in critical_fields:
        fields[field]["critical"] = True
    for field in optional_fields:
        fields[field]["critical"] = False
    required_fields = [field for field in required_fields if field not in excluded]
    critical_fields = [field for field in critical_fields if field not in excluded]
    optional_fields = [field for field in optional_fields if field not in excluded]

    computed_missing = _compute_missing(required_fields, fields)
    completeness = _calc_completeness(critical_fields, fields)

    ai_result = _request_ai_score(
        check_item={**check_item, "required_fields": required_fields, "critical_fields": critical_fields,
                    "optional_fields": optional_fields, "not_applicable_fields": sorted(excluded)} if excluded else check_item,
        fields={field: value for field, value in fields.items() if field not in excluded},
        extracted={field: value for field, value in extracted.items() if field not in excluded},
        missing_fields=_compute_missing(critical_fields, fields),
        optional_missing_fields=_compute_missing(optional_fields, fields),
        semantic_critical_fields=semantic_critical_fields,
        evidence=evidence,
        synonyms=synonyms,
    )
    if excluded:
        ai_result = {**ai_result, "semantic_findings": [
            finding for finding in ai_result.get("semantic_findings", [])
            if isinstance(finding, dict) and finding.get("field") not in excluded
        ]}
    _apply_ai_semantic_matches(fields, ai_result.get("semantic_matches", []), required_fields, evidence, program_fields)
    computed_missing = _compute_missing(required_fields, fields)
    completeness = _calc_completeness(critical_fields, fields)
    decision = _build_decision(
        fields=fields,
        required_fields=required_fields,
        critical_fields=critical_fields,
        optional_fields=optional_fields,
        semantic_critical_fields=semantic_critical_fields,
        completeness=completeness,
        ai_result=ai_result,
        evidence=evidence,
        missing_fields=computed_missing,
        program_findings=program_findings,
        workbook_score=workbook_score,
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

    for key in ("compliance", "evidence_quality", "defect_risk"):
        score = score_detail.get(key)
        if type(score) is not int or not 0 <= score <= SCORE_LIMITS[key]:
            raise ValueError
    if not isinstance(raw["reason"], str) or not raw["reason"].strip():
        raise ValueError
    for key in ("missing_fields", "suggestions", "deductions", "semantic_matches", "semantic_findings"):
        expected = str if key in ("missing_fields", "suggestions") else dict
        if not isinstance(raw.get(key, []), list) or any(not isinstance(v, expected) for v in raw.get(key, [])):
            raise ValueError
    for d in raw.get("deductions", []):
        if (d.get("dimension") not in SCORE_LIMITS or type(d.get("points")) is not int
                or not 0 <= d["points"] <= SCORE_LIMITS[d["dimension"]]
                or not isinstance(d.get("reason"), str)):
            raise ValueError
    raw["reason"] = _to_text(raw.get("reason")) or "AI 已完成评分决策。"
    raw["missing_fields"] = _ensure_list(raw.get("missing_fields"))
    raw["suggestions"] = _ensure_list(raw.get("suggestions"))
    raw["deductions"] = _normalize_deductions(raw.get("deductions", []))
    raw["semantic_matches"] = _ensure_list(raw.get("semantic_matches", []))
    raw["semantic_findings"] = _ensure_list(raw.get("semantic_findings", []))
    return raw


def _scrub_payload(value):
    if isinstance(value, dict):
        return {scrub_classification_text(k): _scrub_payload(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_scrub_payload(v) for v in value]
    return scrub_classification_text(value) if isinstance(value, str) else value


def scoring_evidence(docs):
    """Keep boundary markers distinct from headings inside an attachment."""
    chunks = []
    for doc in docs:
        title = re.sub(r"[\r\n]", " ", str(doc["file_name"]))
        body = re.sub(r"(?m)^--- (?=.+? ---\r?$)", " --- ", str(doc["content"]))
        chunks.append(f"--- {title} ---\n{body}")
    return "\n\n".join(chunks)


_QUOTE_TRANSLATION = {code: code - 0xFEE0 for code in range(0xFF01, 0xFF5F)}
_QUOTE_TRANSLATION.update({ord(sign): "-" for sign in "−—–‐‑﹣"})
_NUMBER = re.compile(r"[+-]?(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\.\d+)(?:e[+-]?\d+)?")


def _quote_text(text):
    # Unlike field names, quotations must retain punctuation and numeric signs.
    compact = "".join(text.translate(_QUOTE_TRANSLATION).split()).lower()
    # A dash between two numbers separates endpoints, it doesn't negate the second.
    return re.sub(r"(?<=\d)-(?=\d)", "–", compact)


def _contains_quote(body, needle):
    offset = body.find(needle)
    if offset < 0:
        return False
    # A match must start and finish outside every numeric token. This includes
    # signs, decimals, thousands separators and exponents, even at quote edges.
    inside = bytearray(len(body) + 1)
    for token in _NUMBER.finditer(body):
        start, end = token.span()
        inside[start + 1:end] = b"\x01" * (end - start - 1)
    while offset >= 0:
        if not inside[offset] and not inside[offset + len(needle)]:
            return True
        offset = body.find(needle, offset + 1)
    return False


def _has_reference(source, quote, evidence):
    if not isinstance(source, str) or not source.strip() or not isinstance(quote, str) or not quote.strip():
        return False
    parts = re.split(r"(?m)^--- (.+?) ---\r?$", evidence)
    needle = _quote_text(quote)
    return any(source in {title, title.replace("\\", "/").split("/")[-1]}
               and _contains_quote(_quote_text(body), needle)
               for title, body in zip(parts[1::2], parts[2::2]))


def _request_ai_score(
    check_item: dict,
    fields: dict,
    extracted: dict,
    missing_fields: list[str],
    optional_missing_fields: list[str],
    semantic_critical_fields: list[str],
    evidence: str,
    synonyms: dict,
) -> dict:
    """请求 AI 输出除完整性基础分外的评分依据，并允许语义补全建议。"""
    required_fields = check_item.get("required_fields", [])
    evidence_text, _ = truncate_text(scrub_classification_text(evidence or ""), setting("MAX_TEXT_LENGTH", MAX_TEXT_LENGTH))

    payload = {
        "item_name": check_item.get("name", ""),
        "required_fields": check_item.get("required_fields", []),
        "critical_fields": check_item.get("critical_fields", check_item.get("required_fields", [])),
        "current_fields": fields,
        "missing_fields": missing_fields,
        "optional_missing_fields": optional_missing_fields,
        "not_applicable_fields": check_item.get("not_applicable_fields", []),
        "semantic_critical_fields": semantic_critical_fields,
        "semantic_criteria": check_item.get("semantic_criteria", []),
        "extra_extracted_fields": {
            k: v for k, v in extracted.items() if k not in required_fields
        },
        "synonyms": {k: synonyms.get(k, []) for k in required_fields},
    }

    user_msg = (
        "你是交维材料 AI 评分决策模块。请基于证据评分，不要臆测。\n"
        "程序已负责总分汇总、pass 判定和 score_level 判定，你不要输出 pass 或总分。\n"
        "你可以对缺失字段做语义复核：如果材料中存在等价表达，请在 semantic_matches 中说明，必须给出 source/evidence/reason。\n"
        "引用时 source 填材料标题中的文件名，evidence 逐字摘录该文件正文的连续原文，保留完整数值、正负号和小数点，不引用文件分隔行。\n"
        "必须逐条按 semantic_criteria 检查内容是否清楚、具体、完整、可执行，不能因关键词出现就判合格。输出 semantic_findings；不足时引用原文并说明缺少什么，材料未提供时明确标记 adequate=false。semantic_findings.field 必须使用检查项配置中的字段原名。\n"
        "关键字段必须提供，但关键字段存在疑点不等于关键语义问题。只有字段属于 semantic_critical_fields、证据能明确证明问题且实际影响交维时，才可阻断。每条不足须输出 certainty（confirmed或uncertain）和 impact（基于所引原文说明具体交维影响，无法确认则为空）。疑似、可能、建议核实等推测只能标为uncertain并预警；不得把数字URL路径、陌生命名、描述简略直接当作无效或测试数据。完整URL中的数字路径可以合法；地址单元格只有数字且无法识别主机或服务地址时，应基于该事实说明地址信息不足，不能推断生产服务不可用。明确空白、模板占位、不可识别地址或材料明确说明配置未完成，可按实际影响判断。不得进行联网探测或假定生产环境。\n"
        "请只返回 JSON 对象，结构如下：\n"
        "{\n"
        '  "semantic_matches": [{"required_field": "字段名", "matched": true, "original_field": "材料字段或表达", "value": "值", "source": "来源", "evidence": "证据", "confidence": "high/medium/low", "reason": "匹配理由"}],\n'
        '  "semantic_findings": [{"field": "检查维度", "adequate": true, "source": "来源", "evidence": "原文证据", "issue": "不足说明", "certainty": "confirmed|uncertain", "impact": "证据明确支持的交维影响"}],\n'
        '  "score_detail": {"compliance": 0-30, "evidence_quality": 0-15, "defect_risk": 0-15},\n'
        '  "deductions": [{"dimension": "compliance|evidence_quality|defect_risk|completeness", "points": 0, "reason": "扣分原因"}],\n'
        '  "reason": "审核说明",\n'
        '  "missing_fields": ["仍未满足的字段"],\n'
        '  "suggestions": ["整改或优化建议"]\n'
        "}\n"
        "评分约束：合规性最高 30，证据可信度最高 15，历史缺陷风险最高 15；分数越高表示越好。普通项缺失只作提醒，不得仅因普通项缺失扣成不合格，也不要因此降低合规性或证据可信度分数。程序标记为不适用的字段不评分、不提示、不整改。\n"
        "语义疑点、待核实事项及普通提醒同样不得作为重大风险扣分或间接把分数压到不通过；扣分须有明确证据。reason只描述证据与不足，不自行宣布通过或不通过，由程序统一生成最终结论。\n"
        "若发现未关闭故障、遗留问题、安全风险、重大缺陷，应降低 defect_risk 分数并写入 deductions。\n\n"
        "【结构化输入】\n"
        f"{json.dumps(_scrub_payload(payload), ensure_ascii=False)}\n\n"
        "【材料证据】\n"
        f"{evidence_text}"
    )

    def validate(raw):
        result = _validate_decision(raw)
        if not set(result["missing_fields"]) <= set(required_fields):
            raise ValueError
        for group, field, flag in (("semantic_matches","required_field","matched"),
                                   ("semantic_findings","field","adequate")):
            for ref in result[group]:
                if ref.get(field) not in required_fields or type(ref.get(flag)) is not bool:
                    raise ValueError
                source, quote = ref.get("source"), ref.get("evidence")
                if ref[flag] or source or quote:
                    if not _has_reference(source, quote, evidence_text):
                        raise ValueError
        return result

    return validated_request(create_chat_completion, "scoring", [
                    {
                        "role": "system",
                        "content": "你是交维材料 AI 评分决策模块。严格返回 JSON 对象，不要输出解释文本。",
                    },
                    {"role": "user", "content": user_msg},
                ], validate, AI_MAX_RETRIES)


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
    program_fields: set[str],
) -> None:
    """用 rules.json 同义词表对缺失字段做确定性补全。"""
    for field in required_fields:
        if field in program_fields or fields.get(field, {}).get("found") is True:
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
    evidence_text: str,
    program_fields: set[str],
) -> None:
    """采纳 AI 给出的语义补全建议，但只允许补 required 字段。"""
    required_set = set(required_fields)
    for match in semantic_matches:
        if not isinstance(match, dict):
            continue
        field = _to_text(match.get("required_field"))
        if field in program_fields or field not in required_set or match.get("matched") is not True:
            continue
        if fields.get(field, {}).get("found") is True:
            continue
        value = _to_text(match.get("value"))
        evidence = _to_text(match.get("evidence"))
        source = _to_text(match.get("source"))
        if not (value and evidence and source):
            continue
        if not _has_reference(source, evidence, evidence_text):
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
    critical_fields: list[str],
    optional_fields: list[str],
    semantic_critical_fields: list[str],
    completeness: int,
    ai_result: dict,
    evidence: str,
    missing_fields: list[str],
    program_findings=None,
    workbook_score=None,
) -> dict:
    semantic_findings = _verified_semantic_findings(
        ai_result.get("semantic_findings", []),
        evidence,
        semantic_critical_fields,
    )
    semantic_findings.extend(program_findings or ())
    score_detail = {
        "completeness": completeness,
        "compliance": ai_result["score_detail"]["compliance"],
        "evidence_quality": _estimate_evidence_quality(fields, critical_fields),
        "defect_risk": ai_result["score_detail"]["defect_risk"],
    }
    return _finalize_decision(
        fields=fields,
        critical_fields=critical_fields,
        optional_fields=optional_fields,
        semantic_critical_fields=semantic_critical_fields,
        semantic_findings=semantic_findings,
        score_detail=score_detail,
        missing_fields=missing_fields,
        deductions=ai_result.get("deductions", []),
        reason=ai_result.get("reason"),
        suggestions=ai_result.get("suggestions", []),
        workbook_score=workbook_score,
    )


def _finalize_decision(
    fields: dict,
    critical_fields: list[str],
    optional_fields: list[str],
    semantic_critical_fields: list[str],
    semantic_findings: list[dict],
    score_detail: dict,
    missing_fields: list[str],
    deductions: list,
    reason: str | None,
    suggestions: list,
    workbook_score=None,
) -> dict:
    score_detail = {
        "completeness": _clamp_score(score_detail.get("completeness", 0), SCORE_LIMITS["completeness"]),
        "compliance": _clamp_score(score_detail.get("compliance", 0), SCORE_LIMITS["compliance"]),
        "evidence_quality": _clamp_score(score_detail.get("evidence_quality", 0), SCORE_LIMITS["evidence_quality"]),
        "defect_risk": _clamp_score(score_detail.get("defect_risk", 0), SCORE_LIMITS["defect_risk"]),
    }
    critical_missing = _compute_missing(critical_fields, fields)
    optional_missing = [
        field for field in optional_fields
        if fields.get(field, {}).get("found") is not True
        and not _explicitly_not_applicable(fields.get(field, {}))
    ]
    blocking_semantic_findings = [finding for finding in semantic_findings if finding.get("blocking") is True]
    workbook_failed = 0
    if workbook_score is not None:
        workbook_failed = workbook_score["required_failed"]
        total = len(critical_fields) + workbook_score["required_total"]
        failures = len(critical_missing) + workbook_failed
        if total and failures:
            score_detail["completeness"] = min(39, max(0, round(40 * (total - failures) / total)))
            deductions = [entry for entry in deductions if entry.get("dimension") != "completeness"]
            deductions.append({"dimension": "completeness", "points": 40 - score_detail["completeness"],
                               "reason": f"{failures} 项适用必填要求未满足，扣 {40 - score_detail['completeness']} 分。"})
        optional_missing = list(dict.fromkeys([*optional_missing, *workbook_score["ordinary_missing"]]))
    optional_deduction = min(len(optional_missing) * OPTIONAL_MISSING_DEDUCTION, OPTIONAL_MISSING_DEDUCTION_CAP,
                             score_detail["compliance"])
    score_detail["compliance"] -= optional_deduction
    before_cap = min(100, sum(score_detail.values()))
    score = min(before_cap, PASS_THRESHOLD - 1) if workbook_failed else before_cap
    if score < before_cap:
        deductions = [*deductions, {"dimension": "workbook_required_cap", "points": before_cap - score,
                                   "reason": f"表格必填要求未满足，单项封顶 {PASS_THRESHOLD - 1} 分，调整 {before_cap - score} 分。"}]
    if optional_deduction:
        deductions = [*deductions, {"dimension": "optional_missing_fields", "points": optional_deduction, "reason": f"普通项缺失 {len(optional_missing)} 项，每项扣 {OPTIONAL_MISSING_DEDUCTION} 分，最多扣 {OPTIONAL_MISSING_DEDUCTION_CAP} 分"}]
    source_missing_fields = [field for field, entry in fields.items() if entry.get("found") is True and not (entry.get("source") and entry.get("evidence"))]
    conflicting_semantic_findings = [
        finding for finding in semantic_findings
        if finding.get("verified_by") != "program"
        and finding.get("field") in fields
        and fields[finding["field"]].get("found") is True
        and _semantic_finding_conflicts_with_extraction(finding)
    ]
    review_warnings = []
    if source_missing_fields:
        review_warnings.append("字段证据缺少来源或原文：" + "、".join(source_missing_fields))
    if conflicting_semantic_findings:
        conflict_fields = list(dict.fromkeys(item["field"] for item in conflicting_semantic_findings))
        review_warnings.append("字段抽取与语义检查存在疑点：" + "、".join(conflict_fields))
    semantic_warnings = [finding for finding in semantic_findings if finding.get("blocking") is not True]
    has_warning = bool(optional_missing or semantic_warnings or review_warnings)
    passed = score >= PASS_THRESHOLD and not critical_missing and not blocking_semantic_findings and not workbook_failed
    if semantic_findings:
        reason = ""
        if semantic_warnings:
            issues = "；".join(f"{item['field']}：{item['issue']}" for item in semantic_warnings)
            reason = f"语义检查预警（不单独阻断）：{issues}。"
    if critical_missing:
        reason = f"关键项缺失：{'、'.join(critical_missing)}。{reason or ''}".strip()
    semantic_blockers = [item for item in blocking_semantic_findings if workbook_score is None or item.get("verified_by") != "program"]
    if workbook_failed:
        summary = workbook_score.get("summary") or f"{workbook_failed} 项表格必填要求未满足"
        reason = f"表格必填要求未满足：{summary}。{reason or ''}"
    if semantic_blockers:
        issues = "；".join(f"{item['field']}：{item['issue']}" for item in semantic_blockers)
        reason = f"存在明确影响交维的关键语义问题：{issues}。{reason or ''}".strip()
    if has_warning:
        if optional_missing:
            reason = f"存在普通项预警：缺失 {len(optional_missing)} 项，扣 {optional_deduction} 分。" + (reason or "")
        if review_warnings:
            reason = "；".join(review_warnings) + "。" + reason
    if semantic_findings:
        conclusion = "本项通过（有预警）。" if passed and has_warning else "本项通过。" if passed else "本项未通过。"
        if score < PASS_THRESHOLD:
            conclusion += f"得分 {score}，低于通过线 {PASS_THRESHOLD}。"
        reason = conclusion + (reason or "")
    return {
        "score": score,
        "pass_threshold": PASS_THRESHOLD,
        "pass": passed,
        "review_status": "failed" if critical_missing or not passed else "warning" if has_warning else "passed",
        "score_level": ("fail" if workbook_score is not None and not passed else "warning" if has_warning else _score_level(score)),
        "score_detail": score_detail,
        "deductions": _normalize_deductions(deductions),
        **({"score_before_required_cap": before_cap, "required_cap_adjustment": before_cap - score} if workbook_score is not None else {}),
        "reason": reason or _default_reason(score, missing_fields),
        "missing_fields": missing_fields,
        "critical_missing_fields": critical_missing,
        "optional_missing_fields": optional_missing,
        "semantic_findings": [
            {key: value for key, value in finding.items() if key != "blocking"}
            for finding in semantic_findings
        ],
        "critical_semantic_findings": blocking_semantic_findings,
        "suggestions": _ensure_list(suggestions),
        "fields": fields,
    }


def _verified_semantic_findings(
    findings: list,
    evidence_text: str,
    semantic_critical_fields: list[str],
) -> list[dict]:
    verified = []
    for finding in findings:
        if not isinstance(finding, dict) or finding.get("adequate") is not False:
            continue
        field = _to_text(finding.get("field"))
        issue = _to_text(finding.get("issue"))
        evidence = _to_text(finding.get("evidence"))
        source = _to_text(finding.get("source"))
        if not (field and issue and evidence and source):
            continue
        if not _has_reference(source, evidence, evidence_text):
            continue
        certainty = _to_text(finding.get("certainty"))
        impact = _to_text(finding.get("impact")) or ""
        speculative = bool(re.search(r"疑似|可能|或许|推测|猜测|建议核实|建议确认|尚待确认|待核实|无法确认|不能确认|不确定|\b(?:suspected|possibly|uncertain)\b", issue + impact, re.IGNORECASE))
        has_impact = bool(impact) and impact.lower() not in {"无", "无影响", "不影响交维", "无明确影响", "未知", "未提供", "none", "unknown", "n/a"}
        blocking = field in semantic_critical_fields and certainty == "confirmed" and has_impact and not speculative
        verified.append({
            "field": field,
            "issue": issue,
            "evidence": evidence,
            "source": source,
            "certainty": "confirmed" if certainty == "confirmed" and not speculative else "uncertain",
            "impact": impact,
            "blocking": blocking,
        })
    return verified


def _calc_completeness(required_fields: list[str], fields: dict) -> int:
    if not required_fields:
        return SCORE_LIMITS["completeness"]
    found_count = sum(1 for field in required_fields if fields.get(field, {}).get("found") is True)
    return _clamp_score(round(found_count / len(required_fields) * SCORE_LIMITS["completeness"]), SCORE_LIMITS["completeness"])


def _compute_missing(required_fields: list[str], fields: dict) -> list[str]:
    return [field for field in required_fields if fields.get(field, {}).get("found") is not True]


def _explicitly_not_applicable(entry: dict) -> bool:
    value = str(entry.get("value") or "").strip().lower()
    return bool(re.fullmatch(r"(?:不适用|不涉及|无此项|n/?a|not applicable)", value, re.IGNORECASE))


def _semantic_finding_conflicts_with_extraction(finding: dict) -> bool:
    text = " ".join(str(finding.get(key) or "") for key in ("issue", "evidence")).lower()
    conflict_terms = ("字段为空", "内容为空", "表格为空", "空白模板", "未填写", "模板占位", "模板示例", "仅为模板", "blank field", "empty field", "template placeholder")
    return any(term in text for term in conflict_terms)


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
