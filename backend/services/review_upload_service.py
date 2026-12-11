"""Persistence and filesystem helpers for streamed review uploads."""
from __future__ import annotations

import json
import logging
import uuid
import zipfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

from sqlalchemy import select
from sqlalchemy.orm import Session

from config import REVIEW_MAX_UPLOAD_BYTES, UPLOAD_DIR, setting, settings_scope
from db.models import ACTIVE_UPLOAD_STATUSES, UPLOAD_TRANSFER_STATUSES, ReviewRun, ReviewTask, ReviewUpload, System
from db.transactions import begin_write
from pipeline.archive_handler import _fix_filename, _should_ignore, is_legacy_office_file
from pipeline.doc_parser import SUPPORTED_EXTS
from services.review_task_service import (
    ReviewTaskError,
    _ensure_no_system_activity,
    _ensure_queue_capacity,
    _ensure_system_exists,
    _validate_task_identity,
)
from services.upload_expiry import cleanup_terminal_upload_archives, expire_uploads, expired_upload_filter, expired_upload_message
from services.domain_catalog import ReviewDomainError, business_domain, normalize_review_domain, stored_review_domain
from services.system_identity import SystemIdentityError, ensure_new_name, validate_system_name
from services.system_service import normalize_system_name
from services.review_domain_state import run_domain_condition
from services.material_domain_action import validate_action

logger = logging.getLogger(__name__)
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


@dataclass(frozen=True)
class UploadPreflight:
    legacy_office_files: list[str]
    can_continue: bool

    def to_dict(self) -> dict:
        return {"legacy_office_files": self.legacy_office_files, "can_continue": self.can_continue}


