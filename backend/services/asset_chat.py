"""Model-planned, bounded read-only queries; facts remain source-owned."""
from __future__ import annotations

import ipaddress
import re
import time

from sqlalchemy import func, or_, select
from sqlalchemy.orm import load_only

from db.models import System

from services import asset_qa_ai
from services.asset_common import normalize

TOPICS = {
    "belonging": ("所属系统", ("属于", "归属", "哪个系统")),
    "hosts": ("主机", ("主机", "服务器")),
    "host_details": ("主机配置", ("cpu", "内存", "主机配置", "主机信息")),
    "middleware": ("中间件", ("中间件",)),
    "programs": ("程序", ("程序", "软件")),
    "users": ("用户与账号", ("用户", "账号", "帐号", "账户")),
    "owners": ("负责人", ("主管", "负责人", "联系人")),
    "databases": ("数据库", ("数据库",)),
    "disks": ("磁盘与文件系统", ("磁盘", "存储", "挂载", "文件系统")),
    "interfaces": ("接口", ("接口",)),
    "progress": ("交维进度", ("进度", "交维情况", "审核情况", "通过了吗", "纳管情况")),
    "details": ("程序详情", ("启动", "停止", "日志", "安装路径", "配置路径")),
}


def explicit_addresses(question):
    addresses = []
    for token in re.findall(r"[0-9a-fA-F:.]{3,}", question):
        try:
            addresses.append(str(ipaddress.ip_address(token.strip("."))))
        except ValueError:
            pass
    return sorted(set(addresses))


def fallback_queries(question):
    text = question.casefold()
    selected = [name for name, (label, words) in TOPICS.items() if any(word in text for word in words)]
    if "details" in selected:
        selected = [name for name in selected if name not in {"middleware", "programs", "hosts"}]
    elif "host_details" in selected or "belonging" in selected or any(name in selected for name in ("middleware", "programs", "users", "owners", "databases", "disks", "interfaces")):
        if not re.search(r"(?:系统|全部|所有|还有).*?(?:哪些|多少|列出).*?(?:主机|服务器)|有哪些主机", text):
            selected = [name for name in selected if name != "hosts"]
    if "middleware" in selected:
        selected = [name for name in selected if name != "programs"]
    return selected[:8]


def reverse_entities(question):
    person = None
    for pattern in (
        r"^(?:请问|查询|查一下|帮我查一下)?\s*([^\s，,？?]{2,20}?)\s*(?:是|负责|管理).{0,10}?(?:什么|哪些|哪个|哪几个)系统",
        r"(?:哪些|哪个|什么)系统.{0,6}?(?:由|是)\s*([^\s，,？?]{2,20}?)\s*(?:负责|管理)",
    ):
        match = re.search(pattern, question)
        if match:
            person = match.group(1)
            break
    if not re.search(r"负责人|负责|主管|管理", question):
        person = None
    global_search = bool(person or re.search(r"(?:哪些|哪个|什么|哪几个|所有|全部)系统", question))
    program = None
    if global_search:
        tokens = re.findall(r"(?<![A-Za-z0-9_.])[A-Za-z][A-Za-z0-9_.-]*", question)
        tokens = [token for token in tokens if token.casefold() not in {"ip", "cpu", "b", "m", "s", "os"}]
        if len(tokens) == 1:
            program = tokens[0]
    return {"global_search": global_search, "person": person, "program": program}


