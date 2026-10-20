"""Immutable delivery snapshots, SMTP sending, retries, and pending reconciliation."""
from __future__ import annotations

import hashlib
import json
import smtplib
import uuid
import logging
from datetime import datetime
from email.message import EmailMessage
from email.utils import getaddresses, make_msgid

from bs4 import BeautifulSoup
from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session
from db.transactions import begin_write

from config import (
    HANDOVER_REPLY_TO,
    SMTP_FROM,
    SMTP_HOST,
    SMTP_PASSWORD,
    SMTP_PORT,
    SMTP_TIMEOUT,
    SMTP_USERNAME,
    SMTP_USE_SSL,
)
from db.handover_models import (
    HandoverContentObject,
    HandoverEmailAttachment,
    HandoverEmailDelivery,
    HandoverEmailDeliveryEvent,
    HandoverEmailDeliveryRecipient,
    HandoverEmailDraft,
    HandoverEmailInlineImage,
    HandoverEmailRecipient,
)
from db.models import ReviewRun, System
from .handover_draft import draft_resource, normalize_email
from .handover_errors import bad_request, conflict, gone, not_found, unavailable
from .handover_security import html_to_text, require_secret_free, sanitize_html
from .handover_storage import verify_content
from .handover_config import delivery_config_status


FORMAL_CONFIRMATION = "我已检查邮件正文、收件人、抄送人和附件，并确认发送该邮件。"
RECONCILE_CONFIRMATION = "我已核对外部邮件记录，并确认本次发送处理结论。"
logger = logging.getLogger(__name__)


def send_test(db: Session, draft_id: int, payload: dict, client_ip: str | None, user_agent: str | None) -> dict:
    _require_delivery_config()
    _begin_write(db)
    recipients = _normalize_test_recipients(payload.get("test_recipients"))
    request = {"type": "test", "draft_id": draft_id, "revision": payload.get("expected_revision"), "recipients": recipients}
    duplicate = _idempotent(db, payload.get("idempotency_key"), request)
    if duplicate:
        return delivery_resource(db, duplicate)
    draft = _active_draft(db, draft_id, payload.get("expected_revision"))
    _ensure_no_pending(db, draft.id)
    snapshot = _snapshot(db, draft, recipients_override=recipients, test=True)
    delivery = _create_pending(db, draft, "test", payload["idempotency_key"], request, snapshot, {}, client_ip, user_agent, None, None, None, commit=False)
    db.commit()
    _smtp_and_complete(db, delivery.id)
    return delivery_resource(db, db.get(HandoverEmailDelivery, delivery.id))


def send_formal(db: Session, draft_id: int, payload: dict, client_ip: str | None, user_agent: str | None) -> dict:
    _require_delivery_config()
    _require_confirmation(payload, FORMAL_CONFIRMATION)
    _begin_write(db)
    expected_latest = payload.get("expected_latest_formal_id")
    if expected_latest is not None and not isinstance(expected_latest, int):
        raise bad_request("INVALID_LATEST_FORMAL_ID", "expected_latest_formal_id 必须是整数或 null。")
    request = {"type": "formal", "draft_id": draft_id, "revision": payload.get("expected_revision"), "expected_latest_formal_id": expected_latest, "confirmed": True}
    duplicate = _idempotent(db, payload.get("idempotency_key"), request)
    if duplicate:
        return delivery_resource(db, duplicate)
    draft = _active_draft(db, draft_id, payload.get("expected_revision"))
    _ensure_no_pending(db, draft.id)
    latest = _latest_formal(db, draft.id)
    latest_id = latest.id if latest else None
    if latest_id != expected_latest:
        raise conflict("FORMAL_HISTORY_CHANGED", "正式发送历史已变化，请刷新确认信息后重试。", {"expected_latest_formal_id": expected_latest, "current_latest_formal_id": latest_id})
    snapshot = _snapshot(db, draft)
    if not any(item["type"] == "to" for item in snapshot["recipients"]):
        raise bad_request("FORMAL_TO_REQUIRED", "正式发送至少需要一个 To 收件人。")
    delivery = _create_pending(db, draft, "formal", payload["idempotency_key"], request, snapshot, {}, client_ip, user_agent, FORMAL_CONFIRMATION, None, None, commit=False)
    for root in _open_incomplete_formal_roots(db, draft.id, excluding_id=delivery.id):
        db.add(HandoverEmailDeliveryEvent(
            delivery_id=root.id,
            related_delivery_id=delivery.id,
            event_type="closed_by_full_resend",
            before_status=root.status,
            after_status=root.status,
            operator_json="{}",
            client_ip=client_ip,
            user_agent=user_agent,
            reason="后续正式发送面向完整当前 To/Cc，旧未完成链路结束",
        ))
    db.commit()
    _smtp_and_complete(db, delivery.id)
    return delivery_resource(db, db.get(HandoverEmailDelivery, delivery.id))


