"""Controlled query intents and answers whose factual values stay server-owned."""
from __future__ import annotations

import ipaddress
import re
import uuid

from sqlalchemy import func, or_, select
from sqlalchemy.orm import load_only

from db.models import AssetDocumentBlock, AssetDocumentTerm, AssetFact, AssetIndex, ReviewRun, System
from services.asset_common import decode, encode, fail, field, normalize, scrub, secret_key
from services.asset_index import DOCUMENTS_READABLE, document_snapshot_status, index_states, terms, visible_indexes
from services.asset_search import associated_facts, progress_result, search_assets, select_scope
from services import asset_qa_ai

INTENTS = {"middleware", "hosts", "programs", "details", "progress", "host_details", "users", "owners", "databases", "disks", "interfaces", "belonging"}
DETAILS = {"启动命令": ("启动", "start", "拉起"), "停止命令": ("停止", "stop", "关闭"), "日志路径": ("日志", "log"), "安装路径": ("安装", "部署路径"), "配置路径": ("配置路径", "配置文件")}


def understand(question, context, deadline, cancelled, budget):
    text = question.casefold()
    if re.search(r"密码|口令|密钥|令牌|password|passwd|secret|credential|private.?key|(?:查询|获取|查看|给我).*\btoken\b", text, re.I):
        return {"intent": "restricted"}
    addresses = []
    for token in re.findall(r"[0-9a-fA-F:.]{3,}", question):
        try:
            addresses.append(str(ipaddress.ip_address(token.strip("."))))
        except ValueError:
            pass
    address = addresses[0] if len(set(addresses)) == 1 else None
    if len(set(addresses)) > 1:
        fail("MULTIPLE_IPS_UNSUPPORTED", "一次问题请指定一个 IP；查询整个系统时可以使用系统名称。")
    intent = None
    if any(word in text for word in ("进度", "交维情况", "审核情况", "通过了吗", "纳管情况")):
        intent = "progress"
    elif any(word in text for word in ("启动", "停止", "日志", "安装路径", "配置路径")):
        intent = "details"
    elif "中间件" in text:
        intent = "middleware"
    elif "程序" in text or "软件" in text:
        intent = "programs"
    elif any(word in text for word in ("用户", "账号", "帐号", "账户")):
        intent = "users"
    elif any(word in text for word in ("主管", "负责人", "联系人")):
        intent = "owners"
    elif "数据库" in text:
        intent = "databases"
    elif any(word in text for word in ("磁盘", "存储", "挂载", "文件系统")):
        intent = "disks"
    elif "接口" in text:
        intent = "interfaces"
    elif any(word in text for word in ("属于", "归属")):
        intent = "belonging"
    elif any(word in text for word in ("cpu", "内存", "负责人", "主管", "配置", "信息")):
        intent = "host_details"
    elif "主机" in text or "服务器" in text:
        intent = "hosts"
    if intent:
        return {"intent": intent, "ip": address, "text": question}
    parsed = asset_qa_ai.request_json("把问题转换为只读资产查询。返回 intent（middleware/hosts/programs/details/progress/host_details）、ip（可空）、program（可空）。不生成SQL或回答。", {"question": question, "context": {"ip": context.get("ip"), "program": context.get("program")}}, deadline, cancelled, budget)
    if parsed.get("intent") not in INTENTS:
        fail("UNSUPPORTED_ASSET_QUESTION", "请明确需要查询的系统、IP、中间件、主机或交维进度。")
    if parsed.get("ip"):
        parsed["ip"] = str(ipaddress.ip_address(parsed["ip"]))
        if parsed["ip"] not in addresses and parsed["ip"] != context.get("ip"):
            fail("ASSET_INTENT_UNGROUNDED", "无法从问题确认该 IP，请明确输入目标地址。")
    parsed["text"] = question
    return parsed


def resolve_system(db, text, scope):
    if scope.get("system_id"):
        return [db.get(System, scope["system_id"])]
    matches = []
    for system in db.scalars(select(System).options(load_only(System.id, System.system_alias, System.system_name)).order_by(System.id).limit(2000)):
        if any(name and normalize(name) in normalize(text) for name in (system.system_alias, system.system_name)):
            matches.append(system)
    return matches


def base_result(scope):
    return {"answer": "", "answer_status": "available", "tables": [], "sources": [], "missing_fields": [], "ambiguities": [], "conflicts": [], "warnings": [], "scope": scope, "index_state": []}


