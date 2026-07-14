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
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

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
from db.models import ReviewRun
from .handover_draft import draft_resource, normalize_email
from .handover_errors import bad_request, conflict, not_found, unavailable
from .handover_security import html_to_text, require_secret_free, sanitize_html
from .handover_storage import verify_content
from .handover_config import delivery_config_status


FORMAL_CONFIRMATION = "我已检查邮件正文、收件人、抄送人和附件，并确认发送该邮件。"
RECONCILE_CONFIRMATION = "我已核对外部邮件记录，并确认本次发送处理结论。"
logger = logging.getLogger(__name__)


def send_test(db: Session, draft_id: int, payload: dict, client_ip: str | None, user_agent: str | None) -> dict:
    _require_delivery_config()
    recipients = _normalize_test_recipients(payload.get("test_recipients"))
    operator = _validate_operator(payload.get("operator"))
    request = {"type": "test", "draft_id": draft_id, "revision": payload.get("expected_revision"), "recipients": recipients, "operator": operator}
    duplicate = _idempotent(db, payload.get("idempotency_key"), request)
    if duplicate:
        return delivery_resource(db, duplicate)
    draft = _active_draft(db, draft_id, payload.get("expected_revision"))
    snapshot = _snapshot(db, draft, recipients_override=recipients, test=True)
    delivery = _create_pending(db, draft, "test", payload["idempotency_key"], request, snapshot, operator, client_ip, user_agent, None, None, None)
    _smtp_and_complete(db, delivery.id)
    return delivery_resource(db, db.get(HandoverEmailDelivery, delivery.id))


def send_formal(db: Session, draft_id: int, payload: dict, client_ip: str | None, user_agent: str | None) -> dict:
    _require_delivery_config()
    operator = _validate_operator(payload.get("operator"))
    _require_confirmation(payload, FORMAL_CONFIRMATION)
    request = {"type": "formal", "draft_id": draft_id, "revision": payload.get("expected_revision"), "operator": operator, "confirmed": True}
    duplicate = _idempotent(db, payload.get("idempotency_key"), request)
    if duplicate:
        return delivery_resource(db, duplicate)
    draft = _active_draft(db, draft_id, payload.get("expected_revision"))
    _ensure_no_pending(db, draft.id)
    existing = db.execute(select(HandoverEmailDelivery).where(HandoverEmailDelivery.draft_id == draft.id, HandoverEmailDelivery.delivery_type == "formal")).scalars().first()
    if existing:
        raise conflict("FORMAL_ROOT_EXISTS", "该草稿已创建正式发送根链路，请使用原样重试或修订补发。", {"delivery_id": existing.id})
    snapshot = _snapshot(db, draft)
    if not any(item["type"] == "to" for item in snapshot["recipients"]):
        raise bad_request("FORMAL_TO_REQUIRED", "正式发送至少需要一个 To 收件人。")
    delivery = _create_pending(db, draft, "formal", payload["idempotency_key"], request, snapshot, operator, client_ip, user_agent, FORMAL_CONFIRMATION, None, None)
    _smtp_and_complete(db, delivery.id)
    return delivery_resource(db, db.get(HandoverEmailDelivery, delivery.id))


def retry_unchanged(db: Session, delivery_id: int, payload: dict, client_ip: str | None, user_agent: str | None) -> dict:
    _require_delivery_config()
    parent = _delivery(db, delivery_id)
    operator = _validate_operator(payload.get("operator"))
    _require_confirmation(payload, FORMAL_CONFIRMATION)
    request = {"type": "retry_unchanged", "delivery_id": delivery_id, "operator": operator, "confirmed": True}
    duplicate = _idempotent(db, payload.get("idempotency_key"), request)
    if duplicate:
        return delivery_resource(db, duplicate)
    if parent.delivery_type == "test" or parent.status not in {"partial", "failed"}:
        raise conflict("DELIVERY_NOT_RETRYABLE", "只有正式发送链路中的失败或部分失败批次可以原样重试。")
    root = _root_delivery(db, parent)
    draft = db.get(HandoverEmailDraft, parent.draft_id)
    _ensure_no_pending(db, draft.id)
    parent_failed = {row.normalized_email for row in _delivery_recipient_rows(db, parent.id) if row.is_envelope_recipient and row.result == "failed"}
    targets = sorted(parent_failed & _outstanding_targets(db, root))
    if not targets:
        raise conflict("NO_RETRY_TARGETS", "该批次没有仍需投递的失败地址。")
    snapshot = json.loads(parent.snapshot_json)
    snapshot["envelope_recipients"] = targets
    snapshot["version_divergence"] = {"kind": "retry_unchanged", "parent_delivery_id": parent.id}
    delivery = _create_pending(db, draft, "retry_unchanged", payload["idempotency_key"], request, snapshot, operator, client_ip, user_agent, FORMAL_CONFIRMATION, root.id, parent.id)
    _smtp_and_complete(db, delivery.id)
    return delivery_resource(db, db.get(HandoverEmailDelivery, delivery.id))


