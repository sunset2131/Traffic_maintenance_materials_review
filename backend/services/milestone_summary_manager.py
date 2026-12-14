"""Independent background queue for AI-written milestone summaries."""
from __future__ import annotations

import logging
import hashlib
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Callable

from sqlalchemy import select, update
from sqlalchemy.orm import Session, load_only

from config import NOTIFICATION_ENABLED, setting, settings_scope
from services.summary_lease import authorized
from services.notification_service import send_review_run_notification
from db.models import ReviewMilestoneSummary, ReviewRun
from db.transactions import begin_write
from services.milestone_summary_service import (
    MAX_ATTEMPTS,
    PROMPT_VERSION,
    claim_next_summary,
    ensure_milestone_summary,
    process_milestone_summary,
)


logger = logging.getLogger(__name__)


def discard_pending_notifications(db: Session) -> None:
    """Consume outstanding automatic delivery requests in the caller's transaction."""
    db.execute(
        update(ReviewMilestoneSummary)
        .where(
            authorized(ReviewMilestoneSummary),
            ReviewMilestoneSummary.notification_requested.is_(True),
            ReviewMilestoneSummary.notification_dispatched.is_(False),
        )
        .values(notification_dispatched=True)
    )


class MilestoneSummaryManager:
    def __init__(self, session_factory: Callable[[], Session]):
        self._session_factory = session_factory
        self._executor: ThreadPoolExecutor | None = None
        self._stopping = threading.Event()
        self._wake_event = threading.Event()
        self._lock = threading.Lock()
        self._ready = False

    @property
    def ready(self) -> bool:
        with self._lock:
            return self._ready

    def start(self) -> None:
        with self._lock:
            if self._executor is not None:
                return
            self._stopping.clear()
            self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="milestone-summary")
            self._ready = True
            executor = self._executor
        executor.submit(self._consume_loop)

    def wake(self) -> None:
        if not self.ready:
            raise RuntimeError("里程碑摘要管理器不可用")
        self._wake_event.set()

    def stop(self, wait: bool = False) -> None:
        with self._lock:
            self._ready = False
            executor = self._executor
            self._executor = None
        self._stopping.set()
        self._wake_event.set()
        if executor is not None:
            executor.shutdown(wait=wait, cancel_futures=True)

    def _consume_loop(self) -> None:
        maintenance_at = 0.0
        try:
            while not self._stopping.is_set():
                self._wake_event.clear()
                try:
                    if time.monotonic() >= maintenance_at:
                        self._recover_expired_claims()
                        self._backfill_batch()
                        self._upgrade_legacy_batch()
                        maintenance_at = time.monotonic() + 60
                    self._dispatch_pending_notifications()
                    with settings_scope() as values:
                        summary_id = claim_next_summary(self._session_factory)
                except Exception:
                    logger.exception("里程碑摘要队列轮询失败")
                    self._wake_event.wait(timeout=1)
                    continue
                if summary_id is None:
                    self._wake_event.wait(timeout=1)
                    continue
                try:
                    with settings_scope(values):
                        process_milestone_summary(self._session_factory, summary_id)
                    self._dispatch_terminal_notification(summary_id.row_id)
                except Exception:
                    logger.exception("里程碑摘要处理失败: summary_id=%s", summary_id)
        except Exception:
            logger.critical("里程碑摘要后台消费循环异常终止", exc_info=True)
            with self._lock:
                self._ready = False

    def _dispatch_terminal_notification(self, summary_id: int) -> None:
        with self._session_factory() as db:
            begin_write(db)
            summary = db.scalar(select(ReviewMilestoneSummary).where(ReviewMilestoneSummary.id == summary_id, authorized(ReviewMilestoneSummary)).with_for_update())
            if (
                summary is None or not summary.notification_requested or summary.notification_dispatched
                or summary.status not in {"ready", "failed"}
            ):
                db.commit()
                return
            summary.notification_dispatched = True
            run_id = summary.review_run_id
            enabled = setting("NOTIFICATION_ENABLED", NOTIFICATION_ENABLED)
            db.commit()
        if not enabled:
            return
        try:
            with self._session_factory() as db:
                outcome = send_review_run_notification(db, run_id)
            if isinstance(outcome, dict) and outcome.get("reason") == "domain_busy":
                with self._session_factory() as db:
                    begin_write(db)
                    summary = db.get(ReviewMilestoneSummary, summary_id)
                    if summary is not None and setting("NOTIFICATION_ENABLED", NOTIFICATION_ENABLED):
                        summary.notification_dispatched = False
                        db.commit()
        except Exception:
            with self._session_factory() as db:
                begin_write(db)
                summary = db.get(ReviewMilestoneSummary, summary_id)
                if summary is not None and setting("NOTIFICATION_ENABLED", NOTIFICATION_ENABLED):
                    summary.notification_dispatched = False
                    db.commit()
            logger.error("进度说明终态后通知调度失败: summary_id=%s", summary_id)

    def _dispatch_pending_notifications(self, limit: int = 100) -> None:
        with self._session_factory() as db:
            if not setting("NOTIFICATION_ENABLED", NOTIFICATION_ENABLED):
                begin_write(db)
                if not setting("NOTIFICATION_ENABLED", NOTIFICATION_ENABLED):
                    discard_pending_notifications(db)
                    db.commit()
                    return
            pending = db.execute(
                select(ReviewMilestoneSummary.id)
                .where(
                    authorized(ReviewMilestoneSummary),
                    ReviewMilestoneSummary.notification_requested.is_(True),
                    ReviewMilestoneSummary.notification_dispatched.is_(False),
                    ReviewMilestoneSummary.status.in_(("ready", "failed")),
                )
                .order_by(ReviewMilestoneSummary.id)
                .limit(limit)
            ).scalars().all()
        for summary_id in pending:
            self._dispatch_terminal_notification(summary_id)

    def _backfill_batch(self, limit: int = 100) -> None:
        with self._session_factory() as db:
            missing_ids = db.execute(
                select(ReviewRun.id)
                .outerjoin(
                    ReviewMilestoneSummary,
                    ReviewMilestoneSummary.review_run_id == ReviewRun.id,
                )
                .where(ReviewRun.ai_quarantined.is_(False), ReviewMilestoneSummary.id.is_(None))
                .order_by(ReviewRun.id)
                .limit(limit)
            ).scalars().all()
        if not missing_ids:
            return
        with self._session_factory() as db:
            try:
                begin_write(db)
                missing = db.execute(
                    select(ReviewRun)
                    .options(load_only(ReviewRun.id, ReviewRun.merged_report_json))
                    .outerjoin(
                        ReviewMilestoneSummary,
                        ReviewMilestoneSummary.review_run_id == ReviewRun.id,
                    )
                    .where(
                        ReviewRun.ai_quarantined.is_(False), ReviewRun.id.in_(missing_ids),
                        ReviewMilestoneSummary.id.is_(None),
                    )
                    .order_by(ReviewRun.id)
                    .limit(limit)
                ).scalars().all()
                if not missing:
                    db.commit()
                    return
                for run in missing:
                    ensure_milestone_summary(db, run)
                db.commit()
            except Exception:
                db.rollback()
                raise

    def _upgrade_legacy_batch(self, limit: int = 100) -> None:
        with self._session_factory() as db:
            candidate = db.scalar(select(ReviewMilestoneSummary.id).where(authorized(ReviewMilestoneSummary), ReviewMilestoneSummary.status == "ready", ReviewMilestoneSummary.prompt_version.is_distinct_from(PROMPT_VERSION), ReviewMilestoneSummary.requested_prompt_version.is_distinct_from(PROMPT_VERSION), (ReviewMilestoneSummary.status != "generating") | (ReviewMilestoneSummary.lease_expires_at.is_(None)) | (ReviewMilestoneSummary.lease_expires_at <= datetime.utcnow())).limit(1))
            if candidate is None:
                return
        with self._session_factory() as db:
            try:
                begin_write(db)
                now = datetime.utcnow()
                rows = db.execute(
                    select(ReviewMilestoneSummary, ReviewRun.merged_report_json)
                    .join(ReviewRun, ReviewRun.id == ReviewMilestoneSummary.review_run_id)
                    .where(
                        ReviewRun.ai_quarantined.is_(False), ReviewMilestoneSummary.status == "ready",
                        (ReviewMilestoneSummary.prompt_version.is_(None))
                        | (ReviewMilestoneSummary.prompt_version != PROMPT_VERSION),
                        (ReviewMilestoneSummary.requested_prompt_version.is_(None))
                        | (ReviewMilestoneSummary.requested_prompt_version != PROMPT_VERSION),
                        (ReviewMilestoneSummary.status != "generating")
                        | (ReviewMilestoneSummary.lease_expires_at.is_(None))
                        | (ReviewMilestoneSummary.lease_expires_at <= now),
                    )
                    .order_by(ReviewMilestoneSummary.id)
                    .limit(min(limit, 100))
                ).all()
                for row, report_json in rows:
                    row.requested_prompt_version = PROMPT_VERSION
                    row.source_report_hash = hashlib.sha256((report_json or "{}").encode("utf-8")).hexdigest()
                    row.status = "pending"
                    row.summary_text = None
                    row.model_name = None
                    row.generated_at = None
                    row.attempt_count = 0
                    row.error_code = None
                    row.error_summary = None
                    row.next_attempt_at = None
                    row.lease_expires_at = None
                    row.updated_at = now
                db.commit()
            except Exception:
                db.rollback()
                raise

    def _recover_expired_claims(self) -> None:
        with self._session_factory() as db:
            candidate = db.scalar(select(ReviewMilestoneSummary.id).where(authorized(ReviewMilestoneSummary), ReviewMilestoneSummary.status == "generating", (ReviewMilestoneSummary.lease_expires_at.is_(None)) | (ReviewMilestoneSummary.lease_expires_at <= datetime.utcnow())).limit(1))
            if candidate is None:
                return
        with self._session_factory() as db:
            begin_write(db)
            now = datetime.utcnow()
            expired = db.execute(
                select(ReviewMilestoneSummary).where(
                    authorized(ReviewMilestoneSummary), ReviewMilestoneSummary.status == "generating",
                    (ReviewMilestoneSummary.lease_expires_at.is_(None))
                    | (ReviewMilestoneSummary.lease_expires_at <= now),
                )
            ).scalars().all()
            if not expired:
                return
            for row in expired:
                row.lease_expires_at = None
                row.updated_at = now
                row.status = "failed"
                row.error_code = "MILESTONE_WORKER_INTERRUPTED"
                row.error_summary = "进度说明生成中断，请手动重试。"
                row.next_attempt_at = None
            db.commit()
