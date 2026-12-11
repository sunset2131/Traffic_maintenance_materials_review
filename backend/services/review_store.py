"""
Persistence service for review results.
"""
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import JSON, case, cast, func, select
from sqlalchemy.orm import Session, defer

from config import MATERIAL_PRIVACY_REDACTION_ENABLED, setting
from db.models import ReviewItem, ReviewRun, System

from .material_privacy import redact_material_payload, redact_material_report
from .milestone_summary_service import ensure_milestone_summary
from .workbook_extraction_service import stage_inherited_extractions, stage_run_extractions

from .system_service import (
    build_anonymous_system_name,
    build_system_key,
    is_unknown_system_name,
    normalize_system_alias,
    normalize_system_name,
)
from .domain_catalog import category_fields, normalize_domain_filter, normalize_review_domain, normalize_review_domain_filter, normalize_type_filter, stored_review_domain, system_domain_fields
from .system_identity import SystemIdentityError, name_conflicts
from .review_domain_state import latest_run_ids, run_domain_condition


PASS_MESSAGE = "交维材料审核通过"
FAIL_MESSAGE = "交维材料审核未通过，请复审"
FORCE_PASS_MESSAGE = "人工确认通过"


@dataclass(frozen=True)
class PreparedReviewReport:
    report: dict
    json_parts: tuple[str | None, ...]
    item_values: tuple[dict, ...]
    item_json_parts: tuple[tuple[str | None, ...], ...]
    summary_json: str
    identity_name: str


def _json_with_evidence(item: dict, current: bool) -> tuple[str | None, ...]:
    if not current:
        return (_json_dumps(item),)
    content = _json_dumps({key: value for key, value in item.items() if key != "evidence_run_id"})
    return (content[:-1] + ("," if len(content) > 2 else "") + '"evidence_run_id":', None, "}")


def prepare_review_report(report: dict, current_item_names: set[str] | None = None) -> PreparedReviewReport:
    """Copy, redact and encode a report, leaving numeric evidence IDs unbound."""
    safe_report = _report_for_storage(report)
    safe_report.update(category_fields(stored_review_domain(report.get("review_domain"), report.get("domain"))))
    parts = ["{"]
    item_values = []
    item_parts = []
    for position, (key, value) in enumerate(safe_report.items()):
        if position:
            parts.append(",")
        parts.append(_json_dumps(key) + ":")
        if key != "check_results" or value is None:
            parts.append(_json_dumps(value))
            continue
        parts.append("[")
        for item_position, item in enumerate(value or []):
            if item_position:
                parts.append(",")
            current = current_item_names is None or str(item.get("item_name") or "") in current_item_names
            serialized = _json_with_evidence(item, current)
            parts.extend(serialized)
            item_parts.append(serialized)
            item_values.append(_review_item_values(item))
        parts.append("]")
    parts.append("}")
    return PreparedReviewReport(
        safe_report, tuple(parts), tuple(item_values), tuple(item_parts),
        _json_dumps(safe_report.get("summary") or {}),
        str(report.get("system_name") or "未知系统"),
    )


def _bind_report_json(parts: tuple[str | None, ...], run_id: int) -> str:
    """Bind only structural ID slots; material text is never substituted."""
    identity = str(run_id)
    return "".join(identity if part is None else part for part in parts)


def prepare_new_full_report(report: dict, source_file_name: str | None = None) -> PreparedReviewReport:
    system_name = str(report.get("system_name") or "未知系统")
    if is_unknown_system_name(system_name):
        report = {**report, "system_name": build_anonymous_system_name(source_file_name)}
    return prepare_review_report(report)


def save_full_review(
    db: Session,
    report: dict,
    source_file_name: str | None = None,
    source_file_size: int | None = None,
) -> dict:
    """Save a full pipeline report as system, run, and item rows."""
    try:
        system, run = stage_full_review(
            db=db,
            report=report,
            source_file_name=source_file_name,
            source_file_size=source_file_size,
        )
        db.commit()
        db.refresh(system)
        db.refresh(run)
        return _full_review_result(system, run, report)
    except Exception:
        db.rollback()
        raise


def stage_full_review(
    db: Session,
    report: dict,
    source_file_name: str | None = None,
    source_file_size: int | None = None,
    *,
    prepared: PreparedReviewReport | None = None,
) -> tuple[System, ReviewRun]:
    """Stage a new-system full review without committing the transaction."""
    prepared = prepared or prepare_new_full_report(report, source_file_name)
    report = prepared.report
    system_name = prepared.identity_name
    domain = str(report.get("domain") or "未知")
    review_domain = stored_review_domain(report.get("review_domain"), domain)
    domain = category_fields(review_domain)["domain"]
    system = _get_or_create_system(
        db=db,
        system_key=build_system_key(system_name, review_domain),
        system_name=system_name,
        normalized_name=normalize_system_name(system_name),
        domain=domain,
        review_domain=review_domain,
    )
    run = _stage_full_review_to_system(
        db=db,
        system=system,
        report=report,
        source_file_name=source_file_name,
        source_file_size=source_file_size,
        update_system_identity=True,
        prepared=prepared,
    )
    return system, run


