"""In-process single-worker lifecycle for review tasks."""
from __future__ import annotations

import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

from sqlalchemy.orm import Session

from services.notification_service import send_review_run_notification
from services.review_task_runner import run_review_task
from services.review_task_service import claim_next_task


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
        if executor is not None:
            executor.shutdown(wait=wait, cancel_futures=True)

    def _consume_loop(self) -> None:
        try:
            while not self._stopping.is_set():
                self._wake_event.clear()
                task_id = claim_next_task(self._session_factory)
                if task_id is None:
                    self._wake_event.wait(timeout=1)
                    continue
                logger.info("review_task_started task_id=%s", task_id)
                self._task_runner(
                    self._session_factory,
                    task_id,
                    notification_scheduler=self._notification_scheduler,
                )
        except Exception:
            logger.critical("审核任务消费循环异常终止", exc_info=True)
            with self._state_lock:
                self._ready = False
                self._accepting = False
