"""Privacy redaction for values extracted from uploaded review materials."""
from __future__ import annotations

import copy
import re
from urllib.parse import urlsplit, urlunsplit


_EMAIL_RE = re.compile(r"(?<![\w.+-])([\w.+-]+)@([\w.-]+\.[A-Za-z]{2,})(?![\w.-])")
_URL_RE = re.compile(r"\bhttps?://[^\s<>\"']+", re.IGNORECASE)
_IPV4_RE = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")
_MOBILE_RE = re.compile(r"(?<!\d)(?:\+?86[ -]?)?1[3-9]\d{9}(?!\d)")
_LANDLINE_RE = re.compile(r"(?<!\d)0\d{2,3}[ -]?\d{7,8}(?!\d)")
_LABELED_PERSON_RE = re.compile(r"(负责人|联系人|姓名|人员|用户|账号)\s*[:：]\s*([\u4e00-\u9fff]{2,4})")
_LABELED_HOST_RE = re.compile(r"(主机名|主机|服务器|节点)\s*[:：]\s*([A-Za-z0-9][A-Za-z0-9._-]{1,62})")

_PERSON_KEYS = {
    "username", "user_name", "account", "account_name", "account_username",
    "person", "person_name", "contact", "contact_name", "owner", "owner_name",
    "\u8d1f\u8d23\u4eba", "\u8054\u7cfb\u4eba", "\u59d3\u540d", "\u4eba\u5458", "\u7528\u6237", "\u7528\u6237id", "\u8d26\u53f7", "\u8d26\u6237", "\u8d26\u53f7\u540d", "\u5e10\u53f7", "\u5e10\u53f7\u540d",
}
_EMAIL_KEYS = {"email", "e_mail", "\u90ae\u7bb1", "\u90ae\u7bb1\u5730\u5740"}
_PHONE_KEYS = {"phone", "telephone", "tel", "mobile", "mobile_phone", "\u7535\u8bdd", "\u624b\u673a", "\u8054\u7cfb\u7535\u8bdd", "\u8054\u7cfb\u65b9\u5f0f"}
_IP_KEYS = {"ip", "ip_address", "ip_addr", "ipv4", "ipv6", "\u5730\u5740", "ip\u5730\u5740"}
_HOST_KEYS = {"host", "hostname", "host_name", "host_label", "server", "server_name", "node", "\u4e3b\u673a", "\u4e3b\u673a\u540d", "\u670d\u52a1\u5668", "\u8282\u70b9"}
_URL_KEYS = {"url", "uri", "endpoint", "address_url", "\u8bbf\u95ee\u5730\u5740", "\u63a5\u53e3\u5730\u5740", "\u94fe\u63a5"}
_PERSON_VALUE_KEYS = {"value", "name", "text", "content", "result", "raw", "display_value"}


def redact_material_report(
    report: dict | None,
    *,
    redact_sensitive_values: bool = True,
) -> dict:
    """Return a copied material-derived report, optionally redacted.

    System names, check-item names, scores and contact records are not treated as
    sensitive here. Legacy entity information is omitted without changing the
    stored report. The caller decides whether sensitive material values are masked.
    """
    if not isinstance(report, dict):
        return {}
    review_report = {key: value for key, value in report.items() if key != "extracted_information"}
    return redact_material_payload(
        review_report,
        redact_sensitive_values=redact_sensitive_values,
    )


def redact_material_payload(value, *, redact_sensitive_values: bool = True):
    """Copy a material-derived value and optionally redact sensitive strings."""
    if not redact_sensitive_values:
        return copy.deepcopy(value)
    return _redact_value(copy.deepcopy(value), key=None, context=None)


def redact_material_text(value: str) -> str:
    """Redact sensitive tokens embedded in evidence, reasons and source text."""
    value = _URL_RE.sub(_mask_url_match, value)
    value = _EMAIL_RE.sub(lambda match: f"{_mask_local(match.group(1))}@{match.group(2)}", value)
    value = _IPV4_RE.sub(lambda match: mask_ip(match.group(0)), value)
    value = _MOBILE_RE.sub(mask_phone, value)
    value = _LANDLINE_RE.sub(mask_phone, value)
    value = _LABELED_PERSON_RE.sub(lambda match: f"{match.group(1)}：{mask_person(match.group(2))}", value)
    return _LABELED_HOST_RE.sub(lambda match: f"{match.group(1)}：{mask_hostname(match.group(2))}", value)


def mask_email(value: str) -> str:
    return _EMAIL_RE.sub(lambda match: f"{_mask_local(match.group(1))}@{match.group(2)}", value)