def save_full_review_for_system(
    db: Session,
    system_id: int,
    report: dict,
    source_file_name: str | None = None,
    source_file_size: int | None = None,
) -> dict | None:
    """Save a full pipeline report as a new run under an existing system."""
    try:
        staged = stage_full_review_for_system(
            db=db,
            system_id=system_id,
            report=report,
            source_file_name=source_file_name,
            source_file_size=source_file_size,
        )
        if staged is None:
            return None
        system, run = staged
        db.commit()
        db.refresh(system)
        db.refresh(run)
        return _full_review_result(system, run, report)
    except Exception:
        db.rollback()
        raise


def stage_full_review_for_system(
    db: Session,
    system_id: int,
    report: dict,
    source_file_name: str | None = None,
    source_file_size: int | None = None,
    *,
    prepared: PreparedReviewReport | None = None,
) -> tuple[System, ReviewRun] | None:
    """Stage an existing-system full review without committing."""
    system = db.get(System, system_id)
    if system is None:
        return None
    if prepared is None:
        report = {**report, "system_name": system.system_name}
        prepared = prepare_review_report(report)
    run = _stage_full_review_to_system(
        db=db,
        system=system,
        report=report,
        source_file_name=source_file_name,
        source_file_size=source_file_size,
        update_system_identity=False,
        prepared=prepared,
    )
    return system, run


def save_recheck_review(
    db: Session,
    system: System,
    raw_report: dict,
    merged_report: dict,
    target_item_names: list[str],
    source_file_name: str | None = None,
    source_file_size: int | None = None,
) -> dict:
    """Save a recheck run with raw partial report and merged final report."""
    try:
        run = stage_recheck_review(
            db=db,
            system=system,
            raw_report=raw_report,
            merged_report=merged_report,
            target_item_names=target_item_names,
            source_file_name=source_file_name,
            source_file_size=source_file_size,
        )
        db.commit()
        db.refresh(system)
        db.refresh(run)
        return {
            "system": system_to_dict(system),
            "run": run_to_dict(run),
            "report": _report_for_display(merged_report),
            "raw_report": _report_for_display(raw_report),
        }
    except Exception:
        db.rollback()
        raise


def stage_recheck_review(
    db: Session,
    system: System,
    raw_report: dict,
    merged_report: dict,
    target_item_names: list[str],
    source_file_name: str | None = None,
    source_file_size: int | None = None,
    *,
    prepared: PreparedReviewReport | None = None,
    prepared_raw_json: str | None = None,
    prepared_targets_json: str | None = None,
) -> ReviewRun:
    """Stage a merged recheck result without committing."""
    if prepared is None:
        raw_report = _report_for_storage(raw_report)
        current_item_names = {
            str(item.get("item_name") or "")
            for item in raw_report.get("check_results") or [] if isinstance(item, dict)
        }
        prepared = prepare_review_report(merged_report, current_item_names)
        prepared_raw_json = _json_dumps(raw_report)
    elif prepared_raw_json is None:
        prepared_raw_json = _json_dumps(_report_for_storage(raw_report))
    merged_report = prepared.report
    summary = merged_report.get("summary") or {}
    status = _status_from_summary(summary)
    result_message = _result_message(status)
    run_no = _next_run_no(db, system.id)

    run = ReviewRun(
        system_id=system.id,
        run_no=run_no,
        domain_run_no=_next_domain_run_no(db, system.id, stored_review_domain(merged_report.get("review_domain"), merged_report.get("domain") or system.domain)),
        review_type="recheck",
        source_file_name=source_file_name,
        source_file_size=source_file_size,
        status=status,
        result_message=result_message,
        domain=category_fields(stored_review_domain(merged_report.get("review_domain"), merged_report.get("domain") or system.domain))["domain"],
        review_domain=stored_review_domain(merged_report.get("review_domain"), merged_report.get("domain") or system.domain),
        system_name=str(merged_report.get("system_name") or system.system_name),
        total=_to_int(summary.get("total")),
        passed=_to_int(summary.get("passed")),
        failed=_to_int(summary.get("failed")),
        pass_rate=_to_float(summary.get("pass_rate"), 0),
        average_score=_to_optional_float(summary.get("average_score")),
        min_score=_to_optional_float(summary.get("min_score")),
        max_score=_to_optional_float(summary.get("max_score")),
        coverage_rate=_to_optional_float(summary.get("coverage_rate")),
        target_item_names_json=prepared_targets_json if prepared_targets_json is not None else _json_dumps(target_item_names),
        merged_report_json="{}",
        raw_report_json=prepared_raw_json,
    )
    db.add(run)
    db.flush()

    run.merged_report_json = _bind_report_json(prepared.json_parts, run.id)
    run.summary_cache_json = prepared.summary_json
    ensure_milestone_summary(db, run, notification_requested=True)

    _stage_prepared_items(db, run, system, prepared)

    system.system_name = run.system_name
    _refresh_system_domain_state(db, system)
    system.domain = run.domain
    system.review_domain = run.review_domain
    system.latest_run_id = run.id
    system.latest_status = status
    system.latest_score = _to_optional_float(summary.get("average_score"))
    system.latest_review_at = run.created_at or datetime.utcnow()
    return run


