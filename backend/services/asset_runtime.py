"""Independent background consumers with bounded resource ownership."""
from __future__ import annotations

import json
import logging
import re
import shutil
import subprocess
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextvars import copy_context
from datetime import datetime, timedelta
from uuid import uuid4

from sqlalchemy import select, update
from config import (
    ASSET_INDEX_TIMEOUT_SECONDS, ASSET_QA_ANSWER_TIMEOUT_SECONDS, REVIEW_FILE_TIMEOUT, UPLOAD_DIR,
    ZIP_FILENAME_ENCODING, document_service_settings, setting, settings_scope, settings_values,
)
from db.models import AssetIndex, AssetQuestion, ReviewRun, System
from services.asset_answer import answer_question
from services.asset_common import decode, encode
from services.asset_documents import source_archives
from services.asset_index import (
    DOCUMENT_BLOCK_LIMIT, DOCUMENTS_READABLE, INDEX_VERSION, build_assets, document_snapshot_status,
    prepare_documents, replace_documents,
)
from services.review_domain_lock import lock_domain
from services.asset_qa_service import RUNNING, begin_asset_write, claim_question, finish_question, maintain_questions, question_concurrency, recover_questions
from services.process_control import OwnedProcess, holds_coordinator_lock, process_runtime_stopping

logger = logging.getLogger(__name__)

MAX_QUESTION_WORKERS = 32
INDEX_HEARTBEAT_SECONDS = 5
MAX_DOCUMENT_RESULT_BYTES = 96 * 1024 * 1024
_RELEASE_LEASE = {"lease_token": None, "lease_timeout_seconds": None, "heartbeat_at": None}


def _locked_index(db, identifier, token=None):
    domain = db.execute(select(AssetIndex.system_id, AssetIndex.review_domain).where(AssetIndex.id == identifier)).first()
    if domain is None:
        return None
    lock_domain(db, *domain)
    query = select(AssetIndex).where(AssetIndex.id == identifier).with_for_update()
    if token is not None:
        query = query.where(AssetIndex.status == "building", AssetIndex.lease_token == token)
    return db.scalar(query)


def _update_claim(db, identifier, token, **changes):
    return db.scalar(update(AssetIndex).where(
        AssetIndex.id == identifier, AssetIndex.status == "building", AssetIndex.lease_token == token,
    ).values(**changes).returning(AssetIndex.id)) is not None


def claim_index(db, timeout):
    begin_asset_write(db)
    pending = db.execute(select(AssetIndex.id, AssetIndex.lease_token).where(AssetIndex.status == "pending")
                         .order_by(AssetIndex.run_id.desc()).limit(1)).first()
    if pending is None:
        return None
    token = uuid4().hex
    identifier = db.scalar(update(AssetIndex).where(
        AssetIndex.id == pending.id, AssetIndex.status == "pending", AssetIndex.lease_token == pending.lease_token,
    ).values(status="building", lease_token=token, lease_timeout_seconds=timeout, heartbeat_at=datetime.utcnow())
        .returning(AssetIndex.id))
    return (identifier, token) if identifier is not None else None


def recover_index_claims(db, timeout, *, coordinator_replaced=False):
    begin_asset_write(db)
    now = datetime.utcnow()
    recovered = []
    for row in db.execute(select(
        AssetIndex.id, AssetIndex.lease_token, AssetIndex.lease_timeout_seconds, AssetIndex.heartbeat_at, AssetIndex.updated_at,
    ).where(AssetIndex.status == "building")):
        if not coordinator_replaced and (row.heartbeat_at or row.updated_at) > now - timedelta(seconds=row.lease_timeout_seconds or timeout):
            continue
        token = db.execute(update(AssetIndex).where(
            AssetIndex.id == row.id, AssetIndex.status == "building", AssetIndex.lease_token == row.lease_token,
            AssetIndex.heartbeat_at == row.heartbeat_at,
        ).values(status="pending", **_RELEASE_LEASE).returning(AssetIndex.id)).first()
        if token is not None and row.lease_token:
            recovered.append(row.lease_token)
    return recovered


