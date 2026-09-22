"""System name normalization and identity helpers."""
import re
import uuid
from pathlib import PurePath


SYSTEM_ALIAS_MAX_LENGTH = 255
UNKNOWN_SYSTEM_NAMES = {
    "",
    "未知",
    "未知系统",
    "未识别",
    "无法识别",
    "unknown",
    "unknown system",
}


class SystemAliasValidationError(ValueError):
    """Raised when a system display alias is invalid."""


def normalize_system_name(system_name: str) -> str:
    """Normalize a display system name for grouping history records."""
    name = str(system_name or "未知系统").strip()
    name = re.sub(r"\s+", "", name)
    return name or "未知系统"


def is_unknown_system_name(system_name: str | None) -> bool:
    """Return whether a detector result is only an unknown-name placeholder."""
    normalized = re.sub(r"\s+", "", str(system_name or "")).strip().lower()
    return normalized in {re.sub(r"\s+", "", value).lower() for value in UNKNOWN_SYSTEM_NAMES}


def build_anonymous_system_name(source_file_name: str | None) -> str:
    """Build a readable, unique identity for a new upload with no system name."""
    stem = PurePath(str(source_file_name or "材料")).stem
    stem = re.sub(r"[\x00-\x1f\\/:*?\"<>|]+", "_", stem)
    stem = re.sub(r"\s+", " ", stem).strip(" ._") or "材料"
    stem = stem[:120]
    return f"未知系统（{stem}）-{uuid.uuid4().hex[:10]}"


def build_system_key(system_name: str, domain: str) -> str:
    normalized_name = normalize_system_name(system_name)
    normalized_domain = str(domain or "未知").strip() or "未知"
    return f"{normalized_name}_{normalized_domain}"


def normalize_system_alias(value) -> str | None:
    """Normalize an optional display alias; blank values clear the alias."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise SystemAliasValidationError("系统别名必须是字符串或 null")
    alias = value.strip()
    if not alias:
        return None
    if len(alias) > SYSTEM_ALIAS_MAX_LENGTH:
        raise SystemAliasValidationError(f"系统别名不能超过 {SYSTEM_ALIAS_MAX_LENGTH} 个字符")
    if any(ord(char) < 32 or ord(char) == 127 for char in alias):
        raise SystemAliasValidationError("系统别名不能包含控制字符")
    return alias
