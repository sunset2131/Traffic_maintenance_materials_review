"""Bounded parameterized tools over immutable asset projections."""
from __future__ import annotations

import ipaddress
import hashlib
import json
import re
from collections import Counter

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import String, cast, func, or_, select
from sqlalchemy.orm import load_only

from db.models import AssetFact, AssetKey, ReviewRun, System
from services.asset_common import decode, normalize, secret_key, vendor_field, vendor_name
from services.asset_index import index_states
from services.asset_search import associated_facts, progress_result, select_scope

KINDS = {"host", "middleware", "database", "disk", "interface", "container", "certificate", "asset", "owner", "user", "system"}
CATALOG = {
    "fields": "查看真实字段目录field_catalog，含field_id/原字段名/工作表/类别/样例；kind可选。证书清单kind=certificate，可按域名、证书类型、部署组件、服务器、颁发机构、有效期等字段查询。根据语义选字段编号而非猜字段名称。",
    "search": "筛选台账。kind/name/person/vendor/ip/system_name可选。vendor精确匹配全部厂商/维保厂商字段，不含联系人字段；filters按真实原字段筛选。公司反查用vendor，不用name。",
    "related": "从input结果关联target=systems/host/middleware/database/disk/interface/user/owner；主机关联仅同系统无歧义IP/主机名。",
    "group": "对input按group_by=system/program/domain/kind或原字段分组；count为登记数，system_count为系统数。",
    "progress": "读取真实审核结果，支持target=all查询所有允许系统，无需系统名/IP或台账索引。status=all/failed/passed；按各域最新轮次，任一域未通过则系统未通过。",
    "source": "读取input中已查到的fact_id对应原始行，不接受任意文件路径。",
    "overview": "介绍系统：按明确system_name或上下文读取系统基本信息及各类台账登记，返回kind_counts中文分类登记数。用途仅以系统信息原字段为准，不按名字推断。",
}


