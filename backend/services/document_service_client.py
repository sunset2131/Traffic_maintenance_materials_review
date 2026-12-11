"""Bounded HTTP calls to the configured document processing service."""

from __future__ import annotations

import asyncio
import errno
import hashlib
import json
import logging
import math
import os
import random
import re
import ssl
import time
from collections.abc import Mapping
from concurrent.futures import Future
from contextlib import ExitStack, asynccontextmanager, contextmanager
from contextvars import ContextVar
from io import BytesIO, StringIO
from pathlib import Path
from threading import Thread
from zipfile import ZipFile

import httpcore
import httpx

import config
from services.runtime_settings.document_service_settings import (
    CONFIG_INVALID, DEPLOYMENT_URL, TOKEN_FIELD, URL_FIELD, validate_token,
)
from services.runtime_settings.document_service_target import normalize_base_url, resolve_endpoint


logger = logging.getLogger(__name__)
PARSE_RESPONSE_LIMIT = 32 * 1024 * 1024
PDF_RESPONSE_LIMIT = 64 * 1024 * 1024
SMALL_RESPONSE_LIMIT = 64 * 1024
UPLOAD_LIMIT = 40 * 1024 * 1024
FILE_BUDGET = 135.0
PROBE_BUDGET = 10.0

MEDIA_TYPES = {
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pdf": "application/pdf",
    "txt": "text/plain",
}
FILE_ERROR_HINTS = {
    (413, "INPUT_LIMIT_EXCEEDED"): "文件超过输入大小限制",
    (415, "UNSUPPORTED_FORMAT"): "文件格式不受支持",
    (422, "DOCUMENT_CORRUPT"): "文件损坏或无法解析",
    (422, "DOCUMENT_ENCRYPTED"): "文件已加密",
    (422, "DOCUMENT_NO_USABLE_CONTENT"): "文件中没有可提取的文字",
    (422, "PDF_NO_TEXT_LAYER"): "PDF 没有可提取的文字层",
    (422, "DOCUMENT_CONVERSION_FAILED"): "文件无法转换为 PDF",
    (422, "RESULT_LIMIT_EXCEEDED"): "解析结果超过限制",
    (422, "DOCUMENT_TEXT_ENCODING_UNSUPPORTED"): "请另存为 UTF-8 后重新上传",
    (504, "DOCUMENT_PROCESSING_TIMEOUT"): "该文件处理超时",
}
RETRYABLE_BUSY = {(429, "CALLER_BUSY"), (503, "SERVICE_BUSY")}
UPSTREAM_ERRORS = FILE_ERROR_HINTS.keys() | RETRYABLE_BUSY | {
    (400, "INVALID_REQUEST"), (401, "UNAUTHORIZED"), (408, "UPLOAD_TIMEOUT"),
    (500, "INTERNAL_ERROR"), (503, "SERVICE_UNAVAILABLE"), (503, "CONVERSION_ENGINE_FAILED"),
}
PROBE_ERRORS = {
    "DOCUMENT_SERVICE_NOT_CONFIGURED": ("not_configured", "尚未配置文档解析服务。"),
    "DOCUMENT_SERVICE_CONFIG_INVALID": ("invalid_config", "请检查文档解析服务的地址和访问 Token。"),
    "DOCUMENT_SERVICE_UNREACHABLE": ("unreachable", "无法连接文档解析服务。"),
    "DOCUMENT_SERVICE_TIMEOUT": ("timeout", "连接或传输超时。"),
    "DOCUMENT_SERVICE_ADMISSION_UNAVAILABLE": ("unavailable", "文档解析请求队列不可用，请检查平台上传目录权限。"),
    "UNAUTHORIZED": ("auth_failed", "文档解析服务拒绝了访问 Token。"),
    "UPLOAD_TIMEOUT": ("timeout", "文档解析服务接收文件超时。"),
    "DOCUMENT_PROCESSING_TIMEOUT": ("timeout", "文档解析服务处理文件超时。"),
    "SERVICE_UNAVAILABLE": ("unavailable", "文档解析服务的依赖暂不可用。"),
    "CONVERSION_ENGINE_FAILED": ("unavailable", "文档解析服务的转换引擎暂不可用。"),
    "INTERNAL_ERROR": ("unavailable", "文档解析服务暂不可用。"),
    "CALLER_BUSY": ("busy", "文档解析服务繁忙，请稍后重试。"),
    "SERVICE_BUSY": ("busy", "文档解析服务繁忙，请稍后重试。"),
    "DOCUMENT_SERVICE_RESPONSE_INVALID": ("protocol_error", "文档解析服务返回了不符合约定的响应。"),
    "DOCUMENT_SERVICE_WORKER_FAILED": ("worker_failed", "文档解析工作进程未返回完整结果，请检查工作进程日志。"),
    "DOCUMENT_SERVICE_WORKER_TIMEOUT": ("worker_timeout", "文档解析工作进程超过等待时限，请检查日志后重新提交。"),
}
_REQUEST_ID = re.compile(r"[0-9a-f]{32}")
_INVALID_TXT_CHARACTERS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\ud800-\udfff]")
_PROBE_TEXT = "regulatory-review-document-service-probe"
_REQUEST_LOCK_BUCKETS = 4096
_REQUEST_LOCK_POLL = 0.05


