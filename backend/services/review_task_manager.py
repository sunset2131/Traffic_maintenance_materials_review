"""Single coordinator with an owned review process per persisted task."""
from __future__ import annotations

import logging
import threading
import time
import tempfile
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

from sqlalchemy.orm import Session
from sqlalchemy.exc import OperationalError

from services.notification_service import send_review_run_notification
from services.review_task_runner import run_review_task
from services.review_task_service import claim_next_task, mark_task_failed
from services.process_control import OwnedProcess
from config import REVIEW_TASK_TIMEOUT, document_service_settings, setting, settings_scope, settings_values


logger = logging.getLogger(__name__)


class NotificationDispatcher:
    def __init__(self, session_factory: Callable[[], Session]):
        self._session_factory = session_factory
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="review-notification")
        self._closed = False
        self._lock = threading.Lock()

    def schedule(self, run_id: int) -> None:
        with self._lock:
            if self._closed:
                raise RuntimeError("通知调度器已关闭")
            self._executor.submit(self._send, run_id)

    def close(self, wait: bool = False) -> None:
        with self._lock:
            self._closed = True
        self._executor.shutdown(wait=wait, cancel_futures=True)

    def _send(self, run_id: int) -> None:
        try:
            with self._session_factory() as db:
                send_review_run_notification(db, run_id)
        except Exception:
            logger.exception("审核通知后台发送失败: run_id=%s", run_id)


class ReviewTaskManager:
    def __init__(
        self,
        session_factory: Callable[[], Session],
        notification_scheduler: Callable[[int], None] | None = None,
        task_runner: Callable[..., None] = run_review_task,
    ):
        self._session_factory = session_factory
        self._notification_scheduler = notification_scheduler
        self._task_runner = task_runner
        self._executor: ThreadPoolExecutor | None = None
        self._wake_event = threading.Event()
        self._stopping = threading.Event()
        self._state_lock = threading.Lock()
        self._ready = False
        self._accepting = False
        self._process = None

    @property
    def ready(self) -> bool:
        with self._state_lock:
            return self._ready

    @property
    def accepting(self) -> bool:
        with self._state_lock:
            return self._accepting

    def start(self) -> None:
        with self._state_lock:
            if self._executor is not None:
                return
            self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="review-worker")
            self._stopping.clear()
            self._ready = True
            self._accepting = True
            executor = self._executor
        executor.submit(self._consume_loop)

    def wake(self) -> None:
        if not self.accepting:
            raise RuntimeError("审核任务管理器不可用")
        self._wake_event.set()

    def stop(self, wait: bool = False) -> None:
        with self._state_lock:
            self._accepting = False
            self._ready = False
            executor = self._executor
            self._executor = None
        self._stopping.set()
        self._wake_event.set()
        with self._state_lock:
            if self._process is not None:
                self._process.terminate()
        if executor is not None:
            executor.shutdown(wait=wait, cancel_futures=True)

    def _consume_loop(self) -> None:
        try:
            while not self._stopping.is_set():
                self._wake_event.clear()
                try:
                    task_id = claim_next_task(self._session_factory)
                except OperationalError:
                    logger.exception("review_queue_poll_failed")
                    self._wake_event.wait(timeout=1)
                    continue
                if task_id is None:
                    self._wake_event.wait(timeout=1)
                    continue
                logger.info("review_task_started task_id=%s", task_id)
                with settings_scope():
                    if self._task_runner is run_review_task:
                        self._run_process(task_id)
                    else:
                        self._task_runner(self._session_factory, task_id, notification_scheduler=self._notification_scheduler)
        except Exception:
            logger.critical("审核任务消费循环异常终止", exc_info=True)
            with self._state_lock:
                self._ready = False
                self._accepting = False

    @settings_scope()
    def _run_process(self, task_id):
        timeout = setting("REVIEW_TASK_TIMEOUT", REVIEW_TASK_TIMEOUT)
        started = time.monotonic()
        deadline = started + timeout
        snapshot = {**settings_values(), **document_service_settings()}
        try:
            with tempfile.TemporaryDirectory(prefix="review-owned-") as workspace, OwnedProcess(
                "review",
                [str(task_id)],
                env={"REVIEW_TASK_ID": str(task_id), "REVIEW_WORKSPACE_PARENT": workspace,
                     "REVIEW_TASK_DEADLINE": str(deadline)},
                settings=snapshot,
                input_timeout=min(10, timeout),
            ) as process:
                with self._state_lock:
                    self._process = process
                while process.poll() is None:
                    if self._stopping.wait(0.5):
                        process.terminate()
                        mark_task_failed(self._session_factory, task_id, "REVIEW_TASK_INTERRUPTED", "服务停止导致审核任务中断，请重新提交。")
                        return
                    if time.monotonic() >= deadline:
                        process.terminate()
                        mark_task_failed(self._session_factory, task_id, "REVIEW_TASK_TIMEOUT", "审核超过整体时限，请检查日志后重新提交。")
                        return
                mark_task_failed(self._session_factory, task_id, "REVIEW_WORKER_EXITED", "审核进程退出且未完成结果提交，请检查日志。")
                logger.info("review_worker_exited task_id=%s exit_code=%s elapsed_ms=%s", task_id, process.poll(), round((time.monotonic() - started) * 1000))
        except Exception:
            logger.exception("review_worker_failed task_id=%s", task_id)
            mark_task_failed(self._session_factory, task_id, "REVIEW_WORKER_FAILED", "审核工作进程启动或执行失败，请检查日志。")
        finally:
            with self._state_lock:
                self._process = None
