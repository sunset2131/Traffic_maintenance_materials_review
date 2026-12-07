"""Isolated connectivity checks for the AI and SMTP settings groups."""
from __future__ import annotations

import json
import logging
import os
import smtplib
import threading
import time
from collections.abc import Mapping
from contextlib import contextmanager
from email.errors import HeaderParseError
from email.headerregistry import Address
from email.message import EmailMessage

import httpx

from pipeline.ai_client import opencode_go_headers
from services.email_service import EmailConfigError, smtp_session
from services.runtime_settings import boundary
from services.runtime_settings.catalog import SettingsError


_PROBE_TIMEOUT = 10
_MIN_INTERVAL = 5
_MAX_AI_RESPONSE_BYTES = 64 * 1024
_AI_FIELDS = {
    "review_ai": ("AI_", ("AI_TIMEOUT", "AI_TOTAL_TIMEOUT")),
    "asset_qa": ("ASSET_QA_AI_", ("ASSET_QA_AI_REQUEST_TIMEOUT_SECONDS", "ASSET_QA_ANSWER_TIMEOUT_SECONDS")),
}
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
    elif group in _AI_FIELDS:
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
        return _probe_ai(group, values)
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


@contextmanager
def _suppress_probe_http_logs():
    thread_id = threading.get_ident()

    def keep_other_threads(_record):
        return threading.get_ident() != thread_id

    loggers = [logging.getLogger(name) for name in ("httpx", "httpcore.connection", "httpcore.http11", "httpcore.http2")]
    for logger in loggers:
        logger.addFilter(keep_other_threads)
    try:
        yield
    finally:
        for logger in loggers:
            logger.removeFilter(keep_other_threads)


def _probe_ai(group: str, values: Mapping) -> dict:
    prefix, timeout_fields = _AI_FIELDS[group]
    endpoint_field = prefix + "BASE_URL"
    base_url = values.get(endpoint_field)
    model = values.get(prefix + "MODEL")
    key = values.get(prefix + "API_KEY")
    if not (base_url and model and key):
        return _result("not_configured", "请先填写 AI 服务地址、模型与凭证。")

    endpoint = boundary.validate_target(endpoint_field, base_url)
    body = {
        "model": model,
        "messages": [{"role": "user", "content": "Reply with OK."}],
        "temperature": 0,
        "max_tokens": 256,
    }
    if thinking_type := values.get(prefix + "THINKING_TYPE"):
        body["thinking"] = {"type": thinking_type}
    if reasoning_effort := values.get(prefix + "REASONING_EFFORT"):
        body["reasoning_effort"] = reasoning_effort
    timeout = min(_PROBE_TIMEOUT, *(values.get(field, _PROBE_TIMEOUT) for field in timeout_fields))
    deadline = time.monotonic() + timeout
    with _suppress_probe_http_logs(), boundary.ai_http_client(endpoint) as client:
        with client.stream(
            "POST",
            base_url.rstrip("/") + "/chat/completions",
            headers={"Authorization": f"Bearer {key}", "Accept-Encoding": "identity", **opencode_go_headers(base_url)},
            json=body,
            timeout=timeout,
            follow_redirects=False,
        ) as response:
            if response.status_code in {401, 403}:
                return _result("auth_failed", "AI 服务拒绝认证，请检查凭证。")
            if response.status_code == 402:
                return _result("unavailable", "AI 服务要求付费，请检查服务地址与订阅是否匹配，以及账户余额。")
            if response.status_code in {400, 404, 422}:
                return _result("model_unavailable", "AI 服务拒绝了当前模型或调用参数。")
            if response.status_code == 429:
                return _result("rate_limited", "AI 服务对当前请求限流，请稍后再试。")
            if not response.is_success:
                return _result("unavailable", "AI 服务未能完成测试请求。")
            content = bytearray()
            for chunk in response.iter_raw(chunk_size=8192):
                if time.monotonic() >= deadline:
                    raise TimeoutError
                content.extend(chunk)
                if len(content) > _MAX_AI_RESPONSE_BYTES:
                    return _result("unavailable", "AI 服务返回的测试响应超出限制。")

    payload = json.loads(content)
    choices = payload.get("choices") if isinstance(payload, dict) else None
    if not (isinstance(choices, list) and choices and isinstance(choices[0], dict)
            and isinstance(choices[0].get("message"), dict)):
        return _result("unavailable", "AI 服务未返回有效的模型响应。")
    return _result("ok", "AI 模型调用成功。")