def save_force_pass_review(
    db: Session,
    *,
    system: System,
    base_run: ReviewRun,
    merged_report: dict,
    raw_report: dict,
    prepared: PreparedReviewReport | None = None,
    prepared_raw_json: str | None = None,
    prepared_extractions: list | None = None,
) -> tuple[System, ReviewRun]:
    """Persist a passed override run copied from the latest review, then commit."""
    try:
        run = _stage_force_pass_review(
            db,
            system=system,
            base_run=base_run,
            merged_report=merged_report,
            raw_report=raw_report,
            prepared=prepared,
            prepared_raw_json=prepared_raw_json,
            prepared_extractions=prepared_extractions,
        )
        db.commit()
        db.refresh(system)
        db.refresh(run)
        return system, run
    except Exception:
        db.rollback()
        raise


def _stage_force_pass_review(
    db: Session,
    *,
    system: System,
    base_run: ReviewRun,
    merged_report: dict,
    raw_report: dict,
    prepared: PreparedReviewReport | None = None,
    prepared_raw_json: str | None = None,
    prepared_extractions: list | None = None,
) -> ReviewRun:
    prepared = prepared or prepare_review_report(merged_report, set())
    merged_report = prepared.report
    if prepared_raw_json is None:
        prepared_raw_json = _json_dumps(_report_for_storage(raw_report))
    summary = merged_report.get("summary") or {}
    run_no = _next_run_no(db, system.id)
    run = ReviewRun(
        system_id=system.id,
        run_no=run_no,
        domain_run_no=_next_domain_run_no(db, system.id, stored_review_domain(base_run.review_domain, base_run.domain)),
        review_type="force_pass",
        source_file_name=base_run.source_file_name,
        source_file_size=base_run.source_file_size,
        status="passed",
        result_message=FORCE_PASS_MESSAGE,
        domain=category_fields(stored_review_domain(base_run.review_domain, base_run.domain))["domain"],
        review_domain=stored_review_domain(base_run.review_domain, base_run.domain),
        system_name=str(merged_report.get("system_name") or system.system_name),
        total=_to_int(summary.get("total")),
        passed=_to_int(summary.get("passed")),
        failed=_to_int(summary.get("failed")),
        pass_rate=_to_float(summary.get("pass_rate"), 0),
        average_score=_to_optional_float(summary.get("average_score")),
        min_score=_to_optional_float(summary.get("min_score")),
        max_score=_to_optional_float(summary.get("max_score")),
        coverage_rate=_to_optional_float(summary.get("coverage_rate")),
        target_item_names_json=None,
        merged_report_json="{}",
        summary_cache_json=prepared.summary_json,
        raw_report_json=prepared_raw_json,
    )
    db.add(run)
    db.flush()
    run.merged_report_json = _bind_report_json(prepared.json_parts, run.id)
    ensure_milestone_summary(db, run, notification_requested=True)
    if prepared_extractions is None:
        stage_inherited_extractions(db, base_run.id, run)
    else:
        stage_run_extractions(db, run, prepared=prepared_extractions)

    _stage_prepared_items(db, run, system, prepared)

    _refresh_system_domain_state(db, system)
    system.latest_run_id = run.id
    system.domain = run.domain
    system.review_domain = run.review_domain
    system.latest_status = "passed"
    system.latest_score = _to_optional_float(summary.get("average_score"))
    system.latest_review_at = run.created_at or datetime.utcnow()
    return run


def system_to_dict(system: System, *, domain_state: dict | None = None) -> dict:
    display_name = system.system_alias or system.system_name
    if domain_state is None:
        domain_state = _system_domain_state(system)
    return {
        "id": system.id,
        "system_key": system.system_key,
        "system_name": system.system_name,
        "system_alias": system.system_alias,
        "display_name": display_name,
        "normalized_name": system.normalized_name,
        **category_fields(stored_review_domain(system.review_domain, system.domain)),
        "review_domains": domain_state["review_domains"],
        **system_domain_fields(domain_state["review_domains"]),
        "latest_runs_by_domain": domain_state["latest_runs_by_domain"],
        **(_loads_json(system.review_summary_json) or {}),
        "latest_run_id": system.latest_run_id,
        "latest_status": system.latest_status,
        "latest_score": system.latest_score,
        "latest_review_at": _dt(system.latest_review_at),
        "created_at": _dt(system.created_at),
        "updated_at": _dt(system.updated_at),
    }


