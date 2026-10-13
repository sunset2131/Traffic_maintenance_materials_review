"""
Persistence service for review results.
"""
import json
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from config import MATERIAL_PRIVACY_REDACTION_ENABLED
from db.models import ReviewItem, ReviewRun, System

from .material_privacy import redact_material_payload, redact_material_report
from .milestone_summary_service import ensure_milestone_summary
from .workbook_extraction_service import stage_inherited_extractions

from .system_service import (
    build_anonymous_system_name,
    build_system_key,
    is_unknown_system_name,
    normalize_system_alias,
    normalize_system_name,
)


PASS_MESSAGE = "交维材料审核通过"
FAIL_MESSAGE = "交维材料审核未通过，请复审"
FORCE_PASS_MESSAGE = "人工确认通过"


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
) -> tuple[System, ReviewRun]:
    """Stage a new-system full review without committing the transaction."""
    system_name = str(report.get("system_name") or "未知系统")
    if is_unknown_system_name(system_name):
        # A new upload without a detectable name must never reuse the shared
        # historical "未知系统" identity. Keep the generated name in the
        # persisted report so the system list and its review history agree.
        system_name = build_anonymous_system_name(source_file_name)
        report = dict(report)
        report["system_name"] = system_name
    domain = str(report.get("domain") or "未知")
    system = _get_or_create_system(
        db=db,
        system_key=build_system_key(system_name, domain),
        system_name=system_name,
        normalized_name=normalize_system_name(system_name),
        domain=domain,
    )
    run = _stage_full_review_to_system(
        db=db,
        system=system,
        report=report,
        source_file_name=source_file_name,
        source_file_size=source_file_size,
        update_system_identity=True,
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
) -> tuple[System, ReviewRun] | None:
    """Stage an existing-system full review without committing."""
    system = db.get(System, system_id)
    if system is None:
        return None
    run = _stage_full_review_to_system(
        db=db,
        system=system,
        report=report,
        source_file_name=source_file_name,
        source_file_size=source_file_size,
        update_system_identity=False,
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
) -> ReviewRun:
    """Stage a merged recheck result without committing."""
    merged_report = _report_for_storage(merged_report)
    raw_report = _report_for_storage(raw_report)
    summary = merged_report.get("summary") or {}
    status = _status_from_summary(summary)
    result_message = _result_message(status)
    run_no = _next_run_no(db, system.id)

    run = ReviewRun(
        system_id=system.id,
        run_no=run_no,
        review_type="recheck",
        source_file_name=source_file_name,
        source_file_size=source_file_size,
        status=status,
        result_message=result_message,
        domain=str(merged_report.get("domain") or system.domain),
        system_name=str(merged_report.get("system_name") or system.system_name),
        total=_to_int(summary.get("total")),
        passed=_to_int(summary.get("passed")),
        failed=_to_int(summary.get("failed")),
        pass_rate=_to_float(summary.get("pass_rate"), 0),
        average_score=_to_optional_float(summary.get("average_score")),
        min_score=_to_optional_float(summary.get("min_score")),
        max_score=_to_optional_float(summary.get("max_score")),
        coverage_rate=_to_optional_float(summary.get("coverage_rate")),
        target_item_names_json=_json_dumps(target_item_names),
        merged_report_json="{}",
        raw_report_json=_json_dumps(raw_report),
    )
    db.add(run)
    db.flush()

    current_item_names = {
        str(item.get("item_name") or "")
        for item in raw_report.get("check_results") or []
        if isinstance(item, dict)
    }
    for item in merged_report.get("check_results") or []:
        if str(item.get("item_name") or "") in current_item_names:
            item["evidence_run_id"] = run.id
    run.merged_report_json = _json_dumps(merged_report)
    ensure_milestone_summary(db, run, notification_requested=True)

    for item in merged_report.get("check_results") or []:
        db.add(_build_review_item(run=run, system=system, item=item))

    system.system_name = run.system_name
    system.domain = run.domain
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
) -> tuple[System, ReviewRun]:
    """Persist a passed override run copied from the latest review, then commit."""
    try:
        run = _stage_force_pass_review(
            db,
            system=system,
            base_run=base_run,
            merged_report=merged_report,
            raw_report=raw_report,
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
) -> ReviewRun:
    merged_report = _report_for_storage(merged_report)
    raw_report = _report_for_storage(raw_report)
    summary = merged_report.get("summary") or {}
    run_no = _next_run_no(db, system.id)
    run = ReviewRun(
        system_id=system.id,
        run_no=run_no,
        review_type="force_pass",
        source_file_name=base_run.source_file_name,
        source_file_size=base_run.source_file_size,
        status="passed",
        result_message=FORCE_PASS_MESSAGE,
        domain=str(merged_report.get("domain") or system.domain),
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
        merged_report_json=_json_dumps(merged_report),
        raw_report_json=_json_dumps(raw_report),
    )
    db.add(run)
    db.flush()
    ensure_milestone_summary(db, run, notification_requested=True)
    stage_inherited_extractions(db, base_run.id, run)

    for item in merged_report.get("check_results") or []:
        db.add(_build_review_item(run=run, system=system, item=item))

    system.latest_run_id = run.id
    system.latest_status = "passed"
    system.latest_score = _to_optional_float(summary.get("average_score"))
    system.latest_review_at = run.created_at or datetime.utcnow()
    return run


