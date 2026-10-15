"""Persistence and filesystem helpers for streamed review uploads."""
from __future__ import annotations

import json
import logging
import uuid
import zipfile
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from config import REVIEW_MAX_UPLOAD_BYTES, REVIEW_MAX_QUEUED_TASKS, UPLOAD_DIR
from db.models import ReviewRun, ReviewTask, ReviewUpload, System
from services.review_task_service import (
    ReviewTaskError,
    _ensure_no_system_activity,
    _ensure_system_exists,
    _validate_task_identity,
)
from services.upload_expiry import expire_uploads

logger = logging.getLogger(__name__)
ACTIVE_UPLOAD_STATUSES = {"created", "uploading", "validating"}
ERROR_MESSAGE_LIMIT = 1000


class ReviewUploadError(Exception):
    def __init__(self, status_code: int, code: str, message: str, context: dict | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.context = context or {}
        self.headers = {"Retry-After": "30"} if code == "REVIEW_QUEUE_FULL" else {}

    def detail(self) -> dict:
        return {"code": self.code, "message": self.message, "context": self.context}


def create_upload(
    db: Session,
    *,
    task_type: str,
    system_id: int | None,
    base_run_id: int | None,
    file_name: str,
    file_size: int,
    contacts: list[dict] | None,
    domain: str | None = None,
) -> ReviewUpload:
    if type(file_size) is not int or file_size <= 0:
        raise ReviewUploadError(400, "REVIEW_UPLOAD_SIZE_INVALID", "文件大小必须为正整数。")
    if file_size > REVIEW_MAX_UPLOAD_BYTES:
        raise ReviewUploadError(413, "REVIEW_UPLOAD_TOO_LARGE", "上传文件超过大小限制。")
    if not file_name.lower().endswith(".zip"):
        raise ReviewUploadError(400, "REVIEW_UPLOAD_FILE_TYPE_INVALID", "仅支持 .zip 格式的压缩包。")

    if not isinstance(task_type, str) or any(value is not None and (type(value) is not int or value <= 0) for value in (system_id, base_run_id)):
        raise ReviewUploadError(400, "REVIEW_UPLOAD_IDENTITY_INVALID", "任务类型或系统、轮次编号格式不正确。")
    if domain is not None:
        if not isinstance(domain, str) or domain.strip().upper() not in {"BM", "S", "OS"}:
            raise ReviewUploadError(400, "REVIEW_DOMAIN_INVALID", "审核域必须为 BM、S 或 OS。")
        domain = domain.strip().upper()
    if domain is not None and task_type == "existing_full" and base_run_id is None:
        raise ReviewUploadError(400, "REVIEW_BASE_RUN_REQUIRED", "已有系统完整审核需提供当前最新轮次编号。")
    if task_type == "recheck" and domain is not None:
        with_domain = db.get(System, system_id)
        if with_domain is not None and domain != with_domain.domain:
            raise ReviewUploadError(409, "REVIEW_DOMAIN_SWITCH_REQUIRES_FULL", "切换审核域需上传完整材料并执行重新完整审核。")
    expire_uploads(db)
    db.execute(text("BEGIN IMMEDIATE"))
    try:
        _validate_upload_identity(db, task_type, system_id, base_run_id)
        system = db.get(System, system_id) if system_id is not None else None
        if task_type == "existing_full" and base_run_id is not None:
            if system is None or system.latest_run_id != base_run_id:
                raise ReviewUploadError(409, "REVIEW_BASE_RUN_STALE", "系统最新轮次已变化，请刷新后重新提交。", {"base_run_id": base_run_id, "latest_run_id": system.latest_run_id if system else None})
        if task_type == "existing_full" and base_run_id is None and system is not None:
            base_run_id = system.latest_run_id
        previous_domain = system.domain if system is not None else None
        if domain is None and task_type != "new_full":
            domain = previous_domain
    except ReviewTaskError as exc:
        db.rollback()
        raise ReviewUploadError(exc.status_code, exc.code, exc.message, exc.context) from exc
    except ReviewUploadError:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise
    token = uuid.uuid4().hex
    temp_path = UPLOAD_DIR / "review-tasks" / ".tmp" / f"{token}.upload"
    upload = ReviewUpload(
        id=token,
        task_type=task_type,
        system_id=system_id,
        base_run_id=base_run_id,
        requested_domain=domain,
        previous_domain=previous_domain,
        status="created",
        file_name=Path(file_name).name[:512],
        file_size=file_size,
        contacts_json=json.dumps(contacts, ensure_ascii=False, separators=(",", ":")) if contacts else None,
        temp_file_path=temp_path.relative_to(UPLOAD_DIR).as_posix(),
    )
    db.add(upload)
    db.commit()
    db.refresh(upload)
    return upload


def get_upload(db: Session, upload_id: str) -> ReviewUpload | None:
    expire_uploads(db)
    return db.get(ReviewUpload, upload_id)


def begin_upload(db: Session, upload_id: str) -> ReviewUpload:
    expire_uploads(db)
    db.execute(text("BEGIN IMMEDIATE"))
    upload = db.get(ReviewUpload, upload_id)
    if upload is None:
        raise ReviewUploadError(404, "REVIEW_UPLOAD_NOT_FOUND", "上传会话不存在。")
    if upload.status != "created":
        if upload.status in {"review_queued", "failed", "cancelled"}:
            raise ReviewUploadError(409, "REVIEW_UPLOAD_NOT_WRITABLE", "当前上传会话已结束，不能再次上传。", {"status": upload.status})
        raise ReviewUploadError(409, "REVIEW_UPLOAD_ALREADY_ACTIVE", "当前上传会话正在接收。")
    upload.status = "uploading"
    upload.started_at = datetime.utcnow()
    upload.last_progress_at = upload.started_at
    db.commit()
    db.refresh(upload)
    return upload


def update_progress(db: Session, upload_id: str, received_bytes: int) -> None:
    db.execute(text("BEGIN IMMEDIATE"))
    upload = db.get(ReviewUpload, upload_id)
    if upload is None or upload.status != "uploading":
        raise ReviewUploadError(409, "REVIEW_UPLOAD_STATE_CONFLICT", "上传已取消或结束。", {"status": upload.status if upload else None})
    upload.received_bytes = min(max(0, int(received_bytes)), upload.file_size)
    upload.last_progress_at = datetime.utcnow()
    db.commit()


def set_validating(db: Session, upload_id: str, received_bytes: int) -> ReviewUpload:
    db.execute(text("BEGIN IMMEDIATE"))
    upload = db.get(ReviewUpload, upload_id)
    if upload is None:
        raise ReviewUploadError(404, "REVIEW_UPLOAD_NOT_FOUND", "上传会话不存在。")
    if upload.status != "uploading":
        raise ReviewUploadError(409, "REVIEW_UPLOAD_STATE_CONFLICT", "上传会话状态已发生变化。", {"status": upload.status})
    upload.received_bytes = received_bytes
    upload.status = "validating"
    upload.last_progress_at = datetime.utcnow()
    db.commit()
    db.refresh(upload)
    return upload


def fail_upload(db: Session, upload_id: str, code: str, message: str, *, force: bool = False) -> ReviewUpload | None:
    db.execute(text("BEGIN IMMEDIATE"))
    upload = db.get(ReviewUpload, upload_id)
    if upload is None:
        return None
    if upload.status in {"cancelled", "failed"} or (upload.status == "review_queued" and not force):
        return upload
    temp_path = _absolute_upload_path(upload.temp_file_path)
    upload.status = "failed"
    upload.error_code = str(code or "REVIEW_UPLOAD_FAILED")[:64]
    upload.error_message = str(message or "上传失败")[:ERROR_MESSAGE_LIMIT]
    upload.temp_file_path = None
    upload.finished_at = datetime.utcnow()
    db.commit()
    db.refresh(upload)
    _unlink(temp_path)
    return upload


def cancel_upload(db: Session, upload_id: str) -> ReviewUpload:
    db.execute(text("BEGIN IMMEDIATE"))
    try:
        upload = db.get(ReviewUpload, upload_id)
        if upload is None:
            db.rollback()
            raise ReviewUploadError(404, "REVIEW_UPLOAD_NOT_FOUND", "上传会话不存在。")
        if upload.status == "cancelled":
            db.commit()
            db.refresh(upload)
            return upload
        if upload.status not in {"created", "uploading", "validating"} and not (upload.status == "failed" and upload.error_code == "UPLOAD_CLIENT_DISCONNECTED"):
            db.rollback()
            raise ReviewUploadError(409, "REVIEW_UPLOAD_NOT_CANCELLABLE", "上传已结束或进入审核队列，不能取消。", {"status": upload.status, "review_task_id": upload.review_task_id})
        upload.status = "cancelled"
        upload.error_code = None
        upload.error_message = None
        upload.finished_at = datetime.utcnow()
        temp_path = _absolute_upload_path(upload.temp_file_path)
        upload.temp_file_path = None
        db.commit()
        db.refresh(upload)
    except Exception:
        db.rollback()
        raise
    _unlink(temp_path)
    return upload


def recover_interrupted_uploads(session_factory) -> int:
    with session_factory() as db:
        uploads = db.scalars(select(ReviewUpload).where(ReviewUpload.status.in_(ACTIVE_UPLOAD_STATUSES))).all()
        paths = []
        for upload in uploads:
            paths.append(_absolute_upload_path(upload.temp_file_path))
            paths.append(UPLOAD_DIR / "review-tasks" / f"{upload.id}.zip")
            upload.status = "failed"
            upload.error_code = "UPLOAD_INTERRUPTED"
            upload.error_message = "服务重启导致上传中断，请重新上传。"
            upload.temp_file_path = None
            upload.finished_at = datetime.utcnow()
        db.commit()
    for path in paths:
        _unlink(path)
    return len(uploads)


def validate_zip_file(path: Path, expected_size: int) -> None:
    try:
        actual_size = path.stat().st_size
    except OSError as exc:
        raise ReviewUploadError(500, "UPLOAD_STORAGE_FAILED", "上传文件无法读取。") from exc
    if actual_size != expected_size:
        raise ReviewUploadError(400, "REVIEW_UPLOAD_SIZE_MISMATCH", "实际接收大小与声明大小不一致。")
    if actual_size == 0:
        raise ReviewUploadError(400, "REVIEW_UPLOAD_EMPTY", "上传文件为空。")
    try:
        with zipfile.ZipFile(path) as archive:
            members = archive.infolist()
            if len(members) > 5000:
                raise ReviewUploadError(400, "REVIEW_UPLOAD_ARCHIVE_INVALID", "压缩包文件数量超过限制。")
            total_size = 0
            for member in members:
                name = member.filename.replace("\\", "/")
                if name.startswith("/") or ":" in name or any(part == ".." for part in Path(name).parts):
                    raise ReviewUploadError(400, "REVIEW_UPLOAD_ARCHIVE_INVALID", "压缩包包含越界路径。")
                if member.flag_bits & 1:
                    raise ReviewUploadError(400, "REVIEW_UPLOAD_ARCHIVE_INVALID", "不支持加密压缩包，请解密后重新压缩上传。")
                if member.file_size > 100 * 1024 * 1024:
                    raise ReviewUploadError(400, "REVIEW_UPLOAD_ARCHIVE_INVALID", "压缩包单个文件超过解压限制。")
                total_size += member.file_size
            if total_size > 500 * 1024 * 1024:
                raise ReviewUploadError(400, "REVIEW_UPLOAD_ARCHIVE_INVALID", "压缩包解压总大小超过限制。")
    except zipfile.BadZipFile as exc:
        raise ReviewUploadError(400, "REVIEW_UPLOAD_ARCHIVE_INVALID", "上传文件不是有效的 ZIP 压缩包。") from exc


def queue_review_task(db: Session, upload_id: str, source_file_path: str, actual_size: int) -> ReviewTask:
    db.execute(text("BEGIN IMMEDIATE"))
    try:
        upload = db.get(ReviewUpload, upload_id)
        if upload is None:
            db.rollback()
            raise ReviewUploadError(404, "REVIEW_UPLOAD_NOT_FOUND", "上传会话不存在。")
        if upload.status == "review_queued" and upload.review_task_id:
            task = db.get(ReviewTask, upload.review_task_id)
            db.commit()
            if task is not None:
                return task
        if upload.status != "validating":
            db.rollback()
            raise ReviewUploadError(409, "REVIEW_UPLOAD_STATE_CONFLICT", "上传会话不能重复入队。", {"status": upload.status})

        _validate_upload_identity(db, upload.task_type, upload.system_id, upload.base_run_id, exclude_upload_id=upload.id)
        task = ReviewTask(
            task_type=upload.task_type,
            status="queued",
            system_id=upload.system_id,
            base_run_id=upload.base_run_id,
            requested_domain=upload.requested_domain,
            previous_domain=upload.previous_domain,
            source_file_name=upload.file_name,
            source_file_path=source_file_path,
            source_file_size=actual_size,
            request_payload_json=json.dumps({"contacts": json.loads(upload.contacts_json or "[]")}, ensure_ascii=False) if upload.task_type == "new_full" else None,
        )
        db.add(task)
        db.flush()
        upload.actual_file_size = actual_size
        upload.source_file_path = source_file_path
        upload.temp_file_path = None
        upload.review_task_id = task.id
        upload.status = "review_queued"
        upload.received_bytes = actual_size
        upload.last_progress_at = datetime.utcnow()
        upload.finished_at = upload.last_progress_at
        db.commit()
        db.refresh(task)
        return task
    except ReviewTaskError as exc:
        db.rollback()
        raise ReviewUploadError(exc.status_code, exc.code, exc.message, exc.context) from exc
    except Exception:
        db.rollback()
        raise


def upload_to_dict(upload: ReviewUpload) -> dict:
    progress = round(upload.received_bytes * 100 / upload.file_size, 2) if upload.file_size else 0
    return {
        "id": upload.id,
        "status": upload.status,
        "task_type": upload.task_type,
        "system_id": upload.system_id,
        "base_run_id": upload.base_run_id,
        "requested_domain": upload.requested_domain,
        "previous_domain": upload.previous_domain,
        "domain_changed": bool(upload.previous_domain and upload.requested_domain and upload.previous_domain != upload.requested_domain),
        "file_name": upload.file_name,
        "file_size": upload.file_size,
        "received_bytes": upload.received_bytes,
        "actual_file_size": upload.actual_file_size,
        "progress": min(100, progress),
        "error_code": upload.error_code,
        "error_message": upload.error_message,
        "review_task_id": upload.review_task_id,
        "created_at": _iso(upload.created_at),
        "started_at": _iso(upload.started_at),
        "last_progress_at": _iso(upload.last_progress_at),
        "finished_at": _iso(upload.finished_at),
    }


def _validate_upload_identity(
    db: Session,
    task_type: str,
    system_id: int | None,
    base_run_id: int | None,
    *,
    exclude_upload_id: str | None = None,
) -> None:
    _validate_task_identity(task_type, system_id, base_run_id)
    _ensure_system_exists(db, task_type, system_id)
    if task_type == "recheck":
        base_run = db.get(ReviewRun, base_run_id)
        system = db.get(System, system_id)
        if base_run is None or base_run.system_id != system_id or system is None or system.latest_run_id != base_run_id:
            raise ReviewUploadError(
                409,
                "REVIEW_RECHECK_BASIS_STALE",
                "复审基准已不是该系统最新审核记录，请刷新后重新提交。",
                {"base_run_id": base_run_id, "system_id": system_id},
            )
    elif task_type == "existing_full" and base_run_id is not None:
        system = db.get(System, system_id)
        if system is None or system.latest_run_id != base_run_id:
            raise ReviewUploadError(
                409,
                "REVIEW_BASE_RUN_STALE",
                "系统最新轮次已变化，请刷新后重新提交。",
                {"base_run_id": base_run_id, "latest_run_id": system.latest_run_id if system else None},
            )
    _ensure_no_system_activity(db, system_id, exclude_upload_id=exclude_upload_id)
    queued = db.scalar(select(func.count(ReviewTask.id)).where(ReviewTask.status == "queued")) or 0
    if int(queued) >= REVIEW_MAX_QUEUED_TASKS:
        raise ReviewUploadError(429, "REVIEW_QUEUE_FULL", "审核队列已满，请稍后重试。")


def _absolute_upload_path(relative_path: str | None) -> Path | None:
    if not relative_path:
        return None
    path = (UPLOAD_DIR / relative_path).resolve()
    if path != UPLOAD_DIR.resolve() and UPLOAD_DIR.resolve() not in path.parents:
        return None
    return path


def _unlink(path: Path | None) -> None:
    if path is None:
        return
    try:
        path.unlink(missing_ok=True)
    except OSError:
        logger.warning("删除上传临时文件失败: %s", path)


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")
