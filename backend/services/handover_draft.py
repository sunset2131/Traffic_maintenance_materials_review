"""Draft, recipients, import preview, attachments, and inline image orchestration."""
from __future__ import annotations

import hashlib
import io
import json
import re
import secrets
import uuid
from datetime import datetime, timedelta
from email.utils import parseaddr

from bs4 import BeautifulSoup
from openpyxl import Workbook, load_workbook
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from config import (
    HANDOVER_MAX_TOTAL_CONTENT_BYTES,
    HANDOVER_RECIPIENT_IMPORT_MAX_BYTES,
    HANDOVER_RECIPIENT_PREVIEW_TTL_SECONDS,
    HANDOVER_REPLY_TO,
    SMTP_FROM,
)
from db.handover_models import (
    HandoverContentObject,
    HandoverEmailAttachment,
    HandoverEmailDelivery,
    HandoverEmailDeliveryRecipient,
    HandoverEmailDraft,
    HandoverEmailInlineImage,
    HandoverEmailRecipient,
    HandoverRecipientImportPreview,
    SystemInformationProfile,
)
from db.models import ReviewRun
from .handover_errors import HandoverError, bad_request, conflict, not_found
from .handover_profile import profile_resource
from .handover_security import html_to_text, require_secret_free, sanitize_html
from .handover_storage import download_remote_image, scan_attachment, store_content, validate_upload, verify_content
from .handover_template import render_template, template_hash
from .handover_config import delivery_config_status


EMAIL_RE = re.compile(r"^[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+$")


def create_or_get_draft(db: Session, run_id: int, creation_mode: str, template_version: str) -> tuple[dict, bool]:
    run = db.get(ReviewRun, run_id)
    if run is None:
        raise not_found("REVIEW_RUN_NOT_FOUND", "审核记录不存在。")
    if run.status != "passed":
        raise conflict("REVIEW_NOT_PASSED", "只有审核通过的轮次可以创建确认交维邮件。")
    existing = _active_draft(db, run_id)
    if existing:
        return draft_resource(db, existing), False
    if creation_mode not in {"ai", "template_only"}:
        raise bad_request("INVALID_CREATION_MODE", "creation_mode 只支持 ai 或 template_only。")
    profile = None
    if creation_mode == "ai":
        profile = db.execute(
            select(SystemInformationProfile)
            .where(SystemInformationProfile.review_run_id == run_id, SystemInformationProfile.status.in_(["ready", "partial"]))
            .order_by(SystemInformationProfile.generation_no.desc())
        ).scalars().first()
        if profile is None:
            raise conflict("PROFILE_NOT_READY", "AI 信息档案尚未生成完成，可选择跳过 AI 创建人工草稿。")
    profile_json = json.loads(profile.profile_json) if profile else None
    subject, raw_html = render_template(template_version, profile_json, run.system_name)
    html, _removed = sanitize_html(raw_html)
    draft = HandoverEmailDraft(
        review_run_id=run_id,
        profile_id=profile.id if profile else None,
        profile_generation_no=profile.generation_no if profile else None,
        template_version=template_version,
        template_hash=template_hash(template_version),
        status="active",
        revision=1,
        subject=subject,
        html_body=html,
        text_body=html_to_text(html),
        creation_mode=creation_mode,
    )
    db.add(draft)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = _active_draft(db, run_id)
        if existing:
            return draft_resource(db, existing), False
        raise
    db.refresh(draft)
    return draft_resource(db, draft), True


def get_draft(db: Session, draft_id: int) -> dict:
    return draft_resource(db, _draft(db, draft_id))


def save_draft(db: Session, draft_id: int, expected_revision: int, subject: str, html_body: str) -> dict:
    draft = _editable_draft(db, draft_id, expected_revision)
    clean_subject = str(subject or "").strip()
    if not clean_subject or not str(html_body or "").strip():
        raise bad_request("EMPTY_EMAIL_CONTENT", "邮件主题和正文不能为空。")
    require_secret_free(clean_subject, html_body)
    clean_html, summary = sanitize_html(html_body)
    clean_html = _freeze_remote_images(db, draft, clean_html)
    require_secret_free(clean_subject, clean_html)
    draft.subject = clean_subject
    draft.html_body = clean_html
    draft.text_body = html_to_text(clean_html)
    draft.revision += 1
    db.commit()
    db.refresh(draft)
    result = draft_resource(db, draft)
    result["sanitization_summary"] = summary
    return result