def retry_unchanged(db: Session, delivery_id: int, payload: dict, client_ip: str | None, user_agent: str | None) -> dict:
    raise gone("DELIVERY_RETRY_REMOVED", "失败恢复已改为向完整当前 To/Cc 再次正式发送。")


def resend_revised(db: Session, delivery_id: int, payload: dict, client_ip: str | None, user_agent: str | None) -> dict:
    raise gone("DELIVERY_RETRY_REMOVED", "失败恢复已改为向完整当前 To/Cc 再次正式发送。")


def resolve_pending(db: Session, delivery_id: int, payload: dict, client_ip: str | None, user_agent: str | None) -> dict:
    _require_delivery_config()
    _begin_write(db)
    delivery = _delivery(db, delivery_id)
    if delivery.status != "pending":
        raise conflict("DELIVERY_NOT_PENDING", "该批次已不处于 Pending，不能重复对账。")
    resolution = payload.get("resolution")
    reason = str(payload.get("reason") or "").strip()
    if resolution not in {"sent", "failed"} or not reason:
        raise bad_request("INVALID_RECONCILIATION", "对账结论只支持 sent/failed，且必须填写原因。")
    _require_confirmation(payload, RECONCILE_CONFIRMATION)
    for row in _delivery_recipient_rows(db, delivery.id):
        if row.is_envelope_recipient and row.result == "pending":
            row.result = resolution
            row.error_code = "MANUAL_RECONCILIATION" if resolution == "failed" else None
            row.smtp_response_summary = "人工对账结论"
    before = delivery.status
    delivery.status = resolution
    delivery.completed_at = datetime.utcnow()
    db.add(HandoverEmailDeliveryEvent(delivery_id=delivery.id, event_type="pending_reconciled", before_status=before, after_status=resolution, operator_json="{}", client_ip=client_ip, user_agent=user_agent, reason=reason, external_reference=str(payload.get("external_reference") or "").strip() or None))
    db.commit()
    logger.info("handover_pending_reconciled delivery_id=%s before=%s after=%s", delivery.id, before, resolution)
    _lock_if_root_complete(db, delivery)
    return delivery_resource(db, delivery)


def list_deliveries(db: Session, draft_id: int) -> dict:
    if db.get(HandoverEmailDraft, draft_id) is None:
        raise not_found("DRAFT_NOT_FOUND", "邮件草稿不存在。")
    rows = db.execute(select(HandoverEmailDelivery).where(HandoverEmailDelivery.draft_id == draft_id).order_by(HandoverEmailDelivery.requested_at.desc(), HandoverEmailDelivery.id.desc())).scalars().all()
    return {"items": [delivery_resource(db, row, detail=False) for row in rows]}


