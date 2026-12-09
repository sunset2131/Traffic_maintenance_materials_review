"""Scoped read-only API for approved external consumers."""
from __future__ import annotations

import json

from fastapi import APIRouter, HTTPException, Query, Request
from sqlalchemy import func, select, text

from db.models import ReviewItem, ReviewRun, System
from db.session import SessionLocal
from services.asset_common import scrub
from services.asset_ledger.registry import allowed_tables
from services.domain_catalog import normalize_review_domain, stored_review_domain
from services.review_domain_state import latest_run_ids, run_domain_condition
from services.review_store import get_system_review_summary


router = APIRouter(prefix="/integration/v1", tags=["外部只读集成"])
SCHEMA_VERSION = 1
MAX_PAGE_SIZE = 200
MAX_OFFSET = 1_000_000
HIDDEN_TABLES = {"os_host_account", "user_plan"}
HIDDEN_FIELDS = {
    "private_key_file_path", "certificate_file_path", "vendor_contact", "department_owner",
    "operations_owner", "os_vendor_contact", "owner_contact", "owner_email",
    "outsourced_owner_contact", "outsourced_owner_email", "database_user", "handler",
    "renewal_owner", "partner_contact", "partner_contact_phone", "mobile_owner",
    "mobile_owner_phone", "account_name", "user_id_text", "primary_group", "group_id_text",
    "associated_groups", "home_path",
}


def _scope(request: Request, system_id: int, domain: str | None = None):
    scope = getattr(request.state, "integration_scope", None)
    if scope is None:
        return
    if (scope["system_ids"] is not None and system_id not in scope["system_ids"]
            or domain is not None and domain not in scope["domains"]):
        raise HTTPException(404, detail={"code": "INTEGRATION_RESOURCE_NOT_FOUND", "message": "资源不存在。"})


def _domain(value: str):
    try:
        return normalize_review_domain(value)
    except ValueError:
        raise HTTPException(422, detail={"code": "INTEGRATION_DOMAIN_INVALID", "message": "材料域必须为 B、M、S 或 S-OS。"}) from None


def _system(db, system_id: int):
    row = db.get(System, system_id)
    if row is None:
        raise HTTPException(404, detail={"code": "INTEGRATION_RESOURCE_NOT_FOUND", "message": "资源不存在。"})
    return row


def _run_payload(run: ReviewRun):
    return {
        "review_run_id": run.id,
        "system_id": run.system_id,
        "review_domain": stored_review_domain(run.review_domain, run.domain),
        "run_no": run.run_no,
        "domain_run_no": run.domain_run_no or run.run_no,
        "review_type": run.review_type,
        "status": run.status,
        "total": run.total,
        "passed": run.passed,
        "failed": run.failed,
        "pass_rate": run.pass_rate,
        "average_score": run.average_score,
        "min_score": run.min_score,
        "max_score": run.max_score,
        "coverage_rate": run.coverage_rate,
        "created_at": run.created_at,
    }


def _run_dict_payload(run: dict):
    return {
        "review_run_id": run["id"],
        "system_id": run["system_id"],
        "review_domain": run["review_domain"],
        "run_no": run["run_no"],
        "domain_run_no": run["domain_run_no"],
        "review_type": run["review_type"],
        "status": run["status"],
        "total": run["total"],
        "passed": run["passed"],
        "failed": run["failed"],
        "pass_rate": run["pass_rate"],
        "average_score": run["average_score"],
        "min_score": run["min_score"],
        "max_score": run["max_score"],
        "coverage_rate": run["coverage_rate"],
        "created_at": run["created_at"],
    }


