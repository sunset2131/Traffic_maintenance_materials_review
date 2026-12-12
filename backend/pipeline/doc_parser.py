"""Adapt remote document-service responses to review records and archive coordinates."""

import hashlib
import json
import logging
import os
import re
import time
from datetime import datetime
from functools import lru_cache
from pathlib import Path, PurePosixPath

from config import REVIEW_FILE_TIMEOUT, document_service_settings, settings_scope, settings_values
from services import document_service_client
from utils.text_utils import clean_text
from utils.time_utils import empty_time_entry, extract_document_time_info, make_time_entry
from .office_signature import legacy_office_suffix

logger = logging.getLogger(__name__)
SUPPORTED_EXTS = {".txt", ".docx", ".xlsx", ".pdf"}
ZIP_METADATA_FILE = ".review_zip_metadata.json"


def _document_record(file_path: str, content: str) -> dict | None:
    if not content:
        return None
    times = extract_document_time_info(content)
    return {
        "file_name": os.path.basename(file_path),
        "path": file_path,
        "content": content,
        "file_time": _file_time_entry(file_path),
        "file_time_candidates": _file_time_candidates(file_path),
        "content_time": times["time"],
        "content_time_candidates": times["time_candidates"],
        "content_time_ai_review": times["time_ai_review"],
    }


def _txt_blocks(lines, relative_path: str) -> list[dict]:
    blocks = []
    header = None
    for line_number, raw_line in enumerate(lines, start=1):
        line = raw_line.strip()
        if not line:
            header = None
            continue
        cells = line.split("\t")
        if len(cells) > 1 and _looks_like_structured_header(cells):
            header = cells
        elif len(cells) < 2:
            header = None
        location = {"line": line_number, "page": None, "sheet": None, "row": None}
        blocks.append(_structured_block(
            relative_path,
            line,
            location,
            f"line-{line_number}",
            _column_metadata(cells, header) if header and len(cells) > 1 else [],
            header if header and len(cells) > 1 else [],
        ))
    return blocks


def _remote_file_bundle(file_path: str, relative_path: str, values, deadline: float, ext: str) -> dict:
    from .document_service_adapter import adapt_document_response

    try:
        payload = document_service_client.parse_document(
            file_path, values=values, remaining_budget=deadline - time.monotonic() - 5,
        )
        return adapt_document_response(file_path, relative_path, payload, deadline)
    except document_service_client.DocumentServiceError as exc:
        result = {"doc": None, "blocks": []}
        # The distributed BM and S templates each include an optional, empty filing placeholder.
        source = PurePosixPath(relative_path)
        if (ext == ".txt" and (exc.status, exc.code) == (422, "DOCUMENT_NO_USABLE_CONTENT")
                and (source.parent.name, source.name) in {
                    ("6.安全加固服务", "6.3 定级备案材料、ICP备案材料（外网系统涉及）.txt"),
                    ("5.资产配置管理", "5.3 定级备案材料、ICP备案材料（外网系统涉及）.txt"),
                } and os.path.getsize(file_path) == 0):
            return result
        if exc.file_hint is None:
            return {**result, "service_error": {"code": exc.code, "status": exc.status, "request_id": exc.request_id}}
        hint = exc.file_hint
        if (exc.status, exc.code) == (415, "UNSUPPORTED_FORMAT"):
            legacy = ext if ext in {".doc", ".xls"} else legacy_office_suffix(Path(file_path))
            if legacy:
                hint = f"文件实际为旧版 {legacy} 格式，请另存为 {legacy}x 后重新上传"
        result["blocks"].append(_material_error_block(relative_path, exc, hint))
        return result


def _material_error_block(path: str, error, hint: str) -> dict:
    return {
        "file_name": PurePosixPath(path).name, "path": path, "content": "", "source_location": {},
        "parse_error": error.code, "parse_error_status": error.status, "parse_error_hint": hint,
        **({"request_id": error.request_id} if error.request_id else {}),
    }


def material_parse_error_hint(block: dict) -> str:
    hint = block.get("parse_error_hint", "")
    if block.get("parse_error") == "DOCUMENT_PROCESSING_TIMEOUT" and block.get("request_id"):
        return f"{hint}，请求 ID {block['request_id']}"
    return hint


def _looks_like_structured_header(cells: list[str]) -> bool:
    accepted = {
        "host", "hostname", "主机", "主机名", "主机名称", "服务器", "服务器名", "节点名",
        "ip", "ip地址", "ipv4", "ipv6", "url", "接口地址", "用户名", "账号", "账户", "涉及主机",
        "system", "系统", "系统名称", "os", "操作系统", "environment", "环境", "运行环境",
        "method", "请求方法", "端口", "port", "服务", "服务名称", "角色", "权限", "用途", "访问控制台地址",
        "程序名称", "软件名称", "程序名", "软件名", "版本", "安装路径", "安装目录", "配置路径", "配置文件", "监听端口", "运行方式",
    }
    normalized = {re.sub(r"[\s:：()（）_\-]", "", str(cell or "").strip().lower()) for cell in cells}
    return len(normalized & accepted) >= 2


def _structured_block(path: str, content: str, location: dict, block_id: str, source_columns: list[dict] | None = None, source_headers: list[str] | None = None) -> dict:
    return {
        "file_name": os.path.basename(path),
        "path": path,
        "content": clean_text(content),
        "source_location": location,
        "source_columns": source_columns or [],
        "source_headers": source_headers or [],
        "block_id": block_id,
    }


def _column_metadata(cells: list[str], headers: list[str] | None = None) -> list[dict]:
    headers = headers or []
    return [
        {"column": index, "header": headers[index - 1] if index <= len(headers) else "", "value": value}
        for index, value in enumerate(cells, start=1)
        if value
    ]