def mask_phone(value: str | re.Match) -> str:
    if isinstance(value, re.Match):
        value = value.group(0)
    digits = re.sub(r"\D", "", value)
    if len(digits) >= 7:
        masked_digits = digits[:3] + "*" * max(0, len(digits) - 7) + digits[-4:]
        iterator = iter(masked_digits)
        return re.sub(r"\d", lambda _match: next(iterator), value)
    return value


def mask_ip(value: str) -> str:
    if "." in value:
        parts = value.split(".")
        if len(parts) == 4:
            return f"{parts[0]}.*.*.{parts[3]}"
    if ":" in value:
        parts = value.split(":")
        if len(parts) > 2:
            return f"{parts[0]}:*:*:{parts[-1]}"
    return value


def mask_hostname(value: str) -> str:
    value = value.strip()
    if len(value) <= 1:
        return "*" if value else value
    if len(value) == 2:
        return value[0] + "*"
    return value[0] + "*" * (len(value) - 2) + value[-1]


def mask_person(value: str) -> str:
    value = value.strip()
    if not value:
        return value
    parts = value.split()
    if len(parts) > 1:
        return " ".join(mask_person(part) for part in parts)
    if len(value) <= 2:
        return value[0] + "*"
    return value[0] + "*" * (len(value) - 2) + value[-1]


def _redact_value(value, *, key: str | None, context: str | None):
    normalized = (key or "").strip().lower()
    inherited_context = normalized if normalized in (_PERSON_KEYS | _EMAIL_KEYS | _PHONE_KEYS | _IP_KEYS | _HOST_KEYS | _URL_KEYS) else context
    if isinstance(value, dict):
        return {
            name: _redact_value(item, key=str(name), context=inherited_context)
            for name, item in value.items()
        }
    if isinstance(value, list):
        return [_redact_value(item, key=key, context=inherited_context) for item in value]
    if not isinstance(value, str):
        return value

    if normalized in _EMAIL_KEYS:
        return mask_email(value)
    if normalized in _PHONE_KEYS:
        return _mask_phone_value(value)
    if normalized in _IP_KEYS:
        return _IPV4_RE.sub(lambda match: mask_ip(match.group(0)), value)
    if normalized in _HOST_KEYS:
        return mask_hostname(value)
    if normalized in _URL_KEYS:
        return _URL_RE.sub(_mask_url_match, value)
    if normalized in _PERSON_KEYS:
        return mask_person(value)
    if inherited_context in _PERSON_KEYS and normalized in _PERSON_VALUE_KEYS:
        return _mask_person_value(value)
    return redact_material_text(value)


def _mask_phone_value(value: str) -> str:
    value = _MOBILE_RE.sub(mask_phone, value)
    return _LANDLINE_RE.sub(mask_phone, value)


def _mask_person_value(value: str) -> str:
    value = redact_material_text(value)
    if re.fullmatch(r"[\u4e00-\u9fff]{2,4}", value.strip()):
        return mask_person(value)
    return re.sub(
        r"[\u4e00-\u9fff]{2,4}",
        lambda match: mask_person(match.group(0)),
        value,
    )


def _mask_url_match(match: re.Match) -> str:
    raw = match.group(0)
    trailing = ""
    while raw and raw[-1] in ".,;:)]}\"'":
        trailing = raw[-1] + trailing
        raw = raw[:-1]
    try:
        parsed = urlsplit(raw)
        if not parsed.hostname:
            return match.group(0)
        host = mask_hostname(parsed.hostname)
        netloc = host
        if parsed.port:
            netloc += f":{parsed.port}"
        if parsed.username:
            netloc = f"{mask_person(parsed.username)}@{netloc}"
        path = _mask_url_component(parsed.path)
        query = _mask_url_component(parsed.query)
        fragment = _mask_url_component(parsed.fragment)
        return urlunsplit((parsed.scheme, netloc, path, query, fragment)) + trailing
    except ValueError:
        return match.group(0)


def _mask_local(value: str) -> str:
    if len(value) <= 1:
        return "*"
    if len(value) == 2:
        return value[0] + "*"
    return value[0] + "*" * (len(value) - 2) + value[-1]


def _mask_url_component(value: str) -> str:
    value = _EMAIL_RE.sub(lambda match: f"{_mask_local(match.group(1))}@{match.group(2)}", value)
    value = _IPV4_RE.sub(lambda match: mask_ip(match.group(0)), value)
    value = _MOBILE_RE.sub(mask_phone, value)
    return _LANDLINE_RE.sub(mask_phone, value)
