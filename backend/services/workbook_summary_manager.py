"""Independent consumer for persisted asset overview jobs."""
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from config import settings_scope
from services.workbook_extraction_service import backfill_interface_summaries, claim_summary, process_summary, upgrade_legacy_summaries

logger = logging.getLogger(__name__)


class WorkbookSummaryManager:
    def __init__(self, session_factory):
        self._session_factory = session_factory
        self._executor = None
        self._stop = threading.Event()
        self._wake = threading.Event()
        self.ready = False

    def start(self):
        if self._executor is not None:
            return
        self._stop.clear()
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="asset-summary")
        self.ready = True
        self._executor.submit(self._consume)

    def wake(self):
        self._wake.set()

    def stop(self, wait=False):
        self.ready = False
        self._stop.set()
        self._wake.set()
        executor, self._executor = self._executor, None
        if executor is not None:
            executor.shutdown(wait=wait, cancel_futures=True)

    def _consume(self):
        maintenance_at = 0.0
        backfill_cursor = 0
        try:
            while not self._stop.is_set():
                self._wake.clear()
                try:
                    if time.monotonic() >= maintenance_at:
                        upgrade_legacy_summaries(self._session_factory)
                        backfill_cursor = backfill_interface_summaries(self._session_factory, backfill_cursor)
                        maintenance_at = time.monotonic() + 60
                    with settings_scope():
                        extraction_id = claim_summary(self._session_factory)
                        if extraction_id is not None:
                            process_summary(self._session_factory, extraction_id)
                    if extraction_id is None:
                        self._wake.wait(timeout=1)
                except Exception:
                    logger.exception("资产概述队列处理异常")
                    self._wake.wait(timeout=1)
        finally:
            self.ready = False
