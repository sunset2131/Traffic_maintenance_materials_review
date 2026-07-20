"""
System name normalization helpers.
"""
import re


SYSTEM_ALIAS_MAX_LENGTH = 255


class SystemAliasValidationError(ValueError):
    """Raised when a system display alias is invalid."""


def normalize_system_name(system_name: str) -> str:
    """Normalize a display system name for grouping history records."""
    name = str(system_name or "未知系统").strip()
    name = re.sub(r"\s+", "", name)
    return name or "未知系统"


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
