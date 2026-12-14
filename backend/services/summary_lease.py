"""Renew an owned summary claim during admission, model calls and retries."""
import logging
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta

from dataclasses import dataclass
from contextvars import ContextVar
from sqlalchemy import select, update
from db.models import ReviewRun, ReviewMilestoneSummary, WorkbookExtraction
from services.aios_client import ModelRequestError

from config import AI_TOTAL_TIMEOUT, setting


@dataclass(frozen=True)
class Claim:
    row_id: int
    token: str


def authorized(model):
    return model.review_run_id.in_(select(ReviewRun.id).where(ReviewRun.ai_quarantined.is_(False)))


def recover_abandoned(factory):
    """Only the startup coordinator may invalidate still-live leases."""
    with factory() as db:
        for model, prefix, error in ((ReviewMilestoneSummary, "", "MILESTONE_WORKER_INTERRUPTED"),
                                     (WorkbookExtraction, "summary_", "ASSET_SUMMARY_INTERRUPTED")):
            status = getattr(model, prefix + "status")
            attempts = getattr(model, prefix + "attempt_count")
            stmt = update(model).where(authorized(model),
                (status == "generating") | ((status == "pending") & (attempts > 0)))
            if prefix:
                stmt = stmt.where(model.summary_inherited.is_(False))
            db.execute(stmt.values(**{prefix+"status":"failed", prefix+"error_code":error,
                prefix+"lease_expires_at":None, prefix+"next_attempt_at":None, "ai_claim_id":None,
                ("summary_error" if prefix else "error_summary"):"生成中断，请手动重试。"}))
        db.commit()


_check = ContextVar("summary_guard", default=None)


def check_current_claim():
    callback = _check.get()
    if callback:
        callback()


@contextmanager
def renew_summary_lease(session_factory, model, row_id, columns, identity):
    stopped = threading.Event()
    mutable_identity = list(identity)
    lease_seconds = max(120, AI_TOTAL_TIMEOUT + 120)
    lock = threading.Lock()

    def conditions():
        status = model.summary_status if hasattr(model, "summary_status") else model.status
        return (model.id == row_id, authorized(model), status == "generating",
                getattr(model, columns[-1]) > datetime.utcnow(),
                *(getattr(model, column) == value for column, value in zip(columns, mutable_identity)))

    def guard():
        with lock, session_factory() as db:
            if db.scalar(select(model.id).where(*conditions())) is None:
                raise ModelRequestError("SUMMARY_LEASE_LOST")

    def renew():
        while not stopped.wait(30):
            try:
                expiration = datetime.utcnow() + timedelta(seconds=lease_seconds)
                with lock, session_factory() as db:
                    result = db.execute(update(model).where(*conditions()).values(**{columns[-1]: expiration}))
                    db.commit()
                    if result.rowcount != 1:
                        return
                    mutable_identity[-1] = expiration
            except Exception:
                logging.getLogger(__name__).exception("summary_lease_renew_failed kind=%s id=%s", model.__tablename__, row_id)

    thread = threading.Thread(target=renew, name="summary-lease", daemon=True)
    thread.start()
    token = _check.set(guard)
    try:
        yield mutable_identity
    finally:
        _check.reset(token)
        stopped.set()
        thread.join()