def make_plan(question, context, deadline, cancelled, budget, cached=None, skip_model=False):
    fallback = fallback_queries(question)
    reverse = reverse_entities(question)
    if reverse["person"]:
        fallback = [topic for topic in fallback if topic != "belonging"]
        if "owners" not in fallback:
            fallback.append("owners")
    if reverse["program"] and not fallback:
        fallback = ["middleware"]
    plan = {"queries": fallback, "target": "auto", "program": reverse["program"], "person": reverse["person"], "system_name": None, "global_search": reverse["global_search"]}
    warning = None
    if skip_model or not asset_qa_ai.configured():
        return plan, {"code": "ASSET_PLAN_UNAVAILABLE", "message": "AI问题理解未配置，当前按明确的台账问题查询。"}
    instruction = (
        "你是只读资产台账查询规划器，不回答事实，不生成SQL或命令。返回JSON："
        'queries（类型字符串数组，最多8项）、target（host/system/all/auto）、program（明确程序名或null）、person（明确负责人姓名或null）、system_name（明确具体系统名称或null）。'
        "允许类型：" + ",".join(TOPICS) + "。一句话有多个问题必须保留所有查询。"
        "用户/账号使用users，不得硬套host_details。belonging查主机归属，owners查系统级主管。"
        "当前问题问整个系统有哪些主机/程序/用户时target=system，即使上轮问过IP也不应继续限定单台主机。"
        "这台主机/该IP的追问target=host；只问程序启动命令用details。无法支持时queries=[]，不要选近似类别。"
        "反向查询必须支持：陈志远是什么系统的负责人→owners,person=陈志远,target=all；有哪些系统存在Nginx→middleware,program=Nginx,target=all。"
        "什么系统、哪些系统、这个系统不是具体系统名，system_name=null；反向查询不继承之前的主机或系统。"
        "system_name和program必须来自问题或已提供上下文，不猜测。历史、域、IP由程序校验。"
    )
    try:
        parsed = cached if cached is not None else asset_qa_ai.request_json(instruction, {"question": question, "context": context}, deadline, cancelled, budget)
        queries = parsed.get("queries")
        if not isinstance(queries, list) or len(queries) > 8 or any(not isinstance(item, str) or item not in TOPICS for item in queries):
            raise ValueError("INVALID_QUERY_PLAN")
        plan["queries"] = list(dict.fromkeys(queries))
        if fallback:
            plan["queries"] = list(dict.fromkeys(plan["queries"] + fallback))[:8]
        if parsed.get("target") not in {"host", "system", "all", "auto"}:
            raise ValueError("INVALID_QUERY_TARGET")
        plan["target"] = parsed["target"]
        for key in ("program", "system_name", "person"):
            value = parsed.get(key)
            if value is not None and (not isinstance(value, str) or len(value) > 255):
                raise ValueError("INVALID_QUERY_ENTITY")
            if value and normalize(value) in normalize(question):
                plan[key] = value
        if plan["system_name"] and re.search(r"哪些|哪个|什么|这个|该系统|所有系统|全部系统", plan["system_name"]):
            plan["system_name"] = None
        if reverse["global_search"]:
            plan["target"] = "all"
        if fallback and not plan["queries"]:
            raise ValueError("EMPTY_SUPPORTED_PLAN")
    except Exception:
        plan = {"queries": fallback, "target": "auto", "program": reverse["program"], "person": reverse["person"], "system_name": None, "global_search": reverse["global_search"]}
        warning = {"code": "ASSET_PLAN_UNAVAILABLE", "message": "AI问题理解暂不可用，本次按可识别的台账问题查询；不会用无关资料代答。"}
    return plan, warning


def describe_facts(result, deadline, cancelled, budget):
    if not asset_qa_ai.configured() or budget[0] >= asset_qa_ai.ASSET_QA_MAX_MODEL_CALLS or cancelled() or time.monotonic() + 5 >= deadline:
        return
    facts = [{"id": source["fact_id"], "name": source.get("system_name"), "fields": source.get("values", {})} for source in result.get("sources", []) if source.get("fact_id")][:30]
    if not facts:
        return
    from services.asset_common import encode, field, secret_key
    if len(encode(facts)) > 20000:
        return
    try:
        selected = asset_qa_ai.request_json(
            "根据问题和已查得的台账选择最值得在回答开头展示的字段。仅返回 highlights 数组，最多6项，每项 fact_id、fields（原始字段名数组，最多4个）。"
            "只选择输入中存在且与问题直接相关的登记；不得产生事实值、命令或推断。表格已完整展示，不必重复所有字段。",
            {"question": result.get("question", ""), "facts": facts}, deadline, cancelled, budget,
        )
        lookup = {str(source["fact_id"]): source for source in result["sources"] if source.get("fact_id")}
        lines = []
        highlights = selected.get("highlights", [])
        if not isinstance(highlights, list):
            raise ValueError("INVALID_HIGHLIGHTS")
        for entry in highlights[:6]:
            source = lookup.get(str(entry.get("fact_id"))) if isinstance(entry, dict) else None
            fields = entry.get("fields", []) if isinstance(entry, dict) else []
            if not source or not isinstance(fields, list):
                continue
            values = source.get("values", {})
            fragments = [f"{name}：{str(values[name])[:500]}" for name in fields[:4] if isinstance(name, str) and name in values and values[name] not in (None, "") and not secret_key(name)]
            if fragments:
                name = field(values, "中间件名称", "帐号名", "用户名", "主机名", "名称", "层级") or "登记"
                lines.append(f"{source.get('system_name', '')}（{source.get('review_domain', '')}）·{name}：" + "；".join(fragments))
        if lines:
            result["answer"] = "\n\n".join(lines) + "\n\n" + result["answer"]
    except Exception:
        result["warnings"].append({"code": "ASSET_PRESENTATION_UNAVAILABLE", "message": "AI摘要暂不可用，已保留完整台账结果与来源。"})


