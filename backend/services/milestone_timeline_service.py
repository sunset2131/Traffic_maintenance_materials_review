"""Read-only aggregation of review tasks and review runs into milestones."""
from __future__ import annotations

import json
import logging
from base64 import urlsafe_b64decode, urlsafe_b64encode
from binascii import Error as Base64Error
from datetime import UTC, datetime

from sqlalchemy import String, case, cast, func, literal, or_, select, union_all
from sqlalchemy.orm import Session, load_only

from db.models import ReviewItem, ReviewMilestoneSummary, ReviewRun, ReviewTask, System
from services.domain_catalog import REVIEW_DOMAINS, category_fields, normalize_review_domain_filter, stored_review_domain, system_domain_fields
from services.material_privacy import redact_material_text
from services.milestone_summary_service import build_milestone_facts
from services.review_domain_state import run_domain_condition

logger = logging.getLogger(__name__)
FEED_WINDOW = 1000


class MilestoneFeedError(ValueError):
    pass


def _event_queries(system_id=None, category=None, processing_status=None, review_status=None, summary_status=None, *, facts=False):
    run_columns = [
        ReviewRun.id, ReviewRun.system_id, ReviewRun.run_no, ReviewRun.domain_run_no,
        ReviewRun.review_type, ReviewRun.source_file_name, ReviewRun.status,
        ReviewRun.domain, ReviewRun.review_domain, ReviewRun.created_at,
    ]
    if facts:
        run_columns.append(ReviewRun.merged_report_json)
    task_columns = load_only(
        ReviewTask.id, ReviewTask.system_id, ReviewTask.review_run_id, ReviewTask.status,
        ReviewTask.source_file_name, ReviewTask.created_at, ReviewTask.started_at, ReviewTask.finished_at,
        ReviewTask.error_code, ReviewTask.error_message, ReviewTask.requested_domain, ReviewTask.requested_review_domain,
    )
    system_columns = load_only(System.id, System.system_name, System.system_alias, System.domain, System.review_domain, System.review_domains_json)
    run_query = (
        select(ReviewRun, System, ReviewMilestoneSummary, ReviewTask)
        .options(
            load_only(*run_columns), task_columns, system_columns,
            load_only(ReviewMilestoneSummary.id, ReviewMilestoneSummary.status, ReviewMilestoneSummary.summary_text,
                      ReviewMilestoneSummary.error_code, ReviewMilestoneSummary.error_summary),
        )
        .join(System, System.id == ReviewRun.system_id)
        .outerjoin(ReviewMilestoneSummary, ReviewMilestoneSummary.review_run_id == ReviewRun.id)
        .outerjoin(ReviewTask, ReviewTask.review_run_id == ReviewRun.id)
    )
    task_query = (
        select(ReviewTask, System).options(task_columns, system_columns)
        .outerjoin(System, System.id == ReviewTask.system_id)
        .where(ReviewTask.review_run_id.is_(None))
    )
    if system_id is not None:
        run_query = run_query.where(ReviewRun.system_id == system_id)
        task_query = task_query.where(ReviewTask.system_id == system_id)
    if category not in (None, "all"):
        run_query = run_query.where(run_domain_condition(category))
        task_query = task_query.where(ReviewTask.requested_review_domain == category)
    if processing_status is not None:
        run_query = run_query.where(func.coalesce(ReviewTask.status, "succeeded") == processing_status)
        task_query = task_query.where(ReviewTask.status == processing_status)
    if review_status is not None:
        run_query = run_query.where(ReviewRun.status == review_status)
        task_query = task_query.where(literal(False))
    if summary_status is not None:
        run_query = run_query.where(func.coalesce(ReviewMilestoneSummary.status, "pending") == summary_status)
        task_query = task_query.where(literal(False))
    return run_query, task_query


def _canonical_category(value):
    return case((value == "BM", "B"), (value == "OS", "S-OS"), else_=value)


