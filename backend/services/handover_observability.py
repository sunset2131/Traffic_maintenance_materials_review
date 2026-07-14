"""Read-only operational metrics without exposing message content or recipients."""
from __future__ import annotations

import shutil
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from config import DATABASE_PATH, HANDOVER_ATTACHMENT_DIR
from db.handover_models import HandoverContentObject, HandoverEmailDelivery, HandoverEmailDraft, SystemInformationProfile


def metrics_resource(db: Session) -> dict:
    profile_counts = _group_counts(db, SystemInformationProfile.status)
    draft_counts = _group_counts(db, HandoverEmailDraft.status)
    delivery_counts = {
        f"{kind}:{status}": count
        for kind, status, count in db.execute(
            select(HandoverEmailDelivery.delivery_type, HandoverEmailDelivery.status, func.count(HandoverEmailDelivery.id))
            .group_by(HandoverEmailDelivery.delivery_type, HandoverEmailDelivery.status)
        ).all()
    }
    oldest_pending = db.execute(
        select(func.min(HandoverEmailDelivery.requested_at)).where(HandoverEmailDelivery.status == "pending")
    ).scalar_one()
    pending_age = max(0, int((datetime.utcnow() - oldest_pending).total_seconds())) if oldest_pending else None
    content_bytes = db.execute(select(func.coalesce(func.sum(HandoverContentObject.size_bytes), 0))).scalar_one()
    root = HANDOVER_ATTACHMENT_DIR.resolve()
    root.mkdir(parents=True, exist_ok=True)
    disk = shutil.disk_usage(root)
    return {
        "profiles": profile_counts,
        "drafts": draft_counts,
        "deliveries": delivery_counts,
        "oldest_pending_age_seconds": pending_age,
        "database_size_bytes": DATABASE_PATH.stat().st_size if DATABASE_PATH and DATABASE_PATH.exists() else None,
        "content_object_bytes": int(content_bytes or 0),
        "storage_free_bytes": disk.free,
        "storage_total_bytes": disk.total,
    }


def _group_counts(db: Session, column) -> dict:
    return {status: count for status, count in db.execute(select(column, func.count()).group_by(column)).all()}
