"""Force-pass an existing system from its latest failed review run."""
from __future__ import annotations

import copy
import json

from sqlalchemy.orm import Session

from db.models import ReviewRun, System
from services.review_store import save_force_pass_review, system_to_dict
from services.review_task_service import ReviewTaskError, ensure_system_has_no_active_task


class ForcePassError(Exception):
    def __init__(self, status_code: int, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.message = message


def force_pass_system(db: Session, system_id: int) -> dict:
    """Create a passed force_pass run from the latest failed review."""
    system = db.get(System, system_id)
    if system is None:
        raise ForcePassError(404, "系统不存在")

    try:
        ensure_system_has_no_active_task(db, system_id)
    except ReviewTaskError as exc:
        raise ForcePassError(exc.status_code, exc.message) from exc

    if system.latest_run_id is None:
        raise ForcePassError(400, "该系统暂无审核记录，无法人工确认通过")

    base_run = db.get(ReviewRun, system.latest_run_id)
    if base_run is None or base_run.system_id != system.id:
        raise ForcePassError(400, "最新审核记录不存在")
    if base_run.status == "passed":
        raise ForcePassError(400, "该系统最新审核已通过，无需人工确认通过")

    merged_report = _load_report(base_run.merged_report_json)
    raw_report = _load_report(base_run.raw_report_json) or copy.deepcopy(merged_report)
    merged_report["force_pass"] = True
    merged_report["force_pass_base_run_id"] = base_run.id
    merged_report["force_pass_base_run_no"] = base_run.run_no

    system, run = save_force_pass_review(
        db,
        system=system,
        base_run=base_run,
        merged_report=merged_report,
        raw_report=raw_report,
    )
    return {
        "system": system_to_dict(system),
        "run": {
            "id": run.id,
            "system_id": run.system_id,
            "run_no": run.run_no,
            "review_type": run.review_type,
            "status": run.status,
            "result_message": run.result_message,
        },
        "report": merged_report,
        "message": "已人工确认通过，将向已启用通知的负责人发送结果邮件。",
    }


def _load_report(raw: str | None) -> dict:
    try:
        value = json.loads(raw or "{}")
    except json.JSONDecodeError as exc:
        raise ForcePassError(500, "审核记录 JSON 解析失败") from exc
    if not isinstance(value, dict):
        raise ForcePassError(500, "审核记录 JSON 格式异常")
    return copy.deepcopy(value)
