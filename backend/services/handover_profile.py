"""Immutable review-run information profile generation."""
from __future__ import annotations

import hashlib
import ipaddress
import json
import socket
import uuid
import logging
from datetime import datetime, timedelta
from urllib.parse import urlparse

from openai import OpenAI
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from config import (
    HANDOVER_PROFILE_AI_ALLOWED_CIDRS,
    HANDOVER_PROFILE_AI_API_KEY,
    HANDOVER_PROFILE_AI_BASE_URL,
    HANDOVER_PROFILE_AI_MODEL,
    HANDOVER_PROFILE_AI_TIMEOUT,
    HANDOVER_PROFILE_LEASE_SECONDS,
)
from db.handover_models import SystemInformationProfile
from db.models import ReviewRun
from .handover_errors import conflict, not_found
from .handover_security import scan_secret, scrub_secret


PROFILE_SCHEMA_VERSION = "v1"
PROMPT_VERSION = "handover-profile-v1"
logger = logging.getLogger(__name__)

FIELD_ALIASES = {
    "system_name": ("系统名称",),
    "system_level": ("系统等级", "系统级别"),
    "handover_start_date": ("交维日期", "转维时间", "维护时间", "并行维护开始"),
    "handover_duration": ("并行维护期限", "维护期限"),
    "involved_teams": ("涉及团队", "维护团队", "运营维护人员", "维护人员"),
    "operations_department": ("运维科室", "维护科室"),
    "operations_manager": ("运维主管", "维护主管"),
    "operations_team": ("运维团队", "运营维护人员", "维护人员"),
    "development_department": ("开发科室", "开发单位", "系统开发厂家"),
    "development_manager": ("开发主管", "局方开发主管"),
    "development_team": ("开发团队", "开发厂家", "系统开发厂家"),
    "business_department": ("运营科室",),
    "business_manager": ("运营主管", "局方需求主管"),
    "business_team": ("运营团队", "运营维护人员"),
    "database_department": ("数据库科室",),
    "database_manager": ("数据库主管", "数据库维护人员"),
    "database_team": ("数据库团队", "数据库维护人员"),
    "host_os_department": ("主机OS维护科室", "主机维护科室"),
    "host_os_manager": ("主机OS维护主管", "系统主机维护人员"),
    "host_os_team": ("主机OS维护团队", "系统主机维护人员"),
    "account_management": ("后台账号", "账号权限", "账号用途", "账号归属", "申请方式", "访问地址", "用户名"),
    "engineering_coordination": ("应用发布", "主机重启", "版本变更", "全局参数", "工程配合"),
    "security_hardening": ("安全报告", "漏洞整改", "基线扫描", "开源软件扫描", "安全加固"),
    "incident_handling": ("故障处理流程", "日常维护范围", "维护手册", "故障处理"),
    "maintenance_boundary": ("维护范围", "日常维护范围", "用途说明", "责任边界"),
    "signature_name": ("联系人", "接口人", "负责人"),
    "signature_phone": ("手机", "联系电话", "联系方式"),
    "signature_email": ("邮箱", "email"),
}


def get_latest_profile(db: Session, run_id: int) -> dict:
    run = db.get(ReviewRun, run_id)
    if run is None:
        raise not_found("REVIEW_RUN_NOT_FOUND", "审核记录不存在。")
    row = db.execute(
        select(SystemInformationProfile)
        .where(SystemInformationProfile.review_run_id == run_id)
        .order_by(SystemInformationProfile.generation_no.desc())
    ).scalars().first()
    return profile_resource(row, run_id) if row else not_requested_resource(run_id)


