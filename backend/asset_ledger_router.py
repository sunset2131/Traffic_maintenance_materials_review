"""Fixed-schema authoritative asset ledger API."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from db.models import ReviewRun, System
from db.session import SessionLocal
from services.asset_ledger.registry import REGISTRY_VERSION, TABLES, allowed_tables
from services.asset_ledger.sync import enqueue_sync
from services.asset_ledger import validation
from services.domain_catalog import normalize_review_domain

router = APIRouter(prefix="/asset-ledger", tags=["资产台账"])

HistorySource = Literal["import", "api", "direct"]
HistoryOperation = Literal[
    "import_insert", "import_update", "import_inactivate", "import_delete",
    "api_insert", "api_update", "api_inactivate", "api_delete",
    "direct_insert", "direct_update", "direct_inactivate", "direct_delete",
]


def _history_time(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


HistoryTime = Annotated[datetime, AfterValidator(_history_time)]


class WriteInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=0, strict=True)
    operator: str = Field(min_length=1, max_length=200)
    source_system: str = Field(min_length=1, max_length=200)
    reason: str = Field(min_length=1, max_length=1000)
    request_id: str | None = Field(None, max_length=128)
    changes: dict[str, str | None] = Field(default_factory=dict, max_length=64)

    @field_validator("operator", "source_system", "reason")
    @classmethod
    def nonblank(cls, value):
        if not value.strip():
            raise ValueError("审计信息不能为空白。")
        return value.strip()

    @field_validator("changes")
    @classmethod
    def bounded_changes(cls, value):
        if any(content is not None and len(content) > 20000 for content in value.values()):
            raise ValueError("单字段最长 20000 字符。")
        return value


def _error(status, code, message):
    raise HTTPException(status, detail={"code": code, "message": message})


def _postgres(db):
    if db.get_bind().dialect.name != "postgresql":
        _error(503, "ASSET_LEDGER_REQUIRES_POSTGRESQL", "正式资产台账仅支持 PostgreSQL。")
    available = db.execute(text("SELECT to_regclass('asset.asset_ledger_workbook_instances') IS NOT NULL AND to_regclass('asset.asset_change_history') IS NOT NULL")).scalar_one()
    if not available:
        _error(503, "ASSET_LEDGER_SCHEMA_NOT_READY", "资产台账数据库结构尚未升级，请先执行数据库迁移。")


def _domain(domain):
    try:
        return normalize_review_domain(domain)
    except ValueError:
        _error(422, "ASSET_DOMAIN_INVALID", "材料域必须为 B、M、S 或 S-OS。")


def _table(domain, code):
    item = allowed_tables(domain).get(code)
    if item is None:
        _error(422, "ASSET_TABLE_NOT_ALLOWED", "清单代码不适用于该材料域。")
    return item


def _audit(db, payload):
    for key, value in {"app.operator": payload.operator, "app.source_system": payload.source_system,
                       "app.reason": payload.reason, "app.request_id": payload.request_id or uuid4().hex,
                       "app.source_type": "api", "app.expected_version": str(payload.expected_version)}.items():
        db.execute(text("SELECT set_config(:key,:value,true)"), {"key": key, "value": value})


@router.get("/table-catalog")
def catalog(domain: str = "S"):
    category = _domain(domain)
    return {"registry_version": REGISTRY_VERSION, "domain": category, "tables": [
        {"table_code": code, "table_name": item["label"], "sql_table": "asset." + item["table"], "sheet": item["sheet"],
         "sheet_aliases": list(validation.K8S_SHEETS) if code == "k8s_service" else [item["sheet"]],
         "validation_rules": validation.catalog_validation_rules(code),
         "fields": [{"field_code": column, "label": header, "sql_type": "TEXT", "filterable": True,
                     "writable": not (code == "system_profile" and column == "system_name"), "sensitive": False}
                    for header, column in item["fields"]], "business_keys": list(item["keys"])}
        for code, item in allowed_tables(category).items()]}


@router.get("/systems/{system_id}/domains/{review_domain}/tables")
def list_tables(system_id: int, review_domain: str):
    category = _domain(review_domain)
    with SessionLocal() as db:
        _postgres(db)
        if db.get(System, system_id) is None:
            _error(404, "SYSTEM_NOT_FOUND", "系统不存在。")
        found = {row["table_code"]: dict(row) for row in db.execute(text("SELECT * FROM asset.asset_ledger_workbook_instances WHERE system_id=:system AND review_domain=:domain"), {"system": system_id, "domain": category}).mappings()}
        items = []
        for code, item in allowed_tables(category).items():
            state = found.get(code, {})
            count = db.execute(text(f'SELECT count(*) FROM asset."{item["table"]}" WHERE system_id=:system AND review_domain=:domain AND record_status=\'active\''), {"system": system_id, "domain": category}).scalar_one()
            items.append({"table_code": code, "table_name": item["label"], "record_count": count,
                          "instance_status": state.get("status", "not_created"), "last_synced_run_id": state.get("last_synced_run_id"),
                          "source_run_id": state.get("source_run_id"), "source_file": state.get("source_file"),
                          "source_sheet": state.get("source_sheet"), "last_error": state.get("error_code"),
                          "error_detail": json.loads(state["error_detail_json"]) if state.get("error_detail_json") else None,
                          "updated_at": state.get("updated_at")})
        return {"system_id": system_id, "review_domain": category, "items": items}


@router.get("/systems/{system_id}/domains/{review_domain}/tables/{table_code}/records")
def records(system_id: int, review_domain: str, table_code: str, offset: int = Query(0, ge=0, le=10000000), limit: int = Query(100, ge=1, le=500), keyword: str = Query("", max_length=200), include_inactive: bool = False):
    category = _domain(review_domain)
    item = _table(category, table_code)
    where = "system_id=:system AND review_domain=:domain"
    params = {"system": system_id, "domain": category, "limit": limit, "offset": offset}
    if not include_inactive:
        where += " AND record_status='active'"
    if keyword:
        params["keyword"] = "%" + keyword.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        where += " AND (" + " OR ".join(f'"{field}" ILIKE :keyword' for _, field in item["fields"]) + ")"
    table = f'asset."{item["table"]}"'
    with SessionLocal() as db:
        _postgres(db)
        total = db.execute(text(f"SELECT count(*) FROM {table} WHERE {where}"), params).scalar_one()
        rows = db.execute(text(f"SELECT * FROM {table} WHERE {where} ORDER BY id LIMIT :limit OFFSET :offset"), params).mappings().all()
        return {"items": [dict(row) for row in rows], "total": total, "offset": offset, "limit": limit}


@router.get("/history")
def history(
    system_id: int | None = None,
    review_domain: str | None = None,
    table_code: str | None = None,
    record_id: int | None = None,
    field_code: str | None = None,
    operator: str | None = Query(None, max_length=200),
    from_time: HistoryTime | None = Query(None, alias="from"),
    to_time: HistoryTime | None = Query(None, alias="to"),
    offset: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    source_type: list[HistorySource] | None = Query(None),
    operation: list[HistoryOperation] | None = Query(None),
    request_id: str | None = Query(None, max_length=200),
):
    if table_code and (table_code not in TABLES or (review_domain and table_code not in allowed_tables(_domain(review_domain)))):
        _error(422, "ASSET_TABLE_NOT_ALLOWED", "未知清单代码或清单不适用于该材料域。")
    clauses, params = [], {"offset": offset, "limit": limit}
    for key, value in (("system_id", system_id), ("review_domain", _domain(review_domain) if review_domain else None), ("table_code", table_code), ("record_id", record_id), ("field_code", field_code), ("operator", operator), ("request_id", request_id)):
        if value is not None:
            clauses.append(f'"{key}"=:{key}')
            params[key] = value
    for key, values in (("source_type", source_type), ("operation", operation)):
        if values:
            placeholders = []
            for index, value in enumerate(dict.fromkeys(values)):
                parameter = f"{key}_{index}"
                placeholders.append(":" + parameter)
                params[parameter] = value
            clauses.append(f'"{key}" IN ({",".join(placeholders)})')
    if from_time:
        clauses.append("created_at>=:from_time")
        params["from_time"] = from_time
    if to_time:
        clauses.append("created_at<=:to_time")
        params["to_time"] = to_time
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    with SessionLocal() as db:
        _postgres(db)
        total = db.execute(text("SELECT count(*) FROM asset.asset_change_history" + where), params).scalar_one()
        rows = db.execute(text("SELECT * FROM asset.asset_change_history" + where + " ORDER BY created_at DESC,id DESC LIMIT :limit OFFSET :offset"), params).mappings().all()
        items = []
        for row in rows:
            item = dict(row)
            item["table_name"] = TABLES.get(row["table_code"], {}).get("label", row["table_code"])
            item["created_at"] = _history_time(row["created_at"]).astimezone(timezone.utc)
            items.append(item)
        return {"items": items, "total": total, "offset": offset, "limit": limit}


@router.get("/sync-status/{system_id}/{review_domain}")
def sync_status(system_id: int, review_domain: str):
    category = _domain(review_domain)
    with SessionLocal() as db:
        _postgres(db)
        jobs = db.execute(text("SELECT run_id,status,attempt_count,error_code,updated_at FROM asset.asset_ledger_sync_jobs WHERE system_id=:system AND review_domain=:domain ORDER BY id DESC LIMIT 50"), {"system": system_id, "domain": category}).mappings().all()
    return {**list_tables(system_id, category), "jobs": [dict(row) for row in jobs]}


@router.post("/sync/{system_id}/{review_domain}", status_code=202)
def sync(system_id: int, review_domain: str):
    category = _domain(review_domain)
    with SessionLocal() as db:
        _postgres(db)
        run = db.execute(text("SELECT id FROM review_runs WHERE system_id=:system AND coalesce(review_domain,domain)=:domain ORDER BY run_no DESC,id DESC LIMIT 1"), {"system": system_id, "domain": category}).first()
        if run is None:
            _error(404, "REVIEW_RUN_NOT_FOUND", "未找到该系统和材料域的审核轮次。")
        result = enqueue_sync(db, db.get(ReviewRun, run.id), force=True)
        db.commit()
        return {"run_id": run.id, **result}


def _write(system_id, domain, code, record_id, payload, operation):
    category = _domain(domain)
    item = _table(category, code)
    writable = {column for _, column in item["fields"] if not (code == "system_profile" and column == "system_name")}
    if payload.changes.keys() - writable or (operation != "inactivate" and not payload.changes) or (operation == "inactivate" and payload.changes):
        _error(422, "ASSET_FIELD_NOT_WRITABLE", "请仅提供允许修改的业务字段；失效请求不携带 changes。")
    if operation == "insert" and payload.expected_version != 0:
        _error(409, "ASSET_VERSION_CONFLICT", "新增记录 expected_version 必须为 0。")
    if operation != "insert" and payload.expected_version < 1:
        _error(409, "ASSET_VERSION_CONFLICT", "更新或失效必须提供当前版本。")
    request_id = payload.request_id or uuid4().hex
    canonical = json.dumps([system_id, category, code, record_id, operation, payload.model_dump(exclude={"request_id"})], sort_keys=True, ensure_ascii=False)
    fingerprint = hashlib.sha256(canonical.encode()).hexdigest()
    table = f'asset."{item["table"]}"'
    with SessionLocal() as db:
        _postgres(db)
        try:
            db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key,0))"), {"key": "asset-request:" + request_id})
            old = db.execute(text("SELECT request_hash,response_json FROM asset.asset_write_requests WHERE request_id=:key"), {"key": request_id}).first()
            if old:
                if old.request_hash != fingerprint:
                    _error(409, "ASSET_REQUEST_ID_REUSED", "同一 request_id 不能用于不同请求。")
                return json.loads(old.response_json)
            from services.review_domain_lock import lock_domain
            from services.review_domain_state import run_domain_condition
            lock_domain(db, system_id, category)
            system = db.get(System, system_id)
            if system is None:
                _error(404, "SYSTEM_NOT_FOUND", "系统不存在。")
            any_run = db.scalar(select(ReviewRun.id).where(ReviewRun.system_id == system_id).limit(1))
            if any_run is not None and db.scalar(select(ReviewRun.id).where(
                ReviewRun.system_id == system_id, run_domain_condition(category),
            ).limit(1)) is None:
                _error(409, "ASSET_REVIEW_DOMAIN_INACTIVE", "该系统已无此材料域，请刷新域列表后重新操作。")
            payload.request_id = request_id
            _audit(db, payload)
            data = dict(payload.changes)
            if operation in {"insert", "update"}:
                target = dict(data)
                if operation == "update":
                    existing = db.execute(text(f"SELECT * FROM {table} WHERE id=:id AND system_id=:system AND review_domain=:domain FOR UPDATE"),
                                          {"id": record_id, "system": system_id, "domain": category}).mappings().first()
                    if existing is None or existing["version"] != payload.expected_version:
                        _error(409, "ASSET_VERSION_CONFLICT", "记录不存在或版本已变化，请重新读取后再修改。")
                    target = {**existing, **data}
                elif code == "system_profile":
                    target["system_name"] = system.system_alias or system.system_name
                violations, _ = validation.validate_record(code, target, allowed_domains=("S" if category == "S-OS" else category,), current=True)
                if violations:
                    raise HTTPException(status_code=422, detail={"code": "ASSET_RECORD_VALIDATION_FAILED",
                                        "message": validation.summarize(violations)["summary"], "violations": violations})
            if operation == "insert":
                data.update(system_id=system_id, review_domain=category)
                names = ",".join('"' + column + '"' for column in data)
                values = ",".join(":" + column for column in data)
                result = db.execute(text(f"INSERT INTO {table} ({names}) VALUES ({values}) RETURNING *"), data).mappings().one()
            else:
                assignments = "record_status='inactive'" if operation == "inactivate" else ",".join(f'"{column}"=:{column}' for column in data)
                result = db.execute(text(f"UPDATE {table} SET {assignments} WHERE id=:id AND system_id=:system AND review_domain=:domain AND version=:expected RETURNING *"), {**data, "id": record_id, "system": system_id, "domain": category, "expected": payload.expected_version}).mappings().first()
                if result is None:
                    _error(409, "ASSET_VERSION_CONFLICT", "记录不存在或版本已变化，请重新读取后再修改。")
            count = db.execute(text("SELECT count(*) FROM asset.asset_change_history WHERE request_id=:request AND table_code=:code AND record_id=:id"), {"request": payload.request_id, "code": code, "id": result["id"]}).scalar_one()
            response = {**dict(result), "history_count": count}
            encoded = json.dumps(response, ensure_ascii=False, default=str)
            db.execute(text("INSERT INTO asset.asset_write_requests(request_id,request_hash,response_json) VALUES (:key,:hash,:response)"), {"key": request_id, "hash": fingerprint, "response": encoded})
            db.commit()
            return json.loads(encoded)
        except HTTPException:
            db.rollback()
            raise
        except IntegrityError:
            db.rollback()
            _error(409, "ASSET_RECORD_CONFLICT", "业务键重复或数据约束不满足。")
        except DBAPIError as error:
            db.rollback()
            state = getattr(error.orig, "sqlstate", "")
            if state == "40001":
                _error(409, "ASSET_VERSION_CONFLICT", "版本已变化，请重新读取。")
            if state in {"55P03", "57014"}:
                _error(503, "ASSET_LEDGER_BUSY", "台账正在更新，请稍后重试。")
            _error(503, "ASSET_LEDGER_WRITE_FAILED", "写入未完成，事务已回滚，请检查数据库结构和权限。")


@router.post("/systems/{system_id}/domains/{review_domain}/tables/{table_code}/records", status_code=201)
def create_record(system_id: int, review_domain: str, table_code: str, payload: WriteInput):
    return _write(system_id, review_domain, table_code, None, payload, "insert")


@router.patch("/systems/{system_id}/domains/{review_domain}/tables/{table_code}/records/{record_id}")
def update_record(system_id: int, review_domain: str, table_code: str, record_id: int, payload: WriteInput):
    return _write(system_id, review_domain, table_code, record_id, payload, "update")


@router.post("/systems/{system_id}/domains/{review_domain}/tables/{table_code}/records/{record_id}/inactivate")
def inactivate_record(system_id: int, review_domain: str, table_code: str, record_id: int, payload: WriteInput):
    return _write(system_id, review_domain, table_code, record_id, payload, "inactivate")