@settings_scope()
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
    review_domain: str | None = None,
    system_name: str | None = None,
    material_domain_action: str | None = None,
    source_review_domain: str | None = None,
    source_base_run_id: int | None = None,
) -> ReviewUpload:
    if type(file_size) is not int or file_size <= 0:
        raise ReviewUploadError(400, "REVIEW_UPLOAD_SIZE_INVALID", "文件大小必须为正整数。")
    if file_size > setting("REVIEW_MAX_UPLOAD_BYTES", REVIEW_MAX_UPLOAD_BYTES):
        raise ReviewUploadError(413, "REVIEW_UPLOAD_TOO_LARGE", "上传文件超过大小限制。")
    if not file_name.lower().endswith(".zip"):
        raise ReviewUploadError(400, "REVIEW_UPLOAD_FILE_TYPE_INVALID", "仅支持 .zip 格式的压缩包。")

    if not isinstance(task_type, str) or any(value is not None and (type(value) is not int or value <= 0) for value in (system_id, base_run_id)):
        raise ReviewUploadError(400, "REVIEW_UPLOAD_IDENTITY_INVALID", "任务类型或系统、轮次编号格式不正确。")
    try:
        selected_review = normalize_review_domain(review_domain if review_domain is not None else domain, allow_none=True)
    except ReviewDomainError as exc:
        raise ReviewUploadError(400, "REVIEW_DOMAIN_INVALID", str(exc)) from exc
    selected_domain = business_domain(selected_review) if selected_review else None
    try:
        if system_name is not None:
            if task_type != "new_full":
                raise SystemIdentityError(400, "REVIEW_SYSTEM_NAME_INVALID", "已有系统请使用 system_id 指定身份，不允许通过上传修改名称。")
            system_name = validate_system_name(system_name)
    except SystemIdentityError as exc:
        raise ReviewUploadError(exc.status_code, exc.code, str(exc), exc.context) from exc
    expire_uploads(db)
    begin_write(db)
    try:
        _validate_upload_identity(db, task_type, system_id, base_run_id, review_domain=selected_review)
        material_domain_action, source_review_domain, source_base_run_id = validate_action(
            db, task_type=task_type, system_id=system_id, target_domain=selected_review,
            base_run_id=base_run_id, action=material_domain_action,
            source_domain=source_review_domain, source_base_run_id=source_base_run_id,
            error_type=ReviewUploadError,
        )
        if system_name is not None:
            ensure_new_name(db, system_name)
        system = db.get(System, system_id) if system_id is not None else None
        if task_type == "existing_full" and base_run_id is not None:
            base_run = db.get(ReviewRun, base_run_id)
            base_category = stored_review_domain(base_run.review_domain, base_run.domain) if base_run else None
            if system is None or base_run is None or base_run.system_id != system.id:
                raise ReviewUploadError(409, "REVIEW_BASE_RUN_STALE", "审核基准轮次不存在或不属于该系统。", {"base_run_id": base_run_id})
            if selected_review is not None and base_category != selected_review:
                raise ReviewUploadError(409, "REVIEW_BASE_RUN_DOMAIN_MISMATCH", "审核基准轮次不属于本次选择的材料域。", {"base_run_id": base_run_id, "review_domain": selected_review})
            if selected_review is None and system.latest_run_id != base_run_id:
                raise ReviewUploadError(409, "REVIEW_BASE_RUN_STALE", "系统最新轮次已变化，请刷新后重新提交。", {"base_run_id": base_run_id, "latest_run_id": system.latest_run_id})
            latest_domain_run = db.execute(
                select(ReviewRun.id)
                .where(ReviewRun.system_id == system.id, run_domain_condition(base_category))
                .order_by(ReviewRun.run_no.desc(), ReviewRun.id.desc())
                .limit(1)
            ).scalar_one_or_none()
            if latest_domain_run != base_run_id:
                raise ReviewUploadError(409, "REVIEW_BASE_RUN_STALE", "该材料域已有更新轮次，请刷新后重新提交。", {"base_run_id": base_run_id, "latest_run_id": latest_domain_run})
        if task_type == "existing_full" and base_run_id is None and system is not None:
            if selected_review is None:
                base_run_id = system.latest_run_id or db.scalar(select(ReviewRun.id).where(
                    ReviewRun.system_id == system.id,
                ).order_by(ReviewRun.run_no.desc(), ReviewRun.id.desc()).limit(1))
            else:
                base_run_id = db.execute(
                    select(ReviewRun.id)
                    .where(ReviewRun.system_id == system.id, run_domain_condition(selected_review))
                    .order_by(ReviewRun.run_no.desc(), ReviewRun.id.desc())
                    .limit(1)
                ).scalar_one_or_none()
                if base_run_id is not None:
                    raise ReviewUploadError(400, "REVIEW_BASE_RUN_REQUIRED", "更新已有材料域必须提供该域最新轮次 base_run_id。")
        previous_review = None
        if system is not None and base_run_id is not None:
            base_run = db.get(ReviewRun, base_run_id)
            if base_run is not None:
                previous_review = stored_review_domain(base_run.review_domain, base_run.domain)
        if selected_review and previous_review != selected_review:
            previous_review = None
        previous_domain = business_domain(previous_review) if previous_review else None
        if selected_review is None and task_type != "new_full":
            selected_review = previous_review
            selected_domain = previous_domain
    except (ReviewTaskError, SystemIdentityError) as exc:
        db.rollback()
        raise ReviewUploadError(exc.status_code, exc.code, str(exc), exc.context) from exc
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
        requested_domain=selected_domain,
        previous_domain=previous_domain,
        requested_review_domain=selected_review,
        previous_review_domain=previous_review,
        material_domain_action=material_domain_action or ("update_domain" if base_run_id is not None else "add_domain") if task_type == "existing_full" and selected_review else material_domain_action,
        source_review_domain=source_review_domain,
        source_base_run_id=source_base_run_id,
        requested_system_name=system_name,
        requested_normalized_name=normalize_system_name(system_name) if system_name else None,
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


@settings_scope()
def get_upload_status(db: Session, upload_id: str) -> dict | None:
    now = datetime.utcnow()
    record = db.execute(select(ReviewUpload, expired_upload_filter(now)).where(ReviewUpload.id == upload_id)).one_or_none()
    if record is None:
        return None
    upload, expired = record
    payload = upload_to_dict(upload)
    if expired:
        payload.update(status="failed", error_code="UPLOAD_SESSION_EXPIRED", finished_at=_iso(now), error_message=expired_upload_message(upload))
        payload.pop("legacy_office_files", None)
        payload.pop("can_continue", None)
    return payload


