"""Task-scoped, serialized Office conversion with isolated workers."""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from threading import RLock

from config import OFFICE_AUTOMATION_ENABLED, OFFICE_AUTOMATION_TIMEOUT, setting, settings_scope
from .office_worker import terminate_owned_application

logger = logging.getLogger(__name__)
_conversion_lock = RLock()
_current_session: ContextVar[OfficeConversionSession | None] = ContextVar("office_conversion_session", default=None)


def _detect_source_suffix(source: Path, kind: str) -> str | None:
    with source.open("rb") as handle:
        signature = handle.read(8)
    if signature != bytes.fromhex("d0cf11e0a1b11ae1"):
        return None
    import olefile

    try:
        with olefile.OleFileIO(source) as compound:
            if compound.exists("EncryptedPackage"):
                return None
            if kind == "word" and compound.exists("WordDocument"):
                return ".doc"
            if kind == "excel" and (compound.exists("Workbook") or compound.exists("Book")):
                return ".xls"
    except (OSError, ValueError):
        logger.warning("OLE 格式识别失败，保留原文件名交给 Office 处理: %s", source)
    return None


class OfficeConversionSession:
    def __init__(self):
        self.cache: dict[tuple, tuple[str | None, str]] = {}
        self.directory = None

    def close(self) -> None:
        if self.directory is not None:
            try:
                self.directory.cleanup()
            except OSError:
                logger.warning("Office 临时文件仍被占用，清理失败；不影响已解析的材料结果。", exc_info=True)
        self.cache.clear()

    @settings_scope()
    def convert(self, source: str, kind: str) -> tuple[str | None, str]:
        if kind not in {"word", "excel"}:
            raise ValueError("unsupported Office application")
        if not setting("OFFICE_AUTOMATION_ENABLED", OFFICE_AUTOMATION_ENABLED) or sys.platform != "win32":
            return None, "本机 Office 自动化未启用或当前不是 Windows"
        path = Path(source).resolve()
        try:
            stat = path.stat()
        except OSError:
            return None, "Office 源文件不可读"
        key = (str(path), stat.st_mtime_ns, stat.st_size, kind)
        with _conversion_lock:
            if key in self.cache:
                return self.cache[key]
            if self.directory is None:
                self.directory = tempfile.TemporaryDirectory(prefix="review-office-", dir=os.environ.get("REVIEW_WORKSPACE_PARENT"))
            output_dir = Path(self.directory.name) / str(len(self.cache))
            output_dir.mkdir()
            target = output_dir / ("converted.docx" if kind == "word" else "converted.xlsx")
            identity = output_dir / "application.json"
            try:
                actual_suffix = _detect_source_suffix(path, kind)
                worker_source = path
                if actual_suffix and path.suffix.lower() != actual_suffix:
                    worker_source = output_dir / f"source{actual_suffix}"
                    shutil.copyfile(path, worker_source)
                    logger.info("Office 文件格式与后缀不一致，使用 %s 临时副本转换，原文件不变: %s", actual_suffix, path)
                result = self._run_worker(worker_source, target, identity, kind)
            except OSError as exc:
                result = None, f"Office 临时副本准备失败：{type(exc).__name__}"
            self.cache[key] = result
            return result

    def _run_worker(self, source: Path, target: Path, identity: Path, kind: str) -> tuple[str | None, str]:
        started = time.monotonic()
        outcome = "failed"
        timeout = setting("OFFICE_AUTOMATION_TIMEOUT", OFFICE_AUTOMATION_TIMEOUT)
        logger.info("office_conversion_started task_id=%s kind=%s file=%s timeout=%s", os.environ.get("REVIEW_TASK_ID"), kind, source.name, timeout)
        worker = Path(__file__).with_name("office_worker.py")
        env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"}
        try:
            result = subprocess.run(
                [sys.executable, "-B", str(worker), kind, str(source), str(target), str(identity)],
                capture_output=True,
                timeout=timeout,
                check=False,
                env=env,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if result.returncode != 0 or not target.is_file():
                detail = (result.stderr or result.stdout).decode("utf-8", "replace").strip()[:600]
                return None, f"{kind} 转换失败（返回码 {result.returncode}）：{detail or '无详细信息'}"
            outcome = "succeeded"
            return str(target), ""
        except subprocess.TimeoutExpired:
            outcome = "timeout"
            return None, f"{kind} 转换超过 {timeout} 秒"
        except Exception as exc:
            return None, f"{kind} 转换进程不可用：{type(exc).__name__}"
        finally:
            cleanup = "failed"
            try:
                cleanup = terminate_owned_application(identity, kind)
                if cleanup == "identity_mismatch":
                    logger.warning("Office 实例身份已变化，跳过该 PID 的清理: kind=%s", kind)
            except Exception:
                logger.warning("未能核验或清理本次 Office 实例，不会结束其他 Office 进程。", exc_info=True)
            logger.info("office_conversion_finished task_id=%s kind=%s file=%s outcome=%s cleanup=%s elapsed_ms=%s", os.environ.get("REVIEW_TASK_ID"), kind, source.name, outcome, cleanup, round((time.monotonic() - started) * 1000))


@contextmanager
def office_conversion_session():
    existing = _current_session.get()
    if existing is not None:
        yield existing
        return
    session = OfficeConversionSession()
    token = _current_session.set(session)
    try:
        with settings_scope():
            yield session
    finally:
        _current_session.reset(token)
        session.close()


def convert_office_file(source: str, kind: str) -> tuple[str | None, str]:
    session = _current_session.get()
    if session is None:
        raise RuntimeError("Office conversion requires a parsing session")
    return session.convert(source, kind)