@settings_scope()
def parse_file_bundle(file_path: str, relative_path: str, *, document_values=None,
                      document_deadline: float | None = None) -> dict:
    started = time.monotonic()
    relative_path = relative_path.replace("\\", "/")
    if document_values is None:
        document_values = {**settings_values(), **document_service_settings()}
    deadline = started + document_values.get("REVIEW_FILE_TIMEOUT", REVIEW_FILE_TIMEOUT)
    if document_deadline is not None:
        deadline = min(deadline, document_deadline)
    result = _remote_file_bundle(file_path, relative_path, document_values, deadline, Path(file_path).suffix.lower())
    result = rebind_file_bundle(result, relative_path)
    logger.info("file_parse_finished task_id=%s elapsed_ms=%s blocks=%s characters=%s",
                os.environ.get("REVIEW_TASK_ID"), round((time.monotonic() - started) * 1000),
                len(result["blocks"]), len((result["doc"] or {}).get("content", "")))
    return result


def rebind_file_bundle(bundle: dict, relative_path: str) -> dict:
    """Bind parsed content to the current archive member without mutating a cached bundle."""
    path = relative_path.replace("\\", "/")
    identity = {"file_name": PurePosixPath(path).name, "path": path}
    digest = hashlib.sha256(path.encode("utf-8")).hexdigest()[:24]
    doc = bundle["doc"]
    blocks = []
    for block in bundle["blocks"]:
        bound = {**block, **identity}
        block_id = block.get("block_id", "")
        if block_id.startswith("docsvc:"):
            bound["block_id"] = f"docsvc:{digest}:{block_id.split(':', 2)[-1]}"
        blocks.append(bound)
    return {**bundle, "doc": {**doc, **identity} if doc is not None else None, "blocks": blocks}


def parse_material_directory(root_dir: str, paths=None, *, source_root=None) -> tuple[list[dict], list[dict]]:
    from services.parse_subprocess import parse_file_subprocess
    from services.review_observability import progress
    values = {**settings_values(), **document_service_settings()}
    timeout = values.get("REVIEW_FILE_TIMEOUT", REVIEW_FILE_TIMEOUT)
    task_deadline = float(os.environ.get("REVIEW_TASK_DEADLINE") or "inf")
    source_root = source_root or root_dir
    paths = sorted(paths if paths is not None else (path for path in Path(root_dir).rglob("*") if path.is_file() and path.suffix.lower() in SUPPORTED_EXTS and not path.name.startswith("~$")))
    docs, blocks = [], []
    for position, path in enumerate(paths):
        relative = path.relative_to(source_root).as_posix()
        progress("parsing", current_file=relative, completed_files=position, total_files=len(paths))
        deadline = min(time.monotonic() + timeout, task_deadline)
        if os.environ.get("REVIEW_TASK_ID"):
            result = parse_file_subprocess(path, relative, settings=values, deadline=deadline, operation="parse-review")
        else:
            result = parse_file_bundle(str(path), relative, document_values=values, document_deadline=deadline)
        if failure := result.get("service_error"):
            raise document_service_client.DocumentServiceError(**failure)
        if doc := result["doc"]:
            if content := doc.get("review_content", doc["content"]):
                docs.append({**doc, "content": content} if "review_content" in doc else doc)
        blocks.extend(block for block in result["blocks"] if not block.get("source_navigation"))
        progress(completed_files=position + 1)
    return docs, blocks


def _file_time_entry(file_path: str) -> dict:
    """
    Build file-level time metadata.

    Priority:
    1. ZIP original entry modified time recorded by archive_handler
    2. File system modified time
    3. Empty normalized time entry
    """
    zip_time = _zip_entry_time(file_path)
    if zip_time:
        return zip_time

    file_metadata_time = _file_metadata_time(file_path)
    if file_metadata_time.get("value"):
        return file_metadata_time

    return empty_time_entry()


def _file_time_candidates(file_path: str) -> list[dict]:
    candidates = []
    file_metadata_time = _file_metadata_time(file_path)
    if file_metadata_time.get("value"):
        candidates.append(file_metadata_time)

    zip_time = _zip_entry_time(file_path)
    if zip_time:
        candidates.append(zip_time)

    return candidates


def _file_metadata_time(file_path: str) -> dict:
    try:
        dt = datetime.fromtimestamp(os.path.getmtime(file_path))
    except OSError:
        return empty_time_entry()

    return make_time_entry(
        value=dt.strftime("%Y-%m-%d %H:%M:%S"),
        source="file_metadata",
        kind="updated_time",
        confidence="medium",
        evidence=f"文件系统修改时间: {os.path.basename(file_path)}",
    )


def _zip_entry_time(file_path: str) -> dict | None:
    current = os.path.abspath(os.path.dirname(file_path))
    while True:
        metadata_path = os.path.join(current, ZIP_METADATA_FILE)
        metadata = _load_zip_metadata(metadata_path)
        if metadata:
            rel_path = os.path.relpath(file_path, current).replace("\\", "/")
            entry = metadata.get(rel_path)
            if isinstance(entry, dict) and entry.get("modified_at"):
                return make_time_entry(
                    value=entry.get("modified_at"),
                    source="zip_entry",
                    kind="updated_time",
                    confidence="high",
                    evidence=f"ZIP条目修改时间: {rel_path}",
                )

        parent = os.path.dirname(current)
        if parent == current:
            return None
        current = parent


@lru_cache(maxsize=128)
def _load_zip_metadata(metadata_path: str) -> dict:
    if not os.path.exists(metadata_path):
        return {}
    try:
        with open(metadata_path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}
