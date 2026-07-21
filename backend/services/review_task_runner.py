"""Execute one persisted review task outside the HTTP request path."""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

from sqlalchemy import text
from sqlalchemy.orm import Session

from config import NOTIFICATION_ENABLED, UPLOAD_DIR
from db.models import ReviewTask, System
from pipeline.orchestrator import run as run_pipeline
from services.contact_service import stage_replace_system_contacts
from services.recheck_service import (
    RecheckNotFoundError,
    RecheckStateError,
    get_recheck_basis,
    merge_recheck_report,
)
from services.review_store import (
    stage_full_review,
    stage_full_review_for_system,
    stage_recheck_review,
)
from services.review_task_service import mark_task_failed


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class TaskInput:
    id: int
    task_type: str
    system_id: int | None
    base_run_id: int | None
    source_file_name: str
    source_file_size: int
    source_path: Path
    request_payload: dict


class ReviewTaskRunError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def run_review_task(
    session_factory: Callable[[], Session],
    task_id: int,
    notification_scheduler: Callable[[int], None] | None = None,
    pipeline_runner: Callable[..., dict] = run_pipeline,
) -> None:
    """Run, persist and complete one task; failures become terminal task rows."""
    try:
        task_input = _load_task_input(session_factory, task_id)
        result = _calculate(task_input, session_factory, pipeline_runner)
        run_id, run_no, system_id = _persist_result(session_factory, task_input, result)
    except ReviewTaskRunError as exc:
        logger.exception("审核任务失败: task_id=%s code=%s", task_id, exc.code)
        mark_task_failed(session_factory, task_id, exc.code, exc.message)
        return
    except Exception:
        logger.exception("审核任务发生未分类异常: task_id=%s", task_id)
        mark_task_failed(
            session_factory,
            task_id,
            "REVIEW_PIPELINE_FAILED",
            "审核处理失败，请检查材料后重新提交。",
        )
        return

    logger.info(
        "review_task_succeeded task_id=%s task_type=%s system_id=%s review_run_id=%s",
        task_id,
        task_input.task_type,
        system_id,
        run_id,
    )
    if not NOTIFICATION_ENABLED or notification_scheduler is None:
        return
    if task_input.task_type == "new_full" and run_no != 1:
        return
    try:
        notification_scheduler(run_id)
        logger.info("review_task_notification_scheduled task_id=%s review_run_id=%s", task_id, run_id)
    except Exception:
        logger.exception("审核通知调度失败: task_id=%s review_run_id=%s", task_id, run_id)


def _load_task_input(
    session_factory: Callable[[], Session],
    task_id: int,
) -> TaskInput:
    with session_factory() as db:
        task = db.get(ReviewTask, task_id)
        if task is None or task.status != "running":
            raise ReviewTaskRunError("REVIEW_TASK_PAYLOAD_INVALID", "审核任务状态不正确。")
        try:
            payload = json.loads(task.request_payload_json) if task.request_payload_json else {}
        except json.JSONDecodeError as exc:
            raise ReviewTaskRunError("REVIEW_TASK_PAYLOAD_INVALID", "审核任务参数损坏。") from exc
        if not isinstance(payload, dict):
            raise ReviewTaskRunError("REVIEW_TASK_PAYLOAD_INVALID", "审核任务参数格式不正确。")

        source_path = _resolve_source_path(task.source_file_path)
        return TaskInput(
            id=task.id,
            task_type=task.task_type,
            system_id=task.system_id,
            base_run_id=task.base_run_id,
            source_file_name=task.source_file_name,
            source_file_size=task.source_file_size,
            source_path=source_path,
            request_payload=payload,
        )


