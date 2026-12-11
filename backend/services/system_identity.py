"""Explicit system naming and upload-name reservations."""
import json

from sqlalchemy import or_, select

from db.models import ACTIVE_UPLOAD_STATUSES, ReviewRun, ReviewTask, ReviewUpload, System
from services.domain_catalog import category_fields, stored_review_domain, system_domain_fields
from services.system_service import normalize_system_name
from services.upload_expiry import expired_upload_filter


class SystemIdentityError(ValueError):
    def __init__(self, status_code, code, message, context=None):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.context = context or {}


def validate_system_name(value):
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > 200:
        raise SystemIdentityError(400, "REVIEW_SYSTEM_NAME_INVALID", "系统名称必须为 1 到 200 个字符。")
    name = value.strip()
    if any(ord(char) < 32 or ord(char) == 127 for char in name):
        raise SystemIdentityError(400, "REVIEW_SYSTEM_NAME_INVALID", "系统名称不能包含控制字符。")
    return name


def name_conflicts(db, name):
    normalized = normalize_system_name(name)
    matches = db.scalars(select(System).where(or_(
        System.normalized_name == normalized, System.normalized_alias == normalized,
    )).order_by(System.id)).all()
    if not matches:
        return []
    latest_runs = dict(db.execute(select(ReviewRun.id, ReviewRun.run_no).where(
        ReviewRun.id.in_([system.latest_run_id for system in matches if system.latest_run_id]),
    )).all())
    return [{
        "id": system.id,
        "system_name": system.system_name,
        "system_alias": system.system_alias,
        "display_name": system.system_alias or system.system_name,
        **category_fields(stored_review_domain(system.review_domain, system.domain)),
        **system_domain_fields(json.loads(system.review_domains_json or "[]") or [stored_review_domain(system.review_domain, system.domain)]),
        "latest_runs_by_domain": json.loads(system.latest_runs_by_domain_json or "{}"),
        "latest_run_id": system.latest_run_id,
        "latest_run_no": latest_runs.get(system.latest_run_id),
    } for system in matches]


def ensure_new_name(db, name, *, exclude_upload_id=None, exclude_task_id=None):
    conflicts = name_conflicts(db, name)
    if conflicts:
        raise SystemIdentityError(409, "REVIEW_SYSTEM_NAME_CONFLICT", "存在同名系统，请选择已有系统作为新一轮审核，或修改名称后新建。", {"candidates": conflicts})
    normalized = normalize_system_name(name)
    uploads = select(ReviewUpload.id).where(
        ReviewUpload.task_type == "new_full",
        ReviewUpload.requested_normalized_name == normalized,
        ReviewUpload.status.in_(ACTIVE_UPLOAD_STATUSES),
        ~expired_upload_filter(),
    )
    tasks = select(ReviewTask.id).where(
        ReviewTask.task_type == "new_full",
        ReviewTask.requested_normalized_name == normalized,
        ReviewTask.status.in_(("queued", "running")),
    )
    if exclude_upload_id:
        uploads = uploads.where(ReviewUpload.id != exclude_upload_id)
    if exclude_task_id:
        tasks = tasks.where(ReviewTask.id != exclude_task_id)
    upload_id = db.scalar(uploads.limit(1))
    task_id = db.scalar(tasks.limit(1))
    if upload_id is not None or task_id is not None:
        raise SystemIdentityError(409, "REVIEW_SYSTEM_NAME_BUSY", "该名称已有上传或审核正在进行，请等待完成或修改名称。", {"upload_id": upload_id, "task_id": task_id})
