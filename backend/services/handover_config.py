"""Shared deployment configuration validation for handover email."""
from email.utils import getaddresses
import re

from config import (
    HANDOVER_ALLOWED_CLIENT_CIDRS,
    HANDOVER_ALLOWED_ORIGINS,
    HANDOVER_ALLOW_NON_BROWSER_CLIENTS,
    HANDOVER_DELIVERY_ENABLED,
    HANDOVER_DEFAULT_TEMPLATE_VERSION,
    AIOS_HANDOVER_ENABLED, AI_TOTAL_TIMEOUT,
    HANDOVER_PROFILE_LEASE_SECONDS,
    HANDOVER_REPLY_TO,
    SMTP_FROM,
    SMTP_HOST,
)


EMAIL_RE = re.compile(r"^[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+$")


def delivery_config_status() -> tuple[bool, list[str]]:
    missing = []
    if not HANDOVER_DELIVERY_ENABLED:
        missing.append("HANDOVER_DELIVERY_ENABLED")
    else:
        if not HANDOVER_ALLOWED_CLIENT_CIDRS.strip():
            missing.append("HANDOVER_ALLOWED_CLIENT_CIDRS")
        if not HANDOVER_ALLOWED_ORIGINS.strip() and not HANDOVER_ALLOW_NON_BROWSER_CLIENTS:
            missing.append("HANDOVER_ALLOWED_ORIGINS")
    for name, value in (("SMTP_HOST", SMTP_HOST), ("SMTP_FROM", SMTP_FROM), ("HANDOVER_REPLY_TO", HANDOVER_REPLY_TO)):
        if not value:
            missing.append(name)
    if SMTP_FROM and not _valid_single_address(SMTP_FROM):
        missing.append("SMTP_FROM_INVALID")
    if HANDOVER_REPLY_TO and not _valid_single_address(HANDOVER_REPLY_TO):
        missing.append("HANDOVER_REPLY_TO_INVALID")
    if HANDOVER_DEFAULT_TEMPLATE_VERSION != "v1":
        missing.append("HANDOVER_DEFAULT_TEMPLATE_VERSION_INVALID")
    return not missing, missing


def profile_ai_config_status() -> str:
    from services.aios_client import configured
    if not AIOS_HANDOVER_ENABLED:
        return "deterministic"
    if not configured() or HANDOVER_PROFILE_LEASE_SECONDS <= AI_TOTAL_TIMEOUT:
        return "misconfigured"
    return "configured"


def _valid_single_address(value: str) -> bool:
    addresses = [address for _name, address in getaddresses([str(value or "")]) if address]
    return len(addresses) == 1 and bool(EMAIL_RE.match(addresses[0]))