def _candidate_keys(run_query, task_query):
    run_category = _canonical_category(func.coalesce(ReviewRun.review_domain, ReviewRun.domain))
    task_category = _canonical_category(func.coalesce(ReviewTask.requested_review_domain, ReviewTask.requested_domain))
    run_keys = run_query.with_only_columns(
        literal("run").label("kind"), ReviewRun.id.label("resource_id"),
        ReviewRun.created_at.label("event_at"), (literal("run:") + cast(ReviewRun.id, String)).label("event_id"),
        ReviewRun.system_id.label("system_id"), run_category.label("category"),
        func.coalesce(ReviewTask.status, "succeeded").label("processing_status"),
        ReviewRun.status.label("review_status"),
        func.coalesce(ReviewMilestoneSummary.status, "pending").label("summary_status"),
        (func.length(func.trim(func.coalesce(ReviewMilestoneSummary.summary_text, ""))) > 0).label("has_summary"),
        maintain_column_froms=True,
    )
    task_keys = task_query.with_only_columns(
        literal("task").label("kind"), ReviewTask.id.label("resource_id"),
        func.coalesce(ReviewTask.finished_at, ReviewTask.started_at, ReviewTask.created_at).label("event_at"),
        (literal("task:") + cast(ReviewTask.id, String)).label("event_id"),
        ReviewTask.system_id.label("system_id"), task_category.label("category"),
        ReviewTask.status.label("processing_status"), literal(None, String).label("review_status"),
        literal(None, String).label("summary_status"), literal(False).label("has_summary"),
        maintain_column_froms=True,
    )
    return union_all(run_keys, task_keys).subquery()


def _read_keys(db, candidates, limit, *, offset=0, anchor=None):
    query = select(candidates).order_by(candidates.c.event_at.desc(), candidates.c.event_id.desc())
    if anchor is not None:
        query = query.where(candidates.c.event_at <= anchor)
    return db.execute(query.offset(offset).limit(limit)).all()


def _materialize(db, queries, run_ids, task_ids, *, facts=False, replacement_task_ids=()):
    run_query, task_query = queries
    events = []
    if run_ids or replacement_task_ids:
        for run, system, summary, task in db.execute(run_query.where(
            or_(ReviewRun.id.in_(run_ids), ReviewTask.id.in_(replacement_task_ids))
        )):
            event = {
                "event_id": f"run:{run.id}", "system": _system_resource(system),
                "task_id": task.id if task else None, "review_run_id": run.id,
                **category_fields(stored_review_domain(run.review_domain, run.domain)),
                "run_no": run.run_no, "domain_run_no": run.domain_run_no or run.run_no,
                "event_at": _iso(run.created_at),
                "source_file_name": run.source_file_name or (task.source_file_name if task else None),
                "processing_status": task.status if task else "succeeded", "review_status": run.status,
                "summary_status": summary.status if summary else "pending",
                "summary_text": summary.summary_text if summary else None,
                "error": _error(task.error_code, task.error_message) if task and task.status == "failed" else _error(summary.error_code, summary.error_summary) if summary and summary.status == "failed" else None,
            }
            if facts:
                try:
                    details = build_milestone_facts(run)
                    event.update({field: details[field] for field in ("passed_items", "failed_items", "warning_items")})
                except Exception:
                    logger.exception("历史里程碑事实解析失败，返回空检查项: run_id=%s", run.id)
            events.append(event)
    if task_ids:
        for task, system in db.execute(task_query.where(ReviewTask.id.in_(task_ids))):
            category = stored_review_domain(task.requested_review_domain, task.requested_domain) if task.requested_review_domain or task.requested_domain else None
            events.append({
                "event_id": f"task:{task.id}", "system": _system_resource(system),
                "task_id": task.id, "review_run_id": None,
                **(category_fields(category) if category else {"domain": None, "review_domain": None, "system_type": None}),
                "run_no": None, "domain_run_no": None,
                "event_at": _iso(task.finished_at or task.started_at or task.created_at),
                "source_file_name": task.source_file_name, "processing_status": task.status,
                "review_status": None, "summary_status": None, "summary_text": None,
                "error": _error(task.error_code, task.error_message) if task.status == "failed" else None,
            })
    for event in events:
        if facts:
            for field in ("passed_items", "failed_items", "warning_items"):
                event.setdefault(field, [])
        else:
            event["has_details"] = event["review_run_id"] is not None
    earliest = datetime.min.replace(tzinfo=UTC)
    return sorted(events, key=lambda event: (
        datetime.fromisoformat(event["event_at"]) if event["event_at"] else earliest, event["event_id"],
    ), reverse=True)


def _events_for_keys(db, queries, keys, *, facts=False):
    return _materialize(
        db, queries, [row.resource_id for row in keys if row.kind == "run"],
        [row.resource_id for row in keys if row.kind == "task"], facts=facts,
    )


