"""Content-addressed attachments and controlled remote inline images."""
from __future__ import annotations

import hashlib
import ipaddress
import io
import mimetypes
import os
import socket
import tempfile
import uuid
from pathlib import Path
from urllib.parse import urljoin, urlparse

import httpx
from docx import Document
from openpyxl import load_workbook
from sqlalchemy import select
from sqlalchemy.orm import Session

from config import (
    HANDOVER_ATTACHMENT_DIR,
    HANDOVER_MAX_SINGLE_CONTENT_BYTES,
    HANDOVER_REMOTE_IMAGE_ALLOWED_HOSTS,
    HANDOVER_REMOTE_IMAGE_CONNECT_TIMEOUT,
    HANDOVER_REMOTE_IMAGE_MAX_REDIRECTS,
    HANDOVER_REMOTE_IMAGE_PRIVATE_HOSTS,
    HANDOVER_REMOTE_IMAGE_READ_TIMEOUT,
)
from db.handover_models import HandoverContentObject
from .handover_errors import HandoverError, bad_request, conflict
from .handover_security import SECRET_RULE_VERSION, scan_secret


ALLOWED_EXTENSIONS = {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".csv", ".txt", ".zip", ".png", ".jpg", ".jpeg"}
DANGEROUS_EXTENSIONS = {".exe", ".dll", ".com", ".bat", ".cmd", ".ps1", ".js", ".html", ".htm", ".svg", ".scr", ".msi", ".jar"}
IMAGE_MIMES = {"image/png", "image/jpeg", "image/gif", "image/webp"}


def validate_upload(filename: str, content: bytes) -> tuple[str, str]:
    safe_name = Path(str(filename or "")).name.strip()
    suffixes = [item.lower() for item in Path(safe_name).suffixes]
    if not safe_name or not suffixes or suffixes[-1] not in ALLOWED_EXTENSIONS:
        raise bad_request("ATTACHMENT_TYPE_NOT_ALLOWED", "不支持该附件类型。")
    if any(item in DANGEROUS_EXTENSIONS for item in suffixes[:-1]):
        raise bad_request("DANGEROUS_DOUBLE_EXTENSION", "附件文件名包含危险的双扩展名。")
    if not content:
        raise bad_request("EMPTY_ATTACHMENT", "附件为空。")
    if len(content) > HANDOVER_MAX_SINGLE_CONTENT_BYTES:
        raise HandoverError(413, "ATTACHMENT_TOO_LARGE", "附件超过单文件大小上限。")
    extension = suffixes[-1]
    _validate_extension_signature(extension, content)
    mime = detect_mime(content, extension)
    return safe_name, mime


def scan_attachment(filename: str, content: bytes) -> tuple[str, str]:
    extension = Path(filename).suffix.lower()
    try:
        text = _extract_text(extension, content)
    except Exception:
        return "unscanned", SECRET_RULE_VERSION
    if text is None:
        return "unscanned", SECRET_RULE_VERSION
    if scan_secret(text):
        raise bad_request("ATTACHMENT_SECRET_DETECTED", "附件疑似包含账户秘密，已阻断保存。", {"rule_version": SECRET_RULE_VERSION})
    return "scanned", SECRET_RULE_VERSION


def store_content(db: Session, content: bytes, mime_type: str) -> HandoverContentObject:
    digest = hashlib.sha256(content).hexdigest()
    existing = db.execute(select(HandoverContentObject).where(HandoverContentObject.sha256 == digest)).scalar_one_or_none()
    if existing:
        verify_content(existing)
        return existing
    root = HANDOVER_ATTACHMENT_DIR.resolve()
    root.mkdir(parents=True, exist_ok=True)
    key = f"{digest[:2]}/{digest[2:4]}/{digest}"
    target = (root / key).resolve()
    if root not in target.parents:
        raise RuntimeError("内容对象路径越界")
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix="handover-", dir=str(root))
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        if not target.exists():
            os.replace(temp_name, target)
        else:
            os.unlink(temp_name)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)
    row = HandoverContentObject(sha256=digest, storage_key=key, mime_type=mime_type, size_bytes=len(content))
    db.add(row)
    db.flush()
    return row


def verify_content(row: HandoverContentObject) -> Path:
    root = HANDOVER_ATTACHMENT_DIR.resolve()
    path = (root / row.storage_key).resolve()
    if root not in path.parents or not path.is_file():
        raise conflict("CONTENT_OBJECT_MISSING", "附件内容对象不存在。", {"content_object_id": row.id})
    content = path.read_bytes()
    if len(content) != row.size_bytes or hashlib.sha256(content).hexdigest() != row.sha256:
        raise conflict("CONTENT_OBJECT_CHANGED", "附件内容对象完整性校验失败。", {"content_object_id": row.id})
    return path


