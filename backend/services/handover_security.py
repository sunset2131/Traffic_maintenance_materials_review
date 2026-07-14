"""Secret exclusion and HTML sanitization for handover email content."""
from __future__ import annotations

import re
from html import escape
from urllib.parse import urlparse

from bs4 import BeautifulSoup, Comment

from config import HANDOVER_MAX_HTML_BYTES
from .handover_errors import HandoverError, bad_request


SECRET_RULE_VERSION = "handover-secret-v1"
REDACTION = "[敏感凭据已移除]"
SECRET_PATTERNS = (
    ("private_key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----", re.I)),
    ("password_assignment", re.compile(r"(?i)\b(?:password|passwd|pwd|密码)\s*[:=]\s*[^\s,;]{4,}")),
    ("token_assignment", re.compile(r"(?i)\b(?:access[_-]?token|refresh[_-]?token|id[_-]?token|token|cookie|secret|client[_-]?secret|api[_-]?key|ak|sk)\s*[:=]\s*[^\s,;]{6,}")),
    ("bearer_token", re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{8,}")),
    ("credential_url", re.compile(r"(?i)\b(?:https?|ftp|sftp)://[^\s/@:]+:[^\s/@]+@")),
)

ALLOWED_TAGS = {
    "p", "br", "div", "span", "strong", "b", "em", "i", "u", "s", "h1", "h2", "h3",
    "ul", "ol", "li", "blockquote", "a", "table", "thead", "tbody", "tfoot", "tr", "th", "td",
    "img", "hr", "sup", "sub",
}
DROP_WITH_CONTENT = {"script", "iframe", "object", "embed", "form", "style", "meta", "link", "base"}
GLOBAL_ATTRS = {"style", "title"}
TAG_ATTRS = {
    "a": {"href", "target", "rel"},
    "img": {"src", "alt", "width", "height"},
    "td": {"colspan", "rowspan"},
    "th": {"colspan", "rowspan"},
    "table": {"cellpadding", "cellspacing"},
}
ALLOWED_STYLES = {
    "color", "background-color", "font-size", "font-family", "font-weight", "font-style", "text-decoration",
    "text-align", "vertical-align", "line-height", "white-space", "width", "height", "max-width", "border",
    "border-top", "border-right", "border-bottom", "border-left", "border-collapse", "padding", "padding-top",
    "padding-right", "padding-bottom", "padding-left", "margin", "margin-top", "margin-right", "margin-bottom",
    "margin-left", "word-break",
}


def scan_secret(value: str | None) -> list[dict]:
    text = str(value or "")
    findings = []
    for rule, pattern in SECRET_PATTERNS:
        for match in pattern.finditer(text):
            findings.append({"rule": rule, "location_type": _location(text, match.start())})
    return findings


def scrub_secret(value: str | None) -> tuple[str, list[dict]]:
    result = str(value or "")
    findings = scan_secret(result)
    for _rule, pattern in SECRET_PATTERNS:
        result = pattern.sub(REDACTION, result)
    return result, findings


def require_secret_free(subject: str, html_body: str) -> None:
    findings = scan_secret(subject) + scan_secret(html_body)
    if findings:
        raise bad_request(
            "ACCOUNT_SECRET_DETECTED",
            "主题或正文疑似包含密码、Token、密钥、Cookie 或带凭据连接信息，已阻断保存。",
            {"findings": findings[:20], "rule_version": SECRET_RULE_VERSION},
        )


def sanitize_html(html: str) -> tuple[str, list[dict]]:
    raw = str(html or "")
    if len(raw.encode("utf-8")) > HANDOVER_MAX_HTML_BYTES:
        raise HandoverError(413, "HTML_TOO_LARGE", "邮件 HTML 超过配置上限。")
    soup = BeautifulSoup(raw, "html.parser")
    removed = []
    for comment in soup.find_all(string=lambda item: isinstance(item, Comment)):
        comment.extract()
        removed.append({"type": "comment"})
    for tag in list(soup.find_all(True)):
        name = tag.name.lower()
        if name in DROP_WITH_CONTENT:
            removed.append({"type": "tag", "name": name})
            tag.decompose()
            continue
        if name not in ALLOWED_TAGS:
            removed.append({"type": "tag", "name": name})
            tag.unwrap()
            continue
        allowed = GLOBAL_ATTRS | TAG_ATTRS.get(name, set())
        for attr in list(tag.attrs):
            lower = attr.lower()
            if lower.startswith("on") or lower not in allowed:
                del tag.attrs[attr]
                removed.append({"type": "attribute", "name": lower})
        if tag.get("style"):
            clean_style, style_removed = _sanitize_style(str(tag["style"]), name)
            if clean_style:
                tag["style"] = clean_style
            else:
                del tag.attrs["style"]
            removed.extend(style_removed)
        if name == "a" and tag.get("href") and not _safe_link(str(tag["href"])):
            del tag.attrs["href"]
            removed.append({"type": "url", "name": "href"})
        if name == "img" and tag.get("src") and not _safe_image_source(str(tag["src"])):
            raise bad_request("INVALID_IMAGE_SOURCE", "图片只允许 HTTPS 导入地址或已冻结的草稿资源。")
        if name == "a" and tag.get("target") == "_blank":
            tag["rel"] = "noopener noreferrer"
    result = "".join(str(node) for node in (soup.body.contents if soup.body else soup.contents)).strip()
    if len(result.encode("utf-8")) > HANDOVER_MAX_HTML_BYTES:
        raise HandoverError(413, "HTML_TOO_LARGE", "净化后的邮件 HTML 超过配置上限。")
    return result, _dedupe_summary(removed)


def html_to_text(html: str) -> str:
    soup = BeautifulSoup(str(html or ""), "html.parser")
    return "\n".join(line.strip() for line in soup.get_text("\n").splitlines() if line.strip())


def _sanitize_style(value: str, tag_name: str) -> tuple[str, list[dict]]:
    clean = []
    removed = []
    for declaration in value.split(";"):
        if ":" not in declaration:
            continue
        prop, raw_value = declaration.split(":", 1)
        prop = prop.strip().lower()
        raw_value = raw_value.strip()
        lowered = raw_value.lower().replace(" ", "")
        invalid = (
            prop not in ALLOWED_STYLES
            or "expression(" in lowered
            or "@import" in lowered
            or "javascript:" in lowered
            or "url(" in lowered
        )
        if invalid:
            removed.append({"type": "style", "name": prop or "unknown"})
        else:
            clean.append(f"{prop}: {raw_value}")
    return "; ".join(clean), removed


def _safe_link(value: str) -> bool:
    parsed = urlparse(value.strip())
    return (not parsed.scheme and not value.strip().lower().startswith("javascript:")) or parsed.scheme.lower() in {"http", "https", "mailto", "tel"}


def _safe_image_source(value: str) -> bool:
    value = value.strip()
    if value.startswith("/api/handover-email-drafts/"):
        return True
    parsed = urlparse(value)
    return parsed.scheme.lower() == "https" and bool(parsed.hostname)


def _location(text: str, offset: int) -> str:
    return f"line:{text.count(chr(10), 0, offset) + 1}"


def _dedupe_summary(items: list[dict]) -> list[dict]:
    counts = {}
    for item in items:
        key = (item.get("type"), item.get("name"))
        counts[key] = counts.get(key, 0) + 1
    return [{"type": key[0], "name": key[1], "count": count} for key, count in counts.items()]