def update_system_alias(db: Session, system_id: int, alias) -> dict | None:
    """Set or clear a system display alias without changing review identity."""
    normalized_alias = normalize_system_alias(alias)
    system = db.get(System, system_id)
    if system is None:
        return None
    try:
        system.system_alias = normalized_alias
        db.commit()
        db.refresh(system)
        return system_to_dict(system)
    except Exception:
        db.rollback()
        raise


def run_to_dict(run: ReviewRun) -> dict:
    if run.summary_cache_json is not None:
        summary = _loads_json(run.summary_cache_json)
    else:
        report = _loads_json(run.merged_report_json) or {}
        summary = report.get("summary") if isinstance(report, dict) else {}
    if not isinstance(summary, dict):
        summary = {}
    return {
        "id": run.id,
        "system_id": run.system_id,
        "run_no": run.run_no,
        "domain_run_no": run.domain_run_no or run.run_no,
        "review_type": run.review_type,
        "material_domain_action": run.material_domain_action,
        "source_review_domain": run.source_review_domain,
        "source_base_run_id": run.source_base_run_id,
        "domain_switch_applied": bool(run.domain_switch_applied),
        "review_scope": "full" if run.review_type == "full" else "partial" if run.review_type == "recheck" else "manual",
        "expected_item_count": run.total,
        "completed_item_count": len(_loads_json(run.target_item_names_json) or []) if run.review_type == "recheck" else run.total,
        "source_file_name": run.source_file_name,
        "source_file_size": run.source_file_size,
        "status": run.status,
        "result_message": run.result_message,
        **category_fields(stored_review_domain(run.review_domain, run.domain)),
        "previous_domain": None,
        "previous_review_domain": None,
        "previous_system_type": None,
        "domain_changed": False,
        "review_domain_changed": False,
        "system_name": run.system_name,
        "total": run.total,
        "passed": run.passed,
        "failed": run.failed,
        "pass_rate": run.pass_rate,
        "average_score": run.average_score,
        "min_score": run.min_score,
        "max_score": run.max_score,
        "coverage_rate": run.coverage_rate,
        "warning_count": _to_int(summary.get("warning_count")),
        "review_outcome": summary.get("review_outcome", run.status),
        "target_item_names": _loads_json(run.target_item_names_json),
        "created_at": _dt(run.created_at),
    }


def list_systems(db: Session, *, domain: str | None = None, review_domain: str | None = None, system_type: str | None = None) -> dict:
    try:
        domain_filter = normalize_domain_filter(domain)
        review_filter = normalize_review_domain_filter(review_domain)
        type_filter = normalize_type_filter(system_type)
    except ValueError as exc:
        raise ValueError(str(exc)) from exc
    run_counts = dict(
        db.execute(
            select(ReviewRun.system_id, func.count(ReviewRun.id))
            .group_by(ReviewRun.system_id)
        ).all()
    )
    systems = db.execute(
        select(System)
        .order_by(System.latest_review_at.desc().nullslast(), System.updated_at.desc())
    ).scalars().all()

    domain_states = {system.id: _system_domain_state(system) for system in systems}
    latest_run_ids_all = {
        run_id
        for state in domain_states.values()
        for run_id in state["latest_runs_by_domain"].values()
        if isinstance(run_id, int)
    }
    run_statuses = (
        dict(
            db.execute(
                select(ReviewRun.id, ReviewRun.status).where(ReviewRun.id.in_(latest_run_ids_all))
            ).all()
        )
        if latest_run_ids_all
        else {}
    )

    items = []
    for system in systems:
        category = stored_review_domain(system.review_domain, system.domain)
        state = domain_states[system.id]
        available_domains = set(state["review_domains"])
        available_domains.add(category)
        if domain_filter and not any(category_fields(item)["domain"] == domain_filter for item in available_domains):
            continue
        if review_filter and review_filter != "all" and review_filter not in available_domains:
            continue
        if type_filter and not any(category_fields(item)["system_type"] == type_filter for item in available_domains):
            continue
        row = system_to_dict(system, domain_state=state)
        domain_statuses = {
            dom: run_statuses[rid]
            for dom, rid in state["latest_runs_by_domain"].items()
            if rid in run_statuses and run_statuses[rid]
        }
        if not domain_statuses and system.latest_status:
            domain_statuses[category] = system.latest_status
        row["domain_statuses"] = domain_statuses
        row["run_count"] = int(run_counts.get(system.id, 0))
        items.append(row)
    return {"items": items}


