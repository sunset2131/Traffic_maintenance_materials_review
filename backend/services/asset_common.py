"""Remove credentials from structured data and text before sharing."""
import re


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