def _trusted_id(value):
    return value if isinstance(value, str) and _REQUEST_ID.fullmatch(value) else None


class DocumentServiceError(RuntimeError):
    def __init__(self, code: str, status: int | None = None, request_id: str | None = None):
        self.code = code
        self.status = status
        self.request_id = _trusted_id(request_id)
        self.file_hint = FILE_ERROR_HINTS.get((status, code))
        self.probe_status, summary = PROBE_ERRORS.get(code, ("protocol_error", "文档解析服务调用失败。"))
        self.summary = self.file_hint or summary
        detail = f"，请求 ID {self.request_id}" if self.request_id else ""
        super().__init__(f"{self.summary.rstrip('。')}（{code}）{detail}。")

    @property
    def category(self) -> str:
        if (self.status, self.code) == (504, "DOCUMENT_PROCESSING_TIMEOUT"):
            return "processing_timeout"
        if self.file_hint:
            return "material"
        return "configuration" if self.probe_status in {"not_configured", "invalid_config", "auth_failed"} else "service"


def enabled(values: Mapping | None = None) -> bool:
    snapshot = config.document_service_settings() if values is None else values
    return (snapshot.get(URL_FIELD, "") != "" or snapshot.get(TOKEN_FIELD, "") != ""
            or bool(snapshot.get(CONFIG_INVALID)))


def _configured_target(values: Mapping) -> tuple[str, str]:
    url = values.get(URL_FIELD, "")
    token = values.get(TOKEN_FIELD, "")
    if values.get(CONFIG_INVALID):
        raise DocumentServiceError("DOCUMENT_SERVICE_CONFIG_INVALID")
    if url == token == "":
        raise DocumentServiceError("DOCUMENT_SERVICE_NOT_CONFIGURED")
    url = normalize_base_url(url)
    if url.startswith("http://") and url != values.get(DEPLOYMENT_URL):
        raise DocumentServiceError("DOCUMENT_SERVICE_CONFIG_INVALID")
    return url, validate_token(token)


def _request_lock_path(url: str) -> Path:
    # Bound the number of files even when testing arbitrary draft targets.
    # All credentials and operations for the same base URL share one bucket.
    bucket = int.from_bytes(hashlib.sha256(url.encode("ascii")).digest()[:2], "big") % _REQUEST_LOCK_BUCKETS
    return config.UPLOAD_DIR / ".document-service-locks" / f"{bucket:03x}.lock"


def _try_request_lock(fd: int) -> bool:
    if os.name == "nt":
        import msvcrt

        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        except OSError as error:
            if error.errno != errno.EACCES:
                raise
            return False
    else:
        import fcntl

        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
    return True


