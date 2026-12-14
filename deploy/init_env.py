"""Create a private Compose environment for a new single-host installation."""

import argparse
import base64
from getpass import GetPassWarning, getpass
import hashlib
from ipaddress import IPv4Address, ip_address
import os
from pathlib import Path
import re
import secrets
import sys
import tempfile
from urllib.parse import urlsplit
import warnings


TEMPLATE = Path(__file__).with_name(".env.example")


def validate_database_url(value):
    # Keep the entire DSN a single, literal Compose value. Do not echo it in errors.
    try:
        url = urlsplit(value)
        valid = (
            value.startswith("postgresql+psycopg://")
            and url.username and url.hostname and url.port != 0
            and url.netloc.count("@") == 1
            and not url.netloc.endswith(":")
            and url.hostname not in ("数据库主机", "主机")
            and url.username not in ("用户名", "用户")
            and url.password not in ("编码后的密码", "密码")
            and url.path != "/库名"
            and re.fullmatch(r"/[^/]+", url.path)
            and not re.search(r"[\s\x00-\x1f\x7f'\\#<>]|%(?![a-fA-F0-9]{2})", value)
        )
    except ValueError:
        valid = False
    if not valid:
        raise ValueError("数据库连接格式错误。请使用 postgresql+psycopg://用户:密码@主机:5432/库名，特殊字符须 URL 编码。")
    host = url.hostname.rstrip(".")
    try:
        address = ip_address(host)
    except ValueError:
        local = host in ("", "localhost") or host.endswith(".localhost")
    else:
        address = getattr(address, "ipv4_mapped", None) or address
        local = address.is_loopback or address.is_unspecified
    if local:
        raise ValueError("容器内的回环地址指向容器自身，请填写容器可访问的数据库主机地址。")


def render(database_url, address, goc_url):
    validate_database_url(database_url)
    try:
        url = urlsplit(goc_url)
        if (url.scheme not in ("http", "https") or not url.hostname or url.port == 0
                or url.username is not None or not goc_url.isprintable()
                or re.search(r"[\s'\\?#$]", goc_url)):
            raise ValueError
    except ValueError:
        raise ValueError("请填写完整的 GOC 校验地址，不带凭据、参数或片段。") from None
    try:
        ip = IPv4Address(address.strip() or "127.0.0.1")
    except ValueError:
        raise ValueError("请填写服务器 IPv4 地址，或直接回车仅供本机使用。") from None
    if ip.is_unspecified or ip.is_multicast or ip.is_reserved:
        raise ValueError("请填写具体的服务器 IP，不能使用通配、组播或保留地址。")

    origin = f"http://{ip}:8080"
    fields = {
        "DATABASE_URL": f"'{database_url}'",
        "PUBLISH_ADDRESS": str(ip),
        "PUBLIC_ORIGIN": origin,
        "SETTINGS_ENCRYPTION_KEY": base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii"),
        "DOCUMENT_SERVICE_DEFAULT_TOKEN": secrets.token_hex(32),
        "GOC_AUTH_CLIENT_KEY": secrets.token_hex(32),
        "AIOS_CLIENT_KEY": secrets.token_hex(32),
        "GOC_VERIFY_URL": f"'{goc_url}'",
        "REVIEW_ENVIRONMENT_ID": secrets.token_hex(16),
        "REVIEW_GOC_SOURCE_SHA256": hashlib.sha256(goc_url.encode()).hexdigest(),
    }
    lines = TEMPLATE.read_text(encoding="utf-8").splitlines()
    for i, line in enumerate(lines):
        key, sep, _ = line.partition("=")
        if sep and key in fields:
            lines[i] = f"{key}={fields.pop(key)}"
    if fields:
        raise ValueError("配置模板缺少初始化字段，请检查部署文件版本。")
    return "\n".join(lines) + "\n", origin


def publish(path, content):
    """Publish a complete 0600 file without replacing an existing file or link."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".review-init-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as output:
            output.write(content)
            output.flush()
            os.fsync(output.fileno())
        os.link(name, path)
    finally:
        os.unlink(name)


def main():
    parser = argparse.ArgumentParser(description="初始化新部署的私有配置，不覆盖已有文件。")
    parser.add_argument("--output", type=Path, default=Path.home() / ".config/regulatory-review/review.env",
                        help="新配置文件路径，默认 ~/.config/regulatory-review/review.env")
    path = parser.parse_args().output.expanduser()
    try:
        if path.exists() or path.is_symlink():
            raise FileExistsError
        with warnings.catch_warnings():
            warnings.simplefilter("error", GetPassWarning)
            db = getpass("PostgreSQL 连接串（输入不回显）：")
        address = input("服务器 IPv4（直接回车使用 127.0.0.1）：")
        content, origin = render(db, address, input("GOC findUserByToken 完整地址（不带参数）：").strip())
        publish(path, content)
    except FileExistsError:
        print("配置文件已存在，未覆盖或重新生成密钥。请沿用并备份原配置。", file=sys.stderr)
        return 1
    except (GetPassWarning, EOFError, KeyboardInterrupt):
        print("初始化已取消，请在支持隐藏输入的交互终端内执行。", file=sys.stderr)
        return 1
    except ValueError as error:
        print(error, file=sys.stderr)
        return 1
    except OSError:
        print("无法创建私有配置。请检查目录、文件权限及文件系统的硬链接支持。", file=sys.stderr)
        return 1
    print(f"已创建 {path}。菜单地址为 {origin}/smc/?isAddShsncToken=true。请备份原配置，勿重新生成环境标识或分享文件内容。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
