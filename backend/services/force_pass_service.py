"""Force-pass an existing system from its latest failed review run."""
from __future__ import annotations

import copy
import json
from types import SimpleNamespace

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from db.models import ReviewRun, System
from db.transactions import begin_write
from services.domain_catalog import category_fields, normalize_review_domain, stored_review_domain
from services.review_domain_state import run_domain_condition
from services.review_store import _json_dumps, _report_for_storage, prepare_review_report, save_force_pass_review, system_to_dict
from services.review_task_service import ReviewTaskError, ensure_system_has_no_active_task
from services.workbook_extraction_service import prepare_run_extractions


class ForcePassError(Exception):
    def __init__(self, status_code: int, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.message = message


def force_pass_system(db: Session, system_id: int, review_domain: str | None = None) -> dict:
    """Create a passed force_pass run from the selected domain's latest failed review."""
    system = db.get(System, system_id)
    if system is None:
        raise ForcePassError(404, "系统不存在")

    try:
        ensure_system_has_no_active_task(db, system_id)
    except ReviewTaskError as exc:
        raise ForcePassError(exc.status_code, exc.message) from exc

    if review_domain is not None:
        selected = normalize_review_domain(review_domain)
        base_run = db.execute(
            select(ReviewRun).where(ReviewRun.system_id == system_id, run_domain_condition(selected))
            .order_by(ReviewRun.run_no.desc(), ReviewRun.id.desc()).limit(1)
        ).scalar_one_or_none()
    else:
        base_run = db.get(ReviewRun, system.latest_run_id) if system.latest_run_id else None
    if base_run is None:
        raise ForcePassError(400, "该系统暂无审核记录，无法人工确认通过")
    if base_run is None or base_run.system_id != system.id:
        raise ForcePassError(400, "最新审核记录不存在")
    if base_run.status == "passed":
        raise ForcePassError(400, "该系统最新审核已通过，无需人工确认通过")

    merged_report = _load_report(base_run.merged_report_json)
    raw_report = _load_report(base_run.raw_report_json) or copy.deepcopy(merged_report)
    category = category_fields(stored_review_domain(base_run.review_domain, base_run.domain))
    merged_report.update(category)
    raw_report.update(category)
    merged_report["force_pass"] = True
    merged_report["force_pass_base_run_id"] = base_run.id
    merged_report["force_pass_base_run_no"] = base_run.run_no

    base = SimpleNamespace(**{name: getattr(base_run, name) for name in (
        "id", "run_no", "domain", "review_domain", "source_file_name", "source_file_size",
    )})
    prepared = prepare_review_report(merged_report, set())
    raw_json = _json_dumps(_report_for_storage(raw_report))
    global_run_no = db.scalar(select(func.max(ReviewRun.run_no)).where(ReviewRun.system_id == system_id)) or 0
    domain_run_no = db.scalar(select(func.max(ReviewRun.domain_run_no)).where(ReviewRun.system_id == system_id, run_domain_condition(category["review_domain"]))) or 0
    candidate_run = ReviewRun(system_id=system_id, run_no=global_run_no + 1, domain_run_no=domain_run_no + 1, domain=category["domain"], review_domain=category["review_domain"])
    extractions = prepare_run_extractions(db, candidate_run, inherit_from_run_id=base.id)
    db.rollback()
    try:
        begin_write(db)
        system = db.get(System, system_id, populate_existing=True)
        if system is None:
            raise ForcePassError(404, "系统不存在")
        latest_domain_id = db.scalar(select(ReviewRun.id).where(ReviewRun.system_id == system_id, run_domain_condition(category["review_domain"])).order_by(ReviewRun.run_no.desc(), ReviewRun.id.desc()).limit(1))
        if latest_domain_id != base.id:
            raise ForcePassError(409, "该材料域最新轮次已变化，请刷新后重新确认。")
        try:
            ensure_system_has_no_active_task(db, system_id)
        except ReviewTaskError as exc:
            raise ForcePassError(exc.status_code, exc.message) from exc
        system, run = save_force_pass_review(
            db,
            system=system,
            base_run=base,
            merged_report=merged_report,
            raw_report=raw_report,
            prepared=prepared,
            prepared_raw_json=raw_json,
            prepared_extractions=extractions,
        )
        if db.get_bind().dialect.name == "postgresql":
            try:
                with db.begin_nested():
                    from services.asset_ledger.sync import enqueue_sync
                    enqueue_sync(db, run)
                db.commit()
            except Exception:
                import logging
                logging.getLogger(__name__).warning("asset_ledger_enqueue_failed run_id=%s", run.id)
        from config import ASSET_QA_ENABLED
        if ASSET_QA_ENABLED and db.get_bind().dialect.name == "postgresql":
            try:
                with db.begin_nested():
                    from services.asset_index import ensure_indexes
                    ensure_indexes(db, run_ids=[run.id])
                    db.flush()
                db.commit()
            except Exception:
                import logging
                logging.getLogger(__name__).warning("asset_index_enqueue_failed run_id=%s", run.id)
    except Exception:
        db.rollback()
        raise
    return {
        "system": system_to_dict(system),
        "run": {
            "id": run.id,
            "system_id": run.system_id,
            "run_no": run.run_no,
            "domain_run_no": run.domain_run_no,
            "review_type": run.review_type,
            "status": run.status,
            "result_message": run.result_message,
            **category,
        },
        "report": merged_report,
        "message": "已人工确认通过。",
    }


def _load_report(raw: str | None) -> dict:
    try:
        value = json.loads(raw or "{}")
    except json.JSONDecodeError as exc:
        raise ForcePassError(500, "审核记录 JSON 解析失败") from exc
    if not isinstance(value, dict):
        raise ForcePassError(500, "审核记录 JSON 格式异常")
    return copy.deepcopy(value)