def replace_recipients(db: Session, draft_id: int, expected_revision: int, raw_recipients: list) -> dict:
    draft = _editable_draft(db, draft_id, expected_revision)
    _ensure_recipients_mutable(db, draft.id)
    recipients, warnings = normalize_recipients(raw_recipients)
    _replace_recipient_rows(db, draft, recipients)
    db.commit()
    db.refresh(draft)
    result = draft_resource(db, draft)
    result["recipient_warnings"] = warnings
    return result


def build_import_template() -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "收件人"
    sheet.append(["邮箱", "类型"])
    sheet.append(["user@example.com", "收件人"])
    sheet.append(["manager@example.com", "抄送"])
    output = io.BytesIO()
    workbook.save(output)
    return output.getvalue()


def preview_recipient_import(db: Session, draft_id: int, expected_revision: int, content: bytes) -> dict:
    draft = _editable_draft(db, draft_id, expected_revision)
    _ensure_recipients_mutable(db, draft.id)
    if not content:
        raise bad_request("EMPTY_XLSX", "导入文件为空。")
    if len(content) > HANDOVER_RECIPIENT_IMPORT_MAX_BYTES:
        raise HandoverError(413, "XLSX_TOO_LARGE", "XLSX 超过导入大小上限。")
    try:
        workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception:
        raise bad_request("INVALID_XLSX", "无法解析 XLSX 文件。")
    if len(workbook.worksheets) != 1:
        raise bad_request("INVALID_XLSX_SHEETS", "收件人 XLSX 必须且只能包含一个工作表。")
    sheet = workbook.active
    rows = list(sheet.iter_rows(values_only=True))
    errors = []
    warnings = []
    if not rows or [str(value or "").strip() for value in rows[0][:2]] != ["邮箱", "类型"]:
        errors.append({"row": 1, "values": list(rows[0][:2]) if rows else [], "reason": "表头必须为“邮箱、类型”"})
    raw = []
    for row_no, row in enumerate(rows[1:], start=2):
        values = list(row[:2]) + [None, None]
        email, kind = str(values[0] or "").strip(), str(values[1] or "").strip()
        if not email and not kind:
            continue
        normalized_kind = {"收件人": "to", "抄送": "cc", "to": "to", "cc": "cc"}.get(kind.lower() if kind.lower() in {"to", "cc"} else kind)
        try:
            normalized_email = normalize_email(email)
        except HandoverError as exc:
            errors.append({"row": row_no, "values": [email, kind], "reason": exc.message})
            continue
        if not normalized_kind:
            errors.append({"row": row_no, "values": [email, kind], "reason": "类型只接受收件人、抄送、To 或 Cc"})
            continue
        raw.append({"email": email, "type": normalized_kind, "normalized_email": normalized_email, "row": row_no})
    recipients, normalization_warnings = normalize_recipients(raw)
    warnings.extend(normalization_warnings)
    old = _recipient_list(db, draft.id)
    diff = _recipient_diff(old, recipients)
    token = secrets.token_urlsafe(32)
    preview = HandoverRecipientImportPreview(
        token_hash=hashlib.sha256(token.encode()).hexdigest(),
        draft_id=draft.id,
        expected_revision=expected_revision,
        xlsx_sha256=hashlib.sha256(content).hexdigest(),
        recipients_json=_dump(recipients),
        diff_json=_dump(diff),
        errors_json=_dump(errors),
        expires_at=datetime.utcnow() + timedelta(seconds=HANDOVER_RECIPIENT_PREVIEW_TTL_SECONDS),
    )
    db.add(preview)
    db.commit()
    return {"preview_token": token, "can_apply": not errors, "recipients": recipients, "diff": diff, "errors": errors, "warnings": warnings, "expires_at": _iso(preview.expires_at)}


def apply_recipient_import(db: Session, draft_id: int, expected_revision: int, token: str) -> dict:
    draft = _editable_draft(db, draft_id, expected_revision)
    token_hash = hashlib.sha256(str(token or "").encode()).hexdigest()
    preview = db.execute(select(HandoverRecipientImportPreview).where(HandoverRecipientImportPreview.token_hash == token_hash)).scalar_one_or_none()
    if preview is None or preview.draft_id != draft.id:
        raise conflict("IMPORT_PREVIEW_INVALID", "收件人导入预览令牌无效。")
    if preview.applied_at or preview.expires_at <= datetime.utcnow() or preview.expected_revision != expected_revision:
        raise conflict("IMPORT_PREVIEW_STALE", "收件人导入预览已过期、已应用或草稿版本已变化。")
    if json.loads(preview.errors_json or "[]"):
        raise bad_request("IMPORT_HAS_ERRORS", "导入预览包含错误，不能应用。")
    _ensure_recipients_mutable(db, draft.id)
    _replace_recipient_rows(db, draft, json.loads(preview.recipients_json))
    preview.applied_at = datetime.utcnow()
    db.commit()
    db.refresh(draft)
    return draft_resource(db, draft)


