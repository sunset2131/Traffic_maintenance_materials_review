"""Persistence and state transitions for asynchronous review tasks."""
from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any, Callable

from sqlalchemy import func, select
from sqlalchemy.orm import Session, defer

from config import REVIEW_MAX_QUEUED_TASKS, setting
from db.models import ACTIVE_UPLOAD_STATUSES, ReviewRun, ReviewTask, ReviewUpload, System
from db.transactions import begin_write
from services.domain_catalog import ReviewDomainError, business_domain, category_fields, normalize_review_domain, stored_review_domain
from services.system_identity import SystemIdentityError, ensure_new_name, validate_system_name
from services.system_service import normalize_system_name
from services.review_domain_state import run_domain_condition
from services.material_domain_action import validate_action


TASK_TYPES = {"new_full", "existing_full", "recheck"}
ACTIVE_STATUSES = {"queued", "running"}
TERMINAL_STATUSES = {"succeeded", "failed"}
ERROR_MESSAGE_LIMIT = 1000


class ReviewTaskError(Exception):
    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        context: dict | None = None,
        headers: dict[str, str] | None = None,
    ):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.context = context or {}
        self.headers = headers or {}

    def detail(self) -> dict:
        return {"code": self.code, "message": self.message, "context": self.context}


def preflight_task_submission(
    db: Session,
    task_type: str,
    system_id: int | None,
    base_run_id: int | None = None,
) -> None:
    """Perform a fast, non-authoritative check before streaming an upload."""
    _validate_task_identity(task_type, system_id, base_run_id)
    _ensure_system_exists(db, task_type, system_id)
    _ensure_no_system_activity(db, system_id)
    _ensure_queue_capacity(db)