async def _prepare_target(url):
    # The OS resolver and certificate loading may block beyond the caller's deadline.
    result = Future()

    def prepare():
        if result.set_running_or_notify_cancel():
            try:
                endpoint = resolve_endpoint(url)
                # Plain HTTP does not need to load a trust store.
                if url.startswith("http://"):
                    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
                else:
                    tls = httpx.create_ssl_context(trust_env=False)
            except Exception as error:
                result.set_exception(error)
            else:
                result.set_result((endpoint, tls))

    Thread(target=prepare, name="document-service-target", daemon=True).start()
    return await asyncio.wrap_future(result)


class _PinnedNetwork(httpcore.AnyIOBackend):
    def __init__(self, endpoint):
        self.endpoint = endpoint

    async def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        if host.rstrip(".").lower() != self.endpoint.host or port != self.endpoint.port:
            raise httpcore.ConnectError("Unexpected document service target")
        return await super().connect_tcp(self.endpoint.ip, port, timeout, local_address, socket_options)


_document_request = ContextVar("document_service_request", default=False)


def _allow_transport_log(_record):
    return not _document_request.get()


# Low-level transport debug records can contain upstream response headers.
for _name in ("httpcore.connection", "httpcore.http11"):
    logging.getLogger(_name).addFilter(_allow_transport_log)