def list_system_deliveries(db: Session, system_id: int, page: int = 1, page_size: int = 50, delivery_type: str | None = None, status: str | None = None) -> dict:
    if db.get(System, system_id) is None:
        raise not_found("SYSTEM_NOT_FOUND", "系统不存在。")
    if page < 1 or page_size < 1 or page_size > 100:
        raise bad_request("INVALID_PAGINATION", "page 必须从 1 开始，page_size 必须在 1 到 100 之间。")
    known_types = {"test", "formal", "retry_unchanged", "resend_revised"}
    known_statuses = {"sent", "partial", "failed", "pending"}
    if delivery_type is not None and delivery_type not in known_types:
        raise bad_request("INVALID_DELIVERY_TYPE", "发送类型筛选值不正确。")
    if status is not None and status not in known_statuses:
        raise bad_request("INVALID_DELIVERY_STATUS", "发送状态筛选值不正确。")
    conditions = [ReviewRun.system_id == system_id]
    if delivery_type:
        conditions.append(HandoverEmailDelivery.delivery_type == delivery_type)
    if status:
        conditions.append(HandoverEmailDelivery.status == status)
    base = select(HandoverEmailDelivery).join(HandoverEmailDraft, HandoverEmailDelivery.draft_id == HandoverEmailDraft.id).join(ReviewRun, HandoverEmailDraft.review_run_id == ReviewRun.id).where(*conditions)
    total = db.execute(select(func.count()).select_from(base.subquery())).scalar_one()
    rows = db.execute(base.order_by(HandoverEmailDelivery.requested_at.desc(), HandoverEmailDelivery.id.desc()).offset((page - 1) * page_size).limit(page_size)).scalars().all()
    return {"items": [delivery_resource(db, row, detail=False) for row in rows], "page": page, "page_size": page_size, "total": total}


def get_delivery(db: Session, delivery_id: int) -> dict:
    return delivery_resource(db, _delivery(db, delivery_id))


def delivery_resource(db: Session, row: HandoverEmailDelivery, detail: bool = True) -> dict:
    snapshot = json.loads(row.snapshot_json)
    recipients = [{"email": item.email, "normalized_email": item.normalized_email, "type": item.recipient_type, "is_envelope_recipient": bool(item.is_envelope_recipient), "result": item.result, "smtp_response_summary": item.smtp_response_summary, "error_code": item.error_code} for item in _delivery_recipient_rows(db, row.id)]
    events = []
    if detail:
        event_rows = db.execute(select(HandoverEmailDeliveryEvent).where(HandoverEmailDeliveryEvent.delivery_id == row.id).order_by(HandoverEmailDeliveryEvent.id)).scalars().all()
        events = [{"id": event.id, "type": event.event_type, "before_status": event.before_status, "after_status": event.after_status, "operator": _operator_resource(event.operator_json), "related_delivery_id": event.related_delivery_id, "reason": event.reason, "external_reference": event.external_reference, "created_at": _iso(event.created_at)} for event in event_rows]
    actions = []
    if row.status == "pending":
        actions = ["resolve_pending"]
    draft = db.get(HandoverEmailDraft, row.draft_id)
    run = db.get(ReviewRun, draft.review_run_id) if draft else None
    result_counts = {name: sum(1 for item in recipients if item["is_envelope_recipient"] and item["result"] == name) for name in ("sent", "failed", "pending")}
    to_count = sum(1 for item in snapshot.get("recipients", []) if item.get("type") == "to")
    cc_count = sum(1 for item in snapshot.get("recipients", []) if item.get("type") == "cc")
    formal_root_id = row.root_delivery_id or (row.id if row.delivery_type == "formal" else None)
    chain_state = outstanding = replacement_id = None
    if row.delivery_type == "formal" and row.root_delivery_id is None:
        chain_state, outstanding, replacement_id = _chain_state(db, row)
    result = {"id": row.id, "draft_id": row.draft_id, "root_delivery_id": row.root_delivery_id, "formal_root_id": formal_root_id, "parent_delivery_id": row.parent_delivery_id, "type": row.delivery_type, "status": row.status, "system_id": run.system_id if run else None, "review_run_id": draft.review_run_id if draft else None, "review_run_no": run.run_no if run else None, "draft_revision": row.draft_revision, "subject": snapshot.get("subject"), "to_count": to_count, "cc_count": cc_count, "sent_count": result_counts["sent"], "failed_count": result_counts["failed"], "pending_count": result_counts["pending"], "chain_state": chain_state, "outstanding_recipient_count": outstanding, "replacement_delivery_id": replacement_id, "recipients": recipients, "operator": _operator_resource(row.operator_json), "requested_at": _iso(row.requested_at), "completed_at": _iso(row.completed_at), "allowed_actions": actions}
    if detail:
        result.update({"html_body": snapshot.get("html_body"), "text_body": snapshot.get("text_body"), "from": snapshot.get("from"), "reply_to": snapshot.get("reply_to"), "attachments": snapshot.get("attachments", []), "inline_images": snapshot.get("inline_images", []), "version_divergence": snapshot.get("version_divergence"), "events": events})
    return result