def download_remote_image(url: str) -> tuple[bytes, str, str]:
    current = str(url or "").strip()
    for redirect_no in range(HANDOVER_REMOTE_IMAGE_MAX_REDIRECTS + 1):
        host = _validate_remote_url(current)
        timeout = httpx.Timeout(HANDOVER_REMOTE_IMAGE_READ_TIMEOUT, connect=HANDOVER_REMOTE_IMAGE_CONNECT_TIMEOUT)
        with httpx.Client(timeout=timeout, follow_redirects=False) as client:
            with client.stream("GET", current, headers={"User-Agent": "handover-image-freezer/1"}) as response:
                if response.status_code in {301, 302, 303, 307, 308}:
                    if redirect_no >= HANDOVER_REMOTE_IMAGE_MAX_REDIRECTS:
                        raise bad_request("IMAGE_REDIRECT_LIMIT", "远程图片重定向次数过多。")
                    location = response.headers.get("location")
                    if not location:
                        raise bad_request("IMAGE_DOWNLOAD_FAILED", "远程图片重定向缺少地址。")
                    current = urljoin(current, location)
                    continue
                if response.status_code != 200:
                    raise bad_request("IMAGE_DOWNLOAD_FAILED", "远程图片下载失败。", {"http_status": response.status_code})
                chunks = []
                total = 0
                for chunk in response.iter_bytes():
                    total += len(chunk)
                    if total > HANDOVER_MAX_SINGLE_CONTENT_BYTES:
                        raise HandoverError(413, "IMAGE_TOO_LARGE", "远程图片超过单文件大小上限。")
                    chunks.append(chunk)
                content = b"".join(chunks)
                mime = detect_image_mime(content)
                header_mime = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
                if mime not in IMAGE_MIMES or (header_mime and header_mime not in IMAGE_MIMES):
                    raise bad_request("IMAGE_TYPE_NOT_ALLOWED", "远程图片类型不受支持或与内容不一致。")
                return content, mime, host
    raise bad_request("IMAGE_DOWNLOAD_FAILED", "远程图片下载失败。")


def detect_mime(content: bytes, extension: str = "") -> str:
    image = detect_image_mime(content)
    if image:
        return image
    if content.startswith(b"%PDF-"):
        return "application/pdf"
    if content.startswith(b"PK\x03\x04"):
        return "application/zip" if extension == ".zip" else (mimetypes.types_map.get(extension) or "application/octet-stream")
    return mimetypes.types_map.get(extension) or "application/octet-stream"


def detect_image_mime(content: bytes) -> str | None:
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if content.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if content.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if len(content) >= 12 and content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return "image/webp"
    return None


def _validate_extension_signature(extension: str, content: bytes) -> None:
    prefix = content[:512].lstrip().lower()
    if prefix.startswith((b"<!doctype html", b"<html", b"<script", b"<svg", b"mz", b"\x7felf")):
        raise bad_request("ATTACHMENT_CONTENT_MISMATCH", "附件内容与允许类型不符。")
    if extension == ".pdf" and not content.startswith(b"%PDF-"):
        raise bad_request("ATTACHMENT_CONTENT_MISMATCH", "PDF 文件签名不正确。")
    if extension in {".png", ".jpg", ".jpeg"} and detect_image_mime(content) not in {"image/png", "image/jpeg"}:
        raise bad_request("ATTACHMENT_CONTENT_MISMATCH", "图片文件签名不正确。")
    if extension in {".zip", ".docx", ".xlsx"} and not content.startswith(b"PK\x03\x04"):
        raise bad_request("ATTACHMENT_CONTENT_MISMATCH", "压缩容器文件签名不正确。")
    if extension in {".doc", ".xls"} and not content.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        raise bad_request("ATTACHMENT_CONTENT_MISMATCH", "旧版 Office 文件签名不正确。")
    if extension in {".txt", ".csv"} and b"\x00" in content[:4096]:
        raise bad_request("ATTACHMENT_CONTENT_MISMATCH", "文本附件包含二进制内容。")


def _extract_text(extension: str, content: bytes) -> str | None:
    if extension in {".txt", ".csv"}:
        for encoding in ("utf-8-sig", "gb18030"):
            try:
                return content.decode(encoding)
            except UnicodeDecodeError:
                continue
        return None
    if extension == ".docx":
        return "\n".join(paragraph.text for paragraph in Document(io.BytesIO(content)).paragraphs)
    if extension == ".xlsx":
        workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        return "\n".join("\t".join(str(value or "") for value in row) for sheet in workbook.worksheets for row in sheet.iter_rows(values_only=True))
    if extension == ".pdf":
        import pdfplumber
        with pdfplumber.open(io.BytesIO(content)) as pdf:
            return "\n".join(page.extract_text() or "" for page in pdf.pages)
    return None


def _validate_remote_url(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme.lower() != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise bad_request("INVALID_IMAGE_SOURCE", "远程图片必须使用不含凭据的 HTTPS 地址。")
    host = parsed.hostname.lower().rstrip(".")
    if not _host_allowed(host, HANDOVER_REMOTE_IMAGE_ALLOWED_HOSTS):
        raise bad_request("IMAGE_HOST_NOT_ALLOWED", "远程图片主机未配置为允许来源。", {"host": host})
    private_allowed = host in _host_items(HANDOVER_REMOTE_IMAGE_PRIVATE_HOSTS)
    try:
        addresses = {item[4][0] for item in socket.getaddrinfo(host, parsed.port or 443, type=socket.SOCK_STREAM)}
    except OSError:
        raise bad_request("IMAGE_DNS_FAILED", "远程图片主机解析失败。", {"host": host})
    if not addresses:
        raise bad_request("IMAGE_DNS_FAILED", "远程图片主机未解析到地址。", {"host": host})
    for address in addresses:
        ip = ipaddress.ip_address(address)
        if not ip.is_global and not private_allowed:
            raise bad_request("IMAGE_SSRF_BLOCKED", "远程图片解析到不允许的网络地址。", {"host": host})
    return host


def _host_allowed(host: str, raw: str) -> bool:
    for item in _host_items(raw):
        if item.startswith("*.") and host.endswith(item[1:]) and host != item[2:]:
            return True
        if host == item:
            return True
    return False


def _host_items(raw: str) -> list[str]:
    return [item.strip().lower().rstrip(".") for item in raw.split(",") if item.strip()]