class _Call:
    def __init__(self, operation: str, kind: str = "-"):
        self.operation = operation
        self.kind = kind
        self.upload_bytes = 0
        self.status: int | None = None
        self.request_id: str | None = None
        self.header_id: str | None = None
        self.queued = False
        self.queue_seconds = 0.0
        self.upstream_retries = 0

    async def run(self, values: Mapping, budget: float, work):
        started = time.monotonic()
        outcome = "error"
        scope = _document_request.set(True)
        self.deadline = asyncio.get_running_loop().time() + budget
        try:
            try:
                self.url, self.token = _configured_target(values)
                self._check_deadline()
                async with asyncio.timeout_at(self.deadline):
                    endpoint, tls = await _prepare_target(self.url)
                    self.transport = httpx.AsyncHTTPTransport(trust_env=False, verify=tls)
                    # Keep the URL hostname for TLS and pin TCP to the resolved IP.
                    self.transport._pool._network_backend = _PinnedNetwork(endpoint)
                    async with self.transport:
                        result = await work(self)
                        self._check_deadline()
                        outcome = "ok"
                        return result
            except (TimeoutError, httpx.TimeoutException):
                raise DocumentServiceError("DOCUMENT_SERVICE_TIMEOUT", self.status, self.request_id) from None
            except (httpx.RemoteProtocolError, httpx.StreamError):
                raise self._invalid() from None
            except httpx.ReadError:
                if self.status == 200:
                    raise self._invalid() from None
                raise DocumentServiceError("DOCUMENT_SERVICE_UNREACHABLE", self.status, self.request_id) from None
            except (OSError, httpx.RequestError):
                raise DocumentServiceError("DOCUMENT_SERVICE_UNREACHABLE", self.status, self.request_id) from None
            except (ValueError, httpx.InvalidURL):
                raise DocumentServiceError("DOCUMENT_SERVICE_CONFIG_INVALID") from None
        except DocumentServiceError as error:
            outcome = error.code
            self.request_id = error.request_id
            raise
        except asyncio.CancelledError:
            outcome = "cancelled"
            raise
        finally:
            _document_request.reset(scope)
            logger.info("document_service operation=%s format=%s bytes=%d elapsed_ms=%d queued=%d queue_ms=%d "
                        "upstream_retries=%d result=%s request_id=%s",
                        self.operation, self.kind, self.upload_bytes, round((time.monotonic() - started) * 1000),
                        self.queued, round(self.queue_seconds * 1000), self.upstream_retries, outcome, self.request_id)

    def _remaining(self) -> float:
        return self.deadline - asyncio.get_running_loop().time()

    def _check_deadline(self):
        if self._remaining() <= 0:
            raise TimeoutError

    def _invalid(self) -> DocumentServiceError:
        return DocumentServiceError("DOCUMENT_SERVICE_RESPONSE_INVALID", self.status, self.request_id)

    @asynccontextmanager
    async def _admission(self):
        path = _request_lock_path(self.url)
        with ExitStack() as resources:
            started = time.monotonic()
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                # A separate handle per attempt releases its lock on close or process exit.
                # Keep the empty file so waiters always open the same inode.
                lock = resources.enter_context(path.open("a+b", buffering=0))
                lock.seek(0)
                while not _try_request_lock(lock.fileno()):
                    self.queued = True
                    await asyncio.sleep(_REQUEST_LOCK_POLL)
            except OSError:
                raise DocumentServiceError("DOCUMENT_SERVICE_ADMISSION_UNAVAILABLE") from None
            finally:
                self.queue_seconds += time.monotonic() - started
            self._check_deadline()
            yield

    async def _request(self, method, path, media_type, limit, *, upload=None, params=None, retry=False):
        self._check_deadline()
        self.status = self.request_id = self.header_id = None
        headers = {"Accept-Encoding": "identity", "Accept": media_type}
        files = None
        if upload is not None:
            headers["Authorization"] = f"Bearer {self.token}"
            files = {"file": (f"material.{self.kind}", upload, MEDIA_TYPES[self.kind])}
        request = httpx.Request(method, self.url + path, headers=headers, files=files, params=params)
        async with self._admission():
            self.upstream_retries += retry
            return await self._exchange(request, media_type, limit)

    async def _exchange(self, request, media_type, limit):
        # Direct transport access avoids redirects, cookie handling and URL logging.
        response = await self.transport.handle_async_request(request)
        try:
            self.status = response.status_code
            self.header_id = response.headers.get("X-Request-ID")
            self.request_id = _trusted_id(self.header_id)
            if self.status != 200:
                if not 400 <= self.status <= 599:
                    raise self._invalid()
                limit, media_type = SMALL_RESPONSE_LIMIT, "application/json"
            actual_type = response.headers.get("Content-Type", "").partition(";")[0].strip().lower()
            encoding = response.headers.get("Content-Encoding", "identity").strip().lower()
            if actual_type != media_type or encoding != "identity":
                raise self._invalid()
            declared = response.headers.get("Content-Length")
            if declared is not None:
                if not re.fullmatch(r"[0-9]+", declared) or len(declared) > 20 or int(declared) > limit:
                    raise self._invalid()
                declared = int(declared)
            body = bytearray()
            async for chunk in response.aiter_raw():
                self._check_deadline()
                if len(body) + len(chunk) > limit:
                    raise self._invalid()
                body.extend(chunk)
            if declared is not None and len(body) != declared:
                raise self._invalid()
            return body
        finally:
            await response.aclose()

    def _json(self, body) -> dict:
        try:
            payload = json.loads(body.decode("utf-8"), parse_constant=_invalid_json_constant)
        except (ValueError, RecursionError):
            raise self._invalid() from None
        if not isinstance(payload, dict):
            raise self._invalid()
        return payload

    def _json_request_id(self, payload):
        value = payload.get("request_id")
        if self.header_id is not None and "request_id" in payload and self.header_id != value:
            self.request_id = None
            raise self._invalid()
        if not _trusted_id(value):
            raise self._invalid()
        self.request_id = value

    async def ready(self):
        payload = self._json(await self._request("GET", "/health/ready", "application/json", SMALL_RESPONSE_LIMIT))
        if self.status == 200 and payload.get("status") == "ok":
            return
        if self.status == 503 and payload.get("status") == "unavailable" and payload.get("code") == "SERVICE_UNAVAILABLE":
            raise DocumentServiceError("SERVICE_UNAVAILABLE", self.status, self.request_id)
        raise self._invalid()

    @contextmanager
    def _open_upload(self, source):
        try:
            if not isinstance(source, bytes) and not source.is_file():
                raise OSError
            upload = BytesIO(source) if isinstance(source, bytes) else source.open("rb")
        except OSError:
            raise DocumentServiceError("DOCUMENT_SERVICE_FILE_UNREADABLE") from None
        with upload:
            self.upload_bytes = len(source) if isinstance(source, bytes) else os.fstat(upload.fileno()).st_size
            if self.upload_bytes > UPLOAD_LIMIT:
                raise DocumentServiceError("INPUT_LIMIT_EXCEEDED", 413)
            yield upload

    async def _file(self, source, path, media_type, limit, params):
        for attempt in range(2):
            with self._open_upload(source) as upload:
                body = await self._request("POST", path, media_type, limit, upload=upload, params=params, retry=bool(attempt))
            if self.status == 200:
                return body
            payload = self._json(body)
            self._json_request_id(payload)
            code = payload.get("code")
            retryable = payload.get("retryable")
            if (not isinstance(code, str) or (self.status, code) not in UPSTREAM_ERRORS
                    or not isinstance(payload.get("message"), str) or type(retryable) is not bool):
                raise self._invalid()
            if attempt == 0 and retryable and (self.status, code) in RETRYABLE_BUSY:
                delay = random.uniform(0.5, 1.5)
                if delay < self._remaining():
                    await asyncio.sleep(delay)
                    continue
            raise DocumentServiceError(code, self.status, self.request_id)

    async def parse(self, source, *, include_markdown=False, parse_attachments=False, probe=False):
        body = await self._file(source, "/v1/office/parse", "application/json",
                                SMALL_RESPONSE_LIMIT if probe else PARSE_RESPONSE_LIMIT,
                                {"includeMarkdown": include_markdown, "parseAttachments": parse_attachments})
        payload = self._json(body)
        self._json_request_id(payload)
        if not _valid_parse_result(payload, self.kind, include_markdown, parse_attachments):
            raise self._invalid()
        return payload

    async def preview(self, source, *, render_attachments, download) -> tuple[bytes, str]:
        body = await self._file(source, "/v1/office/preview.pdf", "application/pdf", PDF_RESPONSE_LIMIT,
                                {"renderAttachments": render_attachments, "download": download})
        pdf = bytes(body)
        if self.request_id is None or not _readable_pdf(pdf):
            raise self._invalid()
        return pdf, self.request_id