def _current_progress(db, system_id, category, *, facts):
    queries = _event_queries(system_id, category, facts=facts)
    candidates = _candidate_keys(*queries)
    ranked = select(
        candidates,
        func.row_number().over(
            partition_by=candidates.c.category, order_by=(candidates.c.event_at.desc(), candidates.c.event_id.desc()),
        ).label("rank"),
    ).subquery()
    keys = db.execute(select(ranked).where(ranked.c.rank == 1)).all()
    events = _events_for_keys(db, queries, keys, facts=facts)
    by_domain = {event["review_domain"]: event for event in events if event["review_domain"] in REVIEW_DOMAINS}
    by_domain = dict(sorted(by_domain.items()))
    return {
        "current": events[0] if events else None, "current_by_domain": by_domain,
        "summary_text": "\n\n".join(
            f"【{domain}】\n{event.get('summary_text') or (event.get('error') or {}).get('message') or event.get('processing_status')}"
            for domain, event in by_domain.items()
        ),
    }


def list_milestones(
    db: Session, *, system_id: int | None = None, limit: int = 50, offset: int = 0,
    processing_status: str | None = None, review_status: str | None = None,
    summary_status: str | None = None, review_domain: str | None = None,
) -> dict | None:
    if system_id is not None and db.get(System, system_id) is None:
        return None
    category = normalize_review_domain_filter(review_domain)
    queries = _event_queries(system_id, category, processing_status, review_status, summary_status, facts=True)
    candidates = _candidate_keys(*queries)
    total = db.scalar(select(func.count()).select_from(candidates)) or 0
    keys = _read_keys(db, candidates, limit, offset=offset)
    response = {"items": _events_for_keys(db, queries, keys, facts=True), "total": total, "limit": limit, "offset": offset}
    if system_id is not None:
        response.update(_current_progress(db, system_id, category, facts=True))
    return response


def _decode_cursor(cursor, scope):
    if not cursor:
        return datetime.utcnow(), None
    try:
        saved_scope, anchor, last_date, event_id = json.loads(urlsafe_b64decode(cursor))
        if saved_scope != scope or not isinstance(event_id, str):
            raise ValueError
        upper, after = datetime.fromisoformat(anchor), datetime.fromisoformat(last_date)
        if upper.tzinfo or after.tzinfo or after > upper:
            raise ValueError
        return upper, (after, event_id)
    except (Base64Error, UnicodeError, ValueError, TypeError) as error:
        raise MilestoneFeedError("进度分页已失效，请重新加载。") from error


def _feed_stats(db, candidates, rows):
    return {
        "total": db.scalar(select(func.count()).select_from(candidates)) or 0,
        "passed": sum(row.review_status == "passed" for row in rows),
        "failed": sum(row.review_status == "failed" or row.processing_status == "failed" for row in rows),
        "systems": len({row.system_id for row in rows if row.system_id is not None}),
        "ready_summaries": sum(row.summary_status == "ready" or row.has_summary for row in rows),
        "pending_summaries": sum(row.summary_status in ("pending", "generating") for row in rows),
        "latest_at": _iso(rows[0].event_at) if rows else None, "window_size": len(rows),
    }


def _search_events(db, events, keyword):
    matches, unresolved = set(), []
    for event in events:
        system = event["system"] or {}
        parts = (system.get("name"), system.get("system_name"), event["source_file_name"], event["summary_text"])
        text = " ".join(part for part in parts if part).lower()
        if keyword in text:
            matches.add(event["event_id"])
        elif event["review_run_id"]:
            unresolved.append((event["event_id"], event["review_run_id"], text))
    if not unresolved:
        return matches

    run_ids = [run_id for _, run_id, _ in unresolved]
    names = {}
    for run_id, name, passed in db.execute(
        select(ReviewItem.run_id, ReviewItem.item_name, ReviewItem.passed)
        .where(ReviewItem.run_id.in_(run_ids)).order_by(ReviewItem.id)
    ):
        names.setdefault(run_id, [])
        if not passed:
            names[run_id].append(redact_material_text(name).strip()[:255] or "未命名检查项")

    # Some imported rounds only have the saved report. Bound the amount of large text read at once.
    legacy = [run_id for run_id in run_ids if run_id not in names]
    for start in range(0, len(legacy), 16):
        query = select(ReviewRun.id, ReviewRun.merged_report_json).where(ReviewRun.id.in_(legacy[start:start + 16]))
        for run_id, report in db.execute(query):
            try:
                data = json.loads(report or "{}")
            except (ValueError, TypeError):
                continue
            checks = data.get("check_results") if isinstance(data, dict) else None
            if isinstance(checks, list):
                names[run_id] = [redact_material_text(str(item.get("item_name") or "")).strip()[:255] or "未命名检查项"
                                 for item in checks if isinstance(item, dict) and item.get("pass") is not True and item.get("passed") is not True]
    for event_id, run_id, text in unresolved:
        if keyword in " ".join(part for part in (text, *names.get(run_id, ())) if part).lower():
            matches.add(event_id)
    return matches