def _snapshot(db: Session, draft: HandoverEmailDraft, recipients_override: list[str] | None = None, envelope_override: list[str] | None = None, test: bool = False) -> dict:
    run = db.get(ReviewRun, draft.review_run_id)
    if run is None or run.status != "passed":
        raise conflict("REVIEW_NOT_PASSED", "审核状态已不是通过，不能发送。")
    clean_html, _summary = sanitize_html(draft.html_body)
    require_secret_free(draft.subject, clean_html)
    recipient_rows = db.execute(select(HandoverEmailRecipient).where(HandoverEmailRecipient.draft_id == draft.id).order_by(HandoverEmailRecipient.sort_order)).scalars().all()
    if recipients_override is not None:
        recipients = [{"email": email, "normalized_email": normalize_email(email), "type": "to"} for email in recipients_override]
    else:
        recipients = [{"email": row.email, "normalized_email": row.normalized_email, "type": row.recipient_type} for row in recipient_rows]
    envelope = envelope_override or [item["normalized_email"] for item in recipients]
    attachments = []
    attachment_rows = db.execute(select(HandoverEmailAttachment).where(HandoverEmailAttachment.draft_id == draft.id).order_by(HandoverEmailAttachment.id)).scalars().all()
    for row in attachment_rows:
        content = db.get(HandoverContentObject, row.content_object_id)
        verify_content(content)
        attachments.append({"id": row.id, "content_object_id": content.id, "filename": row.display_filename, "mime_type": content.mime_type, "size_bytes": content.size_bytes, "sha256": content.sha256, "scan_status": row.scan_status})
    images = []
    image_rows = db.execute(select(HandoverEmailInlineImage).where(HandoverEmailInlineImage.draft_id == draft.id).order_by(HandoverEmailInlineImage.id)).scalars().all()
    for row in image_rows:
        content = db.get(HandoverContentObject, row.content_object_id)
        verify_content(content)
        images.append({"id": row.id, "content_object_id": content.id, "source_url": row.original_url, "source_host": row.source_host, "mime_type": content.mime_type, "size_bytes": content.size_bytes, "sha256": content.sha256})
    subject = f"[测试] {draft.subject}" if test else draft.subject
    html = f'<div style="padding:10px;border:1px solid #f59e0b;background:#fffbeb">这是确认交维邮件测试发送，不代表正式通知。</div>{clean_html}' if test else clean_html
    return {"schema_version": "v1", "review_run_id": draft.review_run_id, "profile_id": draft.profile_id, "profile_generation_no": draft.profile_generation_no, "template_version": draft.template_version, "template_hash": draft.template_hash, "draft_revision": draft.revision, "subject": subject, "html_body": html, "text_body": html_to_text(html), "from": SMTP_FROM, "reply_to": HANDOVER_REPLY_TO, "recipients": recipients, "envelope_recipients": envelope, "attachments": attachments, "inline_images": images, "test": test}


def _create_pending(db, draft, kind, key, request, snapshot, operator, client_ip, user_agent, confirmation, root_id, parent_id, commit=True):
    now = datetime.utcnow()
    delivery = HandoverEmailDelivery(draft_id=draft.id, root_delivery_id=root_id, parent_delivery_id=parent_id, delivery_type=kind, status="pending", idempotency_key=str(key), request_fingerprint=_fingerprint(request), draft_revision=draft.revision, snapshot_json=_dump(snapshot), operator_json=_dump(operator), client_ip=client_ip, user_agent=user_agent, confirmation_text=confirmation, confirmed_at=now if confirmation else None, requested_at=now)
    db.add(delivery)
    db.flush()
    target_set = set(snapshot["envelope_recipients"])
    for item in snapshot["recipients"]:
        normalized = item["normalized_email"]
        db.add(HandoverEmailDeliveryRecipient(delivery_id=delivery.id, email=item["email"], normalized_email=normalized, recipient_type=item["type"], is_envelope_recipient=1 if normalized in target_set else 0, result="pending" if normalized in target_set else "sent", smtp_response_summary=None))
    if commit:
        db.commit()
        db.refresh(delivery)
    logger.info("handover_delivery_snapshot_committed delivery_id=%s draft_id=%s revision=%s type=%s idempotency=%s", delivery.id, draft.id, draft.revision, kind, hashlib.sha256(str(key).encode()).hexdigest()[:12])
    return delivery


