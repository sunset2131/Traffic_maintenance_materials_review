"""
Email sending service.

This module only knows how to send one email through SMTP. Notification
workflow, database records, report rendering, and retry policies belong in
higher-level services.
"""
from __future__ import annotations

import smtplib
from email.message import EmailMessage
from email.utils import getaddresses
from typing import Any

from config import (
    NOTIFICATION_ENABLED,
    SMTP_FROM,
    SMTP_HOST,
    SMTP_PASSWORD,
    SMTP_PORT,
    SMTP_TIMEOUT,
    SMTP_USERNAME,
    SMTP_USE_SSL,
)


class EmailConfigError(RuntimeError):
    """Raised when SMTP configuration or payload is incomplete."""


def send_email(
    to_addresses,
    subject: str,
    html_body: str,
    attachments: list[dict] | None = None,
) -> dict:
    """
    Send an HTML email with optional binary attachments.

    attachments item format:
    {
        "filename": "review-run-1-report.pdf",
        "content_bytes": b"...",
        "mime_type": "application/pdf",
    }
    """
    if not NOTIFICATION_ENABLED:
        return {"status": "skipped", "reason": "notification_disabled"}

    recipients = _normalize_addresses(to_addresses)
    if not recipients:
        raise EmailConfigError("邮件收件人不能为空")
    if not SMTP_HOST:
        raise EmailConfigError("SMTP_HOST 未配置")
    if not SMTP_FROM:
        raise EmailConfigError("SMTP_FROM 未配置")

    message = EmailMessage()
    message["From"] = SMTP_FROM
    message["To"] = ", ".join(recipients)
    message["Subject"] = str(subject or "").strip() or "交维材料审核通知"
    message.set_content(_html_to_plain_text(html_body))
    message.add_alternative(str(html_body or ""), subtype="html")

    for attachment in attachments or []:
        _attach_file(message, attachment)

    with _smtp_client() as smtp:
        if SMTP_USERNAME:
            smtp.login(SMTP_USERNAME, SMTP_PASSWORD)
        smtp.send_message(message)

    return {"status": "sent", "to": recipients}


def _smtp_client():
    if SMTP_USE_SSL:
        return smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, timeout=SMTP_TIMEOUT)

    smtp = smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=SMTP_TIMEOUT)
    smtp.ehlo()
    smtp.starttls()
    smtp.ehlo()
    return smtp


def _normalize_addresses(value) -> list[str]:
    if value is None:
        return []
    raw_values = value if isinstance(value, (list, tuple, set)) else [value]
    addresses = []
    seen = set()
    for name, address in getaddresses([str(item or "") for item in raw_values]):
        clean_address = address.strip()
        if not clean_address:
            continue
        key = clean_address.lower()
        if key in seen:
            continue
        seen.add(key)
        addresses.append(clean_address)
    return addresses


def _attach_file(message: EmailMessage, attachment: dict) -> None:
    if not isinstance(attachment, dict):
        raise EmailConfigError("邮件附件格式不正确")

    filename = str(attachment.get("filename") or "").strip()
    content = attachment.get("content_bytes")
    mime_type = str(attachment.get("mime_type") or "application/octet-stream").strip()
    if not filename:
        raise EmailConfigError("邮件附件 filename 不能为空")
    if content is None:
        raise EmailConfigError(f"邮件附件 {filename} content_bytes 不能为空")
    if isinstance(content, bytearray):
        content = bytes(content)
    if not isinstance(content, bytes):
        raise EmailConfigError(f"邮件附件 {filename} content_bytes 必须是 bytes")

    maintype, subtype = _split_mime_type(mime_type)
    message.add_attachment(
        content,
        maintype=maintype,
        subtype=subtype,
        filename=filename,
    )


def _split_mime_type(value: str) -> tuple[str, str]:
    if "/" not in value:
        return "application", "octet-stream"
    maintype, subtype = value.split("/", 1)
    maintype = maintype.strip() or "application"
    subtype = subtype.strip() or "octet-stream"
    return maintype, subtype


def _html_to_plain_text(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return "请查看支持 HTML 的邮件客户端，或打开附件中的审核报告。"
    return "请查看 HTML 邮件正文，或打开附件中的审核报告。"
