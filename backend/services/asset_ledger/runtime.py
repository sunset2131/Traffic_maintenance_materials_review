"""Single bounded ledger consumer independent of review and question workers."""
import logging
import threading
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import text

from services.asset_ledger.sync import claim_sync_job, run_sync_job

logger = logging.getLogger(__name__)


class AssetLedgerRuntime:
    def __init__(self, session_factory):
        self.factory = session_factory
        self.stopping = threading.Event()
        self.executor = None

    def start(self):
        with self.factory() as db:
            schema_ready = db.execute(text("SELECT to_regclass('asset.asset_ledger_sync_jobs') IS NOT NULL AND to_regclass('asset.asset_projection_jobs') IS NOT NULL")).scalar_one()
            if not schema_ready:
                logger.warning("asset_ledger_schema_not_ready worker_disabled=true")
                return False
            db.execute(text("UPDATE asset.asset_ledger_sync_jobs SET status='pending',error_code='INTERRUPTED',updated_at=now() WHERE status='building'"))
            db.commit()
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="asset-ledger")
        self.executor.submit(self.consume)
        return True

    def stop(self, wait=False):
        self.stopping.set()
        if self.executor:
            self.executor.shutdown(wait=wait, cancel_futures=True)

    def consume(self):
        while not self.stopping.is_set():
            try:
                job = claim_sync_job(self.factory)
                if job:
                    run_sync_job(self.factory, *job)
                else:
                    from services.asset_ledger.projection import refresh_projection
                    if not refresh_projection(self.factory):
                        self.stopping.wait(2)
            except Exception as error:
                logger.warning("asset_ledger_poll_failed error_type=%s", type(error).__name__)
                self.stopping.wait(3)
