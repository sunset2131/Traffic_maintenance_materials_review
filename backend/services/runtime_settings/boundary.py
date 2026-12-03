import ipaddress
import os
import socket
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpcore
import httpx

from .catalog import SettingsError


DEFAULT_CLIENT_NETWORKS = "127.0.0.0/8,::1/128,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,fc00::/7"
DEFAULT_PROXY_NETWORKS = "127.0.0.0/8,::1/128"
_BOOTSTRAP_TARGETS = None


def _ip(value):
    address = ipaddress.ip_address(value)
    return getattr(address, "ipv4_mapped", None) or address


def _allowed_ip(value, networks):
    try:
        address = _ip(value)
        return any(
            address in ipaddress.ip_network(item.strip(), strict=False)
            for item in networks.split(",") if item.strip()
        )
    except ValueError:
        return False


def proxy_client_address(peer, forwarded):
    if forwarded and _allowed_ip(peer, os.environ.get("SETTINGS_TRUSTED_PROXY_CIDRS", DEFAULT_PROXY_NETWORKS)):
        try:
            chain = [_ip(value.strip()) for value in forwarded.split(",")]
        except ValueError:
            return ""
        networks = os.environ.get("SETTINGS_TRUSTED_PROXY_CIDRS", DEFAULT_PROXY_NETWORKS)
        for address in reversed(chain):
            if not _allowed_ip(str(address), networks):
                return str(address)
        return str(chain[0])
    return peer


def proxy_authority(peer, scheme, host, forwarded_proto):
    if forwarded_proto in {"https", "http"} and _allowed_ip(
        peer, os.environ.get("SETTINGS_TRUSTED_PROXY_CIDRS", DEFAULT_PROXY_NETWORKS)
    ):
        scheme = forwarded_proto
    return f"{scheme}://{host}"


def request_client_address(request):
    peer = request.client.host if request.client else ""
    if _allowed_ip(peer, os.environ.get("SETTINGS_TRUSTED_PROXY_CIDRS", DEFAULT_PROXY_NETWORKS)):
        return request.headers.get("x-settings-client") or peer
    return peer


def request_authority(request):
    peer = request.client.host if request.client else ""
    if _allowed_ip(peer, os.environ.get("SETTINGS_TRUSTED_PROXY_CIDRS", DEFAULT_PROXY_NETWORKS)):
        value = request.headers.get("x-settings-authority", "")
        if value and request.headers.get("x-settings-client"):
            return value
    return str(request.base_url).rstrip("/")


def settings_client(request, *, write=False):
    client = request_client_address(request)
    if not _allowed_ip(client, os.environ.get("SETTINGS_ALLOWED_CLIENT_CIDRS", DEFAULT_CLIENT_NETWORKS)):
        raise SettingsError("设置只能从平台内网入口访问。", status=403)
    origin = request.headers.get("origin", "")
    if write or origin:
        configured = set(os.environ.get("SETTINGS_ALLOWED_ORIGINS", "").split())
        actual = request_authority(request)
        allowed_origins = configured
        if not allowed_origins:
            host = urlsplit(actual).hostname or ""
            if host == "localhost" or _allowed_ip(host, DEFAULT_CLIENT_NETWORKS):
                allowed_origins = {actual}
        if origin not in allowed_origins:
            raise SettingsError("请从设置页面所在的地址提交请求。", status=403)
    if write and request.headers.get("content-type", "").split(";", 1)[0].lower() != "application/json":
        raise SettingsError("设置请求必须使用 JSON。", status=415)
    return client


@dataclass(frozen=True)
class Endpoint:
    host: str
    port: int
    ip: str


