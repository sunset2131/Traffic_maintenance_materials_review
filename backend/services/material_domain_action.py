"""Validate explicit domain actions without inferring destructive replacement."""
from sqlalchemy import select

from db.models import ReviewRun
from services.domain_catalog import normalize_review_domain
from services.review_domain_state import run_domain_condition


def latest_domain_run_id(db, system_id, domain):
    return db.scalar(select(ReviewRun.id).where(
        ReviewRun.system_id == system_id, run_domain_condition(domain),
    ).order_by(ReviewRun.run_no.desc(), ReviewRun.id.desc()).limit(1))


def validate_action(db, *, task_type, system_id, target_domain, base_run_id,
                    action=None, source_domain=None, source_base_run_id=None, error_type):
    def reject(code, message, status=400):
        raise error_type(status, code, message)

    if action is None and source_domain is None and source_base_run_id is None:
        return None, None, None
    if task_type != "existing_full":
        reject("REVIEW_DOMAIN_ACTION_INVALID", "域操作参数仅适用于已有系统的重新完整审核。")
    if not isinstance(action, str) or action not in {"update_domain", "add_domain", "switch_domain"} or not target_domain:
        reject("REVIEW_DOMAIN_ACTION_INVALID", "请明确选择目标材料域及 update_domain、add_domain 或 switch_domain。")
    latest = latest_domain_run_id(db, system_id, target_domain)
    if action != "switch_domain":
        if source_domain is not None or source_base_run_id is not None:
            reject("REVIEW_DOMAIN_SOURCE_INVALID", "非切换操作不能指定源域参数。")
        if action == "add_domain" and (latest is not None or base_run_id is not None):
            reject("REVIEW_DOMAIN_ALREADY_EXISTS", "目标材料域已存在，请更新该域材料。", 409)
        if action == "update_domain" and (latest is None or latest != base_run_id):
            reject("REVIEW_BASE_RUN_STALE", "更新材料域必须提供该域最新 base_run_id。", 409)
        return action, None, None
    if base_run_id is not None:
        reject("REVIEW_DOMAIN_SOURCE_INVALID", "切换域不得指定目标 base_run_id，请使用 source_base_run_id。")
    try:
        source_domain = normalize_review_domain(source_domain)
    except ValueError:
        reject("REVIEW_DOMAIN_SOURCE_INVALID", "切换域必须指定有效的源材料域。")
    if type(source_base_run_id) is not int or source_base_run_id <= 0 or source_domain == target_domain:
        reject("REVIEW_DOMAIN_SOURCE_INVALID", "源域与目标域必须不同，并提供源域最新 source_base_run_id。")
    if latest is not None:
        reject("REVIEW_DOMAIN_ALREADY_EXISTS", "目标材料域已存在，不能切换或隐式合并。", 409)
    if latest_domain_run_id(db, system_id, source_domain) != source_base_run_id:
        reject("REVIEW_SOURCE_BASE_RUN_STALE", "源材料域最新轮次已变化，请刷新后重新提交。", 409)
    return action, source_domain, source_base_run_id
