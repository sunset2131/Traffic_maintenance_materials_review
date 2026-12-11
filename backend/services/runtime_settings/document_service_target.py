"""Canonical base URLs and pinned connection targets for the document service."""

import ipaddress
import re
from urllib.parse import urlsplit

from . import boundary


_DNS_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_PATH_SEGMENT = re.compile(r"[A-Za-z0-9._~-]+")
_AUTHORITY = re.compile(r"(?:\[[0-9a-fA-F:.]+\]|[^:[\]]+)(?::[0-9]+)?")


def normalize_base_url(url: str) -> str:
    if (
        not isinstance(url, str)
        or not url
        or len(url) > 4096
        or any(char.isspace() or ord(char) < 32 for char in url)
        or any(char in url for char in "\\?#@%\x7f")
    ):
        raise ValueError("文档解析服务基址无效。")

    parsed = urlsplit(url)
    scheme = parsed.scheme
    if scheme not in {"http", "https"} or not _AUTHORITY.fullmatch(parsed.netloc):
        raise ValueError("文档解析服务协议或主机无效。")
    port = parsed.port
    if port == 0:
        raise ValueError("文档解析服务端口无效。")

    host = parsed.hostname.removesuffix(".")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        host = host.encode("idna").decode("ascii").lower()
        labels = host.split(".")
        if len(host) > 253 or not all(_DNS_LABEL.fullmatch(label) for label in labels):
            raise ValueError("文档解析服务主机无效。") from None
        # Keep alternate numeric spellings of IPv4 out of DNS hostnames.
        if re.fullmatch(r"[0-9]+|0x[0-9a-f]+", labels[-1]):
            raise ValueError("文档解析服务主机无效。") from None
    else:
        if not boundary._allowed_ip(ip, boundary.DEFAULT_CLIENT_NETWORKS):
            raise ValueError("文档解析服务须使用内网或回环地址。")
        host = f"[{ip.compressed}]" if ip.version == 6 else ip.compressed

    path = parsed.path.removesuffix("/")
    if path and not all(
        part not in {".", ".."} and _PATH_SEGMENT.fullmatch(part)
        for part in path[1:].split("/")
    ):
        raise ValueError("文档解析服务部署路径无效。")

    default_port = 443 if scheme == "https" else 80
    authority = f"{host}:{port}" if port is not None and port != default_port else host
    return f"{scheme}://{authority}{path}"


def resolve_endpoint(url: str) -> boundary.Endpoint:
    parsed = urlsplit(normalize_base_url(url))
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        return boundary.resolve_connection_address(parsed.hostname, port, networks=boundary.DEFAULT_CLIENT_NETWORKS)
    except OSError:
        raise OSError("文档解析服务主机无法解析。") from None