def begin_upload(db: Session, upload_id: str) -> ReviewUpload:
    expire_uploads(db)
    begin_write(db)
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
    begin_write(db)
    upload = db.get(ReviewUpload, upload_id)
    if upload is None or upload.status != "uploading":
        raise ReviewUploadError(409, "REVIEW_UPLOAD_STATE_CONFLICT", "上传已取消或结束。", {"status": upload.status if upload else None})
    upload.received_bytes = min(max(0, int(received_bytes)), upload.file_size)
    upload.last_progress_at = datetime.utcnow()
    db.commit()


def set_validating(db: Session, upload_id: str, received_bytes: int) -> ReviewUpload:
    begin_write(db)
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
    begin_write(db)
    upload = db.get(ReviewUpload, upload_id)
    if upload is None:
        return None
    if upload.status in {"cancelled", "failed"} or (upload.status == "review_queued" and not force):
        return upload
    temp_path = _absolute_upload_path(upload.temp_file_path)
    staged = upload.status == "awaiting_confirmation"
    upload.status = "failed"
    upload.error_code = str(code or "REVIEW_UPLOAD_FAILED")[:64]
    upload.error_message = str(message or "上传失败")[:ERROR_MESSAGE_LIMIT]
    upload.preflight_json = None
    if not staged:
        upload.temp_file_path = None
    upload.finished_at = datetime.utcnow()
    db.commit()
    if staged:
        cleanup_terminal_upload_archives(db, [upload_id])
    else:
        _unlink(temp_path)
    db.refresh(upload)
    return upload


def cancel_upload(db: Session, upload_id: str) -> ReviewUpload:
    expire_uploads(db)
    begin_write(db)
    try:
        upload = db.get(ReviewUpload, upload_id)
        if upload is None:
            db.rollback()
            raise ReviewUploadError(404, "REVIEW_UPLOAD_NOT_FOUND", "上传会话不存在。")
        if upload.status in ACTIVE_UPLOAD_STATUSES and db.scalar(
            select(ReviewUpload.id).where(ReviewUpload.id == upload_id, expired_upload_filter())
        ):
            raise ReviewUploadError(409, "REVIEW_UPLOAD_NOT_CANCELLABLE", "上传会话已过期。", {"status": "failed"})
        if upload.status == "cancelled":
            db.commit()
            if upload.temp_file_path:
                cleanup_terminal_upload_archives(db, [upload_id])
            db.refresh(upload)
            return upload
        if upload.status not in ACTIVE_UPLOAD_STATUSES and not (upload.status == "failed" and upload.error_code == "UPLOAD_CLIENT_DISCONNECTED"):
            db.rollback()
            raise ReviewUploadError(409, "REVIEW_UPLOAD_NOT_CANCELLABLE", "上传已结束或进入审核队列，不能取消。", {"status": upload.status, "review_task_id": upload.review_task_id})
        staged = upload.status == "awaiting_confirmation"
        upload.status = "cancelled"
        upload.error_code = None
        upload.error_message = None
        upload.preflight_json = None
        upload.finished_at = datetime.utcnow()
        temp_path = _absolute_upload_path(upload.temp_file_path)
        if not staged:
            upload.temp_file_path = None
        db.commit()
        if staged:
            cleanup_terminal_upload_archives(db, [upload_id])
        else:
            _unlink(temp_path)
        db.refresh(upload)
    except Exception:
        db.rollback()
        raise
    return upload


def recover_interrupted_uploads(session_factory) -> int:
    with session_factory() as db:
        uploads = db.scalars(select(ReviewUpload).where(ReviewUpload.status.in_(UPLOAD_TRANSFER_STATUSES))).all()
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