def resend_revised(db: Session, delivery_id: int, payload: dict, client_ip: str | None, user_agent: str | None) -> dict:
    _require_delivery_config()
    parent = _delivery(db, delivery_id)
    operator = _validate_operator(payload.get("operator"))
    _require_confirmation(payload, FORMAL_CONFIRMATION)
    request = {"type": "resend_revised", "delivery_id": delivery_id, "revision": payload.get("expected_revision"), "operator": operator, "confirmed": True}
    duplicate = _idempotent(db, payload.get("idempotency_key"), request)
    if duplicate:
        return delivery_resource(db, duplicate)
    root = _root_delivery(db, parent)
    if root.status not in {"partial", "failed"} and not _outstanding_targets(db, root):
        raise conflict("DELIVERY_NOT_RESENDABLE", "该正式链路没有待补发地址。")
    draft = _active_draft(db, parent.draft_id, payload.get("expected_revision"))
    _ensure_no_pending(db, draft.id)
    targets = sorted(_outstanding_targets(db, root))
    if not targets:
        raise conflict("NO_RESEND_TARGETS", "该正式链路没有待补发地址。")
    snapshot = _snapshot(db, draft, envelope_override=targets)
    snapshot["version_divergence"] = {"kind": "resend_revised", "successful_addresses_received_older_revision": sorted(_successful_targets(db, root))}
    delivery = _create_pending(db, draft, "resend_revised", payload["idempotency_key"], request, snapshot, operator, client_ip, user_agent, FORMAL_CONFIRMATION, root.id, parent.id)
    _smtp_and_complete(db, delivery.id)
    return delivery_resource(db, db.get(HandoverEmailDelivery, delivery.id))


def resolve_pending(db: Session, delivery_id: int, payload: dict, client_ip: str | None, user_agent: str | None) -> dict:
    _require_delivery_config()
    delivery = _delivery(db, delivery_id)
    if delivery.status != "pending":
        raise conflict("DELIVERY_NOT_PENDING", "该批次已不处于 Pending，不能重复对账。")
    resolution = payload.get("resolution")
    reason = str(payload.get("reason") or "").strip()
    if resolution not in {"sent", "failed"} or not reason:
        raise bad_request("INVALID_RECONCILIATION", "对账结论只支持 sent/failed，且必须填写原因。")
    operator = _validate_operator(payload.get("operator"))
    _require_confirmation(payload, RECONCILE_CONFIRMATION)
    for row in _delivery_recipient_rows(db, delivery.id):
        if row.is_envelope_recipient and row.result == "pending":
            row.result = resolution
            row.error_code = "MANUAL_RECONCILIATION" if resolution == "failed" else None
            row.smtp_response_summary = "人工对账结论"
    before = delivery.status
    delivery.status = resolution
    delivery.completed_at = datetime.utcnow()
    db.add(HandoverEmailDeliveryEvent(delivery_id=delivery.id, event_type="pending_reconciled", before_status=before, after_status=resolution, operator_json=_dump(operator), client_ip=client_ip, user_agent=user_agent, reason=reason, external_reference=str(payload.get("external_reference") or "").strip() or None))
    db.commit()
    logger.info("handover_pending_reconciled delivery_id=%s before=%s after=%s", delivery.id, before, resolution)
    _lock_if_root_complete(db, delivery)
    return delivery_resource(db, delivery)


def list_deliveries(db: Session, draft_id: int) -> dict:
    if db.get(HandoverEmailDraft, draft_id) is None:
        raise not_found("DRAFT_NOT_FOUND", "邮件草稿不存在。")
    rows = db.execute(select(HandoverEmailDelivery).where(HandoverEmailDelivery.draft_id == draft_id).order_by(HandoverEmailDelivery.requested_at.desc())).scalars().all()
    return {"items": [delivery_resource(db, row, detail=False) for row in rows]}