def _summary_payload(db, system_id: int, domain: str):
    result = get_system_review_summary(db, system_id, domain)
    if result is None:
        raise HTTPException(404, detail={"code": "INTEGRATION_RESOURCE_NOT_FOUND", "message": "资源不存在。"})
    return {
        "schema_version": SCHEMA_VERSION,
        "system_id": system_id,
        "review_domain": domain,
        "review_domains": result["review_domains"],
        "status": result["status"],
        "total": result["total"],
        "passed": result["passed"],
        "failed": result["failed"],
        "warning_count": result["warning_count"],
        "average_score": result["average_score"],
        "pass_rate": round(result["passed"] / result["total"], 4) if result["total"] else None,
        "coverage_rate": result["coverage_rate"],
        "latest_review": _run_dict_payload(result["domains"][0]) if result["domains"] else None,
    }


@router.get("/systems")
def list_integrated_systems(
    request: Request,
    review_domain: str | None = None,
    offset: int = Query(0, ge=0, le=MAX_OFFSET),
    limit: int = Query(100, ge=1, le=MAX_PAGE_SIZE),
):
    domain = _domain(review_domain) if review_domain else None
    scope = getattr(request.state, "integration_scope", None)
    if domain and scope is not None and domain not in scope["domains"]:
        raise HTTPException(404, detail={"code": "INTEGRATION_RESOURCE_NOT_FOUND", "message": "资源不存在。"})
    with SessionLocal() as db:
        statement = select(System)
        if scope is not None and scope["system_ids"] is not None:
            statement = statement.where(System.id.in_(scope["system_ids"]))
        if domain:
            statement = statement.where(System.id.in_(select(ReviewRun.system_id).where(run_domain_condition(domain))))
        total = db.scalar(select(func.count()).select_from(statement.subquery())) or 0
        systems = db.scalars(statement.order_by(System.id).offset(offset).limit(limit)).all()
        items = []
        for system in systems:
            system_runs = db.scalars(select(ReviewRun).where(ReviewRun.system_id == system.id)).all()
            domains = sorted({stored_review_domain(run.review_domain, run.domain) for run in system_runs}
                             or {stored_review_domain(None, system.domain)})
            if scope is not None:
                domains = [item for item in domains if item in scope["domains"]]
            if domain:
                domains = [item for item in domains if item == domain]
            latest = {}
            for item_domain in domains:
                summary = _summary_payload(db, system.id, item_domain)
                latest[item_domain] = summary["latest_review"]
            items.append({
                "system_id": system.id,
                "system_name": system.system_name,
                "display_name": system.system_alias or system.system_name,
                "review_domains": domains,
                "latest_reviews": latest,
            })
        return {"schema_version": SCHEMA_VERSION, "items": items, "total": total, "offset": offset, "limit": limit}


@router.get("/systems/{system_id}")
def get_integrated_system(system_id: int, request: Request):
    _scope(request, system_id)
    scope = getattr(request.state, "integration_scope", None)
    with SessionLocal() as db:
        system = _system(db, system_id)
        domains = sorted({stored_review_domain(run.review_domain, run.domain) for run in db.scalars(
            select(ReviewRun).where(ReviewRun.system_id == system_id)
        )})
        if not domains:
            domains = [stored_review_domain(None, system.domain)]
        if scope is not None:
            domains = [domain for domain in domains if domain in scope["domains"]]
        latest = {domain: _summary_payload(db, system_id, domain) for domain in domains}
        return {
            "schema_version": SCHEMA_VERSION,
            "system_id": system.id,
            "system_name": system.system_name,
            "display_name": system.system_alias or system.system_name,
            "review_domains": domains,
            "latest_reviews": latest,
        }


@router.get("/systems/{system_id}/domains/{review_domain}/review-summary")
def get_integrated_review_summary(system_id: int, review_domain: str, request: Request):
    domain = _domain(review_domain)
    _scope(request, system_id, domain)
    with SessionLocal() as db:
        _system(db, system_id)
        return _summary_payload(db, system_id, domain)