class ToolCall(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    id: str = Field(pattern=r"^[a-zA-Z][a-zA-Z0-9_-]{0,31}$")
    tool: str
    target: str = "context"
    input: str | None = Field(None, max_length=32)
    kind: str | None = None
    name: str | None = Field(None, min_length=1, max_length=255)
    person: str | None = Field(None, min_length=1, max_length=128)
    vendor: str | None = Field(None, min_length=1, max_length=255)
    ip: str | None = Field(None, max_length=64)
    system_name: str | None = Field(None, min_length=1, max_length=255)
    review_domain: str | None = None
    filters: list[dict] = Field(default_factory=list, max_length=8)
    group_by: str = Field("system", max_length=128)
    fact_id: str | None = Field(None, max_length=32)
    status: str = "all"


class AssetTools:
    def __init__(self, factory, scope, context, cancelled=lambda: False, deadline=float("inf"), fact_id=None):
        self.factory, self.scope, self.context = factory, dict(scope), dict(context)
        self.cancelled, self.deadline, self.fact_id = cancelled, deadline, fact_id
        self.results, self.calls, self.steps = {}, [], []
        self.indexes, self.states, self.systems, self.runs = {}, [], {}, {}
        with factory() as db:
            for index in select_scope(db, scope):
                self.indexes[index.id] = {"index_id": index.id, "version": index.version, "system_id": index.system_id, "review_run_id": index.run_id, "review_domain": index.review_domain, "usable": index.assets_status in {"ready", "partial"}}
            self.states = index_states(db, scope.get("system_id"), scope.get("review_domain"), scope.get("run_ids"))
            query = select(System).where(System.id == scope["system_id"]) if scope.get("system_id") else select(System)
            for system in db.scalars(query):
                self.systems[system.id] = {"id": system.id, "name": system.system_alias or system.system_name, "original": system.system_name}
            if scope.get("run_ids"):
                query = select(ReviewRun.id, ReviewRun.system_id).where(ReviewRun.id.in_(scope["run_ids"]))
            else:
                category = func.coalesce(ReviewRun.review_domain, ReviewRun.domain)
                from sqlalchemy import case
                canonical = case((category == "BM", "B"), (category == "OS", "S-OS"), else_=category)
                ranked = select(ReviewRun.id.label("id"), func.row_number().over(partition_by=(ReviewRun.system_id, canonical), order_by=(ReviewRun.run_no.desc(), ReviewRun.id.desc())).label("position")).subquery()
                query = select(ReviewRun.id, ReviewRun.system_id).where(ReviewRun.id.in_(select(ranked.c.id).where(ranked.c.position == 1)))
                if scope.get("review_domain") not in (None, "all"):
                    from services.review_domain_state import run_domain_condition
                    query = query.where(run_domain_condition(scope["review_domain"]))
            for run_id, system_id in db.execute(query):
                if system_id in self.systems:
                    self.runs.setdefault(system_id, []).append(run_id)

    def scope_for(self, system_id):
        return {**self.scope, "system_id": system_id, "run_ids": self.runs.get(system_id, [])}

    def explicit_vendors(self, question):
        indexes = [identifier for identifier, index in self.indexes.items() if index["usable"]]
        with self.factory() as db:
            normalized = vendor_name(question)
            contains = func.strpos(normalized, AssetKey.value) if db.get_bind().dialect.name == "postgresql" else func.instr(normalized, AssetKey.value)
            statement = select(AssetKey.value).join(AssetFact, AssetFact.id == AssetKey.fact_id).where(AssetFact.index_id.in_(indexes), AssetKey.key_type == "vendor", func.length(AssetKey.value) >= 2, contains > 0).distinct().order_by(AssetKey.value).limit(5)
            values = list(db.scalars(statement))
        return values if len(values) <= 4 else []

    def field_catalog(self, ids=None, kind=None, limit=160):
        ids = set(self.systems) if ids is None else ids
        fields = {}
        with self.factory() as db:
            rows = list(db.scalars(self.statement(ids, kind).options(load_only(AssetFact.id, AssetFact.kind, AssetFact.data_json, AssetFact.source_json)).order_by(AssetFact.id).limit(10001)))
            for fact in rows[:10000]:
                self.check_budget()
                sheet = decode(fact.source_json, {}).get("sheet", "")
                for name, value in decode(fact.data_json, {}).items():
                    if secret_key(name):
                        continue
                    identifier = "f_" + hashlib.sha256(f"{fact.kind}\0{sheet}\0{name}".encode()).hexdigest()[:16]
                    entry = fields.setdefault(identifier, {"field_id": identifier, "name": name, "kind": fact.kind, "sheet": sheet, "samples": []})
                    sample = str(value)[:140] if value not in (None, "") else None
                    if sample and sample not in entry["samples"] and len(entry["samples"]) < 1:
                        entry["samples"].append(sample)
        self.catalog = {**getattr(self, "catalog", {}), **fields}
        self.catalog_truncated = getattr(self, "catalog_truncated", False) or len(rows) > 10000
        return {"items": list(fields.values())[:limit], "truncated": len(rows) > 10000 or len(fields) > limit}

    def filter_columns(self, condition):
        if "field_id" in condition or "field_ids" in condition:
            identifiers = condition.get("field_ids", [condition.get("field_id")])
            if not isinstance(identifiers, list) or not 1 <= len(identifiers) <= 12 or any(not isinstance(identifier, str) for identifier in identifiers):
                raise ValueError("INVALID_FIELD_IDS")
            if not hasattr(self, "catalog"):
                self.field_catalog(limit=400)
            if any(identifier not in self.catalog for identifier in identifiers):
                raise ValueError("UNKNOWN_FIELD_ID:请使用fields读取真实字段编号")
            return [self.catalog[identifier] for identifier in identifiers]
        name = condition.get("field")
        if not isinstance(name, str) or secret_key(name):
            raise ValueError("INVALID_FILTER_FIELD")
        if not hasattr(self, "catalog"):
            self.field_catalog(limit=400)
        columns = [entry for entry in self.catalog.values() if normalize(entry["name"]) == normalize(name)]
        if not columns:
            raise ValueError("UNKNOWN_FIELD:请使用fields确认真实字段，不能把查询错误当作未命中")
        return columns

    def filter_expression(self, db, column, operation, value):
        name = column["name"]
        if db.get_bind().dialect.name == "postgresql":
            from sqlalchemy.dialects.postgresql import JSONB
            actual = cast(AssetFact.data_json, JSONB)[name].astext
            sheet = cast(AssetFact.source_json, JSONB)["sheet"].astext
        else:
            actual = cast(func.json_extract(AssetFact.data_json, '$.' + json.dumps(name, ensure_ascii=False)), String)
            sheet = func.json_extract(AssetFact.source_json, '$."sheet"')
        normalized = func.lower(func.coalesce(actual, ""))
        for character in (" ", "\n", "\r", "\t", "\u3000"):
            normalized = func.replace(normalized, character, "")
        expected = normalize(value)
        if vendor_field(name):
            normalized = func.replace(func.replace(normalized, "（", "("), "）", ")")
            expected = vendor_name(value)
        condition = normalized == expected if operation == "eq" else normalized.contains(expected, autoescape=True) if operation == "contains" else or_(actual.is_(None), actual == "")
        return (AssetFact.kind == column["kind"]) & (func.coalesce(sheet, "") == column["sheet"]) & condition

    def system_ids(self, call):
        allowed = set(self.systems)
        if call.system_name:
            matches = {identifier for identifier, system in self.systems.items() if normalize(call.system_name) in {normalize(system["name"]), normalize(system["original"])}}
            if len(matches) != 1:
                raise ValueError("SYSTEM_NOT_UNIQUE:请提供明确的系统展示名")
            return matches
        if call.input:
            result = self.results.get(call.input)
            if result is None:
                raise ValueError("UNKNOWN_INPUT")
            return allowed.intersection(result["system_ids"])
        if call.target == "previous":
            if "system_ids" not in self.context:
                raise ValueError("NO_PREVIOUS_SET")
            return allowed.intersection(self.context["system_ids"])
        if call.target == "context":
            if self.context.get("system_id"):
                return allowed.intersection({self.context["system_id"]})
            if "system_ids" in self.context:
                return allowed.intersection(self.context["system_ids"])
        if call.target not in {"all", "context", "previous"}:
            raise ValueError("INVALID_TARGET")
        return allowed

    def records(self, db, statement):
        facts = list(db.scalars(statement.order_by(AssetFact.id).limit(1001)))
        rows = []
        for fact in facts[:1000]:
            index = self.indexes[fact.index_id]
            system = self.systems[index["system_id"]]
            rows.append({"id": str(fact.id), "kind": fact.kind, "name": fact.name, "system_id": system["id"], "system_name": system["name"], "index_id": fact.index_id, "review_domain": index["review_domain"], "review_run_id": index["review_run_id"], "values": decode(fact.data_json, {}), "source": decode(fact.source_json, {})})
        return rows, len(facts) > 1000

    def statement(self, ids, kind=None):
        indexes = [identifier for identifier, index in self.indexes.items() if index["system_id"] in ids and index["usable"]]
        statement = select(AssetFact).where(AssetFact.index_id.in_(indexes))
        return statement.where(AssetFact.kind == kind) if kind else statement

    def search(self, db, call, ids):
        if call.kind and call.kind not in KINDS:
            raise ValueError("INVALID_KIND")
        statement = self.statement(ids, call.kind)
        if call.review_domain:
            if call.review_domain not in {"B", "M", "S", "S-OS"}:
                raise ValueError("INVALID_DOMAIN")
            statement = statement.where(AssetFact.index_id.in_([identifier for identifier, index in self.indexes.items() if index["review_domain"] == call.review_domain]))
        if self.fact_id:
            statement = statement.where(AssetFact.id == int(self.fact_id))
        if call.name:
            statement = statement.where(func.lower(AssetFact.name).contains(call.name.casefold(), autoescape=True))
        if call.person:
            statement = statement.where(AssetFact.id.in_(select(AssetKey.fact_id).where(AssetKey.key_type == "person", AssetKey.value == normalize(call.person))))
        if call.vendor:
            statement = statement.where(AssetFact.id.in_(select(AssetKey.fact_id).where(AssetKey.key_type == "vendor", AssetKey.value == vendor_name(call.vendor))))
        if call.ip:
            address = str(ipaddress.ip_address(call.ip))
            linked = []
            for system_id in sorted(ids):
                self.check_budget(check_cancelled=False)
                if not self.runs.get(system_id):
                    continue
                rows, warnings = associated_facts(db, address, self.scope_for(system_id), call.kind, limit=1001)
                linked.extend(row["id"] for row in rows)
                if warnings:
                    self.steps[-1].setdefault("warnings", []).extend(warnings)
                if len(linked) > 1000:
                    self.steps[-1]["truncated"] = True
                    break
            statement = statement.where(AssetFact.id.in_([int(identifier) for identifier in linked]))
        parsed_filters = []
        for condition in call.filters:
            if not isinstance(condition, dict) or set(condition) - {"field", "field_id", "field_ids", "op", "value"} or sum(key in condition for key in ("field", "field_id", "field_ids")) != 1 or condition.get("op") not in {"eq", "contains", "empty", "gte", "lte"}:
                raise ValueError("INVALID_FILTER")
            operation, value = condition["op"], condition.get("value")
            if not isinstance(value, (str, int, float, type(None))) or len(str(value)) > 255:
                raise ValueError("INVALID_FILTER_VALUE")
            columns = self.filter_columns(condition)
            if operation in {"eq", "contains", "empty"}:
                statement = statement.where(or_(*(self.filter_expression(db, column, operation, value) for column in columns)))
            parsed_filters.append((columns, operation, value))
        rows, truncated = self.records(db, statement)
        for columns, operation, value in parsed_filters:
            if operation in {"eq", "contains", "empty"}:
                continue

            def matches(row):
                for column in columns:
                    actual = row["values"].get(column["name"]) if row["kind"] == column["kind"] and row["source"].get("sheet", "") == column["sheet"] else None
                    try:
                        if actual is not None and re.fullmatch(r"[-+]?\d+(?:\.\d+)?", str(actual).strip()) and (float(actual) >= float(value) if operation == "gte" else float(actual) <= float(value)):
                            return True
                    except (ValueError, TypeError):
                        pass
                return False
            rows = [row for row in rows if matches(row)]
        if any(row["kind"] == "owner" for row in rows):
            self.steps[-1].setdefault("warnings", []).append({"code": "SYSTEM_LEVEL_OWNERS", "message": "以下是系统级运维负责人登记，不等同于主机专属主管。"})
        return self.result(rows, truncated=truncated or self.steps[-1].get("truncated", False) or (bool(call.filters) and getattr(self, "catalog_truncated", False)))

    def result(self, rows, **extra):
        return {"records": rows, "system_ids": sorted({row["system_id"] for row in rows}), "truncated": False, **extra}

    def check_budget(self, check_cancelled=True):
        import time
        if time.monotonic() >= self.deadline or (check_cancelled and self.cancelled()):
            raise TimeoutError("ASSET_TOOL_TIMEOUT")

    def execute(self, payload):
        self.check_budget()
        if len(self.calls) >= 8:
            raise ValueError("TOOL_BUDGET_EXHAUSTED")
        call = ToolCall.model_validate(payload)
        if call.id in self.results or call.tool not in CATALOG:
            raise ValueError("INVALID_TOOL_OR_ID")
        if call.kind and call.kind not in KINDS:
            raise ValueError("INVALID_KIND")
        ids = self.system_ids(call)
        step = {"id": call.id, "tool": call.tool}
        self.steps.append(step)
        self.calls.append(call.model_dump(exclude_none=True))
        with self.factory() as db:
            from db.models import AssetIndex
            versions = dict(db.execute(select(AssetIndex.id, AssetIndex.version).where(AssetIndex.id.in_(self.indexes))).all())
            if any(versions.get(identifier) != index["version"] for identifier, index in self.indexes.items()):
                raise ValueError("SOURCE_CHANGED:材料索引已更新，请重新提问")
            if call.tool == "overview":
                if len(ids) != 1:
                    raise ValueError("OVERVIEW_SYSTEM_REQUIRED:请明确一个系统")
                statement = self.statement(ids)
                if call.review_domain:
                    if call.review_domain not in {"B", "M", "S", "S-OS"}:
                        raise ValueError("INVALID_DOMAIN")
                    statement = statement.where(AssetFact.index_id.in_([identifier for identifier, index in self.indexes.items() if index["review_domain"] == call.review_domain]))
                info, info_truncated = self.records(db, statement.where(AssetFact.kind == "system"))
                assets, assets_truncated = self.records(db, statement.where(AssetFact.kind != "system"))
                rows = (info + assets)[:1000]
                counts = Counter(row["kind"] for row in rows)
                from services.asset_presentation import KIND_LABELS
                result = self.result(rows, system_ids=sorted(ids), truncated=info_truncated or assets_truncated or len(info) + len(assets) > 1000, kind_counts=[{"kind": kind, "label": KIND_LABELS.get(kind, kind), "count": count} for kind, count in sorted(counts.items())])
                if not info:
                    step.setdefault("warnings", []).append({"code": "SYSTEM_DESCRIPTION_UNAVAILABLE", "message": "系统基本信息未提供或尚未就绪；仅能根据资产登记概括部署情况，不能推断业务用途。"})
            elif call.tool == "search":
                result = self.search(db, call, ids)
            elif call.tool == "fields":
                catalog = self.field_catalog(ids, call.kind, limit=400)
                fields = {}
                for entry in catalog["items"]:
                    fields.setdefault(entry["kind"], set()).add(entry["name"])
                result = self.result([], fields={kind: sorted(names) for kind, names in fields.items()}, field_catalog=catalog["items"], truncated=catalog["truncated"])
            elif call.tool in {"related", "source", "group"}:
                previous = self.results.get(call.input)
                if previous is None:
                    raise ValueError("INPUT_REQUIRED")
                rows = previous["records"]
                if call.tool == "source":
                    rows = [row for row in rows if row["id"] == call.fact_id]
                    if not rows:
                        raise ValueError("SOURCE_NOT_IN_RESULT")
                    result = self.result(rows, truncated=previous["truncated"])
                elif call.tool == "group":
                    groups, members = Counter(), {}
                    for row in rows:
                        value = {"system": row["system_name"], "program": row["name"], "domain": row["review_domain"], "kind": row["kind"]}.get(call.group_by, row["values"].get(call.group_by))
                        if value is None and call.group_by not in {"system", "program", "domain", "kind"}:
                            raise ValueError("UNKNOWN_GROUP_FIELD")
                        key = str(value if value not in (None, "") else "未填写")
                        if call.group_by == "system":
                            key = (row["system_id"], key)
                        groups[key] += 1
                        members.setdefault(key, set()).add(row["system_id"])
                    grouped = [{"group": key[1] if isinstance(key, tuple) else key, "count": count, "system_count": len(members[key]), **({"system_id": key[0]} if isinstance(key, tuple) else {})} for key, count in groups.items()]
                    result = self.result(rows, groups=grouped, group_by=call.group_by, truncated=previous["truncated"])
                elif call.target == "systems":
                    result = self.result(rows, systems=[self.systems[identifier] for identifier in previous["system_ids"]], truncated=previous["truncated"])
                else:
                    if call.target not in KINDS:
                        raise ValueError("INVALID_RELATION_TARGET")
                    if call.target == "owner":
                        linked, truncated = self.records(db, self.statement(ids, "owner"))
                    else:
                        links, truncated = {}, False
                        if len(rows) > 200:
                            truncated = True
                        for row in rows[:200]:
                            self.check_budget(check_cancelled=False)
                            keys = list(db.execute(select(AssetKey.key_type, AssetKey.value).where(AssetKey.fact_id == int(row["id"]), AssetKey.key_type.in_(("ip", "host")))))
                            addresses = {value for key_type, value in keys if key_type == "ip"}
                            for key_type, value in keys:
                                if key_type != "host":
                                    continue
                                hosts = list(db.scalars(self.statement({row["system_id"]}).where(AssetFact.kind.in_(("host", "database")), AssetFact.id.in_(select(AssetKey.fact_id).where(AssetKey.key_type == "host", AssetKey.value == value))).limit(201)))
                                candidates = {value for value in db.scalars(select(AssetKey.value).where(AssetKey.fact_id.in_([host.id for host in hosts]), AssetKey.key_type == "ip"))}
                                if len(hosts) <= 200 and len(candidates) == 1:
                                    addresses.update(candidates)
                                elif candidates:
                                    step.setdefault("warnings", []).append({"code": "AMBIGUOUS_HOSTNAME", "host": value, "system_id": row["system_id"]})
                            for address in addresses:
                                if not self.runs.get(row["system_id"]):
                                    continue
                                found, warnings = associated_facts(db, address, self.scope_for(row["system_id"]), call.target, limit=1001)
                                step.setdefault("warnings", []).extend(warnings)
                                links.update({entry["id"]: entry for entry in found})
                            if len(links) > 1000:
                                truncated = True
                                break
                        linked = list(links.values())[:1000]
                    result = self.result(linked, truncated=truncated or previous["truncated"])
                    if call.target == "owner":
                        step.setdefault("warnings", []).append({"code": "SYSTEM_LEVEL_OWNERS", "message": "返回系统级负责人，不代表主机专属主管。"})
            elif call.tool == "progress":
                if call.status not in {"all", "failed", "passed"}:
                    raise ValueError("INVALID_STATUS")
                if len(ids) > 50:
                    raise ValueError("PROGRESS_SYSTEM_LIMIT:请先筛选至50个系统内")
                entries = []
                for system_id in sorted(ids):
                    self.check_budget(check_cancelled=False)
                    if self.runs.get(system_id):
                        scope = self.scope_for(system_id)
                        if call.review_domain:
                            if call.review_domain not in {"B", "M", "S", "S-OS"}:
                                raise ValueError("INVALID_DOMAIN")
                            if self.scope.get("review_domain") not in (None, "all", call.review_domain):
                                continue
                            from services.domain_catalog import stored_review_domain
                            scope["run_ids"] = [run.id for run in db.scalars(select(ReviewRun).where(ReviewRun.id.in_(scope["run_ids"]))) if stored_review_domain(run.review_domain, run.domain) == call.review_domain]
                            scope["review_domain"] = call.review_domain
                            if not scope["run_ids"]:
                                continue
                        entry = progress_result(db, system_id, scope)
                        passed = bool(entry["progress"]) and all(domain["status"] == "passed" for domain in entry["progress"])
                        if call.status == "all" or (passed if call.status == "passed" else not passed):
                            entries.append(entry)
                result = self.result([], system_ids=[entry["system_id"] for entry in entries], progress=entries, status_filter=call.status)
            else:
                raise ValueError("INVALID_TOOL")
        self.check_budget()
        self.results[call.id] = result
        step.update({"rows": len(result["records"]), "systems": len(result["system_ids"]), "truncated": result["truncated"]})
        return self.preview(call.id)

    def preview(self, identifier):
        result = self.results[identifier]
        summary = {key: result[key][:30] if isinstance(result[key], list) else result[key] for key in ("fields", "groups", "systems", "kind_counts") if key in result}
        if "field_catalog" in result:
            summary["field_catalog"] = result["field_catalog"]
        if "progress" in result:
            summary["progress"] = [{"system_id": entry["system_id"], "system_name": self.systems[entry["system_id"]]["name"], "answer": entry["answer"][:1000]} for entry in result["progress"][:20]]
            summary["citation"] = {"result_id": identifier}
            summary["matched_system_count"] = len(result["system_ids"])
            summary["status_filter"] = result["status_filter"]
        return {"id": identifier, "total_returned": len(result["records"]), "truncated": result["truncated"], "system_ids": result["system_ids"][:50], "records": [{**{key: row[key] for key in ("id", "kind", "name", "system_id", "system_name", "review_domain")}, "values": {key: str(value)[:500] if isinstance(value, (str, list, dict)) else value for key, value in list(row["values"].items())[:40]}} for row in result["records"][:30]], **summary, "warnings": self.steps[-1].get("warnings", [])}