def answer_chat(factory, request, context, deadline, cancelled):
    from services.asset_answer import base_result, execute_query
    from services.asset_common import fail
    context = dict(context)
    question = request.get("question", "")
    scope = dict(request.get("scope") or {})
    if re.search(r"密码|口令|密钥|令牌|password|passwd|secret|credential|private.?key|(?:查询|获取|查看|给我).*\btoken\b", question, re.I):
        result = base_result(scope)
        result["answer"] = "本功能不提供密码、密钥或其他凭据查询；可查询已登记的非敏感账号信息。"
        return result, context, "succeeded"
    addresses = explicit_addresses(question)
    if len(addresses) > 1:
        fail("MULTIPLE_IPS_UNSUPPORTED", "一次问题请指定一个 IP；整个系统可使用系统名称查询。")
    budget = request.get("_budget", [0])
    plan, warning = make_plan(question, context, deadline, cancelled, budget, request.get("_legacy_plan"), request.get("_skip_model", False))
    if plan["global_search"] or plan["target"] == "all":
        context = {}
    system_wide = not addresses and (plan["target"] == "system" or bool(re.search(r"(?:这个|该|整个|此|当前)系统|系统(?:有|中|里|的所有)|所有主机|全部主机", question)))
    if system_wide:
        context.pop("ip", None)
        context.pop("program", None)
    if plan.get("system_name") and not scope.get("system_id") and not request.get("fact_id"):
        with factory() as db:
            matches = list(db.scalars(select(System).options(load_only(System.id, System.system_name, System.system_alias)).where(or_(func.lower(System.system_name) == plan["system_name"].lower(), func.lower(System.system_alias) == plan["system_name"].lower())).limit(21)))
        if len(matches) != 1:
            result = base_result(scope)
            result["answer"] = "请确认要查询的系统。" if matches else "未找到问题中指定的系统，请核对名称。"
            result["ambiguities"] = [{"id": f"system-{system.id}", "system_id": system.id, "name": system.system_alias or system.system_name} for system in matches]
            return result, {}, "needs_clarification"
        if matches[0].id != context.get("system_id"):
            context = {}
        scope["system_id"] = matches[0].id
        request = {**request, "scope": scope}
    if addresses and addresses[0] != context.get("ip"):
        context = {}
    history = context.pop("history", [])[-4:]
    if not plan["queries"]:
        result = base_result(scope)
        result["answer"] = "暂时无法确定要查询的台账信息，请说明系统或 IP，以及需要的主机、中间件、账号、负责人或交维进度。"
        if warning:
            result["warnings"].append(warning)
        return result, context, "needs_clarification"
    combined = base_result(scope)
    if warning:
        combined["warnings"].append(warning)
    sections, new_context, pending = [], dict(context), False
    query_context = dict(context)
    source_runs = {}
    states = {}
    matched_systems = set()
    for position, topic in enumerate(plan["queries"]):
        if cancelled():
            break
        if time.monotonic() >= deadline:
            if not sections:
                raise TimeoutError()
            combined["warnings"].append({"code": "QUERY_BUDGET_EXHAUSTED", "message": "查询预算已用完，已保留完成部分，请单独补问未完成问题。"})
            break
        query_request = {**request, "_budget": budget, "_intent": {"intent": topic, "ip": addresses[0] if addresses else None, "program": plan.get("program"), "person": plan.get("person"), "global_search": plan["global_search"] or plan["target"] == "all", "text": question}}
        result, next_context, status = execute_query(factory, query_request, dict(query_context), deadline, cancelled)
        label = TOPICS[topic][0]
        sections.append(f"{label}\n{result['answer']}")
        for table in result.get("tables", []):
            table["title"] = label if not table["id"].startswith("owners-") else "系统级负责人"
            if len(plan["queries"]) > 1:
                table["id"] = f"{topic}-{position}-{table['id']}"
            combined["tables"].append(table)
        for key in ("sources", "warnings", "missing_fields", "conflicts", "ambiguities", "supplements", "progress"):
            if result.get(key):
                combined.setdefault(key, []).extend(result[key])
        for entry in result.get("index_state", []):
            states[(entry.get("system_id"), entry.get("review_run_id"))] = entry
        for entry in result.get("scope", {}).get("source_runs", []):
            source_runs[entry["index_id"]] = entry
        matched_systems.update(source["system_id"] for source in result.get("sources", []) if source.get("system_id"))
        if status == "needs_clarification":
            pending = True
            if result.get("ambiguities"):
                break
        new_context.update(next_context)
    combined["answer"] = "\n\n".join(sections)
    combined["question"] = question
    if not request.get("_skip_model"):
        describe_facts(combined, deadline, cancelled, budget)
    combined.pop("question", None)
    combined["index_state"] = list(states.values())
    if source_runs:
        combined["scope"]["source_runs"] = list(source_runs.values())
    if len(matched_systems) == 1:
        combined["scope"]["system_id"] = next(iter(matched_systems))
    elif len(matched_systems) > 1:
        new_context.pop("system_id", None)
    new_context["history"] = (history + [{"question": question[:2000], "topics": plan["queries"], "answer": combined["answer"][:1600]}])[-4:]
    for key in ("warnings", "ambiguities", "sources"):
        unique = {}
        for entry in combined.get(key, []):
            identity = (entry.get("id"), entry.get("code"), entry.get("system_id"), entry.get("host"))
            unique[identity] = entry
        combined[key] = list(unique.values())
    return combined, new_context, "needs_clarification" if pending else "succeeded"
