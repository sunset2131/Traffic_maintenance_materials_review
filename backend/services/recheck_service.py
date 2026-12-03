"""
Recheck workflow: select failed items, run partial pipeline, merge reports.
"""
import copy
import json
from typing import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from db.models import ReviewRun, System
from services.domain_catalog import category_fields, normalize_review_domain, stored_review_domain
from services.review_domain_state import run_domain_condition
from pipeline.orchestrator import run as run_pipeline
from pipeline.report_builder import build_report

from .review_store import save_recheck_review, system_to_dict


PASSED_MESSAGE = "该系统最新审核已通过，无需复审"


class RecheckNotFoundError(Exception):
    pass


class RecheckStateError(Exception):
    pass


def get_recheck_basis(
    db: Session,
    system_id: int,
    base_run_id: int | None = None,
    review_domain: str | None = None,
) -> dict:
    """Return the immutable report and target items for a recheck submission."""
    if review_domain is not None and review_domain != "未知":
        review_domain = normalize_review_domain(review_domain)
    system = db.get(System, system_id)
    if system is None:
        raise RecheckNotFoundError("系统不存在")

    if base_run_id is None:
        latest_run = _get_latest_run(db, system, review_domain)
    else:
        latest_run = db.get(ReviewRun, base_run_id)
        if latest_run is None or latest_run.system_id != system.id:
            raise RecheckStateError("复审基准审核记录不存在")
        category = stored_review_domain(review_domain, None) if review_domain else stored_review_domain(latest_run.review_domain, latest_run.domain)
        current = _get_latest_run(db, system, category)
        if current is None or current.id != base_run_id:
            raise RecheckStateError("复审基准已不是该材料域最新审核记录")

    if latest_run is None:
        raise RecheckStateError("该系统暂无可复审的审核记录")

    previous_report = _loads_report(latest_run.merged_report_json)
    previous_report.update(category_fields(stored_review_domain(latest_run.review_domain, latest_run.domain)))
    failed_item_names = _recheck_item_names(previous_report)
    return {
        "system_id": system.id,
        "base_run_id": latest_run.id,
        "base_run_no": latest_run.run_no,
        "legacy_bm": _legacy_bm(latest_run),
        "base_status": latest_run.status,
        "previous_report": previous_report,
        "failed_item_names": failed_item_names,
        "needs_recheck": bool(failed_item_names),
    }


def recheck_failed_items(
    db: Session,
    system_id: int,
    zip_bytes: bytes,
    source_file_name: str | None = None,
    source_file_size: int | None = None,
    pipeline_runner: Callable[..., dict] = run_pipeline,
) -> dict:
    system = db.get(System, system_id)
    if system is None:
        raise RecheckNotFoundError("系统不存在")

    latest_run = _get_latest_run(db, system)
    if latest_run is None:
        raise RecheckStateError("该系统暂无可复审的审核记录")

    previous_report = _loads_report(latest_run.merged_report_json)
    failed_item_names = _recheck_item_names(previous_report)
    if not failed_item_names:
        return {
            "message": PASSED_MESSAGE,
            "status": "passed",
            "system": system_to_dict(system),
            "latest_run_id": latest_run.id,
        }

    kwargs = {"target_item_names": failed_item_names}
    if pipeline_runner is run_pipeline:
        kwargs["requested_domain"] = stored_review_domain(latest_run.review_domain, latest_run.domain)
        if _legacy_bm(latest_run):
            kwargs["legacy_bm"] = True
    raw_report = pipeline_runner(zip_bytes, **kwargs)
    merged_report = merge_recheck_report(
        previous_report=previous_report,
        raw_report=raw_report,
        target_item_names=failed_item_names,
        previous_run_no=latest_run.run_no,
    )

    return save_recheck_review(
        db=db,
        system=system,
        raw_report=raw_report,
        merged_report=merged_report,
        target_item_names=failed_item_names,
        source_file_name=source_file_name,
        source_file_size=source_file_size,
    )


def _legacy_bm(run):
    return (not run.review_domain and str(run.domain).upper() == "BM"
            or _loads_report(run.raw_report_json).get("asset_domain_policy") == "legacy_bm")