def retry_failed_indexes(db, run_ids):
    return len(db.scalars(update(AssetIndex).where(
        AssetIndex.run_id.in_(run_ids), AssetIndex.status == "failed",
    ).values(status="pending", error_code=None, **_RELEASE_LEASE).returning(AssetIndex.id)).all())


def _workspace_root():
    root = UPLOAD_DIR.resolve() / ".asset-index-work"
    if root.is_symlink():
        raise OSError("Unsafe asset index workspace")
    return root


def _cleanup_workspace(token):
    if not isinstance(token, str) or not re.fullmatch(r"[0-9a-f]{32}", token):
        return
    try:
        workspace = _workspace_root() / token
    except OSError as exc:
        logger.warning("asset_index_workspace_cleanup_failed error_type=%s", type(exc).__name__)
        return
    # Job termination can race Windows file-handle teardown or a nested worker's own cleanup.
    deadline = time.monotonic() + 5
    while True:
        try:
            shutil.rmtree(workspace)
            return
        except OSError as exc:
            if isinstance(exc, FileNotFoundError) and not workspace.exists():
                return
            if time.monotonic() >= deadline:
                logger.warning("asset_index_workspace_cleanup_failed error_type=%s", type(exc).__name__)
                return
            time.sleep(0.1)


class IndexAttemptError(RuntimeError):
    pass