@router.get("/systems/{system_id}/domains/{review_domain}/review-runs")
def list_integrated_review_runs(
    system_id: int,
    review_domain: str,
    request: Request,
    offset: int = Query(0, ge=0, le=MAX_OFFSET),
    limit: int = Query(100, ge=1, le=MAX_PAGE_SIZE),
):
    domain = _domain(review_domain)
    _scope(request, system_id, domain)
    with SessionLocal() as db:
        _system(db, system_id)
        statement = select(ReviewRun).where(ReviewRun.system_id == system_id, run_domain_condition(domain))
        total = db.scalar(select(func.count()).select_from(statement.subquery())) or 0
        runs = db.scalars(statement.order_by(ReviewRun.run_no.desc(), ReviewRun.id.desc()).offset(offset).limit(limit)).all()
        return {"schema_version": SCHEMA_VERSION, "system_id": system_id, "review_domain": domain,
                "items": [_run_payload(run) for run in runs], "total": total, "offset": offset, "limit": limit}


@router.get("/systems/{system_id}/domains/{review_domain}/review-runs/{run_id}")
def get_integrated_review_run(system_id: int, review_domain: str, run_id: int, request: Request):
    domain = _domain(review_domain)
    _scope(request, system_id, domain)
    with SessionLocal() as db:
        run = db.get(ReviewRun, run_id)
        if run is None or run.system_id != system_id or stored_review_domain(run.review_domain, run.domain) != domain:
            raise HTTPException(404, detail={"code": "INTEGRATION_RESOURCE_NOT_FOUND", "message": "资源不存在。"})
        return {"schema_version": SCHEMA_VERSION, **_run_payload(run)}


@router.get("/systems/{system_id}/domains/{review_domain}/review-runs/{run_id}/items")
def list_integrated_review_items(
    system_id: int,
    review_domain: str,
    run_id: int,
    request: Request,
    offset: int = Query(0, ge=0, le=MAX_OFFSET),
    limit: int = Query(100, ge=1, le=MAX_PAGE_SIZE),
):
    domain = _domain(review_domain)
    _scope(request, system_id, domain)
    with SessionLocal() as db:
        run = db.get(ReviewRun, run_id)
        if run is None or run.system_id != system_id or stored_review_domain(run.review_domain, run.domain) != domain:
            raise HTTPException(404, detail={"code": "INTEGRATION_RESOURCE_NOT_FOUND", "message": "资源不存在。"})
        statement = select(ReviewItem).where(ReviewItem.run_id == run_id, ReviewItem.system_id == system_id)
        total = db.scalar(select(func.count()).select_from(statement.subquery())) or 0
        rows = db.scalars(statement.order_by(ReviewItem.id).offset(offset).limit(limit)).all()
        items = []
        for item in rows:
            raw = {}
            try:
                raw = json.loads(item.raw_item_json or "{}")
            except (ValueError, TypeError):
                pass
            review_status = raw.get("review_status")
            if review_status not in {"passed", "warning", "failed"}:
                review_status = "passed" if item.passed else "failed"
            items.append({
                "review_item_id": item.id,
                "item_name": item.item_name,
                "score": item.score,
                "pass_threshold": item.pass_threshold,
                "passed": item.passed,
                "score_level": item.score_level,
                "review_status": review_status,
            })
        return {"schema_version": SCHEMA_VERSION, "system_id": system_id, "review_domain": domain,
                "review_run_id": run_id, "items": items, "total": total, "offset": offset, "limit": limit}


def _ledger_ready(db):
    if db.get_bind().dialect.name != "postgresql":
        raise HTTPException(503, detail={"code": "ASSET_LEDGER_REQUIRES_POSTGRESQL", "message": "正式资产台账暂不可用。"})
    ready = db.execute(text("SELECT to_regclass('asset.asset_ledger_workbook_instances') IS NOT NULL")).scalar_one()
    if not ready:
        raise HTTPException(503, detail={"code": "ASSET_LEDGER_SCHEMA_NOT_READY", "message": "正式资产台账暂不可用。"})


