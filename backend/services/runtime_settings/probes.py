"""Isolated connectivity checks for the AI and SMTP settings groups."""
from __future__ import annotations

from datetime import datetime, timezone
import os
import smtplib
import threading
import time
from collections.abc import Mapping
from email.errors import HeaderParseError
from email.headerregistry import Address
from email.message import EmailMessage

import httpx

from services import aios_client
from services.email_service import EmailConfigError, smtp_session
from services.runtime_settings.catalog import SettingsError


_PROBE_TIMEOUT = 10
_MIN_INTERVAL = 5
_last_ai = {"status":"untested", "message":"尚未试调", "checked_at":None}
_SMTP_GROUPS = {"mail", "notifications"}
_lock = threading.Lock()
_last_started: dict[str, float] = {}
_in_flight: set[str] = set()


def probe(group: str, values: Mapping, recipient: str | None = None) -> dict:
    if group in _SMTP_GROUPS:
        channel = "mail"
        if recipient is not None:
            recipient = _allowed_recipient(recipient)
            if recipient is None:
                return _result("invalid_recipient", "测试收件地址不在部署允许范围内。")
    elif group == "review_ai":
        channel = group
        if recipient is not None:
            return _result("invalid_recipient", "仅邮件测试支持指定收件地址。")
    else:
        return _result("unsupported", "此设置组不支持此测试。")

    with _lock:
        now = time.monotonic()
        if channel in _in_flight or now - _last_started.get(channel, float("-inf")) < _MIN_INTERVAL:
            return _result("rate_limited", "测试过于频繁，请稍后再试。")
        _in_flight.add(channel)
        _last_started[channel] = now

    try:
        values = dict(values)
        if channel == "mail":
            return _probe_smtp(values, recipient)
        return _probe_ai()
    except SettingsError:
        return _result("invalid_target", "连接目标未通过部署校验。")
    except EmailConfigError:
        return _result("not_configured", "请先填写所需的 SMTP 配置。")
    except smtplib.SMTPAuthenticationError:
        return _result("auth_failed", "SMTP 认证失败，请检查登录凭证。")
    except (httpx.TimeoutException, TimeoutError):
        return _result("timeout", "连接测试超时。")
    except smtplib.SMTPServerDisconnected as exc:
        if isinstance(exc.__context__, TimeoutError):
            return _result("timeout", "连接测试超时。")
        return _result("unavailable", "SMTP 服务中断了连接。")
    except Exception:
        return _result("unavailable", "连接测试失败，请检查服务地址及配置。")
    finally:
        with _lock:
            _in_flight.remove(channel)


def _result(status: str, message: str) -> dict:
    return {"status": status, "message": message}


def _allowed_recipient(value: str) -> str | None:
    candidate = value.strip()
    if not candidate or len(candidate) > 254 or any(char in value for char in "\r\n\0"):
        return None
    try:
        parsed = Address(addr_spec=candidate)
    except (ValueError, HeaderParseError):
        return None
    if not parsed.domain or parsed.addr_spec != candidate:
        return None
    allowlist = {
        address.casefold()
        for address in os.environ.get("SETTINGS_TEST_RECIPIENTS", "").replace(",", " ").split()
    }
    return candidate if candidate.casefold() in allowlist else None


def _probe_smtp(values: Mapping, recipient: str | None) -> dict:
    message = None
    if recipient is not None:
        sender = values.get("SMTP_FROM")
        if not sender:
            raise EmailConfigError("SMTP_FROM 未配置")
        message = EmailMessage()
        message["From"] = sender
        message["To"] = recipient
        message["Subject"] = "运行设置 SMTP 测试"
        message.set_content("这是一封 SMTP 通道测试邮件。")
    with smtp_session(values, timeout_limit=_PROBE_TIMEOUT) as smtp:
        if message is not None:
            smtp.send_message(message, to_addrs=[recipient])
            return _result("ok", "SMTP 服务已接受测试邮件。")
    return _result("ok", "SMTP 连接测试成功。")


def aios_status():
    from config import AIOS_HANDOVER_ENABLED
    with _lock:
        return {"configured": aios_client.configured(), "handover_enabled": AIOS_HANDOVER_ENABLED,
                "last_probe": dict(_last_ai)}


def _probe_ai():
    from pipeline.ai_client import create_chat_completion
    result = _result("failed", "AIOS 试调失败，请核对部署配置和适配服务。")
    try:
        answer = create_chat_completion(messages=[
            {"role": "user", "content": '计算 17+25，只输出 JSON 对象，唯一字段 sum 为整数。'}
        ], purpose="probe", deadline=time.monotonic()+20)
        data = aios_client.strict_json(answer.choices[0].message.content)
        if data == {"sum":42} and type(data["sum"]) is int:
            result = _result("ok", "AIOS 试调成功，已核对计算结果。")
    except aios_client.ModelRequestError as exc:
        if exc.code == "BUDGET_EXHAUSTED":
            result = _result("timeout", "AIOS 试调超时。")
    except (TypeError, ValueError, IndexError, AttributeError):
        pass
    with _lock:
        _last_ai.update(result, checked_at=datetime.now(timezone.utc).isoformat())
    return result