def merge_recheck_report(
    previous_report: dict,
    raw_report: dict,
    target_item_names: list[str],
    previous_run_no: int | None = None,
) -> dict:
    previous_items = previous_report.get("check_results") or []
    raw_items = raw_report.get("check_results") or []
    raw_by_name = {
        str(item.get("item_name") or ""): copy.deepcopy(item)
        for item in raw_items
        if item.get("item_name")
    }
    target_set = set(target_item_names)

    merged_items = []
    for old_item in previous_items:
        item_name = str(old_item.get("item_name") or "")
        if item_name in target_set:
            merged_items.append(
                raw_by_name.get(item_name) or _mark_missing_recheck_item(old_item)
            )
        else:
            carried = copy.deepcopy(old_item)
            if raw_report.get("template_version"):
                carried.setdefault("template_version", previous_report.get("template_version") or "legacy")
                carried["inherited_from_run_no"] = carried.get("inherited_from_run_no") or previous_run_no
            merged_items.append(carried)

    known_names = {str(item.get("item_name") or "") for item in merged_items}
    for item in raw_items:
        item_name = str(item.get("item_name") or "")
        if item_name and item_name not in known_names:
            merged_items.append(copy.deepcopy(item))
            known_names.add(item_name)

    coverage = _merge_coverage(
        previous_report.get("coverage") or {},
        raw_report.get("coverage") or {},
    )
    domain_info = {
        "system_name": previous_report.get("system_name") or raw_report.get("system_name") or "未知系统",
        **category_fields(previous_report.get("review_domain") or raw_report.get("review_domain") or previous_report.get("domain") or raw_report.get("domain") or "未知"),
    }
    merged_report = build_report(domain_info, merged_items, coverage)
    merged_report["review_scope"] = "merged"
    merged_report["recheck_scope"] = "partial"
    merged_report["target_item_names"] = list(target_item_names)
    merged_report["raw_review_scope"] = raw_report.get("review_scope")
    if raw_report.get("template_version"):
        merged_report["template_version"] = raw_report["template_version"]
    if raw_report.get("missing_target_items"):
        merged_report["missing_target_items"] = raw_report.get("missing_target_items")
    return merged_report


def _get_latest_run(db: Session, system: System, review_domain: str | None = None) -> ReviewRun | None:
    if review_domain:
        category = stored_review_domain(review_domain, None)
        return db.execute(
            select(ReviewRun).where(ReviewRun.system_id == system.id, run_domain_condition(category))
            .order_by(ReviewRun.run_no.desc(), ReviewRun.id.desc()).limit(1)
        ).scalar_one_or_none()
    if system.latest_run_id:
        latest_run = db.get(ReviewRun, system.latest_run_id)
        if latest_run is not None:
            return latest_run

    return db.execute(
        select(ReviewRun)
        .where(ReviewRun.system_id == system.id)
        .order_by(ReviewRun.run_no.desc(), ReviewRun.id.desc())
    ).scalars().first()


def _failed_item_names(report: dict) -> list[str]:
    names = []
    seen = set()
    for item in report.get("check_results") or []:
        if item.get("pass") is True:
            continue
        name = str(item.get("item_name") or "").strip()
        if name and name not in seen:
            seen.add(name)
            names.append(name)
    return names


def _recheck_item_names(report: dict) -> list[str]:
    names = []
    seen = set()
    for item in report.get("check_results") or []:
        if item.get("pass") is True:
            continue
        name = str(item.get("item_name") or "").strip()
        if name and name not in seen:
            seen.add(name)
            names.append(name)
    return names


def _mark_missing_recheck_item(item: dict) -> dict:
    result = copy.deepcopy(item)
    result["pass"] = False
    result["score"] = 0
    result["score_level"] = "fail"
    reason = str(result.get("reason") or "").strip()
    note = "本次复审未返回该检查项，沿用上一轮未通过结论。"
    result["reason"] = f"{reason} {note}".strip()
    suggestions = result.get("suggestions")
    if not isinstance(suggestions, list):
        suggestions = []
    suggestions.append("请确认整改包中包含该检查项对应目录和材料。")
    result["suggestions"] = suggestions
    return result


def _merge_coverage(previous: dict, current: dict) -> dict:
    names = list(previous.keys())
    for name in current:
        if name not in previous:
            names.append(name)
    return {
        name: bool(previous.get(name)) or bool(current.get(name))
        for name in names
    }


def _loads_report(value: str | None) -> dict:
    if not value:
        return {}
    try:
        data = json.loads(value)
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}
