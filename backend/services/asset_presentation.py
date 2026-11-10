"""Model-selected prose and tables with server-resolved evidence values."""
from __future__ import annotations

import re
import logging

from services.asset_answer import rows_table
from services.asset_common import secret_key

KIND_LABELS = {"host": "主机", "middleware": "中间件", "database": "数据库及特殊服务器", "disk": "文件系统", "interface": "接口", "container": "容器资产", "certificate": "证书", "asset": "其他资产", "owner": "运维负责人", "user": "账号", "system": "系统信息"}
PRESENTATION_INSTRUCTION = (
    'finish优先返回presentation={"paragraphs":[{"text":"根据材料直接解释用户的问题，使用自然中文，不机械报登记条数。",'
    '"citations":[{"result_id":"s1","fact_id":"记录id","fields":["实际字段名"]}]}],'
    '"tables":[{"result_id":"s1","fields":["需要的原字段名"]}]}。'
    "可以自由组织语句、分段、归纳，但每段必须引用所选结果的真实记录字段；进度/分组引用只传result_id。"
    "系统名称可使用记录system_name，原name仅是行标识不保证是产品名。数字只取程序统计，路径/命令逐字引用，不按常识补全。"
    "厂商角色名称引用实际字段，例如OS维保厂商只能称操作系统维保服务商，不称制造商。未填/截断/未知必须说明。"
    "tables可为空；说明类通常只需文字，复杂比较按需选列。系统列使用system_name（不是猜系统名称原字段）；不要把工具错误或AI失败说成数据不存在。"
    "presentation必须包含paragraphs和tables，tables可为空，按问题语义决定是否需要表格；介绍/解释优先简短中文段落，列表比较才用表格。"
    "文字直接回答问题，不用找到多少条登记代替解释，不输出host/disk/user等内部类型。"
    "只输出text自然段格式及citations，不输出template/bindings或仅highlights。只引用results已选择的结果，每段必须有有效引用，最多6段。只描述引用覆盖的系统，不讨论未返回的系统历史。"
    '进度引用示例：{"text":"系统交维结论及原因。","citations":[{"result_id":"p1"}]}；不要伪造progress的fact_id，citations不可为空。'
    "厂商关系必须核对同一行厂商字段与产品/设备字段，不把备注中的提及当作厂商。"
    "简单介绍系统请用overview读取系统信息及资产概况，不仅按kind分组。系统用途仅能来自系统信息明确描述，未提供就说明未提供，不按名称猜用途。"
    "overview的kind_counts仅表示台账登记条数，不是去重后的实际设备数量；truncated时不能称全部。"
    "命令/路径原样引用，不根据常识补默认值。tables只指定result_id和原字段，不返回自行编造的行或统计。"
)


def render_narrative(paragraph, tools, selected):
    from services.asset_common import encode, scrub
    text, citations = paragraph.get("text"), paragraph.get("citations")
    if not isinstance(text, str) or not text.strip() or len(text) > 1800 or not isinstance(citations, list) or not 1 <= len(citations) <= 20:
        raise ValueError("INVALID_NARRATIVE")
    evidence = []
    for citation in citations:
        if not isinstance(citation, dict) or citation.get("result_id") not in selected:
            raise ValueError("UNKNOWN_CITATION")
        entry = tools.results[citation["result_id"]]
        if citation.get("fact_id") is not None:
            row = next((row for row in entry["records"] if row["id"] == str(citation["fact_id"])), None)
            fields = citation.get("fields", [])
            if row is None or not isinstance(fields, list) or not 1 <= len(fields) <= 20 or any(not isinstance(field, str) or secret_key(field) or field not in set(row["values"]) | {"name", "system_name", "review_domain"} for field in fields):
                raise ValueError("INVALID_CITED_FIELDS")
            evidence.append({"system": row["system_name"], "name": row["name"], "domain": row["review_domain"], "values": {field: row.get(field) if field in {"name", "system_name", "review_domain"} else row["values"][field] for field in fields}})
        elif entry.get("progress") is not None:
            evidence.append({"systems": [{"system_name": tools.systems[item["system_id"]]["name"], "answer": item["answer"], "progress": item["progress"]} for item in entry["progress"]], "system_count": len(entry["system_ids"])})
        elif entry.get("groups") is not None or entry.get("kind_counts") is not None or not entry["records"]:
            evidence.append({"groups": entry.get("groups", []), "kind_counts": entry.get("kind_counts", []), "count": len(entry["records"]), "system_count": len(entry["system_ids"]), "systems": [tools.systems[identifier]["name"] for identifier in entry["system_ids"]]})
        else:
            raise ValueError("RECORD_CITATION_REQUIRED")
    original = encode(evidence)
    for system in tools.systems.values():
        if system["name"] in text and system["name"] not in original:
            raise ValueError("UNCITED_SYSTEM")
    if scrub(text) != text or re.search(r"<[^>]+>", text):
        raise ValueError("UNSAFE_NARRATIVE")
    for token in re.findall(r"[A-Za-z0-9][A-Za-z0-9_.:/@+\-]*", text):
        if token.casefold() not in original.casefold():
            raise ValueError("UNSUPPORTED_FACT_TOKEN")
    for command in re.findall(r"`([^`]+)`", text):
        if not any(command in str(value) for item in evidence for value in item.get("values", {}).values()):
            raise ValueError("UNSUPPORTED_COMMAND")
    return text.strip()


