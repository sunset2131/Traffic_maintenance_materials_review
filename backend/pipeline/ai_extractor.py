"""
第一阶段：AI 信息提取（证据驱动 v0.2）
调用 LLM 按"证据识别"原则从材料文本中提取结构化字段信息，仅提取不做判断。

设计要点（提示词优化方案落地）：
- 统一提示词框架：COMMON_PROMPT（证据驱动原则 + 专项识别增强）+ build_field_prompt
  （按 required_fields + global_synonyms 动态生成字段列表）。
- 配置驱动：rules.json 仅维护 name / domains / required_fields / global_synonyms，
  不再维护 extract_prompt；新增审核项只改 JSON，不改代码、不改 prompt。
- 输出标准化：{found, value, source, evidence, confidence}，支持可解释性与来源追溯；
  found/value 必填保持，source/evidence/confidence 可选，prescreen 仅读 found 不受影响。
"""
import json
import logging
import re

from config import AI_MAX_RETRIES, MAX_TEXT_LENGTH, setting, settings_scope
from utils.time_utils import empty_time_entry, normalize_time_entry
from utils.text_utils import truncate_text
from services.document_service_client import DocumentServiceError
from services.handover_security import scrub_secret

from .ai_client import ModelRequestError, create_chat_completion, validated_request

logger = logging.getLogger(__name__)


# ===== 统一提示词框架 =====

COMMON_PROMPT = """你是交维材料 AI 审核引擎的信息提取模块。请按"证据驱动"原则从材料中提取字段信息。

【信息识别原则】
1. 不要求字段名称完全一致。允许同义词、近义词、缩写、行业惯用叫法。
2. 信息可能出现于：Word 正文、Excel 表格、PDF 文字、图片说明、图标题、页眉页脚、备注栏、附件引用。
3. 字段是否发现须结合上下文和实际内容判断。只提到主题词、目录标题或计划意向，不代表内容已经提供。
4. 附件引用只可作为引用线索，不得据此认定被引用附件已提供或内容合格。

【内容优先原则】
提取实际业务内容，不要只返回字段标题或格式占位符。
- 错误：联系人 = "联系人"（字段标题）
- 错误：联系人 = "姓名/电话/Email"（格式占位，非真实数据）
- 错误：联系人 = "XXX" / "待填写" / "示例：张三"（模板占位）
- 正确：联系人 = "张三 13812345678 zhangsan@xx.com"

【多位置归并原则】
同一字段信息分散在多位置时，自动归并整理后输出。
- 如姓名在联系人表、电话在通讯录，应组合输出"张三 138xxxx8888"。

【真实性原则 — 关键】
仅出现字段标题或格式占位而无实际业务内容，必须判定为未发现（found=false）。典型占位场景：
- 字段标题后为空（如"联系人："后面无内容）
- 格式说明型占位：值是"姓名/电话/Email"、"姓名/手机号/邮箱"、"姓名/工号/联系方式"等格式提示文本，而非真实姓名电话
- 模板未填写：表格数据行整行都是"姓名/电话/Email"等占位文本，说明模板未填真实数据
- 占位符："XXX"、"待填写"、"TBD"、"示例"、"略"等
真实内容示例：联系人="张三 13812345678 zhangsan@xx.com"（具体的人名 + 真实联系方式）
若无法区分是真实内容还是占位，confidence 标 low 并在 evidence 写明疑点。

【专项识别增强】
- 联系人/接口人/负责人类：识别"角色+联系方式"（手机/固话/邮箱/企业微信/QQ/钉钉），
  角色含运维负责人/技术负责人/值班人员/开发主管/需求主管/系统管理员等。
- 接口信息类（重点）：材料常以"接口定义"表格形式呈现，需按以下行标签映射字段：
  · "调用方式"行（如"同步"/"异步"）→ 请求方法
  · "接口方式"行（如 Servlet/REST/SOAP/WebService/RPC/MQ/FTP）→ 接口类型
  · "地址"行或"URL"行（如 http://ip+port/xxx、https://api.xxx.com/yyy）→ URL地址
  · "方法名"行（如 doLogin/handleRequest，即使为空也要看是否有该行标签）→ 方法名
  · "输入参数"行或"参数"表（如 token String token信息）→ 参数
  · "输出参数"行（如 Json 返回结果）→ 参数（归并）
  · "示例"行（如 http://172.16.1.87:12001/dmc/ssoAuth?token=xxx）→ URL地址（归并）
  必须存在实际业务值；字段名、空白模板、示例值和占位符不算发现。
  另外识别 REST/SOAP/WebService/OpenAPI/RPC/MQ/Kafka/FTP/SFTP/ETL，以及 GET/POST 等请求方式。
- 系统架构类：架构图/部署图/拓扑图/微服务架构/K8s 部署图/主备架构/容灾架构/数据流向图，
  仅有图标题不能替代实际架构图或足够的架构说明。
- 运维文档类：运维/维护/操作/部署/安装/故障处理/应急/巡检手册，文件名仅作定位线索；应结合正文判断是否有实际、可用内容。
- 业务连续性类：备份策略（全量/增量/差异/热备/冷备/主从同步/RPO/备份周期）、
  演练方案（应急/容灾/主备切换/高可用演练）、演练报告（演练记录/截图/总结/结果）；
  文件名只作为定位线索，空白模板和纯示例不作为实际材料。

【输出要求】
严格使用下方"待提取字段"列表中的字段名作为 JSON 的键（不要带括号说明，不要扩展字段名）。
每个字段的值必须是固定结构：
{
  "found": true/false,
  "value": "提取到的实际内容，未发现时为空字符串",
  "source": "来源文件名（如 系统相关联系人.xls），未发现时为空字符串",
  "evidence": "材料中证明该信息存在的原始证据片段，未发现时为空字符串",
  "confidence": "high/medium/low，表示提取置信度，未发现时为 low"
}
时间字段由程序规则识别并补挂，不要输出 time，也不要根据材料猜测时间。
不要使用其他键名（如"发现""原始值"等中文键），不要嵌套子对象。
只返回 JSON 对象，不要解释。
"""


