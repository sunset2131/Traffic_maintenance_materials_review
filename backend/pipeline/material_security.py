"""Secret scrubbing shared by classification previews and entity evidence."""
import re
from urllib.parse import parse_qsl, unquote_plus, urlencode, urlsplit, urlunsplit

from services.handover_security import scrub_secret

SECRET_PATTERNS = (
    re.compile(r"(?is)-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----.*?(?:-----END (?:RSA |EC |OPENSSH )?PRIVATE KEY-----|$)"),
    re.compile(r"(?i)(?:密码|口令|令牌|访问密钥|私钥|password|passwd|pwd|token|secret|cookie|api[_-]?key|access[_-]?key)\s*[:：=]\s*[^\s,;；，。]+"),
    re.compile(r"(?i)\bidentified\s+by\s+(?:password\s*)?['\"]?[^\s,;)'\"]{4,}['\"]?"),
    re.compile(r"(?i)\b(?:password|passwd|pwd)\s+(?:is|为|是)\s*['\"]?[^\s,;)'\"]{4,}['\"]?"),
    re.compile(r"密码\s*(?:是|为)\s*[:：]?\s*[^\s,;；，。)'\"]{4,}"),
    re.compile(r"(?is)<(?:password|passwd|pwd|token|secret|sign|apikey|accesskey)\b[^>]*>.*?</(?:password|passwd|pwd|token|secret|sign|apikey|accesskey)\s*>"),
)
SECRET_FIELD_RE = re.compile(r"password|passwd|pwd|token|secret|cookie|private|access.?key|api.?key|authorization|密码|口令|令牌|密钥|私钥", re.I)


def scrub_material_text(value: str | None) -> tuple[str, list[dict]]:
    result = str(value or "")
    findings = []
    for pattern in SECRET_PATTERNS:
        if pattern.search(result):
            findings.append({"rule": "material_secret"})
            result = pattern.sub("[敏感凭据已移除]", result)
    result, common_findings = scrub_secret(result)
    return result, [*findings, *common_findings]


def scrub_classification_text(value: str | None) -> str:
    def safe_url(match):
        raw = match.group(0)
        try:
            parsed = urlsplit(raw)
            if parsed.username or parsed.password:
                return "[敏感链接已移除]"
            query = [(key, entry) for key, entry in parse_qsl(parsed.query, keep_blank_values=True) if not SECRET_FIELD_RE.search(key) and not scrub_material_text(unquote_plus(entry))[1]]
            return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, urlencode(query), ""))
        except ValueError:
            return "[无效链接已移除]"

    result = re.sub(r"https?://[^\s<>\"'`]+", safe_url, str(value or ""), flags=re.I)
    return scrub_material_text(result)[0]