def resolve_binding(tools, selected, binding):
    if not isinstance(binding, dict) or set(binding) - {"result_id", "fact_id", "field", "group", "kind"}:
        raise ValueError("INVALID_BINDING")
    identifier, field = binding.get("result_id"), binding.get("field")
    if not isinstance(identifier, str) or identifier not in selected or not isinstance(field, str) or secret_key(field):
        raise ValueError("UNAVAILABLE_BINDING")
    entry = tools.results[identifier]
    if sum(key in binding for key in ("fact_id", "group", "kind")) > 1:
        raise ValueError("AMBIGUOUS_BINDING")
    if binding.get("fact_id") is not None:
        row = next((row for row in entry["records"] if row["id"] == str(binding["fact_id"])), None)
        if row is None:
            raise ValueError("UNKNOWN_FACT")
        value = row.get(field) if field in {"name", "system_name", "review_domain"} else row["values"].get(field)
    elif "group" in binding:
        group = next((group for group in entry.get("groups", []) if group["group"] == binding["group"]), None)
        value = group.get(field) if group and field in {"group", "count", "system_count"} else None
        if field == "group" and entry.get("group_by") == "kind":
            value = KIND_LABELS.get(value, value)
    elif "kind" in binding:
        category = next((category for category in entry.get("kind_counts", []) if category["kind"] == binding["kind"]), None)
        value = category.get(field) if category and field in {"count", "label"} else None
    else:
        value = len(entry["records"]) if field == "count" else len(entry["system_ids"]) if field == "system_count" else None
    if value in (None, "") or isinstance(value, (dict, list)):
        raise ValueError("EMPTY_BINDING")
    return str(value)


def apply_presentation(result, tools, selected, presentation):
    if not isinstance(presentation, dict):
        return False
    try:
        paragraphs, table_specs = presentation["paragraphs"], presentation["tables"]
        if not isinstance(paragraphs, list) or not 1 <= len(paragraphs) <= 6 or not isinstance(table_specs, list) or len(table_specs) > 8:
            raise ValueError("INVALID_PRESENTATION")
        rendered = []
        for paragraph in paragraphs:
            if not isinstance(paragraph, dict):
                raise ValueError("INVALID_PARAGRAPH")
            if "text" in paragraph:
                rendered.append(render_narrative(paragraph, tools, selected))
                continue
            template, bindings = paragraph["template"], paragraph["bindings"]
            if not isinstance(template, str) or len(template) > 800 or not isinstance(bindings, dict) or not 1 <= len(bindings) <= 12:
                raise ValueError("INVALID_PARAGRAPH")
            placeholders = re.findall(r"\{\{([a-zA-Z][a-zA-Z0-9_]{0,31})\}\}", template)
            if set(placeholders) != set(bindings):
                raise ValueError("UNBOUND_PARAGRAPH")
            literal = re.sub(r"\{\{[a-zA-Z][a-zA-Z0-9_]{0,31}\}\}", "", template)
            if re.search(r"[0-9a-zA-Z/<>{}`]|(?:密码|密钥|口令)", literal):
                raise ValueError("LITERAL_FACT_OR_MARKUP")
            values = {key: resolve_binding(tools, selected, binding) for key, binding in bindings.items()}
            rendered.append(re.sub(r"\{\{([a-zA-Z][a-zA-Z0-9_]{0,31})\}\}", lambda match: values[match[1]], template))
        tables = []
        seen = set()
        for specification in table_specs:
            if not isinstance(specification, dict):
                raise ValueError("INVALID_TABLE_SELECTION")
            identifier, fields = specification["result_id"], specification.get("fields", [])
            if not isinstance(identifier, str) or identifier not in selected or identifier in seen or not isinstance(fields, list) or len(fields) > 20:
                raise ValueError("INVALID_TABLE_SELECTION")
            seen.add(identifier)
            entry = tools.results[identifier]
            if entry.get("groups") is not None:
                table = next(table for table in result["tables"] if table["id"] == identifier)
            else:
                available = {key for row in entry["records"] for key in row["values"] if not secret_key(key)}
                aliases = {"系统名称": "system_name", "材料域": "review_domain"}
                fields = [aliases.get(field, field) if isinstance(field, str) and field not in available else field for field in fields]
                if any(not isinstance(field, str) or field not in available | {"name", "system_name", "review_domain"} or secret_key(field) for field in fields):
                    raise ValueError("UNKNOWN_TABLE_FIELD")
                table = rows_table(entry["records"], [field for field in dict.fromkeys(fields) if field not in {"name", "system_name", "review_domain"}])
                table["id"], table["title"] = identifier, "相关材料登记"
            tables.append(table)
        result["answer"], result["tables"] = "\n\n".join(rendered), tables
        result["presentation"] = {"mode": "text_and_tables" if tables else "text", "values_verified": True}
        return True
    except (ValueError, KeyError, TypeError, StopIteration) as exc:
        logging.getLogger(__name__).warning("asset_presentation_rejected reason=%s", str(exc)[:90])
        result["warnings"].append({"code": "ASSET_PRESENTATION_INVALID", "message": "回答说明的部分引用或格式无法核验，已保留原始查询结果。"})
        return False