def add_attachment(db: Session, draft_id: int, expected_revision: int, filename: str, content: bytes, source_type: str = "upload", mime_type: str | None = None) -> dict:
    draft = _editable_draft(db, draft_id, expected_revision)
    safe_name, detected_mime = validate_upload(filename, content)
    scan_status, rule_version = scan_attachment(safe_name, content)
    if db.execute(select(HandoverEmailAttachment).where(HandoverEmailAttachment.draft_id == draft.id, HandoverEmailAttachment.filename_key == safe_name.casefold())).scalar_one_or_none():
        raise conflict("ATTACHMENT_NAME_CONFLICT", "草稿中已存在同名附件。")
    content_object = store_content(db, content, mime_type or detected_mime)
    _ensure_total_size(db, draft.id, content_object.size_bytes)
    db.add(HandoverEmailAttachment(draft_id=draft.id, content_object_id=content_object.id, display_filename=safe_name, filename_key=safe_name.casefold(), source_type=source_type, scan_status=scan_status, scan_rule_version=rule_version))
    draft.revision += 1
    db.commit()
    db.refresh(draft)
    return draft_resource(db, draft)


def remove_attachment(db: Session, draft_id: int, attachment_id: int, expected_revision: int) -> dict:
    draft = _editable_draft(db, draft_id, expected_revision)
    row = db.get(HandoverEmailAttachment, attachment_id)
    if row is None or row.draft_id != draft.id:
        raise not_found("ATTACHMENT_NOT_FOUND", "附件不存在。")
    db.delete(row)
    draft.revision += 1
    db.commit()
    db.refresh(draft)
    return draft_resource(db, draft)


def import_inline_image(db: Session, draft_id: int, expected_revision: int, url: str) -> dict:
    draft = _editable_draft(db, draft_id, expected_revision)
    content, mime, host = download_remote_image(url)
    content_object = store_content(db, content, mime)
    _ensure_total_size(db, draft.id, content_object.size_bytes)
    row = HandoverEmailInlineImage(draft_id=draft.id, content_object_id=content_object.id, original_url=url, source_host=host, resource_id=str(uuid.uuid4()))
    db.add(row)
    draft.revision += 1
    db.commit()
    db.refresh(row)
    db.refresh(draft)
    result = draft_resource(db, draft)
    result["imported_image_url"] = _image_url(draft.id, row.id)
    return result


def regenerate_draft(db: Session, draft_id: int, expected_revision: int, confirmed: bool, template_version: str, profile_id: int | None = None) -> dict:
    old = _editable_draft(db, draft_id, expected_revision)
    _require_confirmed(confirmed)
    _ensure_no_pending(db, old.id)
    profile = db.get(SystemInformationProfile, profile_id) if profile_id else None
    if profile_id and (profile is None or profile.review_run_id != old.review_run_id or profile.status not in {"ready", "partial"}):
        raise bad_request("INVALID_PROFILE_VERSION", "指定的信息档案版本不可用于该审核轮次。")
    run = db.get(ReviewRun, old.review_run_id)
    subject, raw_html = render_template(template_version, json.loads(profile.profile_json) if profile else None, run.system_name)
    html, _summary = sanitize_html(raw_html)
    old.status = "superseded"
    new = HandoverEmailDraft(review_run_id=old.review_run_id, profile_id=profile.id if profile else None, profile_generation_no=profile.generation_no if profile else None, template_version=template_version, template_hash=template_hash(template_version), status="active", revision=1, subject=subject, html_body=html, text_body=html_to_text(html), creation_mode="regenerate", source_draft_id=old.id)
    db.add(new)
    db.commit()
    db.refresh(new)
    return draft_resource(db, new)