def generate_profile(db: Session, run_id: int, retry: bool = False) -> tuple[dict, bool]:
    run = db.get(ReviewRun, run_id)
    if run is None:
        raise not_found("REVIEW_RUN_NOT_FOUND", "审核记录不存在。")
    if run.status != "passed":
        raise conflict("REVIEW_NOT_PASSED", "只有审核通过的轮次可以生成信息档案。", {"run_id": run_id})
    now = datetime.utcnow()
    latest = db.execute(
        select(SystemInformationProfile)
        .where(SystemInformationProfile.review_run_id == run_id)
        .order_by(SystemInformationProfile.generation_no.desc())
    ).scalars().first()
    if latest and latest.status == "ready":
        return profile_resource(latest), False
    if latest and latest.status == "generating" and latest.lease_expires_at and latest.lease_expires_at > now:
        return profile_resource(latest), True
    if latest and latest.status in {"partial", "failed"} and not retry:
        raise conflict("PROFILE_RETRY_CONFIRMATION_REQUIRED", "档案生成未完整成功，重试需要显式确认。")
    if latest and latest.status == "generating":
        latest.status = "failed"
        latest.error_code = "LEASE_EXPIRED"
        latest.error_summary = "生成租约已过期。"
        latest.completed_at = now
    generation_no = int(latest.generation_no if latest else 0) + 1
    report_text = run.merged_report_json or "{}"
    row = SystemInformationProfile(
        review_run_id=run_id,
        status="generating",
        generation_no=generation_no,
        attempt_id=str(uuid.uuid4()),
        lease_expires_at=now + timedelta(seconds=HANDOVER_PROFILE_LEASE_SECONDS),
        source_report_hash=hashlib.sha256(report_text.encode("utf-8")).hexdigest(),
        provider_type="internal_ai" if _internal_ai_available() else "deterministic",
        model_name=HANDOVER_PROFILE_AI_MODEL or None,
        prompt_version=PROMPT_VERSION,
        profile_schema_version=PROFILE_SCHEMA_VERSION,
        profile_json="{}",
    )
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        # A concurrent request won the (run_id, generation_no) race. It owns
        # the single-flight lease; this request returns that immutable version.
        db.rollback()
        winner = db.execute(
            select(SystemInformationProfile)
            .where(SystemInformationProfile.review_run_id == run_id)
            .order_by(SystemInformationProfile.generation_no.desc())
        ).scalars().first()
        if winner:
            return profile_resource(winner), winner.status == "generating"
        raise
    db.refresh(row)
    logger.info("handover_profile_started run_id=%s profile_id=%s generation_no=%s attempt_id=%s", run_id, row.id, generation_no, row.attempt_id)
    attempt_id = row.attempt_id

    try:
        report = json.loads(report_text)
        profile, partial = _build_profile(report, run)
        current = db.get(SystemInformationProfile, row.id)
        if current is None or current.status != "generating" or current.attempt_id != attempt_id:
            return get_latest_profile(db, run_id), False
        current.profile_json = _dump(profile)
        current.status = "partial" if partial else "ready"
        current.completed_at = datetime.utcnow()
        current.lease_expires_at = None
        if partial:
            current.error_code = "FIELDS_REQUIRE_CONFIRMATION"
            current.error_summary = "部分字段缺失或存在冲突，初稿将使用待确认标记。"
        db.commit()
        db.refresh(current)
        logger.info("handover_profile_completed run_id=%s profile_id=%s status=%s provider=%s", run_id, current.id, current.status, current.provider_type)
        return profile_resource(current), False
    except Exception:
        db.rollback()
        current = db.get(SystemInformationProfile, row.id)
        if current and current.status == "generating" and current.attempt_id == attempt_id:
            current.status = "failed"
            current.error_code = "PROFILE_GENERATION_FAILED"
            current.error_summary = "档案生成失败，未保存模型响应。"
            current.completed_at = datetime.utcnow()
            current.lease_expires_at = None
            db.commit()
            db.refresh(current)
            logger.warning("handover_profile_failed run_id=%s profile_id=%s error_code=%s", run_id, current.id, current.error_code)
            return profile_resource(current), False
        raise


def _build_profile(report: dict, run: ReviewRun) -> tuple[dict, bool]:
    candidates_by_field = {key: [] for key in FIELD_ALIASES}
    for item in report.get("check_results") or []:
        item_name = str(item.get("item_name") or "")
        fields = item.get("fields") or {}
        for raw_name, raw_entry in fields.items():
            if not isinstance(raw_entry, dict) or raw_entry.get("found") is not True:
                continue
            for canonical, aliases in FIELD_ALIASES.items():
                if _matches(str(raw_name), aliases):
                    candidate = _candidate(raw_entry, item_name)
                    if candidate:
                        candidates_by_field[canonical].append(candidate)
    if not candidates_by_field["system_name"]:
        candidates_by_field["system_name"].append({
            "value": run.system_name,
            "source_file": run.source_file_name or "审核记录",
            "evidence": f"审核轮次识别的系统名称：{run.system_name}",
            "confidence": "high",
            "review_item": "审核元数据",
            "extracted_at": _iso(run.created_at),
        })
    profile = {}
    partial = False
    for key, candidates in candidates_by_field.items():
        entry = _merge_candidates(candidates)
        if entry["status"] != "resolved":
            partial = True
        profile[key] = entry
    return profile, partial


def _candidate(entry: dict, item_name: str) -> dict | None:
    value, value_findings = scrub_secret(entry.get("value"))
    source, source_findings = scrub_secret(entry.get("source"))
    evidence, evidence_findings = scrub_secret(entry.get("evidence"))
    if not value.strip() or value_findings or source_findings or evidence_findings:
        return None
    return {
        "value": value.strip(),
        "source_file": source.strip(),
        "evidence": evidence.strip(),
        "confidence": str(entry.get("confidence") or "low").lower(),
        "review_item": item_name,
        "extracted_at": datetime.utcnow().isoformat() + "Z",
    }