def get_system_runs(db: Session, system_id: int, review_domain: str | None = None) -> dict | None:
    system = db.get(System, system_id)
    if system is None:
        return None

    category_filter = normalize_review_domain_filter(review_domain)
    category_filter = None if category_filter in (None, "all") else category_filter
    statement = select(ReviewRun).options(
        defer(ReviewRun.raw_report_json), defer(ReviewRun.merged_report_json)
    ).where(ReviewRun.system_id == system_id)
    if category_filter:
        statement = statement.where(run_domain_condition(category_filter))
    runs = db.execute(
        statement
        .order_by(ReviewRun.run_no.desc(), ReviewRun.id.desc())
    ).scalars().all()

    latest_by_domain = {}
    for run in runs:
        category = stored_review_domain(run.review_domain, run.domain)
        latest_by_domain.setdefault(category, run)
    previous_by_domain = {}
    for run in reversed(runs):
        category = stored_review_domain(run.review_domain, run.domain)
        previous_by_domain[run.id] = previous_by_domain.get(category)
        previous_by_domain[category] = run

    return {
        "system": system_to_dict(system),
        "latest_by_domain": {
            category: run_to_dict(run) for category, run in latest_by_domain.items()
        },
        "runs": [
            {
                **run_to_dict(run),
                "previous_domain": category_fields(stored_review_domain(previous_by_domain[run.id].review_domain, previous_by_domain[run.id].domain))["domain"] if previous_by_domain[run.id] else None,
                "previous_review_domain": stored_review_domain(previous_by_domain[run.id].review_domain, previous_by_domain[run.id].domain) if previous_by_domain[run.id] else None,
                "previous_system_type": category_fields(stored_review_domain(previous_by_domain[run.id].review_domain, previous_by_domain[run.id].domain))["system_type"] if previous_by_domain[run.id] else None,
                "domain_changed": False,
                "review_domain_changed": False,
            }
            for index, run in enumerate(runs)
        ],
    }


def get_review_run_detail(db: Session, run_id: int, *, include_items: bool = True) -> dict | None:
    run = db.scalar(select(ReviewRun).options(defer(ReviewRun.raw_report_json)).where(ReviewRun.id == run_id))
    if run is None:
        return None

    previous = db.scalar(select(ReviewRun).options(defer(ReviewRun.raw_report_json), defer(ReviewRun.merged_report_json)).where(ReviewRun.system_id == run.system_id, run_domain_condition(stored_review_domain(run.review_domain, run.domain)), ReviewRun.run_no < run.run_no).order_by(ReviewRun.run_no.desc(), ReviewRun.id.desc()).limit(1))

    items_query = select(ReviewItem if include_items else ReviewItem.id).where(ReviewItem.run_id == run_id).order_by(ReviewItem.id.asc())
    items = db.scalars(items_query).all()

    report = _report_for_display(_loads_json(run.merged_report_json) or {})
    report.update(category_fields(stored_review_domain(run.review_domain, run.domain)))
    report_items = report.get("check_results") if isinstance(report, dict) else []
    if not isinstance(report_items, list):
        report_items = []
    for report_item, stored_item in zip(report_items, items):
        if isinstance(report_item, dict):
            report_item["review_item_id"] = stored_item.id if include_items else stored_item

    return {
        "run": {
            **run_to_dict(run),
            "previous_domain": category_fields(stored_review_domain(previous.review_domain, previous.domain))["domain"] if previous else None,
            "previous_review_domain": stored_review_domain(previous.review_domain, previous.domain) if previous else None,
            "previous_system_type": category_fields(stored_review_domain(previous.review_domain, previous.domain))["system_type"] if previous else None,
            "domain_changed": bool(previous and category_fields(stored_review_domain(previous.review_domain, previous.domain))["domain"] != category_fields(stored_review_domain(run.review_domain, run.domain))["domain"]),
            "review_domain_changed": bool(previous and stored_review_domain(previous.review_domain, previous.domain) != stored_review_domain(run.review_domain, run.domain)),
        },
        "report": report,
        **({"items": [
            redact_material_payload(
                item_to_dict(item),
                redact_sensitive_values=setting("MATERIAL_PRIVACY_REDACTION_ENABLED", MATERIAL_PRIVACY_REDACTION_ENABLED),
            )
            for item in items
        ]} if include_items else {}),
    }


def latest_run_for_domain(db: Session, system_id: int, review_domain: str | None) -> ReviewRun | None:
    category = stored_review_domain(review_domain, None) if review_domain else None
    query = select(ReviewRun).where(ReviewRun.system_id == system_id)
    if category:
        query = query.where(run_domain_condition(category))
    return db.execute(query.order_by(ReviewRun.run_no.desc(), ReviewRun.id.desc()).limit(1)).scalar_one_or_none()