def copy_draft(db: Session, draft_id: int, expected_revision: int, confirmed: bool, confirm_supersede_active: bool) -> dict:
    source = _draft(db, draft_id)
    if source.status == "active" and source.revision != expected_revision:
        _revision_conflict(source, expected_revision)
    _require_confirmed(confirmed)
    _ensure_no_pending(db, source.id)
    active = _active_draft(db, source.review_run_id)
    if active and active.id != source.id and not confirm_supersede_active:
        raise conflict("ACTIVE_DRAFT_EXISTS", "该审核轮次已有活动草稿，需要确认替代。")
    if active:
        _ensure_no_pending(db, active.id)
        active.status = "superseded"
    new = HandoverEmailDraft(review_run_id=source.review_run_id, profile_id=source.profile_id, profile_generation_no=source.profile_generation_no, template_version=source.template_version, template_hash=source.template_hash, status="active", revision=1, subject=source.subject, html_body=source.html_body, text_body=source.text_body, creation_mode="copy", source_draft_id=source.id)
    db.add(new)
    db.flush()
    for item in _recipient_rows(db, source.id):
        db.add(HandoverEmailRecipient(draft_id=new.id, email=item.email, normalized_email=item.normalized_email, recipient_type=item.recipient_type, sort_order=item.sort_order))
    for item in _attachment_rows(db, source.id):
        db.add(HandoverEmailAttachment(draft_id=new.id, content_object_id=item.content_object_id, display_filename=item.display_filename, filename_key=item.filename_key, source_type=item.source_type, scan_status=item.scan_status, scan_rule_version=item.scan_rule_version))
    image_rows = db.execute(select(HandoverEmailInlineImage).where(HandoverEmailInlineImage.draft_id == source.id).order_by(HandoverEmailInlineImage.id)).scalars().all()
    rewritten_html = new.html_body
    for item in image_rows:
        copied = HandoverEmailInlineImage(draft_id=new.id, content_object_id=item.content_object_id, original_url=item.original_url, source_host=item.source_host, width=item.width, height=item.height, resource_id=str(uuid.uuid4()))
        db.add(copied)
        db.flush()
        rewritten_html = rewritten_html.replace(_image_url(source.id, item.id), _image_url(new.id, copied.id))
    new.html_body = rewritten_html
    new.text_body = html_to_text(rewritten_html)
    db.commit()
    db.refresh(new)
    return draft_resource(db, new)


def abandon_draft(db: Session, draft_id: int, expected_revision: int, confirmed: bool) -> dict:
    draft = _editable_draft(db, draft_id, expected_revision)
    _require_confirmed(confirmed)
    _ensure_no_pending(db, draft.id)
    draft.status = "abandoned"
    db.commit()
    db.refresh(draft)
    return draft_resource(db, draft)


def draft_resource(db: Session, draft: HandoverEmailDraft) -> dict:
    recipients = _recipient_list(db, draft.id)
    attachments = []
    for row in _attachment_rows(db, draft.id):
        content = db.get(HandoverContentObject, row.content_object_id)
        attachments.append({"id": row.id, "filename": row.display_filename, "source_type": row.source_type, "scan_status": row.scan_status, "size_bytes": content.size_bytes, "sha256": content.sha256, "mime_type": content.mime_type})
    images = []
    image_rows = db.execute(select(HandoverEmailInlineImage).where(HandoverEmailInlineImage.draft_id == draft.id).order_by(HandoverEmailInlineImage.id)).scalars().all()
    for row in image_rows:
        content = db.get(HandoverContentObject, row.content_object_id)
        images.append({"id": row.id, "url": _image_url(draft.id, row.id), "source_url": row.original_url, "source_host": row.source_host, "size_bytes": content.size_bytes, "sha256": content.sha256, "mime_type": content.mime_type})
    latest_test = db.execute(select(HandoverEmailDelivery).where(HandoverEmailDelivery.draft_id == draft.id, HandoverEmailDelivery.delivery_type == "test").order_by(HandoverEmailDelivery.requested_at.desc())).scalars().first()
    formal = db.execute(select(HandoverEmailDelivery).where(HandoverEmailDelivery.draft_id == draft.id, HandoverEmailDelivery.delivery_type != "test").order_by(HandoverEmailDelivery.requested_at.desc())).scalars().first()
    profile = db.get(SystemInformationProfile, draft.profile_id) if draft.profile_id else None
    pending = _has_pending(db, draft.id)
    actions = []
    if draft.status == "active":
        actions.append("edit")
        delivery_ready, _missing = delivery_config_status()
        if delivery_ready:
            actions.append("test_send")
        if not pending:
            actions.extend(["abandon", "copy", "regenerate"])
            if delivery_ready:
                actions.append("formal_send")
    elif not pending:
        actions.append("copy")
    return {
        "id": draft.id, "review_run_id": draft.review_run_id, "status": draft.status, "revision": draft.revision,
        "template": {"version": draft.template_version, "hash": draft.template_hash},
        "profile": ({"id": profile.id, "generation_no": profile.generation_no, "status": profile.status} if profile else None),
        "subject": draft.subject, "html_body": draft.html_body, "text_body": draft.text_body,
        "creation_mode": draft.creation_mode, "source_draft_id": draft.source_draft_id,
        "recipients": recipients, "attachments": attachments, "inline_images": images,
        "content_total_bytes": sum(item["size_bytes"] for item in attachments + images),
        "latest_test": ({"status": latest_test.status, "draft_revision": latest_test.draft_revision} if latest_test else {"status": "never_tested", "draft_revision": None}),
        "delivery_summary": ({"id": formal.id, "status": formal.status, "type": formal.delivery_type} if formal else None),
        "allowed_actions": actions, "created_at": _iso(draft.created_at), "updated_at": _iso(draft.updated_at), "sent_at": _iso(draft.sent_at),
        "sender": {"from": SMTP_FROM, "reply_to": HANDOVER_REPLY_TO},
    }


