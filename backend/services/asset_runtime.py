"""Independent background consumers with bounded resource ownership."""
from __future__ import annotations

import json
import logging
import tempfile
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextvars import copy_context
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from sqlalchemy import select
from config import ASSET_INDEX_TIMEOUT_SECONDS, ASSET_QA_ANSWER_TIMEOUT_SECONDS, setting, settings_scope
from db.models import AssetIndex, AssetQuestion, ReviewRun, System
from services.asset_answer import answer_question
from services.asset_documents import source_archives
from services.asset_index import INDEX_VERSION, build_assets, publish_documents
from services.review_domain_lock import lock_domain
from services.asset_qa_service import RUNNING, begin_asset_write, claim_question, finish_question, maintain_questions, question_concurrency, recover_questions
from services.process_control import OwnedProcess

logger = logging.getLogger(__name__)

MAX_QUESTION_WORKERS = 32


def _locked_index(db, identifier, token=None):
    index = db.get(AssetIndex, identifier)
    if index is None:
        return None
    lock_domain(db, index.system_id, index.review_domain)
    db.expire_all()
    index = db.get(AssetIndex, identifier)
    return index if index is not None and (token is None or index.lease_token == token) else None


class AssetRuntime:
    def __init__(self, session_factory):
        self.factory = session_factory
        self.stopping = threading.Event()
        self.executor = None
        self.processes = set()
        self.guard = threading.Lock()

    def start(self):
        recover_questions(self.factory)
        with self.factory() as db:
            for index in db.scalars(select(AssetIndex).where(AssetIndex.status == "building")):
                index.status, index.lease_token = "pending", None
            db.commit()
        self.executor = ThreadPoolExecutor(max_workers=MAX_QUESTION_WORKERS + 2, thread_name_prefix="asset-only")
        self.executor.submit(self.index_loop)
        self.executor.submit(self.question_loop)

    def stop(self, wait=False):
        self.stopping.set()
        with self.guard:
            for process in self.processes:
                process.terminate()
        if self.executor:
            self.executor.shutdown(wait=wait, cancel_futures=True)

    def wake(self):
        return None

    def question_loop(self):
        active = {}
        failed = {}
        next_maintenance = 0
        while not self.stopping.is_set():
            try:
                for future in tuple(active):
                    if future.done():
                        token, deadline = active.pop(future)
                        try:
                            future.result()
                        except Exception as exc:
                            failed[token] = deadline
                            logger.warning("asset_question_worker_failed error_type=%s", type(exc).__name__)
                now = time.monotonic()
                if now >= next_maintenance:
                    expired = {token for token, deadline in active.values() if now >= deadline}
                    expired.update(token for token, deadline in failed.items() if now >= deadline)
                    maintain_questions(self.factory, expired_tokens=expired)
                    for token in expired:
                        failed.pop(token, None)
                    next_maintenance = now + 1
                with settings_scope():
                    capacity = min(MAX_QUESTION_WORKERS, question_concurrency())
                    claimed = claim_question(self.factory) if len(active) < capacity else None
                    if claimed:
                        question_id, token, request = claimed
                        deadline = time.monotonic() + setting("ASSET_QA_ANSWER_TIMEOUT_SECONDS", ASSET_QA_ANSWER_TIMEOUT_SECONDS)
                        with self.guard:
                            if not self.stopping.is_set():
                                future = self.executor.submit(copy_context().run, self.run_question, question_id, token, request, deadline=deadline)
                                active[future] = (token, deadline)
                                continue
                        finish_question(self.factory, question_id, token, {}, {}, "failed", "ASSET_QA_INTERRUPTED")
                if active:
                    wait(active, timeout=0.5, return_when=FIRST_COMPLETED)
                else:
                    self.stopping.wait(0.5)
            except Exception as exc:
                logger.warning("asset_question_poll_failed error_type=%s", type(exc).__name__)
                self.stopping.wait(1)

    @settings_scope()
    def run_question(self, question_id, token, request, *, deadline=None):
        started = time.monotonic()
        if deadline is None:
            deadline = started + setting("ASSET_QA_ANSWER_TIMEOUT_SECONDS", ASSET_QA_ANSWER_TIMEOUT_SECONDS)
        last_checked = [0.0, False]

        def cancelled():
            if self.stopping.is_set():
                return True
            if time.monotonic() - last_checked[0] > 0.5:
                with self.factory() as db:
                    question = db.get(AssetQuestion, question_id)
                    last_checked[1] = question is None or question.status not in RUNNING or question.execution_token != token
                    if question and not last_checked[1]:
                        question.heartbeat_at = datetime.utcnow()
                        db.commit()
                last_checked[0] = time.monotonic()
            return last_checked[1]

        logger.info("asset_question_started question_id=%s", question_id)
        try:
            with self.factory() as db:
                context = dict(request.get("context", {}))
                if context.get("system_id") and db.get(System, context["system_id"]) is None:
                    request["context"] = {}
                elif context.get("run_ids"):
                    existing = set(db.scalars(select(ReviewRun.id).where(ReviewRun.id.in_(context["run_ids"]))))
                    if existing != set(context["run_ids"]):
                        request["context"] = {}
            from services.asset_progress import ProgressPublisher
            request["_publish_progress"] = ProgressPublisher(self.factory, question_id, token)
            request["_publish_progress"]("started")
            result, context, status = answer_question(self.factory, request, request.get("context", {}), deadline, cancelled)
            if time.monotonic() > deadline:
                raise TimeoutError()
            if not cancelled():
                request["_publish_progress"]("assembling")
                finish_question(self.factory, question_id, token, result, context, status)
        except Exception as exc:
            code = "ASSET_QA_TIMEOUT" if isinstance(exc, TimeoutError) else "ASSET_QA_UNAVAILABLE"
            if getattr(exc, "detail", None) and isinstance(exc.detail, dict):
                code = exc.detail.get("code", code)
            finish_question(self.factory, question_id, token, {"answer": "暂时无法完成查询，请稍后重试。", "answer_status": "unavailable", "tables": [], "sources": []}, {}, "failed", code)
            logger.warning("asset_question_failed question_id=%s error_type=%s", question_id, type(exc).__name__)
        logger.info("asset_question_finished question_id=%s elapsed_ms=%s", question_id, round((time.monotonic() - started) * 1000))

    def index_loop(self):
        while not self.stopping.is_set():
            identifier, token = None, None
            try:
                with self.factory() as db:
                    begin_asset_write(db)
                    outdated = db.scalar(select(AssetIndex).where(~AssetIndex.coverage_json.contains(f'"projection_version":{INDEX_VERSION}'), AssetIndex.status != "building").order_by(AssetIndex.run_id.desc()).limit(1))
                    if outdated is not None:
                        outdated_id = outdated.id
                        db.commit()
                        outdated = _locked_index(db, outdated_id)
                        if outdated is None:
                            continue
                        outdated.version += 1
                        build_assets(db, outdated)
                        db.commit()
                        logger.info("asset_projection_upgraded index_id=%s version=%s", outdated.id, INDEX_VERSION)
                        continue
                    index = db.scalar(select(AssetIndex).where(AssetIndex.status == "pending").order_by(AssetIndex.run_id.desc()).limit(1))
                    if index is not None:
                        identifier, token = index.id, uuid4().hex
                        index.status, index.lease_token, index.heartbeat_at = "building", token, datetime.utcnow()
                        db.commit()
                    else:
                        db.commit()
                if identifier is None:
                    self.stopping.wait(2)
                    continue
                self.run_index(identifier, token)
            except Exception as exc:
                logger.warning("asset_index_failed index_id=%s error_type=%s", identifier, type(exc).__name__)
                if identifier:
                    try:
                        with self.factory() as db:
                            index = db.get(AssetIndex, identifier)
                            if index and index.lease_token == token:
                                index.status, index.documents_status, index.error_code = "failed", "failed", "ASSET_INDEX_FAILED"
                                if index.assets_status == "pending":
                                    index.assets_status = "failed"
                                db.commit()
                    except Exception as recovery_error:
                        logger.warning("asset_index_failure_save_failed index_id=%s error_type=%s", identifier, type(recovery_error).__name__)
                self.stopping.wait(1)

    @settings_scope()
    def run_index(self, identifier, token):
        timeout = setting("ASSET_INDEX_TIMEOUT_SECONDS", ASSET_INDEX_TIMEOUT_SECONDS)
        logger.info("asset_index_started index_id=%s", identifier)
        with self.factory() as db:
            index = _locked_index(db, identifier, token)
            if index is None:
                return
            if index.assets_status != "pending":
                index.version += 1
            build_assets(db, index)
            run = db.get(ReviewRun, index.run_id)
            chain = source_archives(db, run)
            db.commit()
        with tempfile.TemporaryDirectory(prefix="asset-index-") as temporary:
            source, output = Path(temporary) / "source.json", Path(temporary) / "result.json"
            source.write_text(json.dumps(chain, ensure_ascii=False), encoding="utf-8")
            started, heartbeat = time.monotonic(), 0.0
            with OwnedProcess("asset-documents", [str(source), str(output)], input_timeout=min(10, timeout)) as process:
                with self.guard:
                    self.processes.add(process)
                try:
                    while process.poll() is None:
                        if self.stopping.wait(0.25) or time.monotonic() - started > timeout:
                            process.terminate()
                            raise TimeoutError()
                        if time.monotonic() - heartbeat > 5:
                            with self.factory() as db:
                                index = db.get(AssetIndex, identifier)
                                if index is None or index.lease_token != token:
                                    process.terminate()
                                    return
                                index.heartbeat_at = datetime.utcnow()
                                db.commit()
                            heartbeat = time.monotonic()
                    payload = json.loads(output.read_text(encoding="utf-8"))
                finally:
                    with self.guard:
                        self.processes.discard(process)
        with self.factory() as db:
            index = _locked_index(db, identifier, token)
            if index and index.lease_token == token:
                publish_documents(db, index, payload["blocks"], payload["coverage"])
                index.lease_token = None
                db.commit()
        logger.info("asset_index_finished index_id=%s", identifier)
