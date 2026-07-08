"""
System name normalization helpers.
"""
import re


def normalize_system_name(system_name: str) -> str:
    """Normalize a display system name for grouping history records."""
    name = str(system_name or "未知系统").strip()
    name = re.sub(r"\s+", "", name)
    return name or "未知系统"


def build_system_key(system_name: str, domain: str) -> str:
    normalized_name = normalize_system_name(system_name)
    normalized_domain = str(domain or "未知").strip() or "未知"
    return f"{normalized_name}_{normalized_domain}"