def _visible_table(domain: str, table_code: str):
    item = allowed_tables(domain).get(table_code)
    if item is None or table_code in HIDDEN_TABLES:
        raise HTTPException(404, detail={"code": "INTEGRATION_RESOURCE_NOT_FOUND", "message": "资源不存在。"})
    fields = [(header, code) for header, code in item["fields"] if code not in HIDDEN_FIELDS]
    return item, fields


@router.get("/systems/{system_id}/domains/{review_domain}/assets/tables")
def list_integrated_asset_tables(system_id: int, review_domain: str, request: Request):
    domain = _domain(review_domain)
    _scope(request, system_id, domain)
    with SessionLocal() as db:
        _system(db, system_id)
        _ledger_ready(db)
        states = {row["table_code"]: row for row in db.execute(text(
            "SELECT table_code,status,source_run_id,last_synced_run_id,error_code,updated_at "
            "FROM asset.asset_ledger_workbook_instances WHERE system_id=:system AND review_domain=:domain"
        ), {"system": system_id, "domain": domain}).mappings()}
        items = []
        for code, table in allowed_tables(domain).items():
            if code in HIDDEN_TABLES:
                continue
            _table, fields = _visible_table(domain, code)
            count = db.execute(text(
                f'SELECT count(*) FROM asset."{table["table"]}" WHERE system_id=:system AND review_domain=:domain AND record_status=\'active\''
            ), {"system": system_id, "domain": domain}).scalar_one()
            state = states.get(code)
            items.append({"table_code": code, "table_name": table["label"], "record_count": count,
                          "instance_status": state["status"] if state else "not_created",
                          "source_run_id": state["source_run_id"] if state else None,
                          "last_synced_run_id": state["last_synced_run_id"] if state else None,
                          "fields": [{"field_code": field, "label": label} for label, field in fields]})
        return {"schema_version": SCHEMA_VERSION, "system_id": system_id, "review_domain": domain, "items": items}


@router.get("/systems/{system_id}/domains/{review_domain}/assets/tables/{table_code}/records")
def list_integrated_asset_records(
    system_id: int,
    review_domain: str,
    table_code: str,
    request: Request,
    offset: int = Query(0, ge=0, le=MAX_OFFSET),
    limit: int = Query(100, ge=1, le=MAX_PAGE_SIZE),
    keyword: str = Query("", max_length=200),
):
    domain = _domain(review_domain)
    _scope(request, system_id, domain)
    table, fields = _visible_table(domain, table_code)
    columns = [code for _, code in fields]
    where = "system_id=:system AND review_domain=:domain AND record_status='active'"
    params = {"system": system_id, "domain": domain, "offset": offset, "limit": limit}
    if keyword:
        params["keyword"] = "%" + keyword.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        where += " AND (" + " OR ".join(f'"{column}" ILIKE :keyword' for column in columns) + ")"
    sql_table = f'asset."{table["table"]}"'
    selected_columns = ("id", "version", "source_run_id", "source_sheet", "source_row_number", "updated_at", *columns)
    select_clause = ", ".join(f'"{column}"' for column in selected_columns)
    with SessionLocal() as db:
        _system(db, system_id)
        _ledger_ready(db)
        total = db.execute(text(f"SELECT count(*) FROM {sql_table} WHERE {where}"), params).scalar_one()
        rows = db.execute(text(
            f"SELECT {select_clause} FROM {sql_table} WHERE {where} ORDER BY id LIMIT :limit OFFSET :offset"
        ), params).mappings().all()
        items = []
        for row in rows:
            items.append({
                "record_id": row["id"],
                "version": row["version"],
                "source_run_id": row["source_run_id"],
                "source_sheet": row["source_sheet"],
                "source_row_number": row["source_row_number"],
                "updated_at": row["updated_at"],
                "fields": {column: str(scrub(row[column]))[:5000] if row[column] is not None else None for column in columns},
            })
        return {"schema_version": SCHEMA_VERSION, "system_id": system_id, "review_domain": domain,
                "table_code": table_code, "items": items, "total": total, "offset": offset, "limit": limit}
