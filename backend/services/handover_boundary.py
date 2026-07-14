"""Origin and deployment network boundary for handover write commands."""
from __future__ import annotations

import ipaddress

from fastapi import Request

from config import (
    HANDOVER_ALLOWED_CLIENT_CIDRS,
    HANDOVER_ALLOWED_ORIGINS,
    HANDOVER_ALLOW_NON_BROWSER_CLIENTS,
    HANDOVER_TRUSTED_PROXY_CIDRS,
    HANDOVER_DELIVERY_ENABLED,
)
from .handover_errors import HandoverError


def enforce_write_boundary(request: Request, delivery_command: bool = False) -> str:
    peer_ip = request.client.host if request.client else ""
    client_ip = _client_ip(request, peer_ip)
    if not HANDOVER_ALLOW_NON_BROWSER_CLIENTS:
        origins = {item.strip() for item in HANDOVER_ALLOWED_ORIGINS.split(",") if item.strip()}
        origin = request.headers.get("origin", "")
        if not origin or origin not in origins or request.headers.get("x-handover-request") != "1":
            raise HandoverError(403, "HANDOVER_ORIGIN_FORBIDDEN", "请求 Origin 或确认交维自定义头不符合部署边界。")
    if delivery_command and not HANDOVER_DELIVERY_ENABLED:
        raise HandoverError(503, "HANDOVER_DELIVERY_UNAVAILABLE", "确认交维发送开关未启用。")
    if delivery_command and not _ip_in_cidrs(client_ip, HANDOVER_ALLOWED_CLIENT_CIDRS):
        raise HandoverError(403, "HANDOVER_NETWORK_FORBIDDEN", "请求来源不在确认交维发送 CIDR 白名单中。")
    return client_ip


def _client_ip(request: Request, peer_ip: str) -> str:
    if _ip_in_cidrs(peer_ip, HANDOVER_TRUSTED_PROXY_CIDRS):
        forwarded = request.headers.get("x-forwarded-for", "").split(",", 1)[0].strip()
        if forwarded:
            try:
                ipaddress.ip_address(forwarded)
                return forwarded
            except ValueError:
                pass
    return peer_ip


def _ip_in_cidrs(value: str, raw_cidrs: str) -> bool:
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return False
    networks = []
    for item in raw_cidrs.split(","):
        try:
            networks.append(ipaddress.ip_network(item.strip(), strict=False))
        except ValueError:
            continue
    return bool(networks) and any(address in network for network in networks)