def _calculate(
    task: TaskInput,
    session_factory: Callable[[], Session],
    pipeline_runner: Callable[..., dict],
) -> dict:
    try:
        zip_bytes = task.source_path.read_bytes()
    except OSError as exc:
        raise ReviewTaskRunError("REVIEW_SOURCE_FILE_MISSING", "审核材料文件不存在或无法读取。") from exc
    if not zip_bytes:
        raise ReviewTaskRunError("REVIEW_SOURCE_FILE_MISSING", "审核材料文件为空。")

    try:
        if task.task_type != "recheck":
            return {"report": pipeline_runner(zip_bytes)}

        with session_factory() as db:
            basis = get_recheck_basis(db, task.system_id, task.base_run_id)
        if not basis["needs_recheck"]:
            raise ReviewTaskRunError("RECHECK_BASE_RUN_STALE", "复审基准已无需复审，请重新确认。")
        raw_report = pipeline_runner(
            zip_bytes,
            target_item_names=basis["failed_item_names"],
        )
        merged_report = merge_recheck_report(
            previous_report=basis["previous_report"],
            raw_report=raw_report,
            target_item_names=basis["failed_item_names"],
        )
        return {
            "raw_report": raw_report,
            "merged_report": merged_report,
            "target_item_names": basis["failed_item_names"],
        }
    except ReviewTaskRunError:
        raise
    except (RecheckNotFoundError, RecheckStateError) as exc:
        raise ReviewTaskRunError("RECHECK_BASE_RUN_STALE", "复审基准已发生变化，请重新提交。") from exc
    except Exception as exc:
        raise ReviewTaskRunError("REVIEW_PIPELINE_FAILED", "审核处理失败，请检查材料后重新提交。") from exc


def _persist_result(
    session_factory: Callable[[], Session],
    task_input: TaskInput,
    result: dict,
) -> tuple[int, int, int]:
    with session_factory() as db:
        db.execute(text("BEGIN IMMEDIATE"))
        try:
            task = db.get(ReviewTask, task_input.id)
            if task is None or task.status != "running":
                raise ReviewTaskRunError("REVIEW_TASK_PAYLOAD_INVALID", "审核任务状态已发生变化。")

            if task_input.task_type == "new_full":
                system, run = stage_full_review(
                    db,
                    result["report"],
                    task_input.source_file_name,
                    task_input.source_file_size,
                )
                contacts = task_input.request_payload.get("contacts")
                if not isinstance(contacts, list):
                    raise ReviewTaskRunError("REVIEW_TASK_PAYLOAD_INVALID", "负责人参数格式不正确。")
                if stage_replace_system_contacts(db, system.id, contacts) is None:
                    raise ReviewTaskRunError("REVIEW_PERSIST_FAILED", "负责人保存失败。")
            elif task_input.task_type == "existing_full":
                staged = stage_full_review_for_system(
                    db,
                    task_input.system_id,
                    result["report"],
                    task_input.source_file_name,
                    task_input.source_file_size,
                )
                if staged is None:
                    raise ReviewTaskRunError("REVIEW_PERSIST_FAILED", "目标系统不存在。")
                system, run = staged
            elif task_input.task_type == "recheck":
                system = db.get(System, task_input.system_id)
                if system is None or system.latest_run_id != task_input.base_run_id:
                    raise ReviewTaskRunError("RECHECK_BASE_RUN_STALE", "复审基准已发生变化，请重新提交。")
                run = stage_recheck_review(
                    db=db,
                    system=system,
                    raw_report=result["raw_report"],
                    merged_report=result["merged_report"],
                    target_item_names=result["target_item_names"],
                    source_file_name=task_input.source_file_name,
                    source_file_size=task_input.source_file_size,
                )
            else:
                raise ReviewTaskRunError("REVIEW_TASK_PAYLOAD_INVALID", "审核任务类型不正确。")

            task.status = "succeeded"
            task.system_id = system.id
            task.review_run_id = run.id
            task.finished_at = datetime.utcnow()
            task.error_code = None
            task.error_message = None
            task.request_payload_json = None
            db.commit()
            return run.id, run.run_no, system.id
        except ReviewTaskRunError:
            db.rollback()
            raise
        except Exception as exc:
            db.rollback()
            raise ReviewTaskRunError("REVIEW_PERSIST_FAILED", "审核结果保存失败，请重新提交。") from exc


def _resolve_source_path(relative_path: str) -> Path:
    root = UPLOAD_DIR.resolve()
    path = (root / str(relative_path or "")).resolve()
    try:
        path.relative_to(root)
    except ValueError as exc:
        raise ReviewTaskRunError("REVIEW_SOURCE_FILE_MISSING", "审核材料文件路径不正确。") from exc
    if not path.is_file():
        raise ReviewTaskRunError("REVIEW_SOURCE_FILE_MISSING", "审核材料文件不存在或无法读取。")
    return path