def build_field_prompt(required_fields: list[str], synonyms: dict) -> str:
    """根据 required_fields + global_synonyms 动态生成字段提取提示。

    输出形如：
        【待提取字段】（括号内为同义词/近义词，AI 应识别这些及其他等价表达；
        JSON 键名必须使用字段名本身，不带括号）
        - 联系人（运维联系人/维护负责人/技术负责人/...）
        - 系统开发厂家（软件开发单位/研发厂商/...）
        - ...
    """
    lines = [
        "\n【待提取字段】（括号内为同义词/近义词，AI 应识别这些及其他等价表达；"
        "JSON 键名必须使用字段名本身，不带括号）"
    ]
    for f in required_fields:
        syns = synonyms.get(f, [])
        if syns:
            lines.append(f"- {f}（{'/'.join(syns)}）")
        else:
            lines.append(f"- {f}")
    return "\n".join(lines)


def _collect_priority_terms(required_fields: list[str], synonyms: dict) -> list[str]:
    """收集当前检查项的字段名和同义词，用于截断前的文档相关性排序。"""
    terms = []
    seen = set()
    for field in required_fields:
        for term in [field, *(synonyms.get(field, []) or [])]:
            term = str(term).strip()
            if len(term) < 2:
                continue
            key = term.lower()
            if key not in seen:
                seen.add(key)
                terms.append(term)
    return terms


def _score_doc_for_fields(doc: dict, terms: list[str]) -> tuple[int, float]:
    """根据字段相关词给文档打分，短且命中多的文档优先，避免被长文档吞掉窗口。"""
    file_name = str(doc.get("file_name", ""))
    content = str(doc.get("content", ""))
    file_name_lower = file_name.lower()
    content_lower = content.lower()

    score = 0
    for term in terms:
        t = term.lower()
        if t in file_name_lower:
            score += 20
        if t in content_lower:
            score += 3

    density = score / max(len(content) / 1000, 1)
    return score, density


