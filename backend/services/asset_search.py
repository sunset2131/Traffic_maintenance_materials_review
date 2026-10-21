"""Indexed, read-only, source-preserving asset lookups."""
from __future__ import annotations

import ipaddress

from sqlalchemy import func, or_, select
from sqlalchemy.orm import load_only

from db.models import AssetFact, AssetIndex, AssetKey, ReviewItem, ReviewRun, System
from services.asset_common import decode, encode, fail, field, normalize
from services.asset_index import index_states, visible_indexes
from services.review_domain_state import latest_run_ids


def select_scope(db, scope):
    system_id = scope.get("system_id")
    run_ids = scope.get("run_ids")
    if run_ids:
        if not system_id:
            fail("HISTORY_SYSTEM_REQUIRED", "查询历史必须指定系统。")
        runs = list(db.scalars(select(ReviewRun).options(load_only(ReviewRun.id, ReviewRun.system_id, ReviewRun.review_domain, ReviewRun.domain)).where(ReviewRun.id.in_(run_ids))))
        if len(runs) != len(set(run_ids)) or any(run.system_id != system_id for run in runs):
            fail("HISTORY_SCOPE_INVALID", "历史轮次不属于指定系统。")
        from services.domain_catalog import stored_review_domain
        domains = [stored_review_domain(run.review_domain, run.domain) for run in runs]
        if len(domains) != len(set(domains)):
            fail("HISTORY_SCOPE_INVALID", "每个域最多指定一个历史轮次。")
        if scope.get("review_domain") not in (None, "all") and any(domain != scope["review_domain"] for domain in domains):
            fail("HISTORY_SCOPE_INVALID", "历史轮次不属于指定材料域。")
    if system_id and db.get(System, system_id) is None:
        fail("SYSTEM_NOT_FOUND", "系统不存在。", 404)
    return visible_indexes(db, system_id, scope.get("review_domain"), run_ids)


def serialize_fact(fact, index, system):
    return {"id": str(fact.id), "kind": fact.kind, "name": fact.name, "system_id": index.system_id, "system_name": system.system_alias or system.system_name, "review_domain": index.review_domain, "review_run_id": index.run_id, "index_id": index.id, "values": decode(fact.data_json, {}), "source": decode(fact.source_json, {})}


def search_assets(db, query="", scope=None, kind=None, offset=0, limit=50, program=None, person=None):
    scope = scope or {}
    indexes = select_scope(db, scope)
    index_map = {index.id: index for index in indexes if index.assets_status in {"ready", "partial"}}
    statement = select(AssetFact).where(AssetFact.index_id.in_(index_map))
    if kind:
        statement = statement.where(AssetFact.kind == kind)
    if program:
        statement = statement.where(func.lower(func.replace(AssetFact.name, " ", "")).contains(normalize(program), autoescape=True))
    if person:
        statement = statement.where(AssetFact.id.in_(select(AssetKey.fact_id).where(AssetKey.key_type == "person", AssetKey.value == normalize(person))))
    if query:
        try:
            value = str(ipaddress.ip_address(query.strip()))
            associated, warnings = associated_facts(db, value, scope, kind, limit=10001)
            return {"items": associated[offset:offset + limit], "total": min(len(associated), 10000), "truncated": len(associated) > 10000, "warnings": warnings, "offset": offset, "limit": limit, "index_state": index_states(db, scope.get("system_id"), scope.get("review_domain"), scope.get("run_ids"))}
        except ValueError:
            value = normalize(query)
            systems = select(System.id).where(or_(func.lower(System.system_alias) == query.strip().lower(), func.lower(System.system_name) == query.strip().lower()))
            statement = statement.where(or_(AssetFact.id.in_(select(AssetKey.fact_id).where(AssetKey.value == value)), AssetFact.index_id.in_(select(AssetIndex.id).where(AssetIndex.system_id.in_(systems)))))
    total = db.scalar(select(func.count()).select_from(statement.subquery())) or 0
    rows = list(db.scalars(statement.order_by(AssetFact.id).offset(offset).limit(limit)))
    system_map = {system.id: system for system in db.scalars(select(System).where(System.id.in_({index.system_id for index in indexes})))}
    result = [serialize_fact(row, index_map[row.index_id], system_map[index_map[row.index_id].system_id]) for row in rows]
    return {"items": result, "total": total, "offset": offset, "limit": limit, "warnings": [], "index_state": index_states(db, scope.get("system_id"), scope.get("review_domain"), scope.get("run_ids"))}


