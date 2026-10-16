"""Read-only aggregation of review tasks and review runs into milestones."""
from __future__ import annotations

import logging
import json
from datetime import UTC, datetime

from sqlalchemy import String, cast, func, literal, select, union_all
from sqlalchemy.orm import Session, load_only

from db.models import ReviewMilestoneSummary, ReviewRun, ReviewTask, System
from services.domain_catalog import category_fields, normalize_review_domain_filter, stored_review_domain, system_domain_fields
from services.review_domain_state import run_domain_condition
from services.material_privacy import redact_material_text
from services.milestone_summary_service import build_milestone_facts


logger = logging.getLogger(__name__)


def list_milestones(
    db: Session,
    *,
    system_id: int | None = None,
    limit: int = 50,
    offset: int = 0,
    processing_status: str | None = None,
    review_status: str | None = None,
    summary_status: str | None = None,
    review_domain: str | None = None,
    _include_current: bool = True,
) -> dict | None:
    if system_id is not None and db.get(System, system_id) is None:
        return None
    category_filter = normalize_review_domain_filter(review_domain)

    run_query = (
        select(ReviewRun, System, ReviewMilestoneSummary, ReviewTask)
        .options(load_only(
            ReviewRun.id,
            ReviewRun.system_id,
            ReviewRun.run_no,
            ReviewRun.domain_run_no,
            ReviewRun.review_type,
            ReviewRun.source_file_name,
            ReviewRun.status,
            ReviewRun.domain,
            ReviewRun.review_domain,
            ReviewRun.created_at,
        ))
        .join(System, System.id == ReviewRun.system_id)
        .outerjoin(ReviewMilestoneSummary, ReviewMilestoneSummary.review_run_id == ReviewRun.id)
        .outerjoin(ReviewTask, ReviewTask.review_run_id == ReviewRun.id)
    )
    if system_id is not None:
        run_query = run_query.where(ReviewRun.system_id == system_id)
    if category_filter and category_filter != "all":
        run_query = run_query.where(run_domain_condition(category_filter))
    task_query = (
        select(ReviewTask, System)
        .outerjoin(System, System.id == ReviewTask.system_id)
        .where(ReviewTask.review_run_id.is_(None))
    )
    if system_id is not None:
        task_query = task_query.where(ReviewTask.system_id == system_id)
    if category_filter and category_filter != "all":
        task_query = task_query.where(ReviewTask.requested_review_domain == category_filter)
    if processing_status is not None:
        run_query = run_query.where(func.coalesce(ReviewTask.status, "succeeded") == processing_status)
        task_query = task_query.where(ReviewTask.status == processing_status)
    if review_status is not None:
        run_query = run_query.where(ReviewRun.status == review_status)
        task_query = task_query.where(literal(False))
    if summary_status is not None:
        run_query = run_query.where(func.coalesce(ReviewMilestoneSummary.status, "pending") == summary_status)
        task_query = task_query.where(literal(False))
    run_keys = run_query.with_only_columns(
        literal("run").label("kind"), ReviewRun.id.label("resource_id"),
        ReviewRun.created_at.label("event_at"),
        (literal("run:") + cast(ReviewRun.id, String)).label("event_id"),
        maintain_column_froms=True,
    )
    task_keys = task_query.with_only_columns(
        literal("task").label("kind"), ReviewTask.id.label("resource_id"),
        func.coalesce(ReviewTask.finished_at, ReviewTask.started_at, ReviewTask.created_at).label("event_at"),
        (literal("task:") + cast(ReviewTask.id, String)).label("event_id"),
        maintain_column_froms=True,
    )
    candidates = union_all(run_keys, task_keys).subquery()
    total = db.scalar(select(func.count()).select_from(candidates)) or 0
    keys = db.execute(select(candidates).order_by(candidates.c.event_at.desc(), candidates.c.event_id.desc()).offset(offset).limit(limit)).all()
    run_ids = [row.resource_id for row in keys if row.kind == "run"]
    task_ids = [row.resource_id for row in keys if row.kind == "task"]
    run_rows = db.execute(run_query.where(ReviewRun.id.in_(run_ids))).all() if run_ids else []
    task_rows = db.execute(task_query.where(ReviewTask.id.in_(task_ids))).all() if task_ids else []

    events = []
    for run, system, summary, task in run_rows:
        summary_status_value = summary.status if summary else "pending"
        event = {
            "event_id": f"run:{run.id}",
            "system": _system_resource(system),
            "task_id": task.id if task else None,
            "review_run_id": run.id,
            **category_fields(stored_review_domain(run.review_domain, run.domain)),
            "run_no": run.run_no,
            "domain_run_no": run.domain_run_no or run.run_no,
            "event_at": _iso(run.created_at),
            "source_file_name": run.source_file_name or (task.source_file_name if task else None),
            "processing_status": task.status if task else "succeeded",
            "review_status": run.status,
            "summary_status": summary_status_value,
            "summary_text": summary.summary_text if summary else None,
            "passed_items": None,
            "failed_items": None,
            "error": _error(task.error_code, task.error_message) if task and task.status == "failed" else _error(summary.error_code, summary.error_summary) if summary and summary.status == "failed" else None,
        }
        if _matches(event, processing_status, review_status, summary_status):
            events.append((event, run))

    for task, system in task_rows:
        event_at = task.finished_at or task.started_at or task.created_at
        event = {
            "event_id": f"task:{task.id}",
            "system": _system_resource(system),
            "task_id": task.id,
            "review_run_id": None,
            **(category_fields(stored_review_domain(task.requested_review_domain, task.requested_domain)) if task.requested_review_domain or task.requested_domain else {"domain": None, "review_domain": None, "system_type": None}),
            "run_no": None,
            "domain_run_no": None,
            "event_at": _iso(event_at),
            "source_file_name": task.source_file_name,
            "processing_status": task.status,
            "review_status": None,
            "summary_status": None,
            "summary_text": None,
            "passed_items": [],
            "failed_items": [],
            "error": _error(task.error_code, task.error_message) if task.status == "failed" else None,
        }
        if _matches(event, processing_status, review_status, summary_status):
            events.append((event, None))

    events.sort(key=lambda item: (item[0]["event_at"] or "", item[0]["event_id"]), reverse=True)
    page = []
    for event, run in events:
        if run is not None:
            try:
                facts = build_milestone_facts(run)
                event["passed_items"] = facts["passed_items"]
                event["failed_items"] = facts["failed_items"]
                event["warning_items"] = facts["warning_items"]
            except Exception:
                logger.exception("历史里程碑事实解析失败，返回空检查项: run_id=%s", run.id)
                event["passed_items"] = []
                event["failed_items"] = []
                event["warning_items"] = []
        else:
            event["passed_items"] = []
            event["failed_items"] = []
            event["warning_items"] = []
        page.append(event)
    response = {"items": page, "total": total, "limit": limit, "offset": offset}
    if system_id is not None and _include_current:
        response["current"] = _latest_current_event(db, system_id, category_filter)
        system = db.get(System, system_id)
        domains = json.loads(system.review_domains_json or "[]") or [stored_review_domain(system.review_domain, system.domain)]
        task_domains = db.scalars(select(ReviewTask.requested_review_domain).where(ReviewTask.system_id == system_id, ReviewTask.requested_review_domain.is_not(None)).distinct()).all()
        domains = sorted(set(domains) | set(task_domains))
        if category_filter not in (None, "all"):
            domains = [category_filter]
        response["current_by_domain"] = {domain: event for domain in domains if (event := _latest_current_event(db, system_id, domain)) is not None}
        response["summary_text"] = "\n\n".join(
            f"【{domain}】\n{event.get('summary_text') or (event.get('error') or {}).get('message') or event.get('processing_status')}"
            for domain, event in response["current_by_domain"].items()
        )
    return response


def _latest_current_event(db: Session, system_id: int, review_domain: str | None = None) -> dict | None:
    result = list_milestones(db, system_id=system_id, review_domain=review_domain, limit=1, _include_current=False)
    return result["items"][0] if result and result["items"] else None


def _matches(event, processing_status, review_status, summary_status) -> bool:
    return (
        (processing_status is None or event["processing_status"] == processing_status)
        and (review_status is None or event["review_status"] == review_status)
        and (summary_status is None or event["summary_status"] == summary_status)
    )


def _system_resource(system: System | None) -> dict | None:
    if system is None:
        return None
    review_domain = stored_review_domain(system.review_domain, system.domain)
    return {
        "id": system.id,
        "name": system.system_alias or system.system_name,
        "system_name": system.system_name,
        **category_fields(review_domain),
        **system_domain_fields(json.loads(system.review_domains_json or "[]") or [review_domain]),
    }


def _error(code, message):
    if not code and not message:
        return None
    safe_message = redact_material_text(str(message or "处理失败。"))[:500]
    return {"code": str(code or "MILESTONE_ERROR")[:64], "message": safe_message}


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.isoformat().replace("+00:00", "Z")