def normalize_recipients(raw_recipients: list) -> tuple[list[dict], list[dict]]:
    if not isinstance(raw_recipients, list):
        raise bad_request("INVALID_RECIPIENTS", "recipients 必须是数组。")
    by_email = {}
    order = []
    warnings = []
    for item in raw_recipients:
        if not isinstance(item, dict):
            raise bad_request("INVALID_RECIPIENT", "收件人条目格式不正确。")
        email = str(item.get("email") or "").strip()
        normalized = item.get("normalized_email") or normalize_email(email)
        kind = str(item.get("type") or item.get("recipient_type") or "").lower()
        if kind not in {"to", "cc"}:
            raise bad_request("INVALID_RECIPIENT_TYPE", "收件人类型只支持 to 或 cc。", {"email": email})
        if normalized not in by_email:
            order.append(normalized)
            by_email[normalized] = {"email": email, "normalized_email": normalized, "type": kind}
        elif by_email[normalized]["type"] == "cc" and kind == "to":
            by_email[normalized] = {"email": email, "normalized_email": normalized, "type": "to"}
            warnings.append({"code": "TO_CC_COLLISION", "email": email, "message": "同一邮箱同时出现 To 和 Cc，已保留 To。"})
    return [by_email[key] for key in order], warnings


def normalize_email(value: str) -> str:
    _name, address = parseaddr(str(value or "").strip())
    if address != str(value or "").strip() or not EMAIL_RE.match(address):
        raise bad_request("INVALID_EMAIL", "邮箱格式不正确。", {"email": str(value or "")[:320]})
    local, domain = address.rsplit("@", 1)
    try:
        ascii_domain = domain.encode("idna").decode("ascii").lower()
    except UnicodeError:
        raise bad_request("INVALID_EMAIL", "邮箱域名格式不正确。")
    return f"{local.lower()}@{ascii_domain}"