def _smtp_and_complete(db: Session, delivery_id: int) -> None:
    delivery = db.get(HandoverEmailDelivery, delivery_id)
    snapshot = json.loads(delivery.snapshot_json)
    targets = snapshot["envelope_recipients"]
    try:
        message = _build_message(db, delivery.id, snapshot)
        with _smtp_client() as smtp:
            if SMTP_USERNAME:
                smtp.login(SMTP_USERNAME, SMTP_PASSWORD)
            refused = smtp.sendmail(_single_address(SMTP_FROM), targets, message.as_bytes()) or {}
        refused_normalized = {normalize_email(str(key)): value for key, value in refused.items()}
        for row in _delivery_recipient_rows(db, delivery.id):
            if not row.is_envelope_recipient:
                continue
            if row.normalized_email in refused_normalized:
                row.result = "failed"
                row.error_code = "SMTP_RECIPIENT_REJECTED"
                row.smtp_response_summary = _smtp_summary(refused_normalized[row.normalized_email])
            else:
                row.result = "sent"
                row.smtp_response_summary = "SMTP accepted"
    except smtplib.SMTPRecipientsRefused as exc:
        refused_normalized = {normalize_email(str(key)): value for key, value in exc.recipients.items()}
        for row in _delivery_recipient_rows(db, delivery.id):
            if not row.is_envelope_recipient:
                continue
            row.result = "failed"
            row.error_code = "SMTP_RECIPIENT_REJECTED"
            row.smtp_response_summary = _smtp_summary(refused_normalized.get(row.normalized_email))
    except Exception as exc:
        db.rollback()
        logger.warning("handover_delivery_outcome_unknown delivery_id=%s error_type=%s", delivery_id, type(exc).__name__)
        return
    results = [row.result for row in _delivery_recipient_rows(db, delivery.id) if row.is_envelope_recipient]
    delivery.status = "sent" if results and all(item == "sent" for item in results) else ("failed" if results and all(item == "failed" for item in results) else "partial")
    delivery.completed_at = datetime.utcnow()
    db.commit()
    logger.info("handover_delivery_completed delivery_id=%s draft_id=%s status=%s type=%s", delivery.id, delivery.draft_id, delivery.status, delivery.delivery_type)
    _lock_if_root_complete(db, delivery)


def _build_message(db: Session, delivery_id: int, snapshot: dict) -> EmailMessage:
    message = EmailMessage()
    message["From"] = snapshot["from"]
    to_values = [item["email"] for item in snapshot["recipients"] if item["type"] == "to"]
    cc_values = [item["email"] for item in snapshot["recipients"] if item["type"] == "cc"]
    if to_values:
        message["To"] = ", ".join(to_values)
    if cc_values:
        message["Cc"] = ", ".join(cc_values)
    message["Reply-To"] = snapshot["reply_to"]
    message["Subject"] = snapshot["subject"]
    message.set_content(snapshot["text_body"])
    html = snapshot["html_body"]
    cid_map = {}
    for image in snapshot.get("inline_images", []):
        cid = make_msgid(domain="handover.local")[1:-1]
        cid_map[image["id"]] = cid
        html = html.replace(f'/api/handover-email-drafts/{delivery_id}/inline-images/{image["id"]}', f"cid:{cid}")
        html = _rewrite_image_id(html, image["id"], cid)
    message.add_alternative(html, subtype="html")
    html_part = message.get_payload()[-1]
    for image in snapshot.get("inline_images", []):
        content = db.get(HandoverContentObject, image["content_object_id"])
        data = verify_content(content).read_bytes()
        maintype, subtype = content.mime_type.split("/", 1)
        html_part.add_related(data, maintype=maintype, subtype=subtype, cid=f'<{cid_map[image["id"]]}>')
    for attachment in snapshot.get("attachments", []):
        content = db.get(HandoverContentObject, attachment["content_object_id"])
        data = verify_content(content).read_bytes()
        maintype, subtype = content.mime_type.split("/", 1) if "/" in content.mime_type else ("application", "octet-stream")
        message.add_attachment(data, maintype=maintype, subtype=subtype, filename=attachment["filename"])
    return message