def _endpoint(field, address, port):
    if field == "SMTP_HOST":
        if not address or any(char in address for char in "/\\?#@\r\n"):
            raise ValueError
        host = address.strip("[]")
        if ":" in host:
            _ip(host)
        number = port
    else:
        parsed = urlsplit(address)
        schemes = {"https", "http"}
        if field == "DATABASE_URL":
            schemes = {"postgresql+psycopg", "postgresql", "postgres"}
        if parsed.scheme not in schemes or not parsed.hostname or parsed.fragment:
            raise ValueError
        if field == "DATABASE_URL":
            if parsed.query:
                raise ValueError
            number = parsed.port or 5432
        else:
            if parsed.username is not None or parsed.password is not None or parsed.query:
                raise ValueError
            number = parsed.port or (443 if parsed.scheme == "https" else 80)
        host = parsed.hostname
    host = host.rstrip(".").lower().encode("idna").decode("ascii")
    if not host or any(char.isspace() for char in host) or not isinstance(number, int) or not 1 <= number <= 65535:
        raise ValueError
    return host, number


def configure_bootstrap_targets(values):
    targets = {}
    for field in (
        "AI_BASE_URL", "ASSET_QA_AI_BASE_URL", "SMTP_HOST", "DATABASE_URL", "VITE_API_PROXY_TARGET",
        "HANDOVER_PROFILE_AI_BASE_URL",
    ):
        val = values.get(field)
        if val:
            try:
                targets[field] = (
                    *_endpoint(field, val, values.get("SMTP_PORT")),
                    urlsplit(val).scheme if field != "SMTP_HOST" else "",
                )
            except ValueError:
                continue
    restore_bootstrap_targets(targets)


def capture_bootstrap_targets():
    return None if _BOOTSTRAP_TARGETS is None else dict(_BOOTSTRAP_TARGETS)


def restore_bootstrap_targets(targets):
    global _BOOTSTRAP_TARGETS
    _BOOTSTRAP_TARGETS = None if targets is None else {field: tuple(address) for field, address in targets.items()}


def validate_target(field, address, *, port=None):
    if _BOOTSTRAP_TARGETS is None:
        import config

        configure_bootstrap_targets({
            key: getattr(config, key, os.environ.get(key))
            for key in (
                "AI_BASE_URL", "ASSET_QA_AI_BASE_URL", "SMTP_HOST", "SMTP_PORT", "DATABASE_URL",
                "VITE_API_PROXY_TARGET", "HANDOVER_PROFILE_AI_BASE_URL",
            )
        })
    try:
        host, number = _endpoint(field, address, port)
        scheme = urlsplit(address).scheme if field != "SMTP_HOST" else ""
    except (ValueError, UnicodeError):
        raise SettingsError("请输入受支持的目标地址和端口。", fields={field: "地址或端口无效。"}) from None
    allowed = set(os.environ.get("SETTINGS_ALLOWED_TARGETS", "").lower().replace(",", " ").split())
    allowed_target = f"[{host}]:{number}" if ":" in host else f"{host}:{number}"
    bootstrap = _BOOTSTRAP_TARGETS.get(field) == (host, number, scheme)
    if not bootstrap and (allowed_target not in allowed or (field.endswith("_BASE_URL") and scheme != "https")):
        raise SettingsError("目标不在服务器允许的连接范围内。", fields={field: "目标未获准。"})
    try:
        addresses = socket.getaddrinfo(host, number, type=socket.SOCK_STREAM)
        for address in addresses:
            ip = _ip(address[4][0])
            if not (ip.is_unspecified or ip.is_multicast):
                return Endpoint(host, number, str(ip))
    except (OSError, ValueError):
        pass
    raise SettingsError("目标地址无法解析。", fields={field: "请检查目标地址或 DNS。"})


class _PinnedNetwork(httpcore.SyncBackend):
    def __init__(self, endpoint):
        self.endpoint = endpoint

    def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        if host.rstrip(".").lower() != self.endpoint.host or port != self.endpoint.port:
            raise httpcore.ConnectError("Unexpected settings target")
        return super().connect_tcp(self.endpoint.ip, port, timeout, local_address, socket_options)


def ai_http_client(endpoint):
    transport = httpx.HTTPTransport(trust_env=False)
    transport._pool._network_backend = _PinnedNetwork(endpoint)
    return httpx.Client(transport=transport, trust_env=False, follow_redirects=False)