def _merge_candidates(candidates: list[dict]) -> dict:
    unique = []
    seen = set()
    for item in candidates:
        key = " ".join(str(item["value"]).lower().split())
        if key not in seen:
            seen.add(key)
            unique.append(item)
    if not unique:
        return _entry(None, [], "missing")
    if len(unique) == 1:
        return _entry(unique[0], unique, "resolved")
    selected = _resolve_with_internal_ai(unique)
    return _entry(selected, unique, "resolved" if selected else "conflict")


def _entry(selected: dict | None, candidates: list[dict], status: str) -> dict:
    base = selected or {}
    return {
        "value": base.get("value"),
        "source_file": base.get("source_file"),
        "evidence": base.get("evidence"),
        "confidence": base.get("confidence", "low"),
        "review_item": base.get("review_item"),
        "extracted_at": base.get("extracted_at", datetime.utcnow().isoformat() + "Z"),
        "candidates": candidates,
        "status": status,
        "format_valid": True,
        "secret_free": not any(scan_secret(str(base.get(key) or "")) for key in ("value", "source_file", "evidence")),
    }


def _resolve_with_internal_ai(candidates: list[dict]) -> dict | None:
    if not _internal_ai_available():
        return None
    try:
        client = OpenAI(api_key=HANDOVER_PROFILE_AI_API_KEY, base_url=HANDOVER_PROFILE_AI_BASE_URL, timeout=HANDOVER_PROFILE_AI_TIMEOUT)
        payload = [{"index": i, "value": c["value"], "evidence": c["evidence"]} for i, c in enumerate(candidates)]
        response = client.chat.completions.create(
            model=HANDOVER_PROFILE_AI_MODEL,
            messages=[
                {"role": "system", "content": "只能依据候选证据选择一个候选索引；无法确定时返回 {\"index\":null}。只返回 JSON。"},
                {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
            ],
            temperature=0,
            response_format={"type": "json_object"},
        )
        parsed = json.loads(response.choices[0].message.content or "{}")
        index = parsed.get("index")
        return candidates[index] if isinstance(index, int) and 0 <= index < len(candidates) else None
    except Exception:
        # Internal AI is optional. Its failure must never fall back to the
        # existing external review model; the conflict stays deterministic.
        return None


def _internal_ai_available() -> bool:
    if not (HANDOVER_PROFILE_AI_BASE_URL and HANDOVER_PROFILE_AI_MODEL and HANDOVER_PROFILE_AI_API_KEY):
        return False
    if HANDOVER_PROFILE_AI_TIMEOUT <= 0 or HANDOVER_PROFILE_LEASE_SECONDS <= HANDOVER_PROFILE_AI_TIMEOUT:
        return False
    parsed = urlparse(HANDOVER_PROFILE_AI_BASE_URL)
    if parsed.scheme != "https" or not parsed.hostname:
        return False
    networks = _networks(HANDOVER_PROFILE_AI_ALLOWED_CIDRS)
    if not networks:
        return False
    try:
        addresses = {item[4][0] for item in socket.getaddrinfo(parsed.hostname, parsed.port or 443, type=socket.SOCK_STREAM)}
        return bool(addresses) and all(any(ipaddress.ip_address(address) in network for network in networks) for address in addresses)
    except (OSError, ValueError):
        return False


def _networks(value: str) -> list:
    result = []
    for item in value.split(","):
        try:
            result.append(ipaddress.ip_network(item.strip(), strict=False))
        except ValueError:
            continue
    return result


def _matches(name: str, aliases: tuple[str, ...]) -> bool:
    normalized = name.lower().replace(" ", "")
    return any(alias.lower().replace(" ", "") in normalized or normalized in alias.lower().replace(" ", "") for alias in aliases)


def profile_resource(row: SystemInformationProfile, run_id: int | None = None) -> dict:
    return {
        "id": row.id,
        "review_run_id": row.review_run_id if row else run_id,
        "status": row.status,
        "generation_no": row.generation_no,
        "attempt_id": row.attempt_id,
        "lease_expires_at": _iso(row.lease_expires_at),
        "provider_type": row.provider_type,
        "model_name": row.model_name,
        "prompt_version": row.prompt_version,
        "source_report_hash": row.source_report_hash,
        "profile": json.loads(row.profile_json or "{}"),
        "error": ({"code": row.error_code, "summary": row.error_summary} if row.error_code else None),
        "updated_at": _iso(row.updated_at),
    }


def not_requested_resource(run_id: int) -> dict:
    return {"id": None, "review_run_id": run_id, "status": "not_requested", "generation_no": 0, "profile": {}, "error": None}


def _dump(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _iso(value) -> str | None:
    return value.isoformat() + ("Z" if value and value.tzinfo is None else "") if value else None
