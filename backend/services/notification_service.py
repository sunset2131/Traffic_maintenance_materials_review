"""
Review notification workflow service.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime
from html import escape
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from config import NOTIFICATION_ENABLED, setting
from db.models import ReviewMilestoneSummary, ReviewNotification, ReviewRun, SystemContact

from .contact_service import get_enabled_contacts
from .email_service import send_email
from .pdf_report import build_review_pdf


PDF_MIME_TYPE = "application/pdf"
ERROR_MESSAGE_LIMIT = 1000


def list_review_run_notifications(db: Session, run_id: int) -> dict | None:
    """Return notification rows for one review run, or None if the run is missing."""
    if db.get(ReviewRun, run_id) is None:
        return None

    notifications = db.execute(
        select(ReviewNotification)
        .where(ReviewNotification.run_id == run_id)
        .order_by(ReviewNotification.created_at.asc(), ReviewNotification.id.asc())
    ).scalars().all()
    return {"items": [_notification_to_dict(item) for item in notifications]}


def send_review_run_notification(db: Session, run_id: int) -> dict:
    from services.review_domain_lock import notification_domain_guard
    run = db.get(ReviewRun, run_id)
    if run is None:
        return {"status": "skipped", "reason": "run_not_found", "run_id": run_id}
    with notification_domain_guard(db, run) as acquired:
        if not acquired:
            return {"status": "skipped", "reason": "domain_busy", "run_id": run_id}
        db.expire_all()
        return _send_review_run_notification(db, run_id)


def _send_review_run_notification(db: Session, run_id: int) -> dict:
    """
    Send review completion emails for one review run.

    One failed recipient must not stop other recipients. Notification rows are
    written only when notification sending is enabled and enabled contacts exist.
    """
    run = db.get(ReviewRun, run_id)
    if run is None:
        return {"status": "skipped", "reason": "run_not_found", "run_id": run_id}

    system = run.system
    if system is None:
        return {"status": "skipped", "reason": "system_not_found", "run_id": run.id}

    if not setting("NOTIFICATION_ENABLED", NOTIFICATION_ENABLED):
        return {"status": "skipped", "reason": "notification_disabled", "run_id": run.id}

    contacts = get_enabled_contacts(db, run.system_id)
    if not contacts:
        return {
            "status": "skipped",
            "reason": "no_enabled_contacts",
            "run_id": run.id,
            "system_id": run.system_id,
        }

    merged_report = _load_merged_report(run)
    display_name = system.system_alias or system.system_name
    merged_report["system_name"] = display_name
    milestone = db.execute(
        select(ReviewMilestoneSummary).where(ReviewMilestoneSummary.review_run_id == run.id)
    ).scalar_one_or_none()
    progress = _milestone_notification_content(milestone)
    subject = _build_subject(run, display_name)
    html_body = _build_html_body(run, merged_report, display_name, progress)

    try:
        pdf_bytes = build_review_pdf(run, merged_report, progress=progress)
    except Exception:
        if not setting("NOTIFICATION_ENABLED", NOTIFICATION_ENABLED):
            return {"status": "skipped", "reason": "notification_disabled", "run_id": run.id}
        results = [
            _write_notification(
                db=db,
                run=run,
                contact=contact,
                status="failed",
                error_message="PDF 报告生成失败",
            )
            for contact in contacts
        ]
        db.commit()
        return _summary(run, results, reason="pdf_generation_failed")

    attachment = {
        "filename": f"review-run-{run.id}-report.pdf",
        "content_bytes": pdf_bytes,
        "mime_type": PDF_MIME_TYPE,
    }

    results = []
    reason = None
    for contact in contacts:
        if not setting("NOTIFICATION_ENABLED", NOTIFICATION_ENABLED):
            reason = "notification_disabled"
            break
        try:
            outcome = send_email(
                to_addresses=[contact.email],
                subject=subject,
                html_body=html_body,
                attachments=[attachment],
            )
            if isinstance(outcome, dict) and outcome.get("status") == "skipped":
                reason = outcome.get("reason", "notification_disabled")
                break
            result = _write_notification(
                db=db,
                run=run,
                contact=contact,
                status="sent",
            )
        except Exception:
            result = _write_notification(
                db=db,
                run=run,
                contact=contact,
                status="failed",
                error_message="SMTP 邮件发送失败",
            )
        db.commit()
        results.append(result)

    if reason and not results:
        return {"status": "skipped", "reason": reason, "run_id": run.id}
    return _summary(run, results, reason=reason)


def _write_notification(
    db: Session,
    run: ReviewRun,
    contact: SystemContact,
    status: str,
    error_message: str | None = None,
) -> dict:
    notification = ReviewNotification(
        system_id=run.system_id,
        run_id=run.id,
        contact_id=contact.id,
        email=contact.email,
        status=status,
        error_message=_short_text(error_message, ERROR_MESSAGE_LIMIT),
        sent_at=datetime.utcnow() if status == "sent" else None,
    )
    db.add(notification)
    db.flush()
    return {
        "id": notification.id,
        "contact_id": contact.id,
        "email": contact.email,
        "status": status,
        "error_message": notification.error_message,
    }


def _notification_to_dict(notification: ReviewNotification) -> dict:
    return {
        "email": notification.email,
        "status": notification.status,
        "error_message": notification.error_message or "",
        "sent_at": _iso_datetime(notification.sent_at),
    }


def _summary(run: ReviewRun, results: list[dict], reason: str | None = None) -> dict:
    sent = sum(1 for item in results if item.get("status") == "sent")
    failed = sum(1 for item in results if item.get("status") == "failed")
    if failed == 0 and sent > 0:
        status = "sent"
    elif sent > 0 and failed > 0:
        status = "partial_failed"
    else:
        status = "failed"

    return {
        "status": status,
        "reason": reason,
        "run_id": run.id,
        "system_id": run.system_id,
        "total": len(results),
        "sent": sent,
        "failed": failed,
        "items": results,
    }


def _load_merged_report(run: ReviewRun) -> dict:
    try:
        value = json.loads(run.merged_report_json)
    except json.JSONDecodeError:
        return {}
    return value if isinstance(value, dict) else {}


def _build_subject(run: ReviewRun, system_name: str | None = None) -> str:
    system_name = system_name or run.system_name
    if run.review_type == "force_pass":
        return f"交维材料审核通过（人工确认）：{system_name}"
    status_text = _status_text(run.status)
    return f"交维材料审核{status_text}：{system_name}"


def _build_html_body(run: ReviewRun, report: dict, system_name: str | None = None, progress=None) -> str:
    summary = report.get("summary") or {}
    check_results = report.get("check_results") or []
    rectification_items = _rectification_items(report, check_results)

    return "\n".join([
        "<html><body>",
        f"<h2>{_escape(system_name or run.system_name)}交维材料审核通知</h2>",
        _notification_intro(run),
        _milestone_html(progress),
        _summary_table(run, summary, system_name),
        _check_results_table(check_results),
        _rectification_table(rectification_items),
        "</body></html>",
    ])


def _milestone_notification_content(summary):
    if summary is not None and summary.status == "ready" and summary.summary_text:
        return {"status": "ready", "text": summary.summary_text}
    if summary is not None and summary.status == "failed":
        return {"status": "failed", "text": "进度说明生成失败，请在系统中查看结构化审核结果。"}
    return {"status": "unavailable", "text": "本轮进度说明暂不可用，请在系统中查看结构化审核结果。"}


def _milestone_html(progress) -> str:
    if not progress:
        return ""
    title = "交维进度说明"
    paragraphs = [
        f"<p>{_escape(paragraph)}</p>"
        for paragraph in str(progress.get("text") or "").split("\n\n")
        if paragraph.strip()
    ]
    return f"<h3>{title}</h3>{''.join(paragraphs)}"


def _summary_table(run: ReviewRun, summary: dict, system_name: str | None = None) -> str:
    total = summary.get("total", run.total)
    passed = summary.get("passed", run.passed)
    failed = summary.get("failed", run.failed)
    rows = [
        ("系统名称", system_name or run.system_name),
        ("业务域 / 类型", f"{run.domain} / {'OS纳管' if getattr(run, 'review_domain', None) == 'S-OS' else '应用系统'}"),
        ("审核次数", f"第 {run.run_no} 次"),
        ("审核类型", _review_type_text(run.review_type)),
        ("审核时间", _format_datetime(run.created_at)),
        ("审核结论", _status_text(run.status)),
        ("平均分", _format_score(run.average_score)),
        ("总项数 / 通过项 / 未通过项", f"{total} / {passed} / {failed}"),
    ]
    return _kv_table("审核概览", rows)


def _check_results_table(check_results: list) -> str:
    rows = []
    for item in check_results:
        if not isinstance(item, dict):
            continue
        passed = item.get("pass", item.get("passed"))
        missing_fields = _join_text_list(item.get("missing_fields")) or "无"
        rows.append(
            "<tr>"
            f"<td>{_escape(item.get('item_name') or '未命名检查项')}</td>"
            f"<td>{_escape(_pass_text(passed))}</td>"
            f"<td>{_escape(_format_score(item.get('score')))}</td>"
            f"<td>{_escape(_short_text(missing_fields, 180, '无'))}</td>"
            "</tr>"
        )
    if not rows:
        return "<h3>检查项状态</h3><p>暂无检查项状态。</p>"
    return (
        "<h3>检查项状态</h3>"
        "<table border=\"1\" cellspacing=\"0\" cellpadding=\"6\">"
        "<thead><tr><th>检查项</th><th>状态</th><th>分数</th><th>缺失字段</th></tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table>"
    )


def _rectification_table(items: list[dict]) -> str:
    rows = []
    for item in items:
        if not isinstance(item, dict):
            continue
        suggestions = _join_text_list(item.get("suggestions"))
        missing_fields = _join_text_list(item.get("missing_fields"))
        rows.append(
            "<tr>"
            f"<td>{_escape(item.get('item_name') or '未命名检查项')}</td>"
            f"<td>{_escape(item.get('priority') or '未分级')}</td>"
            f"<td>{_escape(missing_fields or '无')}</td>"
            f"<td>{_escape(_short_text(suggestions, 180, '无'))}</td>"
            "</tr>"
        )
    if not rows:
        return "<h3>整改项清单</h3><p>暂无整改项。</p>"
    return (
        "<h3>整改项清单</h3>"
        "<table border=\"1\" cellspacing=\"0\" cellpadding=\"6\">"
        "<thead><tr><th>检查项</th><th>优先级</th><th>缺失字段</th><th>整改建议</th></tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table>"
    )


def _kv_table(title: str, rows: list[tuple[str, Any]]) -> str:
    body = "".join(
        f"<tr><th align=\"left\">{_escape(label)}</th><td>{_escape(value)}</td></tr>"
        for label, value in rows
    )
    return (
        f"<h3>{_escape(title)}</h3>"
        f"<table border=\"1\" cellspacing=\"0\" cellpadding=\"6\"><tbody>{body}</tbody></table>"
    )


def _rectification_items(report: dict, check_results: list) -> list[dict]:
    existing = report.get("rectification_items")
    if isinstance(existing, list):
        return existing
    return [
        item
        for item in check_results
        if isinstance(item, dict) and item.get("pass", item.get("passed")) is not True
    ]


def _status_text(value: Any) -> str:
    if value == "passed":
        return "通过"
    if value == "failed":
        return "未通过"
    return "完成"


def _pass_text(value: Any) -> str:
    if value is True:
        return "通过"
    if value is False:
        return "未通过"
    return "未知"


def _notification_intro(run: ReviewRun) -> str:
    if run.review_type == "force_pass":
        return (
            "<p>本轮为人工确认通过。系统已列为通过，"
            "检查项结果仍保留上一轮审核内容。PDF 报告见附件。</p>"
        )
    return "<p>本次审核已完成，PDF 报告见附件。</p>"


def _review_type_text(value: Any) -> str:
    if value == "recheck":
        return "复审"
    if value == "force_pass":
        return "人工确认通过"
    return "完整审核"


def _format_score(value: Any) -> str:
    if value is None or isinstance(value, bool):
        return "-"
    try:
        return f"{float(value):.1f}"
    except (TypeError, ValueError):
        return "-"


def _format_datetime(value: datetime | None) -> str:
    if value is None:
        return "-"
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")


def _iso_datetime(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.isoformat().replace("+00:00", "Z")


def _join_text_list(value: Any) -> str:
    if not value:
        return ""
    values = value if isinstance(value, list) else [value]
    return "；".join(str(item).strip() for item in values if str(item).strip())


def _short_text(value: Any, limit: int, default: str | None = None) -> str | None:
    if value is None:
        return default
    text = " ".join(str(value).split())
    if not text:
        return default
    if len(text) <= limit:
        return text
    return f"{text[:limit]}..."


def _escape(value: Any) -> str:
    if value is None:
        return ""
    return escape(str(value), quote=True)