def system_to_dict(system: System) -> dict:
    display_name = system.system_alias or system.system_name
    return {
        "id": system.id,
        "system_key": system.system_key,
        "system_name": system.system_name,
        "system_alias": system.system_alias,
        "display_name": display_name,
        "normalized_name": system.normalized_name,
        "domain": system.domain,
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
    report = _loads_json(run.merged_report_json) or {}
    summary = report.get("summary") if isinstance(report, dict) else {}
    if not isinstance(summary, dict):
        summary = {}
    return {
        "id": run.id,
        "system_id": run.system_id,
        "run_no": run.run_no,
        "review_type": run.review_type,
        "source_file_name": run.source_file_name,
        "source_file_size": run.source_file_size,
        "status": run.status,
        "result_message": run.result_message,
        "domain": run.domain,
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


def list_systems(db: Session) -> dict:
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

    items = []
    for system in systems:
        row = system_to_dict(system)
        row["run_count"] = int(run_counts.get(system.id, 0))
        items.append(row)
    return {"items": items}


def get_system_runs(db: Session, system_id: int) -> dict | None:
    system = db.get(System, system_id)
    if system is None:
        return None

    runs = db.execute(
        select(ReviewRun)
        .where(ReviewRun.system_id == system_id)
        .order_by(ReviewRun.created_at.desc(), ReviewRun.id.desc())
    ).scalars().all()

    return {
        "system": system_to_dict(system),
        "runs": [run_to_dict(run) for run in runs],
    }


def get_review_run_detail(db: Session, run_id: int) -> dict | None:
    run = db.get(ReviewRun, run_id)
    if run is None:
        return None

    items = db.execute(
        select(ReviewItem)
        .where(ReviewItem.run_id == run_id)
        .order_by(ReviewItem.id.asc())
    ).scalars().all()

    report = _report_for_display(_loads_json(run.merged_report_json) or {})
    report_items = report.get("check_results") if isinstance(report, dict) else []
    if not isinstance(report_items, list):
        report_items = []
    for report_item, stored_item in zip(report_items, items):
        if isinstance(report_item, dict):
            report_item["review_item_id"] = stored_item.id

    return {
        "run": run_to_dict(run),
        "report": report,
        "items": [
            redact_material_payload(
                item_to_dict(item),
                redact_sensitive_values=MATERIAL_PRIVACY_REDACTION_ENABLED,
            )
            for item in items
        ],
    }


def get_review_run_raw(db: Session, run_id: int) -> dict | None:
    run = db.get(ReviewRun, run_id)
    if run is None:
        return None

    return {
        "run_id": run.id,
        "review_type": run.review_type,
        "raw_report": _report_for_display(_loads_json(run.raw_report_json) or {}),
        "merged_report": _report_for_display(_loads_json(run.merged_report_json) or {}),
    }


def _report_for_display(report: dict) -> dict:
    return redact_material_report(
        report,
        redact_sensitive_values=MATERIAL_PRIVACY_REDACTION_ENABLED,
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
) -> System:
    system = db.execute(
        select(System).where(System.system_key == system_key)
    ).scalar_one_or_none()
    if system is not None:
        return system

    system = System(
        system_key=system_key,
        system_name=system_name,
        normalized_name=normalized_name,
        domain=domain,
    )
    db.add(system)
    db.flush()
    return system


def _next_run_no(db: Session, system_id: int) -> int:
    latest = db.execute(
        select(func.max(ReviewRun.run_no)).where(ReviewRun.system_id == system_id)
    ).scalar_one()
    return int(latest or 0) + 1


def _stage_full_review_to_system(
    db: Session,
    system: System,
    report: dict,
    source_file_name: str | None,
    source_file_size: int | None,
    update_system_identity: bool,
) -> ReviewRun:
    report = _report_for_storage(report)
    system_name = str(report.get("system_name") or system.system_name or "未知系统")
    domain = str(report.get("domain") or system.domain or "未知")
    summary = report.get("summary") or {}
    status = _status_from_summary(summary)
    result_message = _result_message(status)
    run_no = _next_run_no(db, system.id)
    run = ReviewRun(
        system_id=system.id,
        run_no=run_no,
        review_type="full",
        source_file_name=source_file_name,
        source_file_size=source_file_size,
        status=status,
        result_message=result_message,
        domain=domain,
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

    for item in report.get("check_results") or []:
        item["evidence_run_id"] = run.id
    report_json = _json_dumps(report)
    run.merged_report_json = report_json
    run.raw_report_json = report_json
    ensure_milestone_summary(db, run, notification_requested=True)

    for item in report.get("check_results") or []:
        db.add(_build_review_item(run=run, system=system, item=item))

    if update_system_identity:
        system.system_name = system_name
        system.normalized_name = normalize_system_name(system_name)
        system.domain = domain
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
        redact_sensitive_values=MATERIAL_PRIVACY_REDACTION_ENABLED,
    )


def _build_review_item(run: ReviewRun, system: System, item: dict) -> ReviewItem:
    return ReviewItem(
        run_id=run.id,
        system_id=system.id,
        item_name=str(item.get("item_name") or "未命名检查项"),
        score=_to_optional_float(item.get("score")),
        pass_threshold=_to_int(item.get("pass_threshold"), 80),
        passed=item.get("pass") is True,
        score_level=item.get("score_level"),
        reason=item.get("reason"),
        missing_fields_json=_json_dumps(item.get("missing_fields") or []),
        suggestions_json=_json_dumps(item.get("suggestions") or []),
        deductions_json=_json_dumps(item.get("deductions") or []),
        fields_json=_json_dumps(item.get("fields") or {}),
        raw_item_json=_json_dumps(item),
    )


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