def create_review_task(
    db: Session,
    *,
    task_type: str,
    system_id: int | None,
    base_run_id: int | None,
    source_file_name: str,
    source_file_path: str,
    source_file_size: int,
    request_payload: dict | None = None,
    requested_domain: str | None = None,
    previous_domain: str | None = None,
    requested_review_domain: str | None = None,
    previous_review_domain: str | None = None,
    system_name: str | None = None,
    material_domain_action: str | None = None,
    source_review_domain: str | None = None,
    source_base_run_id: int | None = None,
) -> ReviewTask:
    """Atomically validate and create a queued review task."""
    _validate_task_identity(task_type, system_id, base_run_id)
    _begin_immediate(db)
    try:
        _ensure_system_exists(db, task_type, system_id)
        try:
            if system_name is not None:
                if task_type != "new_full":
                    raise SystemIdentityError(400, "REVIEW_SYSTEM_NAME_INVALID", "已有系统请使用 system_id 指定身份。")
                system_name = validate_system_name(system_name)
                ensure_new_name(db, system_name)
        except SystemIdentityError as exc:
            raise ReviewTaskError(exc.status_code, exc.code, str(exc), exc.context) from exc
        try:
            selected_review = normalize_review_domain(requested_review_domain if requested_review_domain is not None else requested_domain, allow_none=True)
        except ReviewDomainError as exc:
            raise ReviewTaskError(400, "REVIEW_DOMAIN_INVALID", str(exc)) from exc
        requested_domain = business_domain(selected_review) if selected_review else None
        material_domain_action, source_review_domain, source_base_run_id = validate_action(
            db, task_type=task_type, system_id=system_id, target_domain=selected_review,
            base_run_id=base_run_id, action=material_domain_action,
            source_domain=source_review_domain, source_base_run_id=source_base_run_id,
            error_type=ReviewTaskError,
        )
        domain_was_explicit = selected_review is not None
        if task_type in {"existing_full", "recheck"} and selected_review is None:
            system = db.get(System, system_id)
            base = db.get(ReviewRun, base_run_id) if base_run_id else None
            selected_review = stored_review_domain(base.review_domain, base.domain) if base and base.system_id == system_id else stored_review_domain(system.review_domain, system.domain) if system else None
        if task_type == "existing_full" and base_run_id is not None:
            system = db.get(System, system_id)
            base_run = db.get(ReviewRun, base_run_id)
            if system is None or base_run is None or base_run.system_id != system_id:
                raise ReviewTaskError(409, "REVIEW_BASE_RUN_STALE", "审核基准轮次不存在或不属于该系统。")
            base_category = stored_review_domain(base_run.review_domain, base_run.domain)
            if selected_review is not None and base_category != selected_review:
                raise ReviewTaskError(409, "REVIEW_BASE_RUN_DOMAIN_MISMATCH", "审核基准轮次不属于本次选择的材料域。")
            if not domain_was_explicit and system.latest_run_id != base_run_id:
                raise ReviewTaskError(409, "REVIEW_BASE_RUN_STALE", "系统最新轮次已变化，请刷新后重新提交。")
            if selected_review is not None:
                latest_domain_run = db.execute(
                    select(ReviewRun.id)
                    .where(ReviewRun.system_id == system_id, run_domain_condition(selected_review))
                    .order_by(ReviewRun.run_no.desc(), ReviewRun.id.desc())
                    .limit(1)
                ).scalar_one_or_none()
                if latest_domain_run != base_run_id:
                    raise ReviewTaskError(409, "REVIEW_BASE_RUN_STALE", "该材料域已有更新轮次，请刷新后重新提交。")
        if task_type == "recheck" and selected_review is not None:
            system = db.get(System, system_id)
            base_run = db.get(ReviewRun, base_run_id) if base_run_id else None
            latest = db.execute(
                select(ReviewRun.id)
                .where(ReviewRun.system_id == system_id, run_domain_condition(selected_review))
                .order_by(ReviewRun.run_no.desc(), ReviewRun.id.desc())
                .limit(1)
            ).scalar_one_or_none()
            if system is None:
                raise ReviewTaskError(404, "REVIEW_SYSTEM_NOT_FOUND", "系统不存在。")
            if base_run is None or base_run.system_id != system_id or stored_review_domain(base_run.review_domain, base_run.domain) != selected_review or latest != base_run_id:
                raise ReviewTaskError(409, "REVIEW_RECHECK_BASIS_STALE", "复审基准不是该材料域的最新轮次，请刷新后重试。")
        system = db.get(System, system_id) if system_id is not None else None
        if system is not None:
            if task_type == "existing_full" and base_run_id is None:
                if selected_review is None:
                    base_run_id = system.latest_run_id
                else:
                    base_run_id = db.execute(
                        select(ReviewRun.id)
                        .where(ReviewRun.system_id == system.id, run_domain_condition(selected_review))
                        .order_by(ReviewRun.run_no.desc(), ReviewRun.id.desc())
                        .limit(1)
                    ).scalar_one_or_none()
                    if domain_was_explicit and base_run_id is not None:
                        raise ReviewTaskError(400, "REVIEW_BASE_RUN_REQUIRED", "更新已有材料域必须提供该域最新轮次 base_run_id。")
            previous_review_domain = selected_review if base_run_id is not None else None
            previous_domain = business_domain(previous_review_domain) if previous_review_domain else None
            selected_review = selected_review or previous_review_domain
            requested_domain = business_domain(selected_review)
        _ensure_no_system_activity(db, system_id)
        _ensure_queue_capacity(db)
        task = ReviewTask(
            task_type=task_type,
            status="queued",
            system_id=system_id,
            base_run_id=base_run_id,
            requested_domain=requested_domain,
            previous_domain=previous_domain,
            requested_review_domain=selected_review,
            previous_review_domain=previous_review_domain,
            material_domain_action=material_domain_action or ("update_domain" if base_run_id is not None else "add_domain") if task_type == "existing_full" else material_domain_action,
            source_review_domain=source_review_domain,
            source_base_run_id=source_base_run_id,
            requested_system_name=system_name,
            requested_normalized_name=normalize_system_name(system_name) if system_name else None,
            source_file_name=str(source_file_name or "材料.zip")[:512],
            source_file_path=source_file_path,
            source_file_size=int(source_file_size),
            request_payload_json=(
                json.dumps(request_payload, ensure_ascii=False, separators=(",", ":"))
                if request_payload is not None
                else None
            ),
        )
        db.add(task)
        db.commit()
        db.refresh(task)
        return task
    except Exception:
        db.rollback()
        raise