@settings_scope()
def validate_zip_file(path: Path, expected_size: int, *, require_zip: bool = True) -> UploadPreflight:
    try:
        actual_size = path.stat().st_size
    except OSError as exc:
        raise ReviewUploadError(500, "UPLOAD_STORAGE_FAILED", "上传文件无法读取。") from exc
    if actual_size != expected_size:
        raise ReviewUploadError(400, "REVIEW_UPLOAD_SIZE_MISMATCH", "实际接收大小与声明大小不一致。")
    if actual_size == 0:
        raise ReviewUploadError(400, "REVIEW_UPLOAD_EMPTY", "上传文件为空。")
    legacy_office_files = {}
    can_continue = False
    try:
        with zipfile.ZipFile(path) as archive:
            members = archive.infolist()
            if len(members) > 5000:
                raise ReviewUploadError(400, "REVIEW_UPLOAD_ARCHIVE_INVALID", "压缩包文件数量超过限制。")
            total_size = 0
            for member in members:
                filename = _fix_filename(member).replace("\\", "/")
                for name in (member.filename, filename):
                    name = name.replace("\\", "/")
                    if name.startswith("/") or ":" in name or "\x00" in name or ".." in PurePosixPath(name).parts:
                        raise ReviewUploadError(400, "REVIEW_UPLOAD_ARCHIVE_INVALID", "压缩包包含越界路径。")
                if member.flag_bits & 1:
                    raise ReviewUploadError(400, "REVIEW_UPLOAD_ARCHIVE_INVALID", "不支持加密压缩包，请解密后重新压缩上传。")
                if member.file_size > 100 * 1024 * 1024:
                    raise ReviewUploadError(400, "REVIEW_UPLOAD_ARCHIVE_INVALID", "压缩包单个文件超过解压限制。")
                total_size += member.file_size
                if member.is_dir() or filename.endswith("/") or _should_ignore(filename):
                    continue
                if is_legacy_office_file(filename):
                    legacy_office_files[filename] = None
                elif member.file_size and PurePosixPath(filename).suffix.lower() in SUPPORTED_EXTS:
                    can_continue = True
            if total_size > 500 * 1024 * 1024:
                raise ReviewUploadError(400, "REVIEW_UPLOAD_ARCHIVE_INVALID", "压缩包解压总大小超过限制。")
    except zipfile.BadZipFile as exc:
        if not require_zip:
            return UploadPreflight([], False)
        raise ReviewUploadError(400, "REVIEW_UPLOAD_ARCHIVE_INVALID", "上传文件不是有效的 ZIP 压缩包。") from exc
    return UploadPreflight(sorted(legacy_office_files, key=str.casefold), can_continue)


def stage_upload_confirmation(
    db: Session, upload_id: str, source_file_path: str, actual_size: int, preflight: UploadPreflight,
) -> dict:
    begin_write(db)
    try:
        upload = db.get(ReviewUpload, upload_id)
        if upload is None:
            raise ReviewUploadError(404, "REVIEW_UPLOAD_NOT_FOUND", "上传会话不存在。")
        if upload.status != "validating":
            raise ReviewUploadError(409, "REVIEW_UPLOAD_STATE_CONFLICT", "上传会话状态已发生变化。", {"status": upload.status})
        upload.actual_file_size = actual_size
        upload.temp_file_path = source_file_path
        upload.preflight_json = json.dumps(preflight.to_dict(), ensure_ascii=False)
        upload.status = "awaiting_confirmation"
        upload.last_progress_at = datetime.utcnow()
        result = upload_to_dict(upload)
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise


@settings_scope()
def queue_review_task(
    db: Session, upload_id: str, source_file_path: str | None = None, actual_size: int | None = None, *, confirmed: bool = False,
) -> ReviewTask:
    if confirmed:
        expire_uploads(db)
    begin_write(db)
    try:
        upload = db.get(ReviewUpload, upload_id)
        if upload is None:
            db.rollback()
            raise ReviewUploadError(404, "REVIEW_UPLOAD_NOT_FOUND", "上传会话不存在。")
        if upload.status == "review_queued" and upload.review_task_id and (not confirmed or upload.preflight_json):
            task = db.get(ReviewTask, upload.review_task_id)
            if task is not None:
                db.expunge(task)
                db.commit()
                return task
        if confirmed:
            if upload.error_code == "UPLOAD_SESSION_EXPIRED" or db.scalar(
                select(ReviewUpload.id).where(ReviewUpload.id == upload_id, expired_upload_filter())
            ):
                raise ReviewUploadError(409, "UPLOAD_SESSION_EXPIRED", "上传确认已过期，请重新上传。")
            if upload.status != "awaiting_confirmation":
                raise ReviewUploadError(409, "REVIEW_UPLOAD_STATE_CONFLICT", "上传会话当前不能确认预审。", {"status": upload.status})
            preflight = json.loads(upload.preflight_json or "{}")
            if not preflight.get("can_continue"):
                raise ReviewUploadError(409, "REVIEW_UPLOAD_NO_REVIEWABLE_FILES", "跳过旧格式后没有可预审的文件，请修改后重新上传。")
            source_file_path = upload.temp_file_path
            actual_size = upload.actual_file_size
            path = _absolute_upload_path(source_file_path)
            if path is None or not path.is_file():
                raise ReviewUploadError(409, "REVIEW_UPLOAD_FILE_MISSING", "待确认的 ZIP 已不可用，请重新上传。")
        elif upload.status != "validating":
            raise ReviewUploadError(409, "REVIEW_UPLOAD_STATE_CONFLICT", "上传会话不能重复入队。", {"status": upload.status})

        _validate_upload_identity(db, upload.task_type, upload.system_id, upload.base_run_id, exclude_upload_id=upload.id)
        if upload.requested_system_name:
            ensure_new_name(db, upload.requested_system_name, exclude_upload_id=upload.id)
        task = ReviewTask(
            task_type=upload.task_type,
            status="queued",
            system_id=upload.system_id,
            base_run_id=upload.base_run_id,
            requested_domain=upload.requested_domain,
            previous_domain=upload.previous_domain,
            requested_review_domain=upload.requested_review_domain,
            previous_review_domain=upload.previous_review_domain,
            material_domain_action=upload.material_domain_action,
            source_review_domain=upload.source_review_domain,
            source_base_run_id=upload.source_base_run_id,
            requested_system_name=upload.requested_system_name,
            requested_normalized_name=upload.requested_normalized_name,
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
    except (ReviewTaskError, SystemIdentityError) as exc:
        db.rollback()
        raise ReviewUploadError(exc.status_code, exc.code, str(exc), exc.context) from exc
    except Exception:
        db.rollback()
        raise


def upload_to_dict(upload: ReviewUpload) -> dict:
    progress = round(upload.received_bytes * 100 / upload.file_size, 2) if upload.file_size else 0
    requested_review = stored_review_domain(upload.requested_review_domain, upload.requested_domain) if upload.requested_review_domain or upload.requested_domain else None
    previous_review = stored_review_domain(upload.previous_review_domain, upload.previous_domain) if upload.previous_review_domain or upload.previous_domain else None
    requested_domain = business_domain(requested_review) if requested_review else None
    previous_domain = business_domain(previous_review) if previous_review else None
    return {
        "id": upload.id,
        "status": upload.status,
        "task_type": upload.task_type,
        "system_id": upload.system_id,
        "requested_system_name": upload.requested_system_name,
        "base_run_id": upload.base_run_id,
        "material_domain_action": upload.material_domain_action,
        "source_review_domain": upload.source_review_domain,
        "source_base_run_id": upload.source_base_run_id,
        "requested_domain": requested_domain,
        "previous_domain": previous_domain,
        "requested_review_domain": requested_review,
        "previous_review_domain": previous_review,
        "requested_system_type": "OS纳管" if requested_review == "S-OS" else "应用系统" if requested_review else None,
        "previous_system_type": "OS纳管" if previous_review == "S-OS" else "应用系统" if previous_review else None,
        "domain_changed": bool(previous_domain and requested_domain and previous_domain != requested_domain),
        "review_domain_changed": bool(previous_review and requested_review and previous_review != requested_review),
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
        **(json.loads(upload.preflight_json) if upload.preflight_json else {}),
    }


def _validate_upload_identity(
    db: Session,
    task_type: str,
    system_id: int | None,
    base_run_id: int | None,
    *,
    exclude_upload_id: str | None = None,
    review_domain: str | None = None,
) -> None:
    _validate_task_identity(task_type, system_id, base_run_id)
    _ensure_system_exists(db, task_type, system_id)
    upload = db.get(ReviewUpload, exclude_upload_id) if exclude_upload_id else None
    selected = upload.requested_review_domain if upload else review_domain
    if upload is not None:
        validate_action(
            db, task_type=task_type, system_id=system_id, target_domain=selected,
            base_run_id=base_run_id, action=upload.material_domain_action,
            source_domain=upload.source_review_domain, source_base_run_id=upload.source_base_run_id,
            error_type=ReviewUploadError,
        )
    if task_type == "recheck":
        base_run = db.get(ReviewRun, base_run_id)
        system = db.get(System, system_id)
        category = selected or (stored_review_domain(base_run.review_domain, base_run.domain) if base_run else None)
        if base_run and selected and stored_review_domain(base_run.review_domain, base_run.domain) != selected:
            raise ReviewUploadError(409, "REVIEW_BASE_RUN_DOMAIN_MISMATCH", "复审基准不属于所选材料域；新增域材料请提交完整审核。")
        latest_id = db.scalar(select(ReviewRun.id).where(ReviewRun.system_id == system_id, run_domain_condition(category)).order_by(ReviewRun.run_no.desc(), ReviewRun.id.desc()).limit(1)) if category else None
        if base_run is None or base_run.system_id != system_id or system is None or latest_id != base_run_id:
            raise ReviewUploadError(
                409,
                "REVIEW_RECHECK_BASIS_STALE",
                "复审基准已不是该材料域最新审核记录，请刷新后重新提交。",
                {"base_run_id": base_run_id, "system_id": system_id},
            )
    elif task_type == "existing_full" and base_run_id is not None:
        system = db.get(System, system_id)
        base_run = db.get(ReviewRun, base_run_id)
        if system is None or base_run is None or base_run.system_id != system_id:
            raise ReviewUploadError(409, "REVIEW_BASE_RUN_STALE", "审核基准轮次不存在或不属于该系统。", {"base_run_id": base_run_id})
        if selected and stored_review_domain(base_run.review_domain, base_run.domain) != selected:
            raise ReviewUploadError(409, "REVIEW_BASE_RUN_DOMAIN_MISMATCH", "审核基准轮次不属于本次选择的材料域。", {"base_run_id": base_run_id, "review_domain": selected})
        category = selected or stored_review_domain(base_run.review_domain, base_run.domain)
        latest_id = db.scalar(select(ReviewRun.id).where(ReviewRun.system_id == system_id, run_domain_condition(category)).order_by(ReviewRun.run_no.desc(), ReviewRun.id.desc()).limit(1))
        if latest_id != base_run_id:
            raise ReviewUploadError(409, "REVIEW_BASE_RUN_STALE", "该材料域已有更新轮次，请刷新后重新提交。", {"base_run_id": base_run_id, "latest_run_id": latest_id})
    elif task_type == "existing_full" and upload is not None and selected:
        latest_id = db.scalar(select(ReviewRun.id).where(ReviewRun.system_id == system_id, run_domain_condition(selected)).limit(1))
        if latest_id is not None:
            raise ReviewUploadError(409, "REVIEW_BASE_RUN_STALE", "该材料域已存在审核轮次，请刷新后重新提交。")
    _ensure_no_system_activity(db, system_id, exclude_upload_id=exclude_upload_id)
    _ensure_queue_capacity(db)


def _absolute_upload_path(relative_path: str | None) -> Path | None:
    if not relative_path:
        return None
    path = (UPLOAD_DIR / relative_path).resolve()
    if path != UPLOAD_DIR.resolve() and UPLOAD_DIR.resolve() not in path.parents:
        return None
    return path


def _unlink(path: Path | None) -> bool:
    if path is None:
        return True
    try:
        path.unlink(missing_ok=True)
    except OSError:
        logger.warning("删除上传临时文件失败: %s", path)
        return False
    return True


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")
