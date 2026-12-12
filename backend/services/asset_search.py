"""Indexed, read-only, source-preserving asset lookups."""
from __future__ import annotations

import ipaddress

from sqlalchemy import func, or_, select
from sqlalchemy.orm import load_only

from db.models import AssetFact, AssetIndex, AssetKey, ReviewRun, System
from services.asset_common import decode, fail, normalize
from services.asset_index import index_states, visible_indexes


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