def claim_next_task(session_factory: Callable[[], Session]) -> int | None:
    """Atomically transition the oldest queued task to running."""
    with session_factory() as db:
        if db.scalar(select(ReviewTask.id).where(ReviewTask.status == "running").limit(1)) is not None:
            return None
        if db.scalar(select(ReviewTask.id).where(ReviewTask.status == "queued").limit(1)) is None:
            return None
    with session_factory() as db:
        _begin_immediate(db)
        try:
            running_id = db.execute(
                select(ReviewTask.id).where(ReviewTask.status == "running").limit(1)
            ).scalar_one_or_none()
            if running_id is not None:
                db.commit()
                return None

            task = db.execute(
                select(ReviewTask)
                .where(ReviewTask.status == "queued")
                .order_by(ReviewTask.created_at.asc(), ReviewTask.id.asc())
                .limit(1)
            ).scalar_one_or_none()
            if task is None:
                db.commit()
                return None

            task.status = "running"
            task.started_at = datetime.utcnow()
            task.phase = "reading_archive"
            task.phase_label = "读取压缩包"
            task.last_progress_at = task.started_at
            task.heartbeat_at = task.started_at
            task.finished_at = None
            task.error_code = None
            task.error_message = None
            db.commit()
            return task.id
        except Exception:
            db.rollback()
            raise


def mark_task_failed(
    session_factory: Callable[[], Session],
    task_id: int,
    code: str,
    message: str,
) -> None:
    """Move an active task to failed in its own short transaction."""
    with session_factory() as db:
        _begin_immediate(db)
        try:
            task = db.get(ReviewTask, task_id)
            if task is None:
                raise RuntimeError(f"审核任务不存在: {task_id}")
            if task.status in TERMINAL_STATUSES:
                db.commit()
                return
            if task.status not in ACTIVE_STATUSES:
                raise RuntimeError(f"审核任务状态不可失败: {task.status}")
            task.status = "failed"
            task.phase = "failed"
            task.phase_label = "审核失败"
            task.review_run_id = None
            task.finished_at = datetime.utcnow()
            task.last_progress_at = task.finished_at
            task.error_code = str(code or "REVIEW_PIPELINE_FAILED")[:64]
            task.error_message = _short_text(message, ERROR_MESSAGE_LIMIT)
            task.request_payload_json = None
            db.commit()
        except Exception:
            db.rollback()
            raise


def recover_interrupted_tasks(session_factory: Callable[[], Session]) -> int:
    """Fail all tasks whose in-memory execution context was lost."""
    with session_factory() as db:
        _begin_immediate(db)
        try:
            tasks = db.execute(
                select(ReviewTask).where(ReviewTask.status.in_(ACTIVE_STATUSES))
            ).scalars().all()
            now = datetime.utcnow()
            for task in tasks:
                task.status = "failed"
                task.phase = "failed"
                task.phase_label = "审核失败"
                task.review_run_id = None
                task.finished_at = now
                task.error_code = "REVIEW_TASK_INTERRUPTED"
                task.error_message = "服务重启导致审核任务中断，请重新提交。"
                task.request_payload_json = None
            db.commit()
            return len(tasks)
        except Exception:
            db.rollback()
            raise


def get_review_task(db: Session, task_id: int) -> dict | None:
    task = db.get(ReviewTask, task_id)
    if task is None:
        return None
    system = db.get(System, task.system_id) if task.system_id is not None else None
    return review_task_to_dict(task, _load_run(db, task.review_run_id), system)


def list_review_tasks(db: Session, *, active: bool, limit: int = 20) -> dict:
    query = select(ReviewTask)
    if active:
        query = query.where(ReviewTask.status.in_(ACTIVE_STATUSES)).order_by(
            ReviewTask.created_at.asc(),
            ReviewTask.id.asc(),
        )
    else:
        query = query.order_by(ReviewTask.created_at.desc(), ReviewTask.id.desc()).limit(limit)
    tasks = db.execute(query).scalars().all()
    runs = _load_runs(db, [task.review_run_id for task in tasks])
    systems = _load_systems(db, [task.system_id for task in tasks])
    return {
        "items": [
            review_task_to_dict(task, runs.get(task.review_run_id), systems.get(task.system_id))
            for task in tasks
        ]
    }


def _load_run(db: Session, run_id: int | None) -> ReviewRun | None:
    if run_id is None:
        return None
    return db.scalar(select(ReviewRun).options(defer(ReviewRun.raw_report_json), defer(ReviewRun.merged_report_json)).where(ReviewRun.id == run_id))


def _load_runs(db: Session, run_ids: list[int | None]) -> dict[int, ReviewRun]:
    ids = sorted({run_id for run_id in run_ids if run_id is not None})
    if not ids:
        return {}
    rows = db.execute(select(ReviewRun).options(defer(ReviewRun.raw_report_json), defer(ReviewRun.merged_report_json)).where(ReviewRun.id.in_(ids))).scalars().all()
    return {run.id: run for run in rows}