def associated_facts(db, address, scope, kind=None, limit=1001):
    indexes = select_scope(db, scope)
    index_map = {index.id: index for index in indexes if index.assets_status in {"ready", "partial"}}
    direct = select(AssetKey.fact_id).where(AssetKey.key_type == "ip", AssetKey.value == address)
    host_rows = list(db.scalars(select(AssetFact).where(AssetFact.index_id.in_(index_map), AssetFact.kind.in_(("host", "database")), AssetFact.id.in_(direct)).limit(201)))
    conditions = [AssetFact.id.in_(direct)]
    warnings = []
    direct_systems = {host.id: index_map[host.index_id].system_id for host in host_rows}
    bindings = {(direct_systems[fact_id], value) for fact_id, value in db.execute(select(AssetKey.fact_id, AssetKey.value).where(AssetKey.fact_id.in_(direct_systems), AssetKey.key_type == "host"))}
    matching = list(db.execute(select(AssetFact.id, AssetFact.index_id, AssetKey.value).join(AssetKey, AssetKey.fact_id == AssetFact.id).where(AssetFact.index_id.in_(index_map), AssetFact.kind.in_(("host", "database")), AssetKey.key_type == "host", AssetKey.value.in_({key for system_id, key in bindings})).limit(10001)))
    if len(host_rows) > 200 or len(matching) > 10000:
        warnings.append({"code": "HOST_BINDING_LIMIT", "message": "主机名关联候选过多，仅返回直接 IP 登记，请限定系统或域。"})
    else:
        addresses = {}
        for fact_id, value in db.execute(select(AssetKey.fact_id, AssetKey.value).where(AssetKey.fact_id.in_({row.id for row in matching}), AssetKey.key_type == "ip")):
            addresses.setdefault(fact_id, set()).add(value)
        ambiguous = {(index_map[row.index_id].system_id, row.value) for row in matching if address not in addresses.get(row.id, set())}
        for system_id, key in sorted(bindings):
            if (system_id, key) in ambiguous:
                warnings.append({"code": "AMBIGUOUS_HOSTNAME", "host": key, "system_id": system_id})
                continue
            system_index_ids = [index.id for index in indexes if index.system_id == system_id]
            conditions.append((AssetFact.index_id.in_(system_index_ids)) & AssetFact.id.in_(select(AssetKey.fact_id).where(AssetKey.key_type == "host", AssetKey.value == key)))
    statement = select(AssetFact).where(AssetFact.index_id.in_(index_map), or_(*conditions))
    if kind:
        statement = statement.where(AssetFact.kind == kind)
    systems = {system.id: system for system in db.scalars(select(System).where(System.id.in_({index.system_id for index in indexes})))}
    result = [serialize_fact(row, index_map[row.index_id], systems[index_map[row.index_id].system_id]) for row in db.scalars(statement.order_by(AssetFact.id).limit(limit))]
    return result, warnings


def progress_result(db, system_id, scope):
    system = db.get(System, system_id)
    if system is None:
        fail("SYSTEM_NOT_FOUND", "系统不存在。", 404)
    query = select(ReviewRun).where(ReviewRun.system_id == system_id)
    if scope.get("run_ids"):
        select_scope(db, scope)
        query = query.where(ReviewRun.id.in_(scope["run_ids"]))
    else:
        category = scope.get("review_domain")
        query = query.where(ReviewRun.id.in_(latest_run_ids(system_id, category if category != "all" else None)))
    domains, sources = [], []
    for run in db.scalars(query.options(load_only(ReviewRun.id, ReviewRun.system_id, ReviewRun.run_no, ReviewRun.status, ReviewRun.review_domain, ReviewRun.domain, ReviewRun.total, ReviewRun.passed, ReviewRun.failed))):
        from services.domain_catalog import stored_review_domain
        category = stored_review_domain(run.review_domain, run.domain)
        items = list(db.scalars(select(ReviewItem).where(ReviewItem.run_id == run.id)))
        failed, warnings = [], []
        for item in items:
            raw = decode(item.raw_item_json, {})
            detail = {"name": item.item_name, "reason": item.reason, "suggestions": decode(item.suggestions_json, []), "source_run_id": run.id}
            if not item.passed:
                failed.append(detail)
            elif raw.get("review_status") == "warning" or raw.get("status") == "warning" or item.score_level == "warning":
                warnings.append(detail)
        if run.status == "passed" and failed:
            failed = []
        domains.append({"review_domain": category, "review_run_id": run.id, "run_no": run.run_no, "status": run.status, "total": run.total, "passed": run.passed, "failed": run.failed, "failed_items": failed, "warnings": warnings})
        sources.append({"review_run_id": run.id, "system_id": system_id, "review_domain": category})
    overall = "尚无审核记录" if not domains else "仍有未通过项" if any(item["status"] != "passed" for item in domains) else "各域最新审核均已通过"
    lines = [f"{system.system_alias or system.system_name}：{overall}。"]
    for item in domains:
        names = "、".join(detail["name"] for detail in item["failed_items"][:8])
        text = f"{item['review_domain']} 域：未通过 {names}。" if names else f"{item['review_domain']} 域：已通过。" if item["status"] == "passed" else f"{item['review_domain']} 域：审核未通过，详见该轮报告。"
        suggestions = [str(suggestion) for detail in item["failed_items"] for suggestion in detail["suggestions"][:1]]
        if suggestions:
            text += "主要整改：" + "；".join(suggestions[:3])[:350] + "。"
        if item["warnings"]:
            text += f"另有 {len(item['warnings'])} 项预警，不计为未通过。"
        lines.append(text)
    return {"answer": "\n\n".join(lines), "progress": domains, "sources": sources, "tables": [], "system_id": system_id}
