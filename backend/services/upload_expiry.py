"""Deadlines shared by submission guards and upload housekeeping."""
from datetime import datetime, timedelta

from sqlalchemy import and_, func, or_, select, update

from config import UPLOAD_CREATED_TTL, UPLOAD_IDLE_TIMEOUT, UPLOAD_VALIDATING_TTL, setting, settings_scope
from db.models import ReviewUpload
from db.transactions import begin_write


def expired_upload_filter(now=None):
    now = now or datetime.utcnow()
    created_ttl = setting("UPLOAD_CREATED_TTL", UPLOAD_CREATED_TTL)
    idle_timeout = setting("UPLOAD_IDLE_TIMEOUT", UPLOAD_IDLE_TIMEOUT)
    validating_ttl = setting("UPLOAD_VALIDATING_TTL", UPLOAD_VALIDATING_TTL)
    return or_(
        and_(ReviewUpload.status == "created", ReviewUpload.created_at <= now - timedelta(seconds=created_ttl)),
        and_(ReviewUpload.status == "uploading", func.coalesce(ReviewUpload.last_progress_at, ReviewUpload.started_at, ReviewUpload.created_at) <= now - timedelta(seconds=idle_timeout + 15)),
        and_(ReviewUpload.status == "validating", func.coalesce(ReviewUpload.last_progress_at, ReviewUpload.created_at) <= now - timedelta(seconds=validating_ttl)),
        and_(ReviewUpload.status == "awaiting_confirmation", func.coalesce(ReviewUpload.last_progress_at, ReviewUpload.created_at) <= now - timedelta(seconds=created_ttl)),
    )


def expired_upload_message(upload):
    return "上传确认已过期，请重新上传。" if upload.preflight_json else "上传会话长时间未继续或校验超时，请重新上传。"


@settings_scope()
def expire_uploads(db):
    candidate = db.scalar(select(ReviewUpload.id).where(expired_upload_filter()).limit(1))
    db.rollback()
    if candidate is None:
        return 0
    begin_write(db)
    uploads = db.scalars(select(ReviewUpload).where(expired_upload_filter())).all()
    paths = []
    pending_ids = []
    for upload in uploads:
        if upload.status == "awaiting_confirmation":
            pending_ids.append(upload.id)
        else:
            paths.extend((upload.temp_file_path, f"review-tasks/{upload.id}.zip"))
            upload.temp_file_path = None
        upload.status = "failed"
        upload.error_code = "UPLOAD_SESSION_EXPIRED"
        upload.error_message = expired_upload_message(upload)
        upload.preflight_json = None
        upload.finished_at = datetime.utcnow()
    db.commit()
    from services.review_upload_service import _absolute_upload_path, _unlink
    for path in paths:
        _unlink(_absolute_upload_path(path))
    if pending_ids:
        cleanup_terminal_upload_archives(db, pending_ids)
    return len(uploads)


def cleanup_terminal_upload_archives(db, upload_ids=None) -> None:
    """Retry deletion of staged ZIPs after their sessions end."""
    from services.review_upload_service import _absolute_upload_path, _unlink

    terminal = ReviewUpload.status.in_(("cancelled", "failed"))
    archived = ReviewUpload.temp_file_path.like("review-tasks/%.zip")
    query = select(ReviewUpload.id, ReviewUpload.temp_file_path).where(terminal, archived)
    if upload_ids is not None:
        query = query.where(ReviewUpload.id.in_(upload_ids))
    paths = db.execute(query).all()
    db.rollback()
    deleted = [
        upload_id for upload_id, path in paths
        if path == f"review-tasks/{upload_id}.zip" and _unlink(_absolute_upload_path(path))
    ]
    if deleted:
        begin_write(db)
        db.execute(update(ReviewUpload).where(terminal, archived, ReviewUpload.id.in_(deleted)).values(temp_file_path=None))
        db.commit()