def _load_systems(db: Session, system_ids: list[int | None]) -> dict[int, System]:
    ids = sorted({system_id for system_id in system_ids if system_id is not None})
    if not ids:
        return {}
    rows = db.execute(select(System).where(System.id.in_(ids))).scalars().all()
    return {system.id: system for system in rows}


def review_task_counts(db: Session) -> tuple[int, int]:
    rows = db.execute(
        select(ReviewTask.status, func.count(ReviewTask.id))
        .where(ReviewTask.status.in_(ACTIVE_STATUSES))
        .group_by(ReviewTask.status)
    ).all()
    counts = dict(rows)
    return int(counts.get("running", 0)), int(counts.get("queued", 0))


def review_task_to_dict(
    task: ReviewTask,
    run: ReviewRun | None = None,
    system: System | None = None,
) -> dict:
    requested_review = task.requested_review_domain or (stored_review_domain(None, task.requested_domain) if task.requested_domain else None)
    previous_review = task.previous_review_domain or (stored_review_domain(None, task.previous_domain) if task.previous_domain else None)
    requested_fields = category_fields(requested_review) if requested_review else {"domain": None, "system_type": None, "review_domain": None}
    previous_fields = category_fields(previous_review) if previous_review else {"domain": None, "system_type": None, "review_domain": None}
    material_action = _material_action(run, task, system)
    return {
        "id": task.id,
        "task_type": task.task_type,
        "status": task.status,
        "system_id": task.system_id,
        "system_name": system.system_name if system is not None else None,
        "system_alias": system.system_alias if system is not None else None,
        "system_display_name": (
            (system.system_alias or system.system_name) if system is not None else None
        ),
        "requested_system_name": task.requested_system_name,
        "material_domain_action": material_action["action"],
        "source_review_domain": task.source_review_domain,
        "source_base_run_id": task.source_base_run_id,
        "domain_switch_applied": bool(task.domain_switch_applied),
        "review_scope": "partial" if task.task_type == "recheck" else "full",
        "expected_item_count": run.total if run is not None else task.total_items,
        "completed_item_count": (len(json.loads(run.target_item_names_json or "[]")) if task.task_type == "recheck" else run.total) if run is not None else task.completed_items,
        "material_domain_exists": material_action["exists"],
        "material_domain_latest_run_id": material_action["latest_run_id"],
        "base_run_id": task.base_run_id,
        "requested_domain": requested_fields["domain"],
        "previous_domain": previous_fields["domain"],
        "requested_review_domain": requested_fields["review_domain"],
        "previous_review_domain": previous_fields["review_domain"],
        "requested_system_type": requested_fields["system_type"],
        "previous_system_type": previous_fields["system_type"],
        "domain_changed": bool(previous_review and requested_review and previous_fields["domain"] != requested_fields["domain"]),
        "review_domain_changed": bool(previous_review and requested_review and previous_review != requested_review),
        "review_run_id": task.review_run_id,
        # 关联审核记录的快照字段，供前端展示轮次与成绩；未完成时为空。
        "run_no": run.run_no if run is not None else None,
        "domain_run_no": (run.domain_run_no or run.run_no) if run is not None else None,
        "average_score": run.average_score if run is not None else None,
        "warning_count": _run_summary_value(run, "warning_count") if run is not None else None,
        "review_status": run.status if run is not None else None,
        "source_file_name": task.source_file_name,
        "source_file_size": task.source_file_size,
        "error_code": task.error_code,
        "error_message": task.error_message,
        "created_at": _iso(task.created_at),
        "started_at": _iso(task.started_at),
        "finished_at": _iso(task.finished_at),
        "phase": task.phase,
        "phase_label": task.phase_label,
        "current_file": task.current_file,
        "completed_files": task.completed_files,
        "total_files": task.total_files,
        "completed_items": task.completed_items,
        "total_items": task.total_items,
        "last_progress_at": _iso(task.last_progress_at),
        "heartbeat_at": _iso(task.heartbeat_at),
    }


def _material_action(run: ReviewRun | None, task: ReviewTask, system: System | None) -> dict:
    requested = task.requested_review_domain or task.requested_domain
    if requested:
        requested = stored_review_domain(requested, None)
    if task.task_type == "new_full":
        return {"action": "new_system", "exists": False, "latest_run_id": None}
    if task.material_domain_action:
        return {"action": task.material_domain_action, "exists": task.base_run_id is not None, "latest_run_id": task.base_run_id}
    if system is None or not requested:
        return {"action": "new_system" if task.task_type == "new_full" else "unknown", "exists": False, "latest_run_id": None}
    return {"action": "update_domain" if task.base_run_id is not None else "add_domain", "exists": task.base_run_id is not None, "latest_run_id": task.base_run_id}


