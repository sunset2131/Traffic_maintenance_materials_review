"""Persistence and state transitions for asynchronous review tasks."""
from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any, Callable

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session, defer

from config import REVIEW_MAX_QUEUED_TASKS
from db.models import ReviewRun, ReviewTask, ReviewUpload, System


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
) -> ReviewTask:
    """Atomically validate and create a queued review task."""
    _validate_task_identity(task_type, system_id, base_run_id)
    _begin_immediate(db)
    try:
        _ensure_system_exists(db, task_type, system_id)
        if requested_domain is not None:
            requested_domain = str(requested_domain).strip().upper()
            if requested_domain not in {"BM", "S", "OS"}:
                raise ReviewTaskError(400, "REVIEW_DOMAIN_INVALID", "审核域必须为 BM、S 或 OS。")
            if task_type == "existing_full" and base_run_id is None:
                raise ReviewTaskError(400, "REVIEW_BASE_RUN_REQUIRED", "已有系统完整审核需提供当前最新轮次编号。")
        if task_type == "existing_full" and base_run_id is not None:
            system = db.get(System, system_id)
            if system is None or system.latest_run_id != base_run_id:
                raise ReviewTaskError(409, "REVIEW_BASE_RUN_STALE", "系统最新轮次已变化，请刷新后重新提交。")
        if task_type == "recheck" and requested_domain is not None:
            system = db.get(System, system_id)
            if system is not None and requested_domain != system.domain:
                raise ReviewTaskError(409, "REVIEW_DOMAIN_SWITCH_REQUIRES_FULL", "切换审核域需上传完整材料并执行重新完整审核。")
        system = db.get(System, system_id) if system_id is not None else None
        if system is not None:
            if previous_domain is None:
                previous_domain = system.domain
            if requested_domain is None:
                requested_domain = system.domain
        _ensure_no_system_activity(db, system_id)
        _ensure_queue_capacity(db)
        task = ReviewTask(
            task_type=task_type,
            status="queued",
            system_id=system_id,
            base_run_id=base_run_id,
            requested_domain=requested_domain,
            previous_domain=previous_domain,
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
    return review_task_to_dict(task, _load_run(db, task.review_run_id))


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
    return {"items": [review_task_to_dict(task, runs.get(task.review_run_id)) for task in tasks]}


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


def review_task_counts(db: Session) -> tuple[int, int]:
    rows = db.execute(
        select(ReviewTask.status, func.count(ReviewTask.id))
        .where(ReviewTask.status.in_(ACTIVE_STATUSES))
        .group_by(ReviewTask.status)
    ).all()
    counts = dict(rows)
    return int(counts.get("running", 0)), int(counts.get("queued", 0))


def review_task_to_dict(task: ReviewTask, run: ReviewRun | None = None) -> dict:
    return {
        "id": task.id,
        "task_type": task.task_type,
        "status": task.status,
        "system_id": task.system_id,
        "base_run_id": task.base_run_id,
        "requested_domain": task.requested_domain,
        "previous_domain": task.previous_domain,
        "domain_changed": bool(task.previous_domain and task.requested_domain and task.previous_domain != task.requested_domain),
        "review_run_id": task.review_run_id,
        # 关联审核记录的快照字段，供前端展示轮次与成绩；未完成时为空。
        "run_no": run.run_no if run is not None else None,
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
        ReviewUpload.status.in_(("created", "uploading", "validating")),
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
    if int(queued or 0) >= REVIEW_MAX_QUEUED_TASKS:
        raise ReviewTaskError(
            429,
            "REVIEW_QUEUE_FULL",
            "审核队列已满，请稍后重试。",
            headers={"Retry-After": "30"},
        )


def _begin_immediate(db: Session) -> None:
    db.execute(text("BEGIN IMMEDIATE"))


def _short_text(value: Any, limit: int) -> str:
    text_value = str(value or "").strip()
    return text_value if len(text_value) <= limit else text_value[:limit]


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")