def _file_values_and_budget(values, remaining_budget):
    if values is None:
        values = config.document_service_settings()
        review_timeout = values.get("REVIEW_FILE_TIMEOUT")
        if review_timeout is None:
            review_timeout = config.setting("REVIEW_FILE_TIMEOUT", config.REVIEW_FILE_TIMEOUT)
    else:
        values = dict(values)
        review_timeout = values.get("REVIEW_FILE_TIMEOUT", config.REVIEW_FILE_TIMEOUT)
    budget = min(FILE_BUDGET, review_timeout - 5)
    if remaining_budget is not None:
        budget = min(budget, remaining_budget)
    return values, budget


def parse_document(path: Path | str, *, values: Mapping | None = None, include_markdown: bool = False,
                   parse_attachments: bool = False, remaining_budget: float | None = None) -> dict:
    """Return the validated parse payload, including its request ID."""
    source = Path(path)
    kind = source.suffix.lower().removeprefix(".")
    if kind not in MEDIA_TYPES:
        raise DocumentServiceError("UNSUPPORTED_FORMAT", 415)
    snapshot, budget = _file_values_and_budget(values, remaining_budget)
    return asyncio.run(_Call("parse", kind).run(snapshot, budget, lambda call: call.parse(
        source, include_markdown=include_markdown, parse_attachments=parse_attachments,
    )))


def preview_pdf(path: Path | str, *, values: Mapping | None = None, render_attachments: bool = False,
                download: bool = False, remaining_budget: float | None = None) -> tuple[bytes, str]:
    """Return the validated PDF bytes and their request ID."""
    source = Path(path)
    kind = source.suffix.lower().removeprefix(".")
    if kind not in {"docx", "xlsx"}:
        raise DocumentServiceError("UNSUPPORTED_FORMAT", 415)
    snapshot, budget = _file_values_and_budget(values, remaining_budget)
    return asyncio.run(_Call("preview", kind).run(snapshot, budget, lambda call: call.preview(
        source, render_attachments=render_attachments, download=download,
    )))


def probe_document_service(values: Mapping) -> dict:
    """Verify readiness, authentication and a known DOCX paragraph on the same target."""
    return asyncio.run(probe_document_service_async(values))