def get_delivery(db: Session, delivery_id: int) -> dict:
    return delivery_resource(db, _delivery(db, delivery_id))


def delivery_resource(db: Session, row: HandoverEmailDelivery, detail: bool = True) -> dict:
    snapshot = json.loads(row.snapshot_json)
    recipients = [{"email": item.email, "normalized_email": item.normalized_email, "type": item.recipient_type, "is_envelope_recipient": bool(item.is_envelope_recipient), "result": item.result, "smtp_response_summary": item.smtp_response_summary, "error_code": item.error_code} for item in _delivery_recipient_rows(db, row.id)]
    events = []
    if detail:
        event_rows = db.execute(select(HandoverEmailDeliveryEvent).where(HandoverEmailDeliveryEvent.delivery_id == row.id).order_by(HandoverEmailDeliveryEvent.id)).scalars().all()
        events = [{"id": event.id, "type": event.event_type, "before_status": event.before_status, "after_status": event.after_status, "operator": json.loads(event.operator_json), "reason": event.reason, "external_reference": event.external_reference, "created_at": _iso(event.created_at)} for event in event_rows]
    actions = []
    if row.status in {"partial", "failed"} and row.delivery_type != "test":
        actions = ["retry_unchanged", "resend_revised"]
    if row.status == "pending":
        actions = ["resolve_pending"]
    result = {"id": row.id, "draft_id": row.draft_id, "root_delivery_id": row.root_delivery_id, "parent_delivery_id": row.parent_delivery_id, "type": row.delivery_type, "status": row.status, "draft_revision": row.draft_revision, "subject": snapshot.get("subject"), "recipients": recipients, "operator": json.loads(row.operator_json), "requested_at": _iso(row.requested_at), "completed_at": _iso(row.completed_at), "allowed_actions": actions}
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


def _create_pending(db, draft, kind, key, request, snapshot, operator, client_ip, user_agent, confirmation, root_id, parent_id):
    now = datetime.utcnow()
    delivery = HandoverEmailDelivery(draft_id=draft.id, root_delivery_id=root_id, parent_delivery_id=parent_id, delivery_type=kind, status="pending", idempotency_key=str(key), request_fingerprint=_fingerprint(request), draft_revision=draft.revision, snapshot_json=_dump(snapshot), operator_json=_dump(operator), client_ip=client_ip, user_agent=user_agent, confirmation_text=confirmation, confirmed_at=now if confirmation else None, requested_at=now)
    db.add(delivery)
    db.flush()
    target_set = set(snapshot["envelope_recipients"])
    for item in snapshot["recipients"]:
        normalized = item["normalized_email"]
        db.add(HandoverEmailDeliveryRecipient(delivery_id=delivery.id, email=item["email"], normalized_email=normalized, recipient_type=item["type"], is_envelope_recipient=1 if normalized in target_set else 0, result="pending" if normalized in target_set else "sent", smtp_response_summary=None))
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
    except Exception as exc:
        for row in _delivery_recipient_rows(db, delivery.id):
            if row.is_envelope_recipient:
                row.result = "failed"
                row.error_code = "SMTP_SEND_FAILED"
                row.smtp_response_summary = _safe_error(exc)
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
    if draft and draft.status == "active":
        draft.status = "sent"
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
    if draft.status != "active":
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


def _validate_operator(value):
    if not isinstance(value, dict):
        raise bad_request("INVALID_OPERATOR", "必须填写操作人声明。")
    name = str(value.get("name") or "").strip()
    email = str(value.get("email") or "").strip()
    if not name or not email:
        raise bad_request("INVALID_OPERATOR", "操作人姓名和邮箱必填。")
    normalize_email(email)
    return {"name": name, "email": email, "employee_id": str(value.get("employee_id") or "").strip() or None, "department": str(value.get("department") or "").strip() or None}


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


def _safe_error(exc):
    return f"{type(exc).__name__}: SMTP 调用失败"[:500]


def _smtp_summary(value):
    if isinstance(value, tuple) and value:
        code = value[0]
        return f"SMTP {code} recipient rejected"
    return "SMTP recipient rejected"


def _iso(value):
    return value.isoformat() + ("Z" if value and value.tzinfo is None else "") if value else None
