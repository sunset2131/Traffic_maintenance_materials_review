"""Owned process trees and crash-recoverable OS admission locks."""
from __future__ import annotations

import hashlib
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path

from sqlalchemy import text

from config import BACKEND_DIR, DATABASE_URL, settings_values
from db.session import engine
from db.transactions import COORDINATOR_LOCK_KEY

_local_locks = set()
_local_lock_guard = threading.Lock()
_coordinator_locks = set()


def lock_name(purpose: str) -> str:
    digest = hashlib.sha256(DATABASE_URL.encode()).hexdigest()[:24]
    return f"Local\\review-{digest}-{purpose}"


class InstanceLock:
    def __init__(self, purpose: str):
        self.name = lock_name(purpose)
        self.purpose = purpose
        self.handle = None
        self.acquired = False
        self._db_lock = None

    def acquire(self) -> bool:
        if DATABASE_URL.startswith("postgresql") and self.purpose == "coordinator":
            with _local_lock_guard:
                if self.name in _local_locks:
                    return False
                _local_locks.add(self.name)
            try:
                self._db_lock = engine.connect()
                self.acquired = self._db_lock.scalar(text("SELECT pg_try_advisory_lock(:key)"), {"key": COORDINATOR_LOCK_KEY})
                self._db_lock.commit()
                if self.acquired:
                    with _local_lock_guard:
                        _coordinator_locks.add(self.name)
                else:
                    self.close()
                return bool(self.acquired)
            except Exception:
                if self._db_lock is not None:
                    self._db_lock.close()
                    self._db_lock = None
                with _local_lock_guard:
                    _local_locks.discard(self.name)
                raise
        with _local_lock_guard:
            if self.name in _local_locks:
                return False
            _local_locks.add(self.name)
        try:
            return self._acquire_os_lock()
        finally:
            if not self.acquired:
                with _local_lock_guard:
                    _local_locks.discard(self.name)

    def _acquire_os_lock(self) -> bool:
        if sys.platform == "win32":
            import win32event
            self.handle = win32event.CreateMutex(None, False, self.name)
            result = win32event.WaitForSingleObject(self.handle, 0)
            self.acquired = result in (win32event.WAIT_OBJECT_0, win32event.WAIT_ABANDONED)
        else:
            import fcntl
            path = Path(tempfile.gettempdir()) / self.name.replace("\\", "-")
            self.handle = path.open("a+b")
            try:
                fcntl.flock(self.handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                self.acquired = True
            except BlockingIOError:
                self.acquired = False
        return self.acquired

    def close(self) -> None:
        if self._db_lock is not None:
            if self.acquired:
                with _local_lock_guard:
                    _coordinator_locks.discard(self.name)
            try:
                self._db_lock.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": COORDINATOR_LOCK_KEY})
                self._db_lock.commit()
            finally:
                self._db_lock.close()
                self._db_lock = None
                self.acquired = False
                with _local_lock_guard:
                    _local_locks.discard(self.name)
            return
        if self.handle is None:
            return
        if sys.platform == "win32":
            import win32event
            if self.acquired:
                win32event.ReleaseMutex(self.handle)
            self.handle.Close()
        else:
            self.handle.close()
        if self.acquired:
            with _local_lock_guard:
                _local_locks.discard(self.name)
        self.handle = None
        self.acquired = False


def holds_coordinator_lock(db) -> bool:
    with _local_lock_guard:
        return db.get_bind().url == engine.url and lock_name("coordinator") in _coordinator_locks


_processes = set()
_process_lock = threading.Lock()
_closing = threading.Event()


def start_process_runtime() -> None:
    _closing.clear()


def process_runtime_stopping() -> bool:
    return _closing.is_set()


def stop_owned_processes() -> None:
    _closing.set()
    with _process_lock:
        processes = list(_processes)
    for process in processes:
        process.terminate()


class OwnedProcess:
    def __init__(
        self,
        operation: str,
        arguments: list[str],
        *,
        env: dict | None = None,
        settings: dict | None = None,
        input_timeout: float = 10,
        workspace: Path | None = None,
    ):
        values = settings_values() if settings is None else settings
        from services import aios_client
        from services.runtime_settings.boundary import capture_bootstrap_targets

        def safe(key):
            return not key.upper().startswith(("AI_", "OPENAI_", "AIOS_", "HANDOVER_PROFILE_AI_"))

        payload = json.dumps({
            "settings": {k: v for k, v in values.items() if safe(k)},
            "bootstrap_targets": {k: v for k, v in (capture_bootstrap_targets() or {}).items() if safe(k)},
            "adapter_key": aios_client._client_key if operation in {"ai", "review"} else "",
        }, ensure_ascii=False).encode("utf-8")
        self.job = None
        self._assigned = False
        self._owner_fd = None
        self._terminated = False
        self.process = None
        self._lock = threading.RLock()
        environment = dict(os.environ, **(env or {}))
        environment = {k:v for k,v in environment.items() if safe(k) or k in {
            "AIOS_TIMEOUT_SECONDS", "AIOS_MAX_CONCURRENCY", "AIOS_HANDOVER_ENABLED"}}
        workspace = workspace or environment.get("REVIEW_WORKSPACE_PARENT")
        self._directory = tempfile.TemporaryDirectory(prefix="review-process-", dir=workspace)
        gate = Path(self._directory.name) / "start"
        if values:
            from services.runtime_settings.document_service_settings import DOCUMENT_SERVICE_FIELDS, SNAPSHOT_KEYS

            if not DOCUMENT_SERVICE_FIELDS.isdisjoint(values) or not SNAPSHOT_KEYS.isdisjoint(values):
                environment = {
                    key: value for key, value in environment.items() if key.upper() not in DOCUMENT_SERVICE_FIELDS
                }
        environment["REVIEW_START_GATE"] = str(gate)
        environment["PYTHONUNBUFFERED"] = "1"
        environment["PYTHONPATH"] = str(BACKEND_DIR)
        environment.pop("REVIEW_SETTINGS_STDIN", None)
        pipe = {}
        if payload is not None:
            environment["REVIEW_SETTINGS_STDIN"] = "1"
            pipe["stdin"] = subprocess.PIPE
        command = [sys.executable, "-B", "-m", "services.process_worker", operation, *arguments]
        try:
            with _process_lock:
                if _closing.is_set():
                    raise RuntimeError("服务正在停止，拒绝启动工作进程")
                if sys.platform == "win32":
                    import win32job
                    job_name = f"Local\\review-job-{uuid.uuid4().hex}"
                    self.job = win32job.CreateJobObject(None, job_name)
                    limits = win32job.QueryInformationJobObject(self.job, win32job.JobObjectExtendedLimitInformation)
                    limits["BasicLimitInformation"]["LimitFlags"] |= win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
                    win32job.SetInformationJobObject(self.job, win32job.JobObjectExtendedLimitInformation, limits)
                    environment["REVIEW_OWNER_JOB"] = job_name
                    self.process = subprocess.Popen(command, cwd=BACKEND_DIR, env=environment, creationflags=subprocess.CREATE_NO_WINDOW, **pipe)
                    win32job.AssignProcessToJobObject(self.job, int(self.process._handle))
                    self._assigned = True
                else:
                    read_fd, self._owner_fd = os.pipe()
                    environment["REVIEW_OWNER_FD"] = str(read_fd)
                    command[3] = "services.process_watchdog"
                    try:
                        self.process = subprocess.Popen(command, cwd=BACKEND_DIR, env=environment, start_new_session=True,
                                                        pass_fds=(read_fd,), **pipe)
                    finally:
                        os.close(read_fd)
                _processes.add(self)
                if operation == "ai":
                    from services.summary_lease import check_current_claim
                    check_current_claim()
                gate.touch()
            if payload is not None:
                self._send_settings(payload, input_timeout)
        except BaseException:
            self.close()
            raise

    def _send_settings(self, payload: bytes, timeout: float) -> None:
        sent = threading.Event()

        def write():
            try:
                with self.process.stdin as stream:
                    stream.write(payload)
            except OSError:
                return
            sent.set()

        writer = threading.Thread(target=write, name="process-settings", daemon=True)
        writer.start()
        writer.join(timeout)
        if writer.is_alive():
            self.terminate()
            writer.join(timeout=1)
            raise TimeoutError("工作进程配置传输超时")
        if not sent.is_set():
            raise RuntimeError("工作进程未接收配置")

    def poll(self):
        return self.process.poll()

    def wait(self, timeout: float):
        return self.process.wait(timeout=timeout)

    def terminate(self) -> None:
        with self._lock:
            if self._terminated:
                return
            if self.job is not None:
                import win32job
                win32job.TerminateJobObject(self.job, 1)
            if self.process is not None:
                if sys.platform == "win32":
                    if not self._assigned and self.process.poll() is None:
                        self.process.kill()
                else:
                    if self._owner_fd is not None:
                        os.close(self._owner_fd)
                        self._owner_fd = None
                        try:
                            self.process.wait(timeout=1)
                        except subprocess.TimeoutExpired:
                            pass
                    try:
                        os.killpg(self.process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                self.process.wait(timeout=10)
            if self.job is not None and self._assigned:
                deadline = time.monotonic() + 10
                while win32job.QueryInformationJobObject(self.job, win32job.JobObjectBasicAccountingInformation)["ActiveProcesses"]:
                    if time.monotonic() >= deadline:
                        raise TimeoutError("工作进程未能退出")
                    time.sleep(0.02)
            self._terminated = True

    def close(self) -> None:
        with _process_lock:
            _processes.discard(self)
        with self._lock:
            try:
                self.terminate()
            finally:
                if self.job is not None:
                    self.job.Close()
                    self.job = None
                if self._owner_fd is not None:
                    os.close(self._owner_fd)
                    self._owner_fd = None
                if self.process is not None and self.process.stdin is not None:
                    self.process.stdin.close()
                self._directory.cleanup()

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.close()