def source_entries(rows):
    return [{"id": str(uuid.uuid4()), "fact_id": row["id"], "system_id": row["system_id"], "system_name": row["system_name"], "values": row["values"], **row["source"]} for row in rows]


def candidates(rows):
    return [{"id": "fact-" + row["id"], "fact_id": row["id"], "system_id": row["system_id"], "review_domain": row["review_domain"], "review_run_id": row["review_run_id"], "name": row["name"], "system_name": row["system_name"], "index_id": row["index_id"]} for row in rows]


def rows_table(rows, fields):
    result = []
    for row in rows:
        values = {"system_name": row["system_name"], "review_domain": row["review_domain"], "name": row["name"], "fact_id": row["id"]}
        for name in fields:
            values[name] = field(row["values"], name)
        result.append(values)
    return {"id": "assets", "columns": [{"key": "system_name", "label": "系统"}, {"key": "review_domain", "label": "材料域"}, {"key": "name", "label": "名称"}] + [{"key": name, "label": name} for name in fields], "rows": result, "total": len(result)}


def detect_conflicts(rows, fields):
    seen, conflicts = {}, []
    for row in rows:
        binding = field(row["values"], "服务器", "业务网IPV4", "业务IP", "主机名")
        identity = (row["system_id"], normalize(row["name"]), normalize(binding))
        for name in fields:
            value = field(row["values"], name)
            if value in (None, ""):
                continue
            key = (*identity, name)
            previous = seen.setdefault(key, [])
            if any(item["value"] != value and item["review_domain"] != row["review_domain"] for item in previous):
                conflicts.append({"field": name, "name": row["name"], "records": previous + [{"review_domain": row["review_domain"], "value": value, "fact_id": row["id"]}]})
            previous.append({"review_domain": row["review_domain"], "value": value, "fact_id": row["id"]})
    return conflicts


def document_candidates(db, row, requested):
    words = terms(row["name"])
    blocks = list(db.scalars(select(AssetDocumentBlock).where(AssetDocumentBlock.index_id == row["index_id"], AssetDocumentBlock.id.in_(select(AssetDocumentTerm.block_id).where(AssetDocumentTerm.value.in_(words)))).order_by(AssetDocumentBlock.id).limit(80)))
    selected = []
    for block in blocks:
        text = block.content.casefold()
        if any(word in text for name in requested for word in DETAILS.get(name, ())):
            selected.append(block)
    return selected[:12]


def document_evidence(db, row, requested):
    index = db.get(AssetIndex, row["index_id"])
    if index is None:
        return "expired", []
    state = document_snapshot_status(index)
    coverage = decode(index.coverage_json, {}).get("documents", {})
    source_ids = set(coverage.get("source_run_ids", []))
    if source_ids and source_ids - set(db.scalars(select(ReviewRun.id).where(ReviewRun.id.in_(source_ids)))):
        state = "partial"
    blocks = document_candidates(db, row, requested) if state in DOCUMENTS_READABLE else []
    evidence, characters = [], 0
    for block in blocks:
        remaining = 24000 - characters
        if remaining <= 0:
            break
        text = block.content[:remaining]
        evidence.append({"id": str(block.id), "text": text, "file": block.file_path, "location": decode(block.location_json, {}), "source_run_id": block.source_run_id})
        characters += len(text)
    return state, evidence


