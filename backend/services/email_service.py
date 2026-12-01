"""
Email sending service.

This module only knows how to send one email through SMTP. Notification
workflow, database records, report rendering, and retry policies belong in
higher-level services.
"""
from __future__ import annotations

import smtplib
import socket
import ssl
from collections.abc import Mapping
from contextlib import contextmanager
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
    setting,
    settings_scope,
)


class EmailConfigError(RuntimeError):
    """Raised when SMTP configuration or payload is incomplete."""


class EmailDeliveryError(RuntimeError):
    """Raised when SMTP delivery fails."""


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
    if not setting("NOTIFICATION_ENABLED", NOTIFICATION_ENABLED):
        return {"status": "skipped", "reason": "notification_disabled"}

    recipients = _normalize_addresses(to_addresses)
    if not recipients:
        raise EmailConfigError("邮件收件人不能为空")

    message = EmailMessage()
    message["To"] = ", ".join(recipients)
    message["Subject"] = str(subject or "").strip() or "交维材料审核通知"
    message.set_content(_html_to_plain_text(html_body))
    message.add_alternative(str(html_body or ""), subtype="html")

    for attachment in attachments or []:
        _attach_file(message, attachment)

    with settings_scope() as snapshot:
        if not setting("NOTIFICATION_ENABLED", NOTIFICATION_ENABLED):
            return {"status": "skipped", "reason": "notification_disabled"}
        values = {
            "SMTP_HOST": setting("SMTP_HOST", SMTP_HOST),
            "SMTP_PORT": setting("SMTP_PORT", SMTP_PORT),
            "SMTP_FROM": setting("SMTP_FROM", SMTP_FROM),
            "SMTP_USERNAME": setting("SMTP_USERNAME", SMTP_USERNAME),
            "SMTP_PASSWORD": setting("SMTP_PASSWORD", SMTP_PASSWORD),
            "SMTP_USE_SSL": setting("SMTP_USE_SSL", SMTP_USE_SSL),
            "SMTP_TIMEOUT": setting("SMTP_TIMEOUT", SMTP_TIMEOUT),
        }
        if not values["SMTP_FROM"]:
            raise EmailConfigError("SMTP_FROM 未配置")
        message["From"] = values["SMTP_FROM"]
        try:
            with smtp_session(values, validate=bool(snapshot.keys() & {"SMTP_HOST", "SMTP_PORT"})) as smtp:
                smtp.send_message(message)
        except EmailConfigError:
            raise
        except Exception:
            raise EmailDeliveryError("SMTP 邮件发送失败") from None

    return {"status": "sent", "to": recipients}


@contextmanager
def smtp_session(values: Mapping, *, validate: bool = True, timeout_limit: int | None = None):
    host = values.get("SMTP_HOST")
    if not host:
        raise EmailConfigError("SMTP_HOST 未配置")
    use_ssl = values.get("SMTP_USE_SSL", True)
    port = values.get("SMTP_PORT", 465)
    timeout = values.get("SMTP_TIMEOUT", 30)
    if timeout_limit is not None:
        timeout = min(timeout, timeout_limit)
    address = host
    if validate:
        from services.runtime_settings.boundary import validate_target

        endpoint = validate_target("SMTP_HOST", host, port=port)
        host, address, port = endpoint.host, endpoint.ip, endpoint.port

    tls_context = ssl.create_default_context()
    kwargs = {"timeout": timeout, "local_hostname": socket.gethostname()}
    smtp = smtplib.SMTP_SSL(context=tls_context, **kwargs) if use_ssl else smtplib.SMTP(**kwargs)
    try:
        smtp._host = host
        code, response = smtp.connect(address, port)
        if code != 220:
            raise smtplib.SMTPConnectError(code, response)
        if not use_ssl:
            smtp.starttls(context=tls_context)
        smtp.ehlo_or_helo_if_needed()
        username = values.get("SMTP_USERNAME")
        if username:
            smtp.login(username, values.get("SMTP_PASSWORD", ""))
        yield smtp
    finally:
        try:
            if smtp.sock is not None:
                smtp.quit()
        except (OSError, smtplib.SMTPException):
            pass
        finally:
            smtp.close()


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