def _run_summary_value(run: ReviewRun, key: str) -> int:
    try:
        summary = json.loads(run.summary_cache_json) if run.summary_cache_json is not None else (json.loads(run.merged_report_json or "{}").get("summary") or {})
        return int((summary or {}).get(key) or 0)
    except (TypeError, ValueError, json.JSONDecodeError):
        return 0


def _validate_task_identity(
    task_type: str,
    system_id: int | None,
    base_run_id: int | None,
) -> None:
    if task_type not in TASK_TYPES:
        raise ReviewTaskError(400, "REVIEW_TASK_TYPE_INVALID", "审核任务类型不正确。")
    if task_type == "new_full":
        if system_id is not None or base_run_id is not None:
            raise ReviewTaskError(400, "REVIEW_TASK_TARGET_INVALID", "新系统审核不能指定系统或基准轮次。")
        return
    if system_id is None:
        raise ReviewTaskError(400, "REVIEW_TASK_TARGET_INVALID", "审核任务缺少目标系统。")
    if task_type == "recheck" and base_run_id is None:
        raise ReviewTaskError(400, "REVIEW_TASK_TARGET_INVALID", "复审任务缺少基准轮次。")
    if task_type == "existing_full" and base_run_id is None:
        return
    if task_type != "recheck" and base_run_id is not None and task_type != "existing_full":
        raise ReviewTaskError(400, "REVIEW_TASK_TARGET_INVALID", "完整审核不能指定复审基准。")


def _ensure_system_exists(db: Session, task_type: str, system_id: int | None) -> None:
    if task_type == "new_full":
        return
    if db.get(System, system_id) is None:
        raise ReviewTaskError(404, "REVIEW_SYSTEM_NOT_FOUND", "系统不存在。")


def ensure_system_has_no_active_task(db: Session, system_id: int | None) -> None:
    """Reject when the system already has a queued or running review task."""
    _ensure_no_system_activity(db, system_id)


def _ensure_no_system_activity(db: Session, system_id: int | None, *, exclude_upload_id: str | None = None) -> None:
    if system_id is None:
        return
    task_id = db.execute(
        select(ReviewTask.id)
        .where(ReviewTask.system_id == system_id)
        .where(ReviewTask.status.in_(ACTIVE_STATUSES))
        .order_by(ReviewTask.created_at.asc(), ReviewTask.id.asc())
        .limit(1)
    ).scalar_one_or_none()
    if task_id is not None:
        raise ReviewTaskError(
            409,
            "REVIEW_TASK_ALREADY_ACTIVE",
            "该系统已有未完成的审核任务。",
            {"task_id": task_id},
        )
    upload_query = select(ReviewUpload.id).where(
        ReviewUpload.system_id == system_id,
        ReviewUpload.status.in_(ACTIVE_UPLOAD_STATUSES),
    )
    from services.upload_expiry import expired_upload_filter
    upload_query = upload_query.where(~expired_upload_filter())
    if exclude_upload_id is not None:
        upload_query = upload_query.where(ReviewUpload.id != exclude_upload_id)
    upload_id = db.scalar(upload_query.limit(1))
    if upload_id is not None:
        raise ReviewTaskError(409, "REVIEW_UPLOAD_ALREADY_ACTIVE", "该系统已有未完成的上传会话。", {"upload_id": upload_id})


def _ensure_queue_capacity(db: Session) -> None:
    queued = db.execute(
        select(func.count(ReviewTask.id)).where(ReviewTask.status == "queued")
    ).scalar_one()
    if int(queued or 0) >= setting("REVIEW_MAX_QUEUED_TASKS", REVIEW_MAX_QUEUED_TASKS):
        raise ReviewTaskError(
            429,
            "REVIEW_QUEUE_FULL",
            "审核队列已满，请稍后重试。",
            headers={"Retry-After": "30"},
        )


def _begin_immediate(db: Session) -> None:
    begin_write(db)


def _short_text(value: Any, limit: int) -> str:
    text_value = str(value or "").strip()
    return text_value if len(text_value) <= limit else text_value[:limit]


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")