def supplement_documents(session_factory, row, requested, result, deadline, cancelled, budget, *, snapshot=None):
    if snapshot is None:
        with session_factory() as db:
            if db.get_bind().dialect.name == "postgresql":
                db.connection(execution_options={"isolation_level": "REPEATABLE READ"})
            snapshot = document_evidence(db, row, requested)
    state, evidence = snapshot
    if cancelled():
        return
    if state == "expired":
        result["warnings"].append({"code": "SOURCE_EXPIRED"})
        return
    if state not in DOCUMENTS_READABLE:
        result["warnings"].append({"code": "DOCUMENT_INDEX_NOT_READY", "message": "文档索引尚未就绪，暂不能补查。"})
        return
    if not evidence:
        result["answer"] += "\n\n手册中未检索到明确记录。"
        if state == "partial":
            result["warnings"].append({"code": "DOCUMENT_COVERAGE_INCOMPLETE"})
        return
    try:
        parsed = asset_qa_ai.request_json("仅从给定证据中提取所请求字段。返回 entries 数组，每项 field、value、block_id、quote。value和quote必须是对应原文连续片段，不改写命令，不补默认值；没有则不返回。", {"requested": requested, "program": row["name"], "evidence": evidence}, deadline, cancelled, budget)
        lookup = {item["id"]: item for item in evidence}
        for entry in parsed.get("entries", [])[:12]:
            source = lookup.get(str(entry.get("block_id")))
            name, value, quote = entry.get("field"), entry.get("value"), entry.get("quote")
            if not source or name not in requested or not isinstance(value, str) or not value or not isinstance(quote, str) or value not in quote or quote not in source["text"]:
                continue
            addresses = str(field(row["values"], "服务器") or "")
            applicable = bool(addresses and "\n" not in quote and re.search(r"(?<![\w.:])" + re.escape(addresses) + r"(?![\w.:])", quote, re.I) and normalize(row["name"]) in normalize(quote))
            identifier = str(uuid.uuid4())
            result.setdefault("supplements", []).append({"field": name, "value": value, "source_id": identifier, "applicability": "host" if applicable else "system_unconfirmed"})
            result["sources"].append({"id": identifier, "block_id": source["id"], "system_id": row["system_id"], "review_run_id": row["review_run_id"], "index_id": row["index_id"], "review_domain": row["review_domain"], "source_run_id": source["source_run_id"], "source_file": source["file"], "location": source["location"], "quote": quote})
            result["answer"] += f"\n\n手册补充：{name}为 {value}。" + ("" if applicable else "这是系统级说明，材料未明确其是否适用于该主机。")
    except Exception:
        result["warnings"].append({"code": "DOCUMENT_AI_UNAVAILABLE", "message": "手册补查暂不可用，已保留台账结果。"})
    if state == "partial":
        result["warnings"].append({"code": "DOCUMENT_COVERAGE_INCOMPLETE"})


