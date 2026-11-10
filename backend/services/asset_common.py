"""Shared bounds, credential scrubbing and domain values for asset queries."""
from __future__ import annotations

import ipaddress
import json
import re
import unicodedata

from fastapi import HTTPException


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def decode(value, default=None):
    try:
        return json.loads(value) if value else default
    except (ValueError, TypeError):
        return default


def fail(code, message, status=422):
    raise HTTPException(status, detail={"code": code, "message": message})


def normalize(value):
    return re.sub(r"\s+", "", str(value or "")).casefold()


def vendor_name(value):
    return normalize(unicodedata.normalize("NFKC", str(value or "")))


def vendor_field(header):
    name = normalize(header)
    return bool(re.search(r"厂商|制造商|生产商|供应商|颁发机构|manufacturer|vendor|supplier|issuer", name, re.I)) and not bool(re.search(r"联系|电话|邮箱|负责人|地址|日期|时间|期限|到期|contact|phone|email", name, re.I))


def ip_keys(value):
    result = set()
    for token in re.split(r"[\s,，;；/、()（）\[\]]+", str(value or "")):
        try:
            result.add(str(ipaddress.ip_address(token)))
        except ValueError:
            pass
    return result


def secret_key(value):
    text = str(value)
    if re.search(r"(?:private.?key|私钥).*(?:file|path|文件|路径)", text, re.I):
        return False
    return bool(re.search(r"密码|口令|密钥|令牌|password|passwd|secret|token|credential|private.?key", text, re.I))


def scrub(value):
    if isinstance(value, dict):
        return {str(key): scrub(item) for key, item in value.items() if not secret_key(key)}
    if isinstance(value, list):
        return [scrub(item) for item in value]
    if not isinstance(value, str):
        return value
    value = value.replace("\x00", "")
    value = re.sub(r"-----BEGIN [^-]*PRIVATE KEY-----.*?-----END [^-]*PRIVATE KEY-----", "[凭据已移除]", value, flags=re.S)
    value = re.sub(r"(?im)^.*(?:密码|口令|密钥|password|passwd|api[_ -]?key|access[_ -]?token|authorization|bearer|secret)\s*[:：=\t ].*$", "[凭据行已移除]", value)
    value = re.sub(r"(?im)^.*(?:--(?:password|token|secret|api-key)\b|\s-a\s+\S+|\s-p\S+).*$", "[含凭据参数的命令已移除]", value)
    value = re.sub(r"(?i)\b(?:sk|ghp|gho)_[a-z0-9_-]{16,}|\bsk-[a-z0-9_-]{16,}|\beyJ[a-z0-9_-]+\.[a-z0-9_-]+\.[a-z0-9_-]+", "[凭据已移除]", value)
    value = re.sub(r"(://)[^\s/@]+:[^\s/@]+@", r"\1[凭据已移除]@", value)
    value = re.sub(r"(?i)([?&](?:token|key|password|secret|access_token)=)[^&\s]+", r"\1[已移除]", value)
    return value


def field(data, *names):
    for name in names:
        for key, value in data.items():
            if normalize(key) == normalize(name) and value not in (None, ""):
                return value
    return None