def _freeze_remote_images(db: Session, draft: HandoverEmailDraft, html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup.find_all("img"):
        src = str(tag.get("src") or "")
        if src.startswith("/api/handover-email-drafts/"):
            match = re.fullmatch(r"/api/handover-email-drafts/(\d+)/inline-images/(\d+)", src)
            image = db.get(HandoverEmailInlineImage, int(match.group(2))) if match else None
            if not match or int(match.group(1)) != draft.id or image is None or image.draft_id != draft.id:
                raise bad_request("INVALID_CONTROLLED_IMAGE", "正文包含不属于当前草稿的受控图片引用。")
            continue
        if not src.startswith("https://"):
            continue
        content, mime, host = download_remote_image(src)
        content_object = store_content(db, content, mime)
        _ensure_total_size(db, draft.id, content_object.size_bytes)
        row = HandoverEmailInlineImage(draft_id=draft.id, content_object_id=content_object.id, original_url=src, source_host=host, resource_id=str(uuid.uuid4()))
        db.add(row)
        db.flush()
        tag["src"] = _image_url(draft.id, row.id)
    return str(soup)


def _ensure_total_size(db: Session, draft_id: int, added: int = 0) -> None:
    attachment_ids = db.execute(select(HandoverEmailAttachment.content_object_id).where(HandoverEmailAttachment.draft_id == draft_id)).scalars().all()
    image_ids = db.execute(select(HandoverEmailInlineImage.content_object_id).where(HandoverEmailInlineImage.draft_id == draft_id)).scalars().all()
    total = sum(db.get(HandoverContentObject, item).size_bytes for item in [*attachment_ids, *image_ids]) + added
    if total > HANDOVER_MAX_TOTAL_CONTENT_BYTES:
        raise HandoverError(413, "TOTAL_CONTENT_TOO_LARGE", "普通附件与内嵌图片合计超过配置上限。")


def _recipient_diff(old: list[dict], new: list[dict]) -> dict:
    old_map = {item["normalized_email"]: item for item in old}
    new_map = {item["normalized_email"]: item for item in new}
    return {
        "added": [new_map[key] for key in new_map.keys() - old_map.keys()],
        "removed": [old_map[key] for key in old_map.keys() - new_map.keys()],
        "type_changed": [{"email": new_map[key]["email"], "from": old_map[key]["type"], "to": new_map[key]["type"]} for key in old_map.keys() & new_map.keys() if old_map[key]["type"] != new_map[key]["type"]],
    }


def _replace_recipient_rows(db: Session, draft: HandoverEmailDraft, recipients: list[dict]) -> None:
    db.execute(delete(HandoverEmailRecipient).where(HandoverEmailRecipient.draft_id == draft.id))
    for index, item in enumerate(recipients):
        db.add(HandoverEmailRecipient(draft_id=draft.id, email=item["email"], normalized_email=item["normalized_email"], recipient_type=item["type"], sort_order=index))
    draft.revision += 1


def _editable_draft(db: Session, draft_id: int, expected_revision: int) -> HandoverEmailDraft:
    draft = _draft(db, draft_id)
    if draft.status != "active":
        raise conflict("DRAFT_LOCKED", "该草稿已锁定，不能修改。", {"draft_id": draft.id, "status": draft.status})
    if draft.revision != expected_revision:
        _revision_conflict(draft, expected_revision)
    return draft


def _revision_conflict(draft, expected):
    raise conflict("DRAFT_REVISION_CONFLICT", "草稿已被其他页面更新，请重新加载。", {"draft_id": draft.id, "expected_revision": expected, "current_revision": draft.revision})


def _draft(db, draft_id):
    row = db.get(HandoverEmailDraft, draft_id)
    if row is None:
        raise not_found("DRAFT_NOT_FOUND", "邮件草稿不存在。")
    return row


def _active_draft(db, run_id):
    return db.execute(select(HandoverEmailDraft).where(HandoverEmailDraft.review_run_id == run_id, HandoverEmailDraft.status == "active")).scalar_one_or_none()


def _recipient_rows(db, draft_id):
    return db.execute(select(HandoverEmailRecipient).where(HandoverEmailRecipient.draft_id == draft_id).order_by(HandoverEmailRecipient.sort_order, HandoverEmailRecipient.id)).scalars().all()


def _recipient_list(db, draft_id):
    return [{"id": row.id, "email": row.email, "normalized_email": row.normalized_email, "type": row.recipient_type} for row in _recipient_rows(db, draft_id)]


def _attachment_rows(db, draft_id):
    return db.execute(select(HandoverEmailAttachment).where(HandoverEmailAttachment.draft_id == draft_id).order_by(HandoverEmailAttachment.id)).scalars().all()


def _has_pending(db, draft_id):
    return db.execute(select(func.count(HandoverEmailDelivery.id)).where(HandoverEmailDelivery.draft_id == draft_id, HandoverEmailDelivery.status == "pending")).scalar_one() > 0


def _ensure_no_pending(db, draft_id):
    if _has_pending(db, draft_id):
        raise conflict("PENDING_RECONCILIATION_REQUIRED", "存在结果未知的发送批次，必须先完成人工对账。")


def _ensure_recipients_mutable(db, draft_id):
    formal = db.execute(select(func.count(HandoverEmailDelivery.id)).where(HandoverEmailDelivery.draft_id == draft_id, HandoverEmailDelivery.delivery_type == "formal")).scalar_one()
    if formal:
        raise conflict("ROOT_RECIPIENTS_FROZEN", "首次正式发送已冻结根目标集合；变更收件人需要复制为新草稿。")


def _require_confirmed(value):
    if value is not True:
        raise bad_request("CONFIRMATION_REQUIRED", "该操作需要显式确认。")


def _image_url(draft_id, image_id):
    return f"/api/handover-email-drafts/{draft_id}/inline-images/{image_id}"


def _dump(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _iso(value):
    return value.isoformat() + ("Z" if value and value.tzinfo is None else "") if value else None