def execute_query(session_factory, request, context, deadline, cancelled):
    scope = dict(request.get("scope") or {})
    text = request.get("question", "")
    explicit_domain = re.search(r"(?<![A-Za-z])(S-OS|B|M|S)\s*域", text, re.I)
    if explicit_domain:
        scope["review_domain"] = explicit_domain.group(1).upper()
    budget = request.get("_budget", [0])
    intent = request.get("_intent") or understand(text, context, deadline, cancelled, budget)
    result = base_result(scope)
    if re.search(r"历史|上一轮|上次登记|上一次|第\s*\d+\s*轮", text) and not scope.get("run_ids"):
        result["answer"] = "请指定需要查询的历史轮次，避免把旧登记与当前配置混用。"
        return result, {}, "needs_clarification"
    if intent["intent"] == "restricted":
        result["answer"] = "本功能不提供密码、密钥或其他凭据查询。"
        return result, context, "succeeded"
    address = intent.get("ip") or context.get("ip")
    if intent.get("ip") and intent["ip"] != context.get("ip"):
        context = {}
    with session_factory() as db:
        if db.get_bind().dialect.name == "postgresql":
            db.connection(execution_options={"isolation_level": "REPEATABLE READ"})
        systems = resolve_system(db, text, scope)
        if context.get("system_id") and not intent.get("global_search") and not request.get("scope", {}).get("system_id") and not systems and re.search(r"[\w\u4e00-\u9fff-]{2,}系统", text) and not any(word in text for word in ("该系统", "这个系统", "此系统", "当前系统", "上个系统", "属于什么系统", "属于哪个系统")):
            result["answer"] = "未匹配到问题中明确提及的系统，请确认系统名称或指定系统。"
            return result, {}, "needs_clarification"
        if len(systems) == 1:
            scope["system_id"] = systems[0].id
            if context.get("system_id") and context["system_id"] != systems[0].id:
                address = intent.get("ip")
                context = {}
        elif len(systems) > 1:
            result["ambiguities"] = [{"id": f"system-{system.id}", "system_id": system.id, "name": system.system_alias or system.system_name} for system in systems]
            result["answer"] = "匹配到多个系统，请确认需要查询哪一个。"
            return result, {}, "needs_clarification"
        if scope.get("system_id") is None and context.get("system_id") and not intent.get("ip"):
            scope["system_id"] = context["system_id"]
        result["scope"] = scope
        indexes = select_scope(db, scope)
        result["index_state"] = index_states(db, scope.get("system_id"), scope.get("review_domain"), scope.get("run_ids"))
        current_runs = sorted(index.run_id for index in indexes)
        if context.get("run_ids") and context["run_ids"] != current_runs:
            result["warnings"].append({"code": "MATERIAL_UPDATED", "message": "材料轮次已更新，本次按新的有效台账重新查询。"})
            context.pop("program", None)
        if intent["intent"] == "progress":
            if not scope.get("system_id") and address:
                related, warnings = associated_facts(db, address, scope, "host")
                result["warnings"].extend(warnings)
                related_systems = {row["system_id"] for row in related}
                if len(related_systems) == 1:
                    scope["system_id"] = next(iter(related_systems))
                elif len(related_systems) > 1:
                    result["ambiguities"] = [{"id": f"system-{row['system_id']}", "system_id": row["system_id"], "name": row["system_name"]} for row in {row["system_id"]: row for row in related}.values()]
            if not scope.get("system_id"):
                result["answer"] = "请说明需要查询哪个系统的交维进度。"
                return result, context, "needs_clarification"
            result.update(progress_result(db, scope["system_id"], scope))
            for source in result["sources"]:
                source["id"] = uuid.uuid4().hex
            return result, {"system_id": scope["system_id"]}, "succeeded"
        kind = {"middleware": "middleware", "programs": "middleware", "details": "middleware", "hosts": "host", "users": "user", "databases": "database", "disks": "disk", "interfaces": "interface", "belonging": "host"}.get(intent["intent"])
        if intent["intent"] == "owners":
            related, warnings = associated_facts(db, address, scope) if address else ([], [])
            system_ids = {row["system_id"] for row in related} or ({scope["system_id"]} if scope.get("system_id") else set())
            if not system_ids and not address and not intent.get("person"):
                result["answer"] = "请说明要查询哪个系统或 IP 的负责人。"
                return result, context, "needs_clarification"
            rows = []
            for system_id in sorted(system_ids):
                found = search_assets(db, scope={**scope, "system_id": system_id}, kind="owner", person=intent.get("person"), limit=200)
                rows.extend(found["items"])
                result["warnings"].extend(found.get("warnings", []))
            if not system_ids and intent.get("person") and not address:
                found = search_assets(db, scope=scope, kind="owner", person=intent["person"], limit=1000)
                rows = found["items"]
                result["warnings"].extend(found.get("warnings", []))
            result["warnings"].extend(warnings)
            if rows:
                result["warnings"].append({"code": "SYSTEM_LEVEL_OWNERS", "message": "以下是系统级运维负责人；材料未明确其是该主机专属主管。"})
        elif address:
            rows, warnings = associated_facts(db, address, scope, kind)
            result["warnings"].extend(warnings)
        elif scope.get("system_id") or (intent.get("global_search") and intent.get("program") and kind == "middleware"):
            found = search_assets(db, scope=scope, kind=kind, program=intent.get("program") if kind == "middleware" else None, limit=1000)
            rows = found["items"]
            if found["total"] > len(rows):
                result["warnings"].append({"code": "RESULT_LIMIT", "message": "结果超过单次问答上限，请限定主机或域，或使用资产检索分页。"})
        else:
            result["answer"] = "请提供 IP 或系统名称，以便确定查询范围。"
            return result, context, "needs_clarification"
        if request.get("fact_id") and intent["intent"] == "details":
            rows = [row for row in rows if row["id"] == str(request["fact_id"])]
        if intent["intent"] in {"middleware", "programs"} and intent.get("program"):
            rows = [row for row in rows if normalize(intent["program"]) in normalize(row["name"])]
        if intent["intent"] == "details":
            named = [row for row in rows if normalize(row["name"]) in normalize(text)]
            program = intent.get("program") or context.get("program")
            explicit_tokens = re.findall(r"[A-Za-z][A-Za-z0-9_.-]*", text)
            explicit_tokens = [token for token in explicit_tokens if token.casefold() not in {"ip", "start", "stop", "log", "logs", "cpu", "b", "m", "s", "os"} and not any(normalize(token) in normalize(system.system_alias or system.system_name) for system in systems)]
            if named:
                rows = named
            elif explicit_tokens:
                rows = [row for row in rows if any(normalize(token) in normalize(row["name"]) for token in explicit_tokens)]
            elif program:
                rows = [row for row in rows if normalize(row["name"]) == normalize(program)]
            if len(rows) > 1:
                result["answer"] = "存在多个匹配的程序登记，请确认系统、域或具体实例。"
                result["ambiguities"] = candidates(rows)
                return result, {"ip": address, **({"system_id": scope["system_id"]} if scope.get("system_id") else {})}, "needs_clarification"
        if not rows:
            result["answer"] = "当前可用台账中未检索到明确记录。"
            if not indexes or any(item["assets_status"] != "ready" for item in result["index_state"]):
                result["warnings"].append({"code": "ASSET_COVERAGE_INCOMPLETE", "message": "部分台账未就绪、缺失或解析失败，不能确认材料中没有此信息。"})
            return result, {"ip": address, **({"system_id": scope["system_id"]} if scope.get("system_id") else {}), "run_ids": current_runs}, "succeeded"
        if intent["intent"] == "host_details":
            host_rows = [row for row in rows if row["kind"] in {"host", "database"}]
            rows = host_rows
            if not request.get("_intent") and any(word in text for word in ("主管", "负责人", "联系人")):
                owners = []
                for system_id in sorted({item["system_id"] for item in rows}):
                    owners.extend(search_assets(db, scope={**scope, "system_id": system_id}, kind="owner", limit=200)["items"])
                if owners:
                    result["tables"].append(rows_table(owners, sorted({key for owner in owners for key in owner["values"]})))
                    result["sources"].extend(source_entries(owners))
                    result["warnings"].append({"code": "SYSTEM_LEVEL_OWNERS", "message": "另附资产表系统级运维层级负责人，不等同于已明确绑定该主机的主管。"})
        if len(rows) > 1000:
            result["warnings"].append({"code": "RESULT_LIMIT", "message": "结果超过单次问答上限，请缩小系统或域范围，或使用资产检索分页。"})
        rows = rows[:1000]
        result["sources"].extend(source_entries(rows))
        if any(entry.get("assets_status") != "ready" for entry in result["index_state"]):
            result["warnings"].append({"code": "ASSET_COVERAGE_INCOMPLETE", "message": "返回可用台账登记；其他材料可能缺失、未就绪或解析失败。"})
        result["ambiguities"] = candidates(rows) if len({row["system_id"] for row in rows}) > 1 else []
        fields = ["端口"]
        if intent["intent"] == "details":
            fields = [name for name, words in DETAILS.items() if any(word in text.casefold() for word in words)] or ["启动命令", "日志路径"]
        elif intent["intent"] in {"hosts", "host_details", "users", "owners", "databases", "disks", "interfaces", "belonging"}:
            fields = sorted({key for row in rows for key in row["values"]})[:80]
        elif intent["intent"] == "programs":
            fields = ["版本", "端口", "服务器", "启动命令", "停止命令", "日志路径"]
        primary_table = rows_table(rows, fields)
        for position, table in enumerate(result["tables"]):
            table["id"] = f"owners-{position}"
        result["tables"].insert(0, primary_table)
        result["conflicts"] = detect_conflicts(rows, fields)
        result["answer"] = f"资产表中检索到 {len(rows)} 条相关登记，按系统和材料域列出。"
        if intent.get("global_search") and (intent.get("person") or intent.get("program")):
            names = "、".join(sorted({row["system_name"] for row in rows}))
            result["answer"] = f"台账中与{intent.get('person') or intent.get('program')}匹配的系统有：{names}。共 {len(rows)} 条登记，详见下表。"
        if intent["intent"] == "belonging":
            result["answer"] = "该 IP 在以下系统的主机台账中有登记：" + "、".join(sorted({row["system_name"] for row in rows})) + "。"
        if result["conflicts"]:
            result["answer"] += "不同域存在登记差异，请分别查看。"
        result["scope"]["source_runs"] = [{"index_id": index.id, "review_run_id": index.run_id, "system_id": index.system_id, "review_domain": index.review_domain} for index in indexes]
        new_context = {"ip": address, "run_ids": current_runs}
        if len({row["system_id"] for row in rows}) == 1:
            new_context["system_id"] = rows[0]["system_id"]
        if intent["intent"] == "details" and len(rows) == 1:
            row = rows[0]
            new_context["program"] = row["name"]
            missing = [name for name in fields if field(row["values"], name) in (None, "")]
            result["missing_fields"] = [{"field": name, "reason": "资产表未提供"} for name in missing]
            result["answer"] = "\n".join(f"{name}：{field(row['values'], name) or '资产表未提供'}" for name in fields)
        else:
            missing = []
        snapshot = document_evidence(db, row, missing) if missing else None
    if cancelled():
        return result, new_context, "succeeded"
    if missing:
        supplement_documents(session_factory, row, missing, result, deadline, cancelled, budget, snapshot=snapshot)
    return result, new_context, "succeeded"


def answer_question(session_factory, request, context, deadline, cancelled):
    from services.asset_query_agent import answer_with_tools
    return answer_with_tools(session_factory, request, context, deadline, cancelled)