async def probe_document_service_async(values: Mapping) -> dict:
    async def probe(call):
        await call.ready()
        result = await call.parse(_probe_docx(), probe=True)
        blocks = result["blocks"]
        if (result["doc"]["text"] != _PROBE_TEXT or len(blocks) != 1
                or blocks[0]["type"] != "paragraph" or blocks[0].get("text") != _PROBE_TEXT
                or (blocks[0]["source_location"] or {}).get("block_index") != 1):
            raise call._invalid()
        return {"status": "ok", "message": "文档解析服务就绪，合成 DOCX 解析通过。", "request_id": call.request_id}

    try:
        return await _Call("probe", "docx").run(dict(values), PROBE_BUDGET, probe)
    except DocumentServiceError as error:
        status, message = PROBE_ERRORS.get(error.code, PROBE_ERRORS["DOCUMENT_SERVICE_RESPONSE_INVALID"])
        result = {"status": status, "message": message, "code": error.code}
        if error.request_id is not None:
            result["request_id"] = error.request_id
        return result


def _probe_docx() -> bytes:
    with BytesIO() as output:
        with ZipFile(output, "w") as document:
            document.writestr("[Content_Types].xml", (
                '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.'
                'wordprocessingml.document.main+xml"/></Types>'
            ))
            document.writestr("_rels/.rels", (
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rdoc" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
                'officeDocument" Target="word/document.xml"/></Relationships>'
            ))
            document.writestr("word/document.xml", (
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                f'<w:body><w:p><w:r><w:t>{_PROBE_TEXT}</w:t></w:r></w:p></w:body></w:document>'
            ))
        return output.getvalue()


def _invalid_json_constant(_value):
    raise ValueError("Invalid JSON number")


def _readable_pdf(pdf: bytes) -> bool:
    if not re.match(rb"%PDF-\d\.\d[\r\n]", pdf) or not pdf[-1024:].rstrip().endswith(b"%%EOF"):
        return False
    import pymupdf

    try:
        with pymupdf.open(stream=pdf, filetype="pdf") as document:
            if document.is_repaired or document.is_encrypted or document.page_count < 1:
                return False
            return not document.load_page(0).rect.is_empty
    except (RuntimeError, ValueError):
        return False


def _positive_integer(value) -> bool:
    return type(value) is int and value > 0


def _numeric(value) -> bool:
    return type(value) is int or (type(value) is float and math.isfinite(value))


def _is_string(value) -> bool:
    return isinstance(value, str)


def _items(value, predicate) -> bool:
    return isinstance(value, list) and all(predicate(item) for item in value)


def _optional(record, key, predicate) -> bool:
    return key not in record or predicate(record[key])


def _table_position(value) -> bool:
    keys = {"row_number", "column_number", "cell_block_index"}
    return (isinstance(value, dict) and bool(keys & value.keys())
            and all(_optional(value, key, _positive_integer) for key in keys))


def _textbox_position(value) -> bool:
    return (isinstance(value, dict) and _positive_integer(value.get("textbox_index"))
            and _optional(value, "block_index", _positive_integer)
            and _optional(value, "anchor_table_path", lambda path: _items(path, _table_position)))


def _word_part(value) -> bool:
    return (isinstance(value, dict) and value.get("kind") in ("header", "footer")
            and value.get("variant") in ("default", "first", "even")
            and _is_string(value.get("path")) and _positive_integer(value.get("section_number")))


def _xml_path(value) -> bool:
    return bool(value) and _items(value, _positive_integer)


_LOCATION_FIELDS = {
    "block_index": _positive_integer,
    "word_part": _word_part,
    "word_table_path": lambda path: _items(path, _table_position),
    "word_textbox_path": lambda path: _items(path, _textbox_position),
    "word_xml_path": _xml_path,
    "word_paragraph_xml_paths": lambda paths: _items(paths, _xml_path) and len(paths) >= 2,
    "sheet_name": _is_string,
    "row_number": _positive_integer,
    "cell_address": lambda value: _is_string(value) and re.fullmatch(r"[A-Z]+[1-9][0-9]*", value) is not None,
    "line_number": _positive_integer,
    "page_number": _positive_integer,
    "bbox": lambda value: _items(value, _numeric) and len(value) == 4,
}