def _excerpt_around_terms(content: str, terms: list[str], limit: int) -> str:
    """超长文档截取包含字段相关词的片段，而不是机械取开头。"""
    if len(content) <= limit:
        return content

    content_lower = content.lower()
    positions = [
        content_lower.find(term.lower())
        for term in terms
        if len(term) >= 2 and content_lower.find(term.lower()) >= 0
    ]
    if not positions:
        return content[:limit] + "\n...（后文已截断）"

    pos = min(positions)
    start = max(0, pos - limit // 4)
    if start + limit > len(content):
        start = max(0, len(content) - limit)
    prefix = "...（前文已截断）\n" if start > 0 else ""
    suffix = "\n...（后文已截断）" if start + limit < len(content) else ""
    return prefix + content[start : start + limit] + suffix


def _build_evidence_text(docs: list[dict], required_fields: list[str], synonyms: dict) -> str:
    text_limit = setting("MAX_TEXT_LENGTH", MAX_TEXT_LENGTH)
    """在全局截断前优先保留与当前 required_fields 最相关的文档内容。"""
    terms = _collect_priority_terms(required_fields, synonyms)
    scored_docs = []
    for idx, doc in enumerate(docs):
        score, density = _score_doc_for_fields(doc, terms)
        scored_docs.append((idx, doc, score, density))

    scored_docs.sort(key=lambda item: (-item[1].get("retrieval_score", 0), -item[3], -item[2], item[0]))

    file_catalog = "\n".join(
        f"- {d.get('file_name', '')}" for d in docs if d.get("file_name")
    )[:max(0, text_limit // 4)]
    chunks = [f"【文件清单】\n{file_catalog}"] if file_catalog else []
    used = sum(len(c) for c in chunks)

    for _, doc, _score, _density in scored_docs:
        file_name = doc.get("file_name", "")
        content, _findings = scrub_secret(str(doc.get("content", "")))
        if not content.strip():
            continue

        remaining = text_limit - used - 32
        if remaining <= 500:
            break

        per_doc_limit = min(len(content), 5000, max(1200, remaining))
        excerpt = _excerpt_around_terms(content, terms, per_doc_limit)
        chunk = f"--- {file_name} ---\n{excerpt}"
        chunks.append(chunk)
        used += len(chunk) + 2

    return "\n\n".join(chunks)


@settings_scope()
def extract_fields(check_item: dict, docs: list[dict], synonyms: dict | None = None, material_index=None, directory: str | None = None) -> dict:
    program_fields = set(check_item.get("program_verified_fields", []))
    required = list(dict.fromkeys([
        *check_item.get("required_fields", []),
        *check_item.get("critical_fields", []),
        *check_item.get("optional_fields", []),
    ]))
    required = [field for field in required if field not in program_fields]
    if not required:
        return {}
    if material_index is None:
        return _extract_fields_once({**check_item, "required_fields": required}, docs, synonyms)
    result = {field: _empty_entry() for field in required}
    seen_inputs = set()
    for level in (0, 1, 2, 3):
        missing = [field for field in required if result[field].get("found") is not True]
        if not missing:
            break
        try:
            candidates = docs if level == 3 else material_index.retrieve({**check_item, "required_fields": missing}, synonyms or {}, level=level, directory=directory, limit=setting("MAX_TEXT_LENGTH", MAX_TEXT_LENGTH))
        except (DocumentServiceError, ModelRequestError):
            raise
        except Exception:
            logger.warning("材料索引检索失败，回退原检查项目录全文。", exc_info=True)
            continue
        signature = tuple((doc.get("path"), doc.get("block_id"), doc.get("content")) for doc in candidates)
        if not candidates or signature in seen_inputs:
            continue
        seen_inputs.add(signature)
        extracted = _extract_fields_once({**check_item, "required_fields": missing}, candidates, synonyms)
        for field, entry in extracted.items():
            if field not in result or result[field].get("found") is not True:
                result[field] = entry
    return result


def _extract_fields_once(check_item: dict, docs: list[dict], synonyms: dict | None = None) -> dict:
    """
    将检查项的全部材料文本发送给 AI，按证据驱动原则提取指定字段信息。

    Args:
        check_item: rules.json 中该检查项的配置（含 name、required_fields）
        docs: 该检查项目录下全部文档的解析结果列表
        synonyms: global_synonyms（字段→同义词列表），用于动态生成字段提示；为 None 时按无同义词处理

    Returns:
        {
            "字段名": {
                "found": bool,
                "value": str|None,
                "source": str|None,
                "evidence": str|None,
                "confidence": str|None,
                "time": dict
            },
            ...
        }
    """
    required_fields = check_item.get("required_fields", [])

    # docs 为空：直接降级，不调 AI（让 prescreen 判全 missing）
    if not any(str(doc.get("content") or "").strip() for doc in docs):
        return {f: _empty_entry() for f in required_fields}

    # 拼接文档前先按当前检查项字段相关性排序，避免关键材料被长文档截断挤出上下文。
    joined = _build_evidence_text(docs, required_fields, synonyms or {})
    text, _was_truncated = truncate_text(joined, setting("MAX_TEXT_LENGTH", MAX_TEXT_LENGTH))

    field_prompt = build_field_prompt(required_fields, synonyms or {})
    if "OS" in check_item.get("domains", []):
        field_prompt += "\n【OS专项证据及适用性要求】\n" + "\n".join(check_item.get("semantic_criteria", []))
        field_prompt += "\n有明确证据说明普通项不涉及时，保留其来源和证据，value填写不适用；不能将未填写或缺失猜测为不适用。密码字段不得提取。\n"
    user_msg = COMMON_PROMPT + field_prompt + "\n\n【材料内容】\n" + text

    def validate(parsed):
        if not set(required_fields) <= parsed.keys():
            raise ValueError
        for entry in parsed.values():
            if not isinstance(entry, dict) or type(entry.get("found")) is not bool:
                raise ValueError
            if entry.get("confidence") not in (None, "", "low", "medium", "high"):
                raise ValueError
            if entry["found"]:
                if any(not isinstance(entry.get(k), str) or not entry[k].strip()
                       for k in ("value", "source", "evidence")):
                    raise ValueError
                evidence = _norm_body(entry["evidence"])
                source = entry["source"]
                if (not evidence or evidence not in _norm_body(text)
                        or not any(source in {doc.get("path"), doc.get("file_name"),
                                               str(doc.get("path") or "").split("/")[-1]}
                                   and evidence in _norm_body(doc.get("content")) for doc in docs)):
                    raise ValueError
            elif entry.get("value") not in (None, ""):
                raise ValueError
        return _normalize_extracted(parsed, required_fields, docs)

    return validated_request(create_chat_completion, "extract", [
                    {
                        "role": "system",
                        "content": "你是交维材料 AI 审核引擎的信息提取模块。严格按用户指令的 JSON 结构返回，只返回 JSON 对象，不要任何解释。",
                    },
                    {"role": "user", "content": user_msg},
                ], validate, AI_MAX_RETRIES)


def _empty_entry() -> dict:
    """未发现字段的空条目（统一契约 5 字段）。"""
    return {
        "found": False,
        "value": None,
        "source": None,
        "evidence": None,
        "confidence": None,
        "time": empty_time_entry(),
    }


# found 标志键候选（按优先级，兼容 AI 中英文键名）
_FOUND_KEYS = ("found", "发现", "是否发现", "是否存在", "is_found", "exists")
# value 键候选（按优先级，兼容 AI 中英文键名）
_VALUE_KEYS = ("value", "原始值", "值", "内容", "result")
# source 键候选
_SOURCE_KEYS = ("source", "来源", "来源文件", "文件", "file")
# evidence 键候选
_EVIDENCE_KEYS = ("evidence", "证据", "原始证据", "证据片段", "原文")
# confidence 键候选
_CONFIDENCE_KEYS = ("confidence", "置信度", "可信度", "confidence_level")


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


def _pick(raw: dict, keys: tuple):
    """从 raw 中按候选键优先级取第一个存在的值（不存在返回 None）。"""
    for k in keys:
        if k in raw:
            return raw[k]
    return None


def _normalize_entry(raw) -> dict:
    """将单个字段的 AI 返回值归一为统一契约：
    {"found": bool, "value": str|None, "source": str|None, "evidence": str|None, "confidence": str|None}

    兼容 AI 多种返回形态：
    - dict 含 found 标志键：取 found（稳健解析）/ value / source / evidence / confidence
    - dict 无 found 标志但有 value 键：用 value 推断 found
    - dict 既无 found 也无 value（自由嵌套）：取任意非空子值兜底
    - 非 dict 值：转 str 并据此推断 found
    - None / 空串：全空条目
    兼容旧版仅 {found, value} 结构（source/evidence/confidence 缺省 None）。
    """
    if isinstance(raw, dict):
        source = _normalize_value(_pick(raw, _SOURCE_KEYS))
        evidence = _normalize_value(_pick(raw, _EVIDENCE_KEYS))
        confidence_raw = _pick(raw, _CONFIDENCE_KEYS)
        confidence = _normalize_value(confidence_raw) if confidence_raw is not None else None

        found_key = next((k for k in _FOUND_KEYS if k in raw), None)
        value_key = next((k for k in _VALUE_KEYS if k in raw), None)
        if found_key is not None:
            entry = {
                "found": _to_bool(raw[found_key]),
                "value": _normalize_value(raw[value_key]) if value_key else None,
                "source": source,
                "evidence": evidence,
                "confidence": confidence,
                "time": empty_time_entry(),
            }
            return _scrub_entry(entry)
        if value_key is not None:
            val = _normalize_value(raw[value_key])
            return _scrub_entry({
                "found": val is not None,
                "value": val,
                "source": source,
                "evidence": evidence,
                "confidence": confidence,
                "time": empty_time_entry(),
            })
        # dict 既无 found 也无 value：自由嵌套，取任意非空子值兜底
        for v in raw.values():
            if v is not None and str(v).strip() != "":
                return _scrub_entry({
                    "found": True,
                    "value": str(v),
                    "source": source,
                    "evidence": evidence,
                    "confidence": confidence,
                    "time": empty_time_entry(),
                })
        return _empty_entry()
    if raw is None:
        return _empty_entry()
    val = _normalize_value(raw)
    if val is None:
        return _empty_entry()
    return _scrub_entry({
        "found": True,
        "value": val,
        "source": None,
        "evidence": None,
        "confidence": None,
        "time": empty_time_entry(),
    })


def _scrub_entry(entry: dict) -> dict:
    for key in ("value", "source", "evidence"):
        if entry.get(key):
            entry[key], _findings = scrub_secret(str(entry[key]))
    return entry


def _normalize_extracted(parsed: dict, required_fields: list[str], docs: list[dict] | None = None) -> dict:
    """
    将 AI 返回的不稳定 JSON 结构规范化为统一契约：
        {"字段名": {"found": bool, "value": str|None, "source": ..., "evidence": ..., "confidence": ...}, ...}

    - 每个 required_field 都生成条目（缺失 → 空条目 found=False）。
    - AI 额外发现的字段（不在 required 里）也以同结构保留，供 prescreen 的 extra_fields。
    - AI 未返回 time 时，按字段 source/evidence 匹配解析文档，优先挂正文时间 content_time，再兜底文件时间 file_time。
    """
    result = {}
    for f in required_fields:
        result[f] = _normalize_entry(parsed.get(f))
    for k, v in parsed.items():
        if k not in result:
            result[k] = _normalize_entry(v)
    _attach_doc_times(result, docs or [])
    for entry in result.values():
        evidence = _norm_body(entry.get("evidence"))
        if entry.get("found") is not True or not evidence:
            continue
        matches = [doc for doc in docs or [] if (doc.get("path") or doc.get("block_id"))
                   and evidence in _norm_body(doc.get("content"))]
        scores = [_source_match_score(str(entry.get("source") or ""), doc) for doc in matches]
        best_score = max(scores, default=0)
        if best_score:
            matches = [doc for doc, score in zip(matches, scores) if score == best_score]
        # A PDF line or table row can repeat evidence already present in its parent page block.
        detailed_pages = {(doc.get("path"), doc["source_location"].get("page")) for doc in matches
                          if doc.get("source_type") in {"pdf_line", "table_row"} and doc.get("source_location", {}).get("page")}
        matches = [doc for doc in matches if doc.get("source_type") != "pdf_page"
                   or (doc.get("path"), doc["source_location"]["page"]) not in detailed_pages]
        if len(matches) == 1:
            doc = matches[0]
            entry["source"] = doc.get("path") or doc.get("file_name")
            if doc.get("block_id"):
                entry["source_block_id"] = doc["block_id"]
                entry["source_location"] = doc.get("source_location") or {}
    return result


def _attach_doc_times(fields: dict, docs: list[dict]) -> None:
    for entry in fields.values():
        if not isinstance(entry, dict):
            continue

        current_time = normalize_time_entry(entry.get("time"))
        if current_time.get("value") or entry.get("found") is not True:
            entry["time"] = current_time
            continue

        doc = _match_time_doc(entry, docs)
        entry["time"] = _doc_time_entry(doc) if doc else empty_time_entry()


def _match_time_doc(entry: dict, docs: list[dict]) -> dict | None:
    candidates = [doc for doc in docs if _doc_time_entry(doc).get("value")]
    if not candidates:
        return None

    source = _meaningful_text(entry.get("source"))
    evidence = _meaningful_text(entry.get("evidence"))
    value = _meaningful_text(entry.get("value"))

    best_doc = None
    best_score = 0
    for doc in candidates:
        score = 0
        if source:
            score += _source_match_score(source, doc)
        if evidence and _text_contains(doc.get("content"), evidence):
            score += 80
        if value and len(value) >= 4 and _text_contains(doc.get("content"), value):
            score += 20

        if score > best_score:
            best_score = score
            best_doc = doc

    if best_doc is not None:
        return best_doc

    if len(candidates) == 1:
        return candidates[0]
    return None


def _doc_time_entry(doc: dict | None) -> dict:
    if not isinstance(doc, dict):
        return empty_time_entry()
    content_time = normalize_time_entry(doc.get("content_time"))
    if content_time.get("value"):
        return content_time
    return normalize_time_entry(doc.get("file_time"))


def _source_match_score(source: str, doc: dict) -> int:
    source_norm = _norm_source(source)
    file_norm = _norm_source(doc.get("file_name"))
    path_norm = _norm_source(doc.get("path"))
    if not source_norm:
        return 0
    if source_norm in {file_norm, path_norm}:
        return 120
    if file_norm and (file_norm in source_norm or source_norm in file_norm):
        return 100
    if path_norm and (path_norm in source_norm or source_norm in path_norm):
        return 90
    return 0


def _meaningful_text(value) -> str | None:
    text = _normalize_value(value)
    if text is None:
        return None
    if text in {"-", "无", "未知", "未提供", "未发现"}:
        return None
    return text


def _text_contains(haystack, needle: str) -> bool:
    haystack_norm = _norm_body(haystack)
    needle_norm = _norm_body(needle)
    if not haystack_norm or not needle_norm:
        return False
    if needle_norm in haystack_norm:
        return True
    if len(needle_norm) > 60 and needle_norm[:60] in haystack_norm:
        return True
    return False


def _norm_source(value) -> str:
    return re.sub(r"[\s/\\]+", "/", str(value or "").strip().lower())


def _norm_body(value) -> str:
    return re.sub(r"\s+", "", str(value or ""))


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