def get_system_review_summary(db: Session, system_id: int, review_domain: str | None = None) -> dict | None:
    system = db.get(System, system_id)
    if system is None:
        return None
    category = normalize_review_domain_filter(review_domain)
    category = None if category in (None, "all") else category
    runs = db.execute(
        select(ReviewRun).options(defer(ReviewRun.raw_report_json), defer(ReviewRun.merged_report_json))
        .where(ReviewRun.id.in_(latest_run_ids(system_id, category)))
    ).scalars().all()
    latest = {}
    for run in runs:
        run_category = stored_review_domain(run.review_domain, run.domain)
        if category and run_category != category:
            continue
        latest.setdefault(run_category, run)
    if not latest:
        return {"system_id": system_id, "review_domain": category or "all", "review_domains": [], "review_types": [], "domains": [], "total": 0, "passed": 0, "failed": 0, "warning_count": 0, "average_score": None, "coverage_rate": None, "status": None}
    selected = list(latest.values())
    selected.sort(key=lambda item: stored_review_domain(item.review_domain, item.domain))
    total = sum(int(run.total or 0) for run in selected)
    passed = sum(int(run.passed or 0) for run in selected)
    failed = sum(int(run.failed or 0) for run in selected)
    weighted_scores = [(float(run.average_score), max(int(run.total or 0), 1)) for run in selected if run.average_score is not None]
    coverage = [(float(run.coverage_rate), max(int(run.total or 0), 1)) for run in selected if run.coverage_rate is not None]
    return {
        "system_id": system_id,
        "review_domain": category or "all",
        "review_domains": [stored_review_domain(run.review_domain, run.domain) for run in selected],
        "domains": [run_to_dict(run) for run in sorted(selected, key=lambda item: stored_review_domain(item.review_domain, item.domain))],
        "total": total,
        "passed": passed,
        "failed": failed,
        "warning_count": sum(run_to_dict(run)["warning_count"] for run in selected),
        "review_types": sorted({run.review_type for run in selected}),
        "average_score": round(sum(score * weight for score, weight in weighted_scores) / sum(weight for _, weight in weighted_scores), 2) if weighted_scores else None,
        "coverage_rate": round(sum(value * weight for value, weight in coverage) / sum(weight for _, weight in coverage), 4) if coverage else None,
        "status": "passed" if all(run.status == "passed" for run in selected) else "failed",
    }


def list_system_review_items(db: Session, system_id: int, review_domain: str | None = "all", *, offset: int = 0, limit: int = 100, status: str | None = None) -> dict | None:
    if db.get(System, system_id) is None:
        return None
    category = normalize_review_domain_filter(review_domain)
    category = None if category in (None, "all") else category
    if status not in (None, "passed", "warning", "failed"):
        raise ValueError("检查项状态必须为 passed、warning 或 failed。")
    query = (
        select(ReviewItem, ReviewRun).options(defer(ReviewRun.raw_report_json), defer(ReviewRun.merged_report_json))
        .join(ReviewRun, ReviewRun.id == ReviewItem.run_id)
        .where(ReviewRun.id.in_(latest_run_ids(system_id, category)))
    )
    if status:
        stored_status = cast(ReviewItem.raw_item_json, JSON)["review_status"].as_string() if db.get_bind().dialect.name == "postgresql" else func.json_extract(ReviewItem.raw_item_json, "$.review_status")
        item_status = func.coalesce(stored_status, case((ReviewItem.passed.is_(True), "passed"), else_="failed"))
        query = query.where(item_status == status)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.execute(query.order_by(ReviewRun.created_at.desc(), ReviewRun.id.desc(), ReviewItem.id.asc()).offset(offset).limit(limit)).all()
    return {
        "system_id": system_id,
        "review_domain": category or "all",
        "total": int(total),
        "offset": offset,
        "limit": limit,
        "items": [
            {**redact_material_payload(item_to_dict(item), redact_sensitive_values=setting("MATERIAL_PRIVACY_REDACTION_ENABLED", MATERIAL_PRIVACY_REDACTION_ENABLED)), **category_fields(stored_review_domain(run.review_domain, run.domain)), "run_no": run.run_no, "domain_run_no": run.domain_run_no or run.run_no}
            for item, run in rows
        ],
    }


def get_review_run_raw(db: Session, run_id: int) -> dict | None:
    run = db.get(ReviewRun, run_id)
    if run is None:
        return None

    return {
        "run_id": run.id,
        "review_type": run.review_type,
        "material_domain_action": run.material_domain_action,
        "source_review_domain": run.source_review_domain,
        "source_base_run_id": run.source_base_run_id,
        "domain_switch_applied": bool(run.domain_switch_applied),
        "review_scope": "full" if run.review_type == "full" else "partial" if run.review_type == "recheck" else "manual",
        "expected_item_count": run.total,
        "completed_item_count": len(_loads_json(run.target_item_names_json) or []) if run.review_type == "recheck" else run.total,
        "raw_report": _report_with_category(run, _loads_json(run.raw_report_json) or {}),
        "merged_report": _report_with_category(run, _loads_json(run.merged_report_json) or {}),
    }


def _report_with_category(run: ReviewRun, report: dict) -> dict:
    result = _report_for_display(report)
    result.update(category_fields(stored_review_domain(run.review_domain, run.domain)))
    return result


def _report_for_display(report: dict) -> dict:
    return redact_material_report(
        report,
        redact_sensitive_values=setting("MATERIAL_PRIVACY_REDACTION_ENABLED", MATERIAL_PRIVACY_REDACTION_ENABLED),
    )