def _location(value) -> bool:
    return (isinstance(value, dict) and value.get("origin") == "original"
            and all(_optional(value, key, predicate) for key, predicate in _LOCATION_FIELDS.items()))


def _warning(value) -> bool:
    return (isinstance(value, dict) and _is_string(value.get("code")) and _is_string(value.get("message"))
            and _optional(value, "source_location", _location))


_BLOCK_TYPES = {
    "paragraph", "table", "table_row", "sheet", "sheet_row", "cell", "pdf_page", "text", "image", "attachment",
    "word_header", "word_footer", "word_textbox",
}
_BLOCK_FIELDS = {
    **dict.fromkeys(("text", "file_name", "attachment_id", "alt_text", "formula"), _is_string),
    **dict.fromkeys(("list_level", "row_span", "column_span"), _positive_integer),
    **dict.fromkeys(("page_width", "page_height"), lambda value: _numeric(value) and value > 0),
    **dict.fromkeys(("is_header", "hidden"), lambda value: type(value) is bool),
    "heading_level": lambda value: _positive_integer(value) and value <= 6,
    "list_kind": lambda value: value in ("ordered", "unordered"),
    "list_ordinal": lambda value: type(value) is int and value >= 0,
    "merge_ranges": lambda value: _items(value, _is_string),
    "value": lambda value: value is None or type(value) in (str, bool) or _numeric(value),
}


def _valid_blocks(blocks) -> bool:
    pending = [blocks]
    while pending:
        siblings = pending.pop()
        if not isinstance(siblings, list):
            return False
        for block in siblings:
            if not isinstance(block, dict) or not _is_string(block.get("type")) or block["type"] not in _BLOCK_TYPES:
                return False
            if "source_location" not in block or (block["source_location"] is not None and not _location(block["source_location"])):
                return False
            if not all(_optional(block, key, predicate) for key, predicate in _BLOCK_FIELDS.items()):
                return False
            if "children" in block:
                pending.append(block["children"])
    return True


def _valid_doc(doc, markdown) -> bool:
    return (isinstance(doc, dict) and _is_string(doc.get("file_name"))
            and _is_string(doc.get("format")) and doc["format"] in MEDIA_TYPES
            and _is_string(doc.get("text")) and ("markdown" in doc) == markdown
            and _optional(doc, "markdown", _is_string))


def _valid_attachment(attachment, markdown) -> bool:
    return (isinstance(attachment, dict) and _is_string(attachment.get("id"))
            and _optional(attachment, "file_name", _is_string)
            and "source_location" in attachment
            and (attachment["source_location"] is None or _location(attachment["source_location"]))
            and attachment.get("status") in ("parsed", "metadata_only", "skipped", "failed")
            and (attachment.get("status") != "parsed" or "doc" in attachment)
            and _optional(attachment, "doc", lambda doc: _valid_doc(doc, markdown))
            and _valid_blocks(attachment.get("blocks")) and _items(attachment.get("warnings"), _warning))


def _valid_parse_result(payload, kind, markdown, parse_attachments) -> bool:
    doc, blocks, attachments = payload.get("doc"), payload.get("blocks"), payload.get("attachments")
    if (not _valid_doc(doc, markdown) or doc["file_name"] != f"material.{kind}" or doc["format"] != kind
            or not _valid_blocks(blocks) or not _items(payload.get("warnings"), _warning)
            or not _items(attachments, lambda item: _valid_attachment(item, markdown))):
        return False
    if attachments and (not parse_attachments or kind in {"pdf", "txt"}):
        return False
    if kind == "txt":
        return _valid_txt(doc["text"], blocks)
    return bool(doc["text"].strip() or blocks)


def _valid_txt(text: str, blocks: list) -> bool:
    if not text.strip() or _INVALID_TXT_CHARACTERS.search(text):
        return False
    used = 0
    for number, line in enumerate(StringIO(text), 1):
        if not line.strip():
            continue
        if used == len(blocks):
            return False
        block = blocks[used]
        used += 1
        if (block["type"] != "text" or block.get("text") != line.removesuffix("\n")
                or (block["source_location"] or {}).get("line_number") != number or block.get("children")):
            return False
    return used == len(blocks)