def _worker_result(output, returncode):
    try:
        if returncode != 0 or output.stat().st_size > MAX_DOCUMENT_RESULT_BYTES:
            raise ValueError()
        payload = json.loads(output.read_text(encoding="utf-8"))
        blocks, coverage, error = payload["blocks"], payload["coverage"], payload["error_code"]
        if (not isinstance(blocks, list) or len(blocks) > DOCUMENT_BLOCK_LIMIT
                or not isinstance(coverage, dict) or not isinstance(coverage["errors"], list)
                or not isinstance(coverage["members"], list) or type(coverage["truncated"]) is not bool
                or type(coverage["files"]) is not int or coverage["files"] != len(coverage["members"])
                or type(coverage["completed"]) is not int or not 0 <= coverage["completed"] <= coverage["files"]
                or (error is not None and (not isinstance(error, str) or not re.fullmatch(r"[A-Z0-9_]{1,64}", error)))):
            raise ValueError()
        if any(not isinstance(block["content"], str) or not isinstance(block["path"], str)
               or not isinstance(block["source_location"], dict) or type(block["source_run_id"]) is not int for block in blocks):
            raise ValueError()
        if any(not isinstance(member, dict) or type(member["source_run_id"]) is not int for member in coverage["members"]):
            raise ValueError()
        return blocks, coverage, error
    except (OSError, KeyError, TypeError, ValueError, RecursionError):
        raise IndexAttemptError("ASSET_INDEX_WORKER_FAILED") from None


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
            coordinator_replaced = holds_coordinator_lock(db)
            recovered = recover_index_claims(
                db, setting("ASSET_INDEX_TIMEOUT_SECONDS", ASSET_INDEX_TIMEOUT_SECONDS),
                coordinator_replaced=coordinator_replaced,
            )
            db.commit()
        if coordinator_replaced:
            # A previous coordinator can exit between releasing a row and removing its workspace.
            try:
                recovered = [entry.name for entry in _workspace_root().iterdir()]
            except FileNotFoundError:
                pass
            except OSError as exc:
                logger.warning("asset_index_workspace_scan_failed error_type=%s", type(exc).__name__)
        for token in recovered:
            _cleanup_workspace(token)
        self.executor = ThreadPoolExecutor(max_workers=MAX_QUESTION_WORKERS + 2, thread_name_prefix="asset-only")
        self.executor.submit(self.index_loop)
        self.executor.submit(self.question_loop)

    def stop(self, wait=False):
        self.stopping.set()
        with self.guard:
            processes = tuple(self.processes)
        for process in processes:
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
            try:
                with settings_scope():
                    timeout = setting("ASSET_INDEX_TIMEOUT_SECONDS", ASSET_INDEX_TIMEOUT_SECONDS)
                    deadline = time.monotonic() + timeout
                    with self.factory() as db:
                        recovered = recover_index_claims(db, timeout)
                        db.commit()
                        claim = claim_index(db, timeout)
                        db.commit()
                    for token in recovered:
                        _cleanup_workspace(token)
                    if claim:
                        self.run_index(*claim, deadline=deadline)
                        continue
                if not self._refresh_old_projection():
                    self.stopping.wait(2)
            except Exception as exc:
                logger.warning("asset_index_poll_failed error_type=%s", type(exc).__name__)
                self.stopping.wait(1)

    def _refresh_old_projection(self):
        with self.factory() as db:
            identifier = db.scalar(select(AssetIndex.id).where(
                ~AssetIndex.coverage_json.contains(f'"projection_version":{INDEX_VERSION}'),
                AssetIndex.status.not_in(("pending", "building")),
            ).order_by(AssetIndex.run_id.desc()).limit(1))
            if identifier is None:
                return False
            index = _locked_index(db, identifier)
            if (index is None or index.status in ("pending", "building")
                    or decode(index.coverage_json, {}).get("projection_version") == INDEX_VERSION):
                return False
            index.version += 1
            build_assets(db, index)
            db.commit()
            return True

    def _stopping(self):
        return self.stopping.is_set() or process_runtime_stopping()

    def _build_index_assets(self, db, index):
        if (index.assets_status in ("ready", "partial")
                and decode(index.coverage_json, {}).get("projection_version") == INDEX_VERSION):
            return
        try:
            with db.begin_nested():
                if index.assets_status != "pending":
                    index.version += 1
                build_assets(db, index)
        except Exception as exc:
            if index.assets_status == "pending":
                index.assets_status = "failed"
            logger.warning("asset_projection_failed index_id=%s error_type=%s", index.id, type(exc).__name__)

    def _build_index_documents(self, identifier, token, chain, settings, deadline):
        workspace = _workspace_root() / token
        workspace.mkdir(parents=True, exist_ok=False)
        try:
            source, output = workspace / "source.json", workspace / "result.json"
            source.write_text(json.dumps(chain, ensure_ascii=False), encoding="utf-8")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise IndexAttemptError("ASSET_INDEX_TIMEOUT")
            try:
                process = OwnedProcess("asset-documents", [str(source), str(output), str(deadline)],
                                       env={"REVIEW_WORKSPACE_PARENT": str(workspace)}, settings=settings,
                                       input_timeout=min(10, remaining), workspace=workspace)
            except (OSError, TimeoutError, RuntimeError) as exc:
                code = "ASSET_INDEX_TIMEOUT" if time.monotonic() >= deadline else "ASSET_INDEX_WORKER_FAILED"
                raise IndexAttemptError(code) from exc
            with process:
                with self.guard:
                    self.processes.add(process)
                try:
                    heartbeat = time.monotonic() + INDEX_HEARTBEAT_SECONDS
                    while True:
                        now = time.monotonic()
                        if self._stopping():
                            return None
                        if now >= deadline:
                            raise IndexAttemptError("ASSET_INDEX_TIMEOUT")
                        if now >= heartbeat:
                            with self.factory() as db:
                                if not _update_claim(db, identifier, token, heartbeat_at=datetime.utcnow()):
                                    return None
                                db.commit()
                            heartbeat = time.monotonic() + INDEX_HEARTBEAT_SECONDS
                        try:
                            returncode = process.wait(min(0.25, deadline - now))
                        except subprocess.TimeoutExpired:
                            continue
                        if self._stopping():
                            return None
                        return _worker_result(output, returncode)
                finally:
                    with self.guard:
                        self.processes.discard(process)
        finally:
            _cleanup_workspace(token)

    def _publish_index(self, identifier, token, chain, prepared, coverage, error, deadline):
        with self.factory() as db:
            index = _locked_index(db, identifier, token)
            if index is None or self._stopping():
                return
            source_ids = {item["run_id"] for item in chain if item["type"] != "gap"}
            run_ids = source_ids | {index.run_id}
            existing = set(db.scalars(select(ReviewRun.id).where(ReviewRun.id.in_(run_ids))
                                      .order_by(ReviewRun.id).with_for_update(read=True, key_share=True, skip_locked=True)))
            if (existing != run_ids or set(coverage["source_run_ids"]) - source_ids
                    or source_archives(db, db.get(ReviewRun, index.run_id)) != chain):
                error = "ASSET_INDEX_SOURCE_CHANGED"
            if time.monotonic() >= deadline:
                raise IndexAttemptError("ASSET_INDEX_TIMEOUT")
            gap = coverage["errors"] or coverage["truncated"]
            if gap and (document_snapshot_status(index) in DOCUMENTS_READABLE or not prepared):
                error = error or "ASSET_DOCUMENT_COVERAGE_INCOMPLETE"
            if error:
                self._fail_index(db, index, token, error, coverage)
            else:
                status, published = replace_documents(db, index, prepared, coverage)
                if self._stopping():
                    return
                if time.monotonic() >= deadline:
                    raise IndexAttemptError("ASSET_INDEX_TIMEOUT")
                if _update_claim(db, identifier, token, status="ready", documents_status=status, coverage_json=published,
                                 error_code=None, **_RELEASE_LEASE):
                    db.commit()

    def _fail_index(self, db, index, token, code, coverage):
        documents_status = document_snapshot_status(index)
        previous = decode(index.coverage_json, {})
        previous["documents_attempt"] = {**coverage, "error_code": code}
        if _update_claim(db, index.id, token, status="failed", error_code=code, coverage_json=encode(previous),
                         documents_status=documents_status if documents_status in DOCUMENTS_READABLE else "failed",
                         **_RELEASE_LEASE):
            db.commit()

    @settings_scope()
    def run_index(self, identifier, token, *, deadline=None):
        timeout = setting("ASSET_INDEX_TIMEOUT_SECONDS", ASSET_INDEX_TIMEOUT_SECONDS)
        if deadline is None:
            deadline = time.monotonic() + timeout
        snapshot = {
            **settings_values(),
            **document_service_settings(),
            "ASSET_INDEX_TIMEOUT_SECONDS": timeout,
            "REVIEW_FILE_TIMEOUT": setting("REVIEW_FILE_TIMEOUT", REVIEW_FILE_TIMEOUT),
            "ZIP_FILENAME_ENCODING": setting("ZIP_FILENAME_ENCODING", ZIP_FILENAME_ENCODING),
        }
        coverage = {}
        logger.info("asset_index_started index_id=%s", identifier)
        try:
            with self.factory() as db:
                index = _locked_index(db, identifier, token)
                if index is None or self._stopping():
                    return
                self._build_index_assets(db, index)
                chain = source_archives(db, db.get(ReviewRun, index.run_id))
                db.commit()
            result = self._build_index_documents(identifier, token, chain, snapshot, deadline)
            if result is None:
                return
            blocks, coverage, error = result
            prepared, coverage = prepare_documents(blocks, coverage)
            if time.monotonic() >= deadline:
                raise IndexAttemptError("ASSET_INDEX_TIMEOUT")
            self._publish_index(identifier, token, chain, prepared, coverage, error, deadline)
            logger.info("asset_index_finished index_id=%s", identifier)
        except Exception as exc:
            if self._stopping():
                return
            code = "ASSET_INDEX_WRITE_FAILED" if coverage else "ASSET_INDEX_FAILED"
            if isinstance(exc, IndexAttemptError):
                code = str(exc)
            with self.factory() as db:
                index = _locked_index(db, identifier, token)
                if index is not None:
                    self._fail_index(db, index, token, code, coverage)
            logger.warning("asset_index_failed index_id=%s error_code=%s error_type=%s", identifier, code, type(exc).__name__)
        finally:
            if self._stopping():
                with self.factory() as db:
                    if _update_claim(db, identifier, token, status="pending", **_RELEASE_LEASE):
                        db.commit()