def _rewrite_image_id(html: str, image_id: int, cid: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    suffix = f"/inline-images/{image_id}"
    for tag in soup.find_all("img"):
        if str(tag.get("src") or "").endswith(suffix):
            tag["src"] = f"cid:{cid}"
    return str(soup)


def _lock_if_root_complete(db: Session, delivery: HandoverEmailDelivery) -> None:
    if delivery.delivery_type == "test":
        return
    root = _root_delivery(db, delivery)
    if _outstanding_targets(db, root) or _chain_has_pending(db, root):
        return
    draft = db.get(HandoverEmailDraft, root.draft_id)
    if draft and draft.status in {"active", "sent"}:
        draft.status = "sent"
        if draft.sent_at is None:
            draft.sent_at = datetime.utcnow()
        db.commit()


def _successful_targets(db, root):
    ids = _chain_ids(db, root)
    return set(db.execute(select(HandoverEmailDeliveryRecipient.normalized_email).where(HandoverEmailDeliveryRecipient.delivery_id.in_(ids), HandoverEmailDeliveryRecipient.is_envelope_recipient == 1, HandoverEmailDeliveryRecipient.result == "sent")).scalars().all())


def _outstanding_targets(db, root):
    root_targets = {row.normalized_email for row in _delivery_recipient_rows(db, root.id) if row.is_envelope_recipient}
    return root_targets - _successful_targets(db, root)


def _chain_has_pending(db, root):
    return db.execute(select(func.count(HandoverEmailDelivery.id)).where(HandoverEmailDelivery.id.in_(_chain_ids(db, root)), HandoverEmailDelivery.status == "pending")).scalar_one() > 0


def _chain_ids(db, root):
    return [root.id, *db.execute(select(HandoverEmailDelivery.id).where(HandoverEmailDelivery.root_delivery_id == root.id)).scalars().all()]


def _root_delivery(db, delivery):
    return db.get(HandoverEmailDelivery, delivery.root_delivery_id) if delivery.root_delivery_id else delivery


def _active_draft(db, draft_id, expected_revision):
    draft = db.get(HandoverEmailDraft, draft_id)
    if draft is None:
        raise not_found("DRAFT_NOT_FOUND", "邮件草稿不存在。")
    if not draft.is_current or draft.status not in {"active", "sent"}:
        raise conflict("DRAFT_LOCKED", "草稿已锁定，不能发送。")
    if not isinstance(expected_revision, int) or draft.revision != expected_revision:
        raise conflict("DRAFT_REVISION_CONFLICT", "草稿已被其他页面更新，请重新加载。", {"expected_revision": expected_revision, "current_revision": draft.revision})
    return draft


def _ensure_no_pending(db, draft_id):
    if db.execute(select(func.count(HandoverEmailDelivery.id)).where(HandoverEmailDelivery.draft_id == draft_id, HandoverEmailDelivery.status == "pending")).scalar_one():
        raise conflict("PENDING_RECONCILIATION_REQUIRED", "存在结果未知的发送批次，必须先完成人工对账。")


def _idempotent(db, key, normalized_request):
    try:
        parsed = str(uuid.UUID(str(key)))
    except (ValueError, TypeError):
        raise bad_request("INVALID_IDEMPOTENCY_KEY", "idempotency_key 必须是 UUID。")
    existing = db.execute(select(HandoverEmailDelivery).where(HandoverEmailDelivery.idempotency_key == parsed)).scalar_one_or_none()
    if existing and existing.request_fingerprint != _fingerprint(normalized_request):
        raise conflict("IDEMPOTENCY_KEY_REUSED", "该幂等键已用于不同请求。")
    return existing


def _require_confirmation(payload, text):
    if payload.get("confirmed") is not True or payload.get("confirmation_text") != text:
        raise bad_request("CONFIRMATION_REQUIRED", "确认勾选或固定确认文本不正确。")


def _normalize_test_recipients(values):
    if not isinstance(values, list) or not values:
        raise bad_request("TEST_RECIPIENTS_REQUIRED", "测试发送至少需要一个临时测试地址。")
    result = []
    seen = set()
    for value in values:
        normalized = normalize_email(str(value or "").strip())
        if normalized not in seen:
            seen.add(normalized)
            result.append(str(value).strip())
    return result


def _require_delivery_config():
    ready, missing = delivery_config_status()
    if not ready:
        raise unavailable("HANDOVER_DELIVERY_UNAVAILABLE", "确认交维发送已关闭或配置不完整。")


def _delivery(db, delivery_id):
    row = db.get(HandoverEmailDelivery, delivery_id)
    if row is None:
        raise not_found("DELIVERY_NOT_FOUND", "发送批次不存在。")
    return row


def _delivery_recipient_rows(db, delivery_id):
    return db.execute(select(HandoverEmailDeliveryRecipient).where(HandoverEmailDeliveryRecipient.delivery_id == delivery_id).order_by(HandoverEmailDeliveryRecipient.id)).scalars().all()


def _latest_formal(db: Session, draft_id: int) -> HandoverEmailDelivery | None:
    return db.execute(select(HandoverEmailDelivery).where(HandoverEmailDelivery.draft_id == draft_id, HandoverEmailDelivery.delivery_type == "formal", HandoverEmailDelivery.root_delivery_id.is_(None)).order_by(HandoverEmailDelivery.requested_at.desc(), HandoverEmailDelivery.id.desc())).scalars().first()


def _chain_state(db: Session, root: HandoverEmailDelivery) -> tuple[str, int, int | None]:
    outstanding = len(_outstanding_targets(db, root))
    if _chain_has_pending(db, root):
        return "pending", outstanding, None
    if not outstanding:
        return "complete", 0, None
    closed = db.execute(select(HandoverEmailDeliveryEvent).where(HandoverEmailDeliveryEvent.delivery_id == root.id, HandoverEmailDeliveryEvent.event_type == "closed_by_full_resend").order_by(HandoverEmailDeliveryEvent.id.desc())).scalars().first()
    if closed:
        return "closed_by_full_resend", outstanding, closed.related_delivery_id
    return "incomplete", outstanding, None


def _open_incomplete_formal_roots(db: Session, draft_id: int, excluding_id: int | None = None) -> list[HandoverEmailDelivery]:
    rows = db.execute(select(HandoverEmailDelivery).where(HandoverEmailDelivery.draft_id == draft_id, HandoverEmailDelivery.delivery_type == "formal", HandoverEmailDelivery.root_delivery_id.is_(None)).order_by(HandoverEmailDelivery.id)).scalars().all()
    return [row for row in rows if row.id != excluding_id and _chain_state(db, row)[0] == "incomplete"]


def _operator_resource(raw: str | None) -> dict | None:
    try:
        value = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return None
    return value if isinstance(value, dict) and value else None


def _begin_write(db: Session) -> None:
    if db.get_bind().dialect.name == "postgresql":
        begin_write(db)
        return
    if db.bind is None or db.bind.dialect.name != "sqlite":
        return
    try:
        connection = db.connection()
        raw = connection.connection.driver_connection
        if not raw.in_transaction:
            connection.exec_driver_sql("BEGIN IMMEDIATE")
    except OperationalError as exc:
        db.rollback()
        raise conflict("HANDOVER_WRITE_CONFLICT", "交维邮件正在被其他请求更新，请刷新后重试。") from exc


def _smtp_client():
    if SMTP_USE_SSL:
        return smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, timeout=SMTP_TIMEOUT)
    smtp = smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=SMTP_TIMEOUT)
    smtp.ehlo(); smtp.starttls(); smtp.ehlo()
    return smtp


def _single_address(value):
    addresses = [address for _name, address in getaddresses([str(value or "")]) if address]
    if len(addresses) != 1:
        return ""
    try:
        normalize_email(addresses[0])
    except Exception:
        return ""
    return addresses[0]


def _fingerprint(value):
    return hashlib.sha256(_dump(value).encode()).hexdigest()


def _dump(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _smtp_summary(value):
    if isinstance(value, tuple) and value:
        code = value[0]
        return f"SMTP {code} recipient rejected"
    return "SMTP recipient rejected"


def _iso(value):
    return value.isoformat() + ("Z" if value and value.tzinfo is None else "") if value else None