def _split_event_ids(event_ids):
    runs, tasks = set(), set()
    for key in event_ids:
        kind, _, value = key.partition(":")
        if kind not in ("run", "task") or not value.isascii() or not value.isdecimal() or len(value) > 10 or int(value) > 2147483647:
            raise MilestoneFeedError("无效的进度事件标识。")
        (runs if kind == "run" else tasks).add(int(value))
    return runs, tasks


def list_milestone_feed(
    db: Session, *, system_id=None, limit=30, cursor=None, event_ids=(), q="",
    processing_status=None, review_status=None, summary_status=None, review_domain=None,
):
    if system_id is not None and db.get(System, system_id) is None:
        return None
    category = normalize_review_domain_filter(review_domain)
    keyword = q.strip().lower()
    # Global domain selection is applied inside the existing recent-event window.
    queries = _event_queries(system_id, category if system_id is not None else None, processing_status, review_status, summary_status)
    candidates = _candidate_keys(*queries)
    if event_ids:
        if cursor or len(event_ids) > 30:
            raise MilestoneFeedError("刷新进度时请指定最多 30 个事件，且无需分页游标。")
        run_ids, task_ids = _split_event_ids(event_ids)
        events = _materialize(db, queries, run_ids, task_ids, replacement_task_ids=task_ids)
        if category not in (None, "all"):
            events = [event for event in events if event["review_domain"] == category]
        if keyword:
            matching = _search_events(db, events, keyword)
            events = [event for event in events if event["event_id"] in matching]
        seen = {event["event_id"] for event in events}
        response = {"items": events, "removed_event_ids": sorted(set(event_ids) - seen)}
    else:
        scope = [system_id, processing_status, review_status, summary_status, category, keyword]
        anchor, after = _decode_cursor(cursor, scope)
        window = _read_keys(db, candidates, FEED_WINDOW, anchor=anchor)
        keys = window
        if category not in (None, "all") and system_id is None:
            keys = [row for row in keys if row.category == category]
        if keyword:
            matching = _search_events(db, _events_for_keys(db, queries, keys), keyword)
            keys = [row for row in keys if row.event_id in matching]
        total = len(keys)
        if after is not None:
            keys = [row for row in keys if (row.event_at, row.event_id) < after]
        page = keys[:limit]
        has_more = len(keys) > limit
        next_cursor = urlsafe_b64encode(json.dumps([
            scope, anchor.isoformat(), page[-1].event_at.isoformat(), page[-1].event_id,
        ]).encode()).decode() if has_more else None
        response = {"items": _events_for_keys(db, queries, page), "total": total, "limit": limit,
                    "has_more": has_more, "next_cursor": next_cursor}
        if system_id is None:
            if any((processing_status, review_status, summary_status)):
                all_candidates = _candidate_keys(*_event_queries())
                response["stats"] = _feed_stats(db, all_candidates, _read_keys(db, all_candidates, FEED_WINDOW, anchor=anchor))
            else:
                response["stats"] = _feed_stats(db, candidates, window)
    if system_id is not None:
        response.update(_current_progress(db, system_id, category, facts=False))
    return response


def get_milestone_event(db: Session, event_id: str, *, system_id=None):
    run_ids, task_ids = _split_event_ids([event_id])
    events = _materialize(db, _event_queries(system_id, facts=True), run_ids, task_ids, facts=True, replacement_task_ids=task_ids)
    return events[0] if events else None


def _system_resource(system: System | None) -> dict | None:
    if system is None:
        return None
    review_domain = stored_review_domain(system.review_domain, system.domain)
    return {
        "id": system.id, "name": system.system_alias or system.system_name, "system_name": system.system_name,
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
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")
