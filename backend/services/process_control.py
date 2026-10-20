"""Owned process trees and crash-recoverable OS admission locks."""
from __future__ import annotations

import hashlib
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

from config import BACKEND_DIR, DATABASE_URL
from db.session import engine
from db.transactions import COORDINATOR_LOCK_KEY

_local_locks = set()
_local_lock_guard = threading.Lock()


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
                if not self.acquired:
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


_processes = set()
_process_lock = threading.Lock()
_closing = threading.Event()


def start_process_runtime() -> None:
    _closing.clear()


def stop_owned_processes() -> None:
    _closing.set()
    with _process_lock:
        processes = list(_processes)
    for process in processes:
        process.terminate()


class OwnedProcess:
    def __init__(self, operation: str, arguments: list[str], *, env: dict | None = None):
        self.job = None
        self.process = None
        self._lock = threading.RLock()
        self._directory = tempfile.TemporaryDirectory(prefix="review-process-")
        gate = Path(self._directory.name) / "start"
        environment = dict(os.environ, **(env or {}))
        environment["REVIEW_START_GATE"] = str(gate)
        environment["PYTHONUNBUFFERED"] = "1"
        environment["PYTHONPATH"] = str(BACKEND_DIR)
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
                    self.process = subprocess.Popen(command, cwd=BACKEND_DIR, env=environment, creationflags=subprocess.CREATE_NO_WINDOW)
                    win32job.AssignProcessToJobObject(self.job, int(self.process._handle))
                else:
                    self.process = subprocess.Popen(command, cwd=BACKEND_DIR, env=environment, start_new_session=True)
                _processes.add(self)
                gate.touch()
        except BaseException:
            self.close()
            raise

    def poll(self):
        return self.process.poll()

    def wait(self, timeout: float):
        return self.process.wait(timeout=timeout)

    def terminate(self) -> None:
        with self._lock:
            if self.job is not None:
                import win32job
                win32job.TerminateJobObject(self.job, 1)
            elif self.process is not None and self.process.poll() is None:
                if sys.platform == "win32":
                    self.process.kill()
                else:
                    try:
                        os.killpg(self.process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
            if self.process is not None:
                self.process.wait(timeout=10)

    def close(self) -> None:
        with _process_lock:
            _processes.discard(self)
        with self._lock:
            self.terminate()
            if self.job is not None:
                self.job.Close()
                self.job = None
            self._directory.cleanup()

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.close()