def item_to_dict(item: ReviewItem) -> dict:
    raw_item = _loads_json(item.raw_item_json) or {}
    if not isinstance(raw_item, dict):
        raw_item = {}
    fields = _loads_json(item.fields_json)
    if not isinstance(fields, dict):
        fields = {}
    return {
        "id": item.id,
        "review_item_id": item.id,
        "run_id": item.run_id,
        "system_id": item.system_id,
        "item_name": item.item_name,
        "score": item.score,
        "pass_threshold": item.pass_threshold,
        "passed": item.passed,
        "pass": raw_item.get("pass", item.passed),
        "score_level": item.score_level,
        "review_status": raw_item.get("review_status", "passed" if item.passed else "failed"),
        "reason": item.reason,
        "missing_fields": _loads_json(item.missing_fields_json) or [],
        "critical_missing_fields": _list_or_empty(raw_item.get("critical_missing_fields")),
        "optional_missing_fields": _list_or_empty(raw_item.get("optional_missing_fields")),
        "semantic_findings": _list_or_empty(raw_item.get("semantic_findings")),
        "critical_semantic_findings": _list_or_empty(raw_item.get("critical_semantic_findings")),
        **{key: raw_item[key] for key in ("inherited_from_run_no", "template_version", "workbook_validation",
                                         "score_detail", "score_before_required_cap", "required_cap_adjustment") if key in raw_item},
        "suggestions": _loads_json(item.suggestions_json) or [],
        "deductions": _loads_json(item.deductions_json) or [],
        "fields": fields,
        "raw_item": raw_item,
        "created_at": _dt(item.created_at),
    }


def _get_or_create_system(
    db: Session,
    system_key: str,
    system_name: str,
    normalized_name: str,
    domain: str,
    review_domain: str | None = None,
) -> System:
    review_domain = stored_review_domain(review_domain, domain)
    system = db.execute(
        select(System).where(System.system_key == system_key)
    ).scalar_one_or_none()
    conflicts = name_conflicts(db, system_name)
    if system is not None or conflicts:
        raise SystemIdentityError(409, "REVIEW_SYSTEM_NAME_CONFLICT", "存在同名系统，请明确选择已有系统或修改名称。", {"candidates": conflicts})

    system = System(
        system_key=system_key,
        system_name=system_name,
        normalized_name=normalized_name,
        domain=domain,
        review_domain=review_domain,
    )
    db.add(system)
    db.flush()
    return system


def _next_run_no(db: Session, system_id: int) -> int:
    latest = db.execute(
        select(func.max(ReviewRun.run_no)).where(ReviewRun.system_id == system_id)
    ).scalar_one()
    return int(latest or 0) + 1


def _next_domain_run_no(db: Session, system_id: int, review_domain: str) -> int:
    latest = db.execute(
        select(func.max(ReviewRun.domain_run_no)).where(
            ReviewRun.system_id == system_id,
            run_domain_condition(review_domain),
        )
    ).scalar_one()
    return int(latest or 0) + 1


def _system_domain_state(system: System, runs: list[ReviewRun] | None = None) -> dict:
    if runs is None:
        runs = []
    latest_by_domain = {}
    for run in sorted(runs, key=lambda item: (item.created_at or datetime.min, item.id)):
        category = stored_review_domain(run.review_domain, run.domain)
        latest_by_domain[category] = run.id
    if system.latest_runs_by_domain_json:
        try:
            stored = json.loads(system.latest_runs_by_domain_json)
            if isinstance(stored, dict):
                latest_by_domain.update({str(key): int(value) for key, value in stored.items() if value is not None})
        except (TypeError, ValueError, json.JSONDecodeError):
            pass
    domains = set(latest_by_domain)
    if system.review_domain:
        domains.add(stored_review_domain(system.review_domain, system.domain))
    if not domains and system.domain:
        domains.add(stored_review_domain(None, system.domain))
    return {"review_domains": sorted(domains), "latest_runs_by_domain": latest_by_domain}


def _refresh_system_domain_state(db: Session, system: System) -> None:
    rows = db.execute(
        select(ReviewRun.review_domain, ReviewRun.domain, ReviewRun.id)
        .where(ReviewRun.id.in_(latest_run_ids(system.id)))
        .order_by(ReviewRun.run_no.asc(), ReviewRun.id.asc())
    ).all()
    latest = {}
    for review_domain, domain, run_id in rows:
        latest[stored_review_domain(review_domain, domain)] = run_id
    system.review_domains_json = json.dumps(sorted(latest), ensure_ascii=False, separators=(",", ":"))
    system.latest_runs_by_domain_json = json.dumps(latest, ensure_ascii=False, separators=(",", ":"))
    summary = get_system_review_summary(db, system.id, "all") or {}
    system.review_summary_json = json.dumps({
        "overall_status": summary.get("status"),
        "overall_score": summary.get("average_score"),
        "overall_coverage_rate": summary.get("coverage_rate"),
        "overall_total": summary.get("total", 0),
        "overall_passed": summary.get("passed", 0),
        "overall_failed": summary.get("failed", 0),
        "overall_warning_count": summary.get("warning_count", 0),
    }, ensure_ascii=False, separators=(",", ":"))


