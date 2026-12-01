"""Renew an owned summary claim during admission, model calls and retries."""
import logging
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta

from sqlalchemy import update

from config import AI_TOTAL_TIMEOUT, setting


@contextmanager
def renew_summary_lease(session_factory, model, row_id, columns, identity):
    stopped = threading.Event()
    mutable_identity = list(identity)
    lease_seconds = max(120, setting("AI_TOTAL_TIMEOUT", AI_TOTAL_TIMEOUT) + 120)

    def renew():
        while not stopped.wait(30):
            try:
                expiration = datetime.utcnow() + timedelta(seconds=lease_seconds)
                with session_factory() as db:
                    status_column = model.summary_status if hasattr(model, "summary_status") else model.status
                    result = db.execute(update(model).where(model.id == row_id, status_column == "generating", *[getattr(model, column) == value for column, value in zip(columns, mutable_identity)]).values(**{columns[-1]: expiration}))
                    db.commit()
                    if result.rowcount != 1:
                        return
                    mutable_identity[-1] = expiration
            except Exception:
                logging.getLogger(__name__).exception("summary_lease_renew_failed kind=%s id=%s", model.__tablename__, row_id)

    thread = threading.Thread(target=renew, name="summary-lease", daemon=True)
    thread.start()
    try:
        yield mutable_identity
    finally:
        stopped.set()
        thread.join()