def _stage_full_review_to_system(
    db: Session,
    system: System,
    report: dict,
    source_file_name: str | None,
    source_file_size: int | None,
    update_system_identity: bool,
    prepared: PreparedReviewReport | None = None,
) -> ReviewRun:
    prepared = prepared or prepare_review_report(report)
    report = prepared.report
    system_name = str(report.get("system_name") or system.system_name or "未知系统")
    review_domain = stored_review_domain(report.get("review_domain"), report.get("domain") or system.domain)
    domain = category_fields(review_domain)["domain"]
    summary = report.get("summary") or {}
    status = _status_from_summary(summary)
    result_message = _result_message(status)
    run_no = _next_run_no(db, system.id)
    run = ReviewRun(
        system_id=system.id,
        run_no=run_no,
        domain_run_no=_next_domain_run_no(db, system.id, review_domain),
        review_type="full",
        source_file_name=source_file_name,
        source_file_size=source_file_size,
        status=status,
        result_message=result_message,
        domain=domain,
        review_domain=review_domain,
        system_name=system_name,
        total=_to_int(summary.get("total")),
        passed=_to_int(summary.get("passed")),
        failed=_to_int(summary.get("failed")),
        pass_rate=_to_float(summary.get("pass_rate"), 0),
        average_score=_to_optional_float(summary.get("average_score")),
        min_score=_to_optional_float(summary.get("min_score")),
        max_score=_to_optional_float(summary.get("max_score")),
        coverage_rate=_to_optional_float(summary.get("coverage_rate")),
        target_item_names_json=None,
        merged_report_json="{}",
        raw_report_json="{}",
    )
    db.add(run)
    db.flush()

    report_json = _bind_report_json(prepared.json_parts, run.id)
    run.merged_report_json = report_json
    run.summary_cache_json = prepared.summary_json
    run.raw_report_json = report_json
    ensure_milestone_summary(db, run, notification_requested=True)

    _stage_prepared_items(db, run, system, prepared)

    if update_system_identity:
        system.system_name = system_name
        system.normalized_name = normalize_system_name(system_name)
    _refresh_system_domain_state(db, system)
    system.domain = domain
    system.review_domain = review_domain
    system.latest_run_id = run.id
    system.latest_status = status
    system.latest_score = _to_optional_float(summary.get("average_score"))
    system.latest_review_at = run.created_at or datetime.utcnow()

    return run


def _full_review_result(system: System, run: ReviewRun, report: dict) -> dict:
    return {
        "system": system_to_dict(system),
        "run": run_to_dict(run),
        "report": _report_for_display(report),
    }


def _report_for_storage(report: dict) -> dict:
    return redact_material_report(
        report,
        redact_sensitive_values=setting("MATERIAL_PRIVACY_REDACTION_ENABLED", MATERIAL_PRIVACY_REDACTION_ENABLED),
    )


def _build_review_item(run: ReviewRun, system: System, item: dict) -> ReviewItem:
    return ReviewItem(
        run_id=run.id,
        system_id=system.id,
        raw_item_json=_json_dumps(item),
        **_review_item_values(item),
    )


def _review_item_values(item: dict) -> dict:
    return {
        "item_name": str(item.get("item_name") or "未命名检查项"),
        "score": _to_optional_float(item.get("score")),
        "pass_threshold": _to_int(item.get("pass_threshold"), 80),
        "passed": item.get("pass") is True,
        "score_level": item.get("score_level"),
        "reason": item.get("reason"),
        "missing_fields_json": _json_dumps(item.get("missing_fields") or []),
        "suggestions_json": _json_dumps(item.get("suggestions") or []),
        "deductions_json": _json_dumps(item.get("deductions") or []),
        "fields_json": _json_dumps(item.get("fields") or {}),
    }


def _stage_prepared_items(db: Session, run: ReviewRun, system: System, prepared: PreparedReviewReport) -> None:
    for values, parts in zip(prepared.item_values, prepared.item_json_parts):
        db.add(ReviewItem(
            run_id=run.id, system_id=system.id,
            raw_item_json=_bind_report_json(parts, run.id), **values,
        ))


def _status_from_summary(summary: dict) -> str:
    outcome = summary.get("review_outcome")
    if outcome in {"passed", "failed"}:
        return outcome
    return "passed" if _to_int(summary.get("failed")) == 0 else "failed"


def _result_message(status: str) -> str:
    if status == "passed":
        return PASS_MESSAGE
    return FAIL_MESSAGE


def _json_dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _loads_json(value: str | None):
    if not value:
        return None
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return None


def _list_or_empty(value) -> list:
    return value if isinstance(value, list) else []


def _to_int(value, default: int = 0) -> int:
    if isinstance(value, bool):
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _to_float(value, default: float = 0) -> float:
    if isinstance(value, bool):
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _to_optional_float(value) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _dt(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.isoformat().replace("+00:00", "Z")
