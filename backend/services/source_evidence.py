"""Resolve saved review evidence and render bounded previews of its source."""
from __future__ import annotations

import hashlib
import json
import logging
import lzma
import os
import re
import stat
import tempfile
import unicodedata
import time
import zipfile
import zlib
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath
from threading import Event

try:
    import pymupdf as fitz
except ModuleNotFoundError:  # pragma: no cover - compatibility with older PyMuPDF releases
    import fitz
from sqlalchemy import select
from sqlalchemy.orm import Session

from config import (
    EVIDENCE_MARKDOWN_ENABLED, REVIEW_FILE_TIMEOUT, REVIEW_MAX_UPLOAD_BYTES, UPLOAD_DIR,
    document_service_settings, setting, settings_scope, settings_values,
)
from db.models import ReviewItem, ReviewRun, ReviewTask
from pipeline.archive_handler import _fix_filename, sanitize_os_account_workbook_bytes
from services import document_service_client
from services.domain_catalog import stored_review_domain
from services.material_workbooks import account_filename
from services.runtime_settings.document_service_settings import DOCUMENT_SERVICE_FIELDS, SNAPSHOT_KEYS
from pipeline.office_signature import legacy_office_suffix


logger = logging.getLogger(__name__)
MAX_SOURCE_MEMBERS = 5000
MAX_SOURCE_MEMBER_BYTES = 100 * 1024 * 1024
MAX_SOURCE_EXPANDED_BYTES = 500 * 1024 * 1024
OFFICE_SUFFIXES = {".doc", ".docx", ".xls", ".xlsx"}
LEGACY_OFFICE_SUFFIXES = {".doc", ".xls"}
SUPPORTED_PREVIEW_SUFFIXES = OFFICE_SUFFIXES | {".pdf"}
PREVIEW_SETTINGS = {
    "REVIEW_FILE_TIMEOUT", "REVIEW_MAX_UPLOAD_BYTES", "ZIP_FILENAME_ENCODING",
}
READABLE_STATUSES = {"ready", "evidence_not_found", "scanned_pdf_unsupported"}
WORKER_ERROR_STATUSES = {
    "archive_missing": 409, "conversion_failed": 409, "evidence_missing": 409,
    "processing_timeout": 409, "source_ambiguous": 409, "source_missing": 409, "unsupported_format": 409,
    "preview_worker_failed": 502, "service_response_invalid": 502,
    "service_configuration_error": 503, "service_unavailable": 503,
}
PreviewResult = tuple[bytes, list[tuple[int, int, int]], str]


class EvidencePreviewError(Exception):
    def __init__(self, status: str, message: str, http_status: int = 409, request_id: str | None = None):
        super().__init__(message)
        self.status = status
        self.message = message
        self.http_status = http_status
        self.request_id = document_service_client._trusted_id(request_id)

    def detail(self) -> dict:
        result = {"code": self.status, "message": self.message}
        if self.request_id is not None:
            result["request_id"] = self.request_id
        return result


@dataclass(frozen=True)
class EvidencePreviewSource:
    archive: Path
    path: str
    quote: str | None
    exact_path: bool = False
    stamp: tuple | None = None
    identity: tuple | None = None


@dataclass(frozen=True)
class EvidenceRun:
    id: int
    run_no: int
    task: ReviewTask | None
    fields: dict
    full: bool = False
    report_item: dict | None = None


@settings_scope()
def list_item_evidence(db: Session, run_id: int, item_id: int) -> dict:
    run, item = _load_run_item(db, run_id, item_id)
    item_data = _item_data(item)
    history = _evidence_history(db, run, item, item_data) if item_data["fields"] else []
    archive_status = {}
    evidences = []
    for field, entry in item_data["fields"].items():
        if not isinstance(entry, dict):
            continue
        quote = _clean_text(entry.get("evidence"))
        path = _relative_source(_clean_text(entry.get("source")))
        resolved = _resolve_origin(history, item_data.get("evidence_run_id"), field, entry, path) if quote and path else None
        origin, _, _ = resolved or (None, None, False)
        if not quote:
            status = "evidence_missing"
        elif path is None:
            status = "source_missing"
        elif origin is None:
            status = "archive_missing"
        elif path.suffix.lower() not in SUPPORTED_PREVIEW_SUFFIXES - LEGACY_OFFICE_SUFFIXES:
            status = "unsupported_format"
        else:
            if origin.id not in archive_status:
                try:
                    _archive_path(origin.task)
                    archive_status[origin.id] = "ready"
                except EvidencePreviewError as error:
                    archive_status[origin.id] = error.status
            status = archive_status[origin.id]
        evidences.append({
            "id": _evidence_id(item.id, field, quote),
            "field_name": field,
            "value": _clean_text(entry.get("value")),
            "source_file_name": PurePosixPath(_clean_text(entry.get("source")).replace("\\", "/")).name,
            "evidence": _clean_text(entry.get("evidence")),
            "evidence_run_id": origin.id if origin else None,
            "evidence_run_no": origin.run_no if origin else None,
            "status": status,
            **({"markdown_status": _markdown_source(
                history, item_data.get("evidence_run_id"), field, entry, archive_status,
            )[0]} if EVIDENCE_MARKDOWN_ENABLED else {}),
        })
    return {"run_id": run.id, "run_no": run.run_no, "item_id": item.id, "item_name": item.item_name,
            **({"can_compare": True} if EVIDENCE_MARKDOWN_ENABLED and run.review_type == "recheck" else {}),
            "evidences": evidences}


@settings_scope()
def resolve_evidence_preview(db: Session, run_id: int, item_id: int, evidence_id: str) -> EvidencePreviewSource:
    run, item = _load_run_item(db, run_id, item_id)
    data = _item_data(item)
    for field, entry in data["fields"].items():
        if not isinstance(entry, dict):
            continue
        quote = _clean_text(entry.get("evidence"))
        if _evidence_id(item.id, field, quote) != evidence_id:
            continue
        if not quote:
            raise EvidencePreviewError("evidence_missing", "该字段没有已保存的证据原句。")
        path = _relative_source(_clean_text(entry.get("source")))
        if path is None:
            raise EvidencePreviewError("source_missing", "该字段没有可用的来源文件。")
        history = _evidence_history(db, run, item, data)
        resolved = _resolve_origin(history, data.get("evidence_run_id"), field, entry, path)
        if resolved is None:
            raise EvidencePreviewError("archive_missing", "无法确定证据对应的原始审核轮次。")
        origin, path, exact_path = resolved
        return EvidencePreviewSource(_archive_path(origin.task), path.as_posix(), quote, exact_path)
    raise EvidencePreviewError("evidence_missing", "找不到该条检查项证据。", 404)


def sensitive_member(name: str) -> bool:
    return account_filename(name) or bool(re.search(r"账号|账户|口令|密码", unicodedata.normalize("NFKC", name)))


def _markdown_source(history, explicit, field, entry, archive_status):
    # PDF may use a historical fallback. Full-text export requires a unique origin.
    quote = _clean_text(entry.get("evidence"))
    path = _relative_source(_clean_text(entry.get("source")))
    if not quote:
        return "evidence_missing", None
    if not path:
        return "source_missing", None
    if sensitive_member(str(path)):
        return "sensitive_source", None
    if path.suffix.lower() not in {".docx", ".xlsx", ".pdf", ".txt"}:
        return "unsupported_format", None
    resolved = _resolve_origin(history, explicit, field, entry, path, strict=True)
    if resolved is None:
        return "source_ambiguous", None
    origin, target, exact = resolved
    if sensitive_member(str(target)):
        return "sensitive_source", None
    if origin.id not in archive_status:
        try:
            _archive_path(origin.task)
            archive_status[origin.id] = "ready"
        except EvidencePreviewError:
            archive_status[origin.id] = "archive_missing"
    if archive_status[origin.id] != "ready":
        return "archive_missing", None
    return "available", (origin, target, exact)


def resolve_markdown(db, run_id, item_id, evidence_id, *, compare=False):
    if not EVIDENCE_MARKDOWN_ENABLED:
        raise EvidencePreviewError("markdown_disabled", "正文阅读未启用。", 404)
    run, item = _load_run_item(db, run_id, item_id)
    data = _item_data(item)
    for field, entry in data["fields"].items():
        if not isinstance(entry, dict):
            continue
        quote = _clean_text(entry.get("evidence"))
        if _evidence_id(item.id, field, quote) != evidence_id:
            continue
        history = _evidence_history(db, run, item, data)
        status, resolved = _markdown_source(history, data.get("evidence_run_id"), field, entry, {})
        if not resolved:
            raise EvidencePreviewError(status, "材料来源缺失、不唯一或不支持导出正文。")
        origin, path, exact = resolved
        source = EvidencePreviewSource(_archive_path(origin.task), path.as_posix(), quote, exact)
        if compare:
            if run.review_type != "recheck" or len(history) < 2 or history[0].id != run.id:
                raise EvidencePreviewError("comparison_unavailable", "仅支持对比有完整基准的复审材料。")
            # Do not retain ORM objects across archive reads. A missing older ZIP only
            # matters when it must be consulted to resolve this material.
            chain = []
            for row in history:
                try:
                    archive = str(_archive_path(row.task))
                except EvidencePreviewError:
                    archive = None
                chain.append({"id": row.id, "run_no": row.run_no, "path": archive})
            return source, origin.id, origin.run_no, chain
        return source, origin.id, origin.run_no
    raise EvidencePreviewError("evidence_missing", "找不到该条证据。", 404)


def _evidence_id(item_id: int, field: str, quote: str) -> str:
    return hashlib.sha256(f"{item_id}:{field}:{quote}".encode("utf-8")).hexdigest()[:24]


def _load_run_item(db: Session, run_id: int, item_id: int) -> tuple[ReviewRun, ReviewItem]:
    run = db.get(ReviewRun, run_id)
    if run is None:
        raise EvidencePreviewError("run_missing", "审核记录不存在。", 404)
    item = db.scalar(select(ReviewItem).where(
        ReviewItem.id == item_id, ReviewItem.run_id == run.id, ReviewItem.system_id == run.system_id,
    ))
    if item is None:
        raise EvidencePreviewError("item_missing", "检查项不存在。", 404)
    return run, item


def _item_data(item: ReviewItem) -> dict:
    data = _load_object(item.raw_item_json)
    if not isinstance(data.get("fields"), dict):
        data["fields"] = _load_object(item.fields_json)
    return data


def _claimed_task(db: Session, run: ReviewRun) -> ReviewTask | None:
    task_types = ("new_full", "existing_full") if run.review_type == "full" else ("recheck",)
    return db.scalar(select(ReviewTask).where(
        ReviewTask.review_run_id == run.id,
        ReviewTask.system_id == run.system_id,
        ReviewTask.status == "succeeded",
        ReviewTask.task_type.in_(task_types),
    ))


def _archive_for_run(db: Session, run: ReviewRun | None) -> Path:
    if run is None:
        raise EvidencePreviewError("archive_missing", "原始审核记录已不存在。")
    return _archive_path(_claimed_task(db, run))


def _archive_path(task: ReviewTask | None) -> Path:
    if task is None or not task.source_file_path:
        raise EvidencePreviewError("archive_missing", "未找到该轮审核保存的原始材料。")
    try:
        root = UPLOAD_DIR.resolve()
        archive = (root / task.source_file_path).resolve()
        if archive.is_relative_to(root) and archive.suffix.lower() == ".zip" and archive.is_file():
            return archive
    except (OSError, RuntimeError, ValueError):
        pass
    raise EvidencePreviewError("archive_missing", "原始材料压缩包已不存在或路径不可用。")


def _evidence_history(db: Session, run: ReviewRun, item: ReviewItem, item_data: dict) -> list[EvidenceRun]:
    """Walk only actual baselines, stopping at the latest full review in the chain."""
    domain = stored_review_domain(run.review_domain, run.domain)
    history = []
    current = run
    while True:
        if current.review_type == "force_pass":
            base_id = _load_object(current.merged_report_json).get("force_pass_base_run_id")
        elif current.review_type == "recheck":
            task = _claimed_task(db, current)
            data = _report_item(current.raw_report_json, item.item_name)
            history.append(EvidenceRun(current.id, current.run_no, task, _fields(data), report_item=data))
            base_id = task.base_run_id if task else None
        elif current.review_type == "full":
            data = item_data if current.id == run.id else _report_item(current.merged_report_json, item.item_name)
            history.append(EvidenceRun(current.id, current.run_no, _claimed_task(db, current), _fields(data),
                                       full=True, report_item=data))
            break
        else:
            break
        if type(base_id) is not int or base_id <= 0:
            break
        base = db.get(ReviewRun, base_id)
        if (base is None or base.system_id != run.system_id or base.run_no >= current.run_no
                or stored_review_domain(base.review_domain, base.domain) != domain):
            break
        current = base
    return history


def _report_item(report_json: str, item_name: str) -> dict:
    items = _load_object(report_json).get("check_results")
    if not isinstance(items, list):
        return {}
    matches = [item for item in items if isinstance(item, dict) and item.get("item_name") == item_name]
    return matches[0] if len(matches) == 1 else {}


def _fields(data: dict) -> dict:
    fields = data.get("fields")
    return fields if isinstance(fields, dict) else {}


def _resolve_origin(
    history: list[EvidenceRun], explicit: int | None, field: str, entry: dict, path: PurePosixPath,
    *, strict: bool = False,
) -> tuple[EvidenceRun, PurePosixPath, bool] | None:
    # source_block_id is assigned with the actual parsed path by the extractor.
    block_id = entry.get("source_block_id")
    exact_path = isinstance(block_id, str) and bool(block_id)
    quote = _normalize_quote(entry.get("evidence"))
    if strict and (not history or not history[-1].full or any(row.task is None for row in history)):
        return None
    fallback = None
    for origin in history:
        saved = origin.fields.get(field)
        if not isinstance(saved, dict) or _normalize_quote(saved.get("evidence")) != quote:
            continue
        saved_path = _relative_source(_clean_text(saved.get("source")))
        if saved_path is None:
            continue
        saved_block_id = saved.get("source_block_id")
        saved_exact = isinstance(saved_block_id, str) and bool(saved_block_id)
        if not _paths_agree(path, exact_path, saved_path, saved_exact):
            continue
        if saved_exact or (not exact_path and len(saved_path.parts) > len(path.parts)):
            match = (origin, saved_path, saved_exact)
        else:
            match = (origin, path, exact_path)
        if type(explicit) is int and origin.id == explicit:
            return match
        if strict and fallback is not None and explicit is None:
            return None
        if fallback is None:
            fallback = match
    if strict and explicit is not None:
        return None
    return fallback


def _paths_agree(left: PurePosixPath, left_exact: bool, right: PurePosixPath, right_exact: bool) -> bool:
    if left_exact and right_exact:
        return left == right
    left_name, right_name = left.as_posix().casefold(), right.as_posix().casefold()
    return (left_name == right_name or (not right_exact and left_name.endswith("/" + right_name))
            or (not left_exact and right_name.endswith("/" + left_name)))


def _relative_source(value: str) -> PurePosixPath | None:
    name = value.replace("\\", "/")
    path = PurePosixPath(name)
    if not path.parts or path.is_absolute() or PureWindowsPath(name).drive or ".." in path.parts or "\x00" in name:
        return None
    return path


def preview_deadline() -> float:
    return time.monotonic() + min(
        document_service_client.FILE_BUDGET, setting("REVIEW_FILE_TIMEOUT", REVIEW_FILE_TIMEOUT) - 5,
    )


def _remaining(deadline: float) -> float:
    seconds = deadline - time.monotonic()
    if seconds <= 0:
        raise EvidencePreviewError("processing_timeout", "源文件预览处理超时，请稍后重试。")
    return seconds


@settings_scope()
def build_evidence_preview(db: Session, run_id: int, item_id: int, evidence_id: str) -> PreviewResult:
    return render_evidence_preview(resolve_evidence_preview(db, run_id, item_id, evidence_id))


@settings_scope()
def render_evidence_preview(
    source: EvidencePreviewSource, *, deadline: float | None = None, workspace: Path | None = None,
) -> PreviewResult:
    deadline = preview_deadline() if deadline is None else deadline
    _remaining(deadline)
    values = document_service_settings()
    try:
        with source.archive.open("rb") as archive:
            if os.fstat(archive.fileno()).st_size > setting("REVIEW_MAX_UPLOAD_BYTES", REVIEW_MAX_UPLOAD_BYTES):
                raise EvidencePreviewError("archive_missing", "原始材料压缩包超过大小限制。")
            with zipfile.ZipFile(archive) as zipped:
                members = _matching_members(zipped, source, deadline)
                matched = None
                match_count = 0
                for name, info in members:
                    _remaining(deadline)
                    result = _render_member(zipped, name, info, source.quote, values, deadline, workspace)
                    if len(members) == 1:
                        return result
                    if result[2] == "ready":
                        match_count += 1
                        matched = result if match_count == 1 else None
                if matched is not None:
                    return matched
    except (OSError, zipfile.BadZipFile):
        raise EvidencePreviewError("archive_missing", "原始材料压缩包无法读取。") from None
    raise EvidencePreviewError("source_ambiguous", "多个同名来源文件无法与已保存证据唯一对应。")


def _matching_members(
    zipped: zipfile.ZipFile, source: EvidencePreviewSource, deadline: float,
) -> list[tuple[str, zipfile.ZipInfo]]:
    path = _relative_source(source.path)
    if path is None:
        raise EvidencePreviewError("source_missing", "该字段没有可用的来源文件。")
    entries = zipped.infolist()
    if len(entries) > MAX_SOURCE_MEMBERS or sum(info.file_size for info in entries) > MAX_SOURCE_EXPANDED_BYTES:
        raise EvidencePreviewError("archive_missing", "原始材料压缩包超过解压限制。")
    candidates, exact = [], []
    basename = path.name.casefold()
    for info in entries:
        _remaining(deadline)
        if info.is_dir() or "\x00" in info.orig_filename or stat.S_ISLNK(info.external_attr >> 16):
            continue
        member = _relative_source(_fix_filename(info))
        if member is not None and member.name.casefold() == basename:
            candidates.append((member.as_posix(), info))
            if member == path:
                exact.append(candidates[-1])

    qualified = len(path.parts) > 1
    if len(exact) > 1:
        raise EvidencePreviewError("source_ambiguous", "原始压缩包中有多个同路径的来源文件。")
    if source.exact_path:
        candidates = exact
    elif qualified:
        suffix = "/" + path.as_posix().casefold()
        candidates = [(name, info) for name, info in candidates if ("/" + name.casefold()).endswith(suffix)]
    if not candidates:
        raise EvidencePreviewError("source_missing", "原始压缩包中找不到该来源文件。")
    if source.identity is not None:
        from services.material_archive import _archive_stamp, _identity
        if (len(candidates) != 1 or _identity(candidates[0][1]) != tuple(source.identity)
                or _archive_stamp(zipped.fp) != tuple(source.stamp)):
            raise EvidencePreviewError("source_missing", "材料已变化，请刷新材料清单。")
    return candidates


def _read_source_member(zipped: zipfile.ZipFile, info: zipfile.ZipInfo, name: str) -> bytes:
    if info.flag_bits & 1:
        raise EvidencePreviewError("source_missing", "该来源文件在压缩包内已加密，无法读取。")
    if info.file_size > MAX_SOURCE_MEMBER_BYTES:
        raise EvidencePreviewError("conversion_failed", "来源文件超过预览大小限制。")
    try:
        with zipped.open(info) as stream:
            content = stream.read(MAX_SOURCE_MEMBER_BYTES + 1)
    except (OSError, EOFError, RuntimeError, zipfile.BadZipFile, lzma.LZMAError, zlib.error):
        raise EvidencePreviewError("source_missing", "该来源文件无法从压缩包读取。") from None
    if len(content) > MAX_SOURCE_MEMBER_BYTES:
        raise EvidencePreviewError("conversion_failed", "来源文件超过预览大小限制。")
    if not content:
        raise EvidencePreviewError("source_missing", "来源文件内容为空。")
    if account_filename(name):
        try:
            basename = PurePosixPath(name.replace("\\", "/")).name
            return sanitize_os_account_workbook_bytes(content, current="系统后台账号" in basename)
        except Exception:
            raise EvidencePreviewError("conversion_failed", "账号清单无法安全移除密码列，暂不能预览。") from None
    return content


def _render_member(zipped, name, info, quote, values, deadline, workspace) -> PreviewResult:
    suffix = PurePosixPath(name).suffix.lower()
    if suffix not in SUPPORTED_PREVIEW_SUFFIXES:
        message = "该格式目前只显示证据文本，不支持版式预览。" if suffix == ".txt" else "该文件格式不支持版式预览。"
        raise EvidencePreviewError("unsupported_format", message)
    if suffix in LEGACY_OFFICE_SUFFIXES:
        raise _legacy_format_error(suffix)
    content = _read_source_member(zipped, info, name)
    request_id = None
    if suffix in OFFICE_SUFFIXES:
        content, request_id = _office_pdf(content, suffix, values, deadline, workspace)
    try:
        annotated, matches = _annotate_pdf(content, quote, deadline=deadline)
    except EvidencePreviewError as error:
        if error.status in {"evidence_not_found", "scanned_pdf_unsupported"}:
            return content, [], error.status
        if request_id and error.status == "conversion_failed":
            raise EvidencePreviewError("service_response_invalid", error.message, 502, request_id) from None
        if request_id:
            raise EvidencePreviewError(error.status, error.message, error.http_status, request_id) from None
        raise
    return annotated, matches, "ready"


@contextmanager
def _preview_workspace(prefix: str, parent: Path | None = None):
    directory = os.fspath(parent) if parent is not None else tempfile.gettempdir()
    if os.name == "nt" and not directory.startswith("\\\\?\\"):
        directory = ("\\\\?\\UNC\\" + directory[2:]) if directory.startswith("\\\\") else "\\\\?\\" + directory
    temporary = tempfile.TemporaryDirectory(prefix=prefix, dir=directory)
    name = temporary.name
    # Pass an ordinary path to the worker and keep the extended path for Windows cleanup.
    if name[:8].upper() == "\\\\?\\UNC\\":
        name = "\\\\" + name[8:]
    else:
        name = name.removeprefix("\\\\?\\")
    try:
        yield Path(name)
    finally:
        # Files can remain briefly locked on Windows after an owned process exits.
        for delay in (0, 0.05, 0.15, 0.4, 1):
            if delay:
                time.sleep(delay)
            try:
                temporary.cleanup()
            except OSError as error:
                if delay == 1 or (not isinstance(error, PermissionError) and getattr(error, "winerror", None) != 145):
                    raise
            else:
                break


def _office_pdf(content: bytes, suffix: str, values, deadline: float, workspace: Path | None):
    try:
        with _preview_workspace("material-", workspace) as directory:
            source = directory / f"material{suffix}"
            _remaining(deadline)
            source.write_bytes(content)
            try:
                return document_service_client.preview_pdf(
                    source, values=values, render_attachments=False, download=False,
                    # Leave time for the worker to return the client's typed timeout.
                    remaining_budget=max(0, _remaining(deadline) - 0.25),
                )
            except document_service_client.DocumentServiceError as error:
                raise _service_preview_error(error, source) from None
    except OSError:
        raise _worker_failed() from None


def _legacy_format_error(suffix: str, request_id: str | None = None) -> EvidencePreviewError:
    target = ".docx" if suffix == ".doc" else ".xlsx"
    return EvidencePreviewError("unsupported_format", f"该来源文件为旧版 {suffix}，请另存为 {target} 后重新提交。", request_id=request_id)


def _service_preview_error(error: document_service_client.DocumentServiceError, source: Path) -> EvidencePreviewError:
    request_id = error.request_id
    if error.code == "UNSUPPORTED_FORMAT":
        suffix = legacy_office_suffix(source)
        if suffix in LEGACY_OFFICE_SUFFIXES:
            return _legacy_format_error(suffix, request_id)
        return EvidencePreviewError("unsupported_format", "来源文件的实际格式不受支持，请核对文件内容与扩展名。", request_id=request_id)
    if error.category == "processing_timeout":
        return EvidencePreviewError("processing_timeout", "该文件转换 PDF 超时，请调整材料后重试。", request_id=request_id)
    if error.category == "material":
        return EvidencePreviewError("conversion_failed", f"{error.file_hint}。", request_id=request_id)
    if error.category == "configuration":
        return EvidencePreviewError("service_configuration_error", "请检查文档解析服务的地址和访问 Token。", 503, request_id)
    if error.code in {"DOCUMENT_SERVICE_RESPONSE_INVALID", "INVALID_REQUEST"}:
        return EvidencePreviewError("service_response_invalid", "文档解析服务返回无效响应，请联系管理员。", 502, request_id)
    if error.code == "DOCUMENT_SERVICE_FILE_UNREADABLE":
        return _worker_failed()
    return EvidencePreviewError("service_unavailable", error.summary, 503, request_id)


def _annotate_pdf(
    content: bytes, quote: str | None, *, deadline: float | None = None,
) -> tuple[bytes, list[tuple[int, int, int]]]:
    deadline = preview_deadline() if deadline is None else deadline
    _remaining(deadline)
    normalized = _normalize_quote(quote)
    if quote is not None and not normalized:
        raise EvidencePreviewError("evidence_missing", "该字段没有已保存的证据原句。")
    matches = []
    has_text = False
    try:
        with fitz.open(stream=content, filetype="pdf") as document:
            if document.needs_pass:
                raise EvidencePreviewError("conversion_failed", "PDF 文件已加密，无法预览。")
            if not document.is_pdf or not len(document):
                raise EvidencePreviewError("conversion_failed", "PDF 文件无法打开。")
            if quote is None:  # Verified material opened without a field quotation.
                return content, []
            for page_number, page in enumerate(document, start=1):
                _remaining(deadline)
                has_text = has_text or bool(page.get_text("text").strip())
                rects = page.search_for(normalized, quads=False)
                if not rects and normalized != quote:
                    rects = page.search_for(quote.strip(), quads=False)
                if rects:
                    page.add_highlight_annot(rects).update()
                    matches.extend((page_number, max(0, round(rect.x0 - 50)), max(0, round(rect.y0 - 50))) for rect in rects)
            _remaining(deadline)
            if matches:
                result = document.tobytes(garbage=3, deflate=True)
                _remaining(deadline)
                return result, matches
    except (RuntimeError, ValueError):
        raise EvidencePreviewError("conversion_failed", "PDF 文件无法打开或标注。") from None
    if not has_text:
        raise EvidencePreviewError("scanned_pdf_unsupported", "PDF 没有可搜索的文本层，扫描件暂不支持自动定位。")
    raise EvidencePreviewError("evidence_not_found", "未能在源文件中精确找到已保存的证据原句。")


def _worker_failed() -> EvidencePreviewError:
    return EvidencePreviewError("preview_worker_failed", "源文件预览工作进程失败，请稍后重试。", 502)


def render_evidence_preview_in_worker(
    source: EvidencePreviewSource, deadline: float, cancelled: Event,
) -> PreviewResult | None:
    from services.process_control import OwnedProcess

    if cancelled.is_set():
        return None
    values = {key: value for key, value in settings_values().items() if key in PREVIEW_SETTINGS}
    document_keys = DOCUMENT_SERVICE_FIELDS | SNAPSHOT_KEYS
    values.update({key: value for key, value in document_service_settings().items() if key in document_keys})
    try:
        with _preview_workspace("review-preview-") as workspace:
            (workspace / "source.json").write_text(json.dumps({
                "archive": str(source.archive), "path": source.path, "quote": source.quote, "exact_path": source.exact_path,
                "stamp": source.stamp, "identity": source.identity,
            }, ensure_ascii=False), encoding="utf-8")
            with OwnedProcess(
                "evidence-preview", [str(workspace), str(deadline)], settings=values,
                input_timeout=min(10, _remaining(deadline)),
            ) as process:
                while (exit_code := process.poll()) is None:
                    if cancelled.is_set() or cancelled.wait(min(0.05, _remaining(deadline))):
                        return None
            if cancelled.is_set():
                return None
            if exit_code != 0:
                raise _worker_failed()
            result = _read_worker_result(workspace, unmarked=source.quote is None)
            _remaining(deadline)
            return result
    except EvidencePreviewError:
        if cancelled.is_set():
            return None
        raise
    except Exception as error:
        if cancelled.is_set():
            return None
        logger.warning("evidence_preview_process_failed error_type=%s", type(error).__name__)
        raise _worker_failed() from None


def run_evidence_preview_worker(workspace: Path, deadline: float) -> None:
    try:
        try:
            data = json.loads((workspace / "source.json").read_text(encoding="utf-8"))
            data["archive"] = Path(data["archive"])
            pdf, matches, status = render_evidence_preview(
                EvidencePreviewSource(**data), deadline=deadline, workspace=workspace,
            )
            if len(pdf) > MAX_SOURCE_MEMBER_BYTES:
                raise EvidencePreviewError("conversion_failed", "源文件的 PDF 预览结果超过大小限制。")
            (workspace / "preview.pdf").write_bytes(pdf)
            result = {"status": status, "matches": matches, "size": len(pdf)}
        except EvidencePreviewError as error:
            result = {"error": error.detail(), "http_status": error.http_status}
        (workspace / "result.json").write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    except Exception as error:
        logger.warning("evidence_preview_worker_failed error_type=%s", type(error).__name__)
        raise SystemExit(1) from None


def _read_worker_result(workspace: Path, *, unmarked=False) -> PreviewResult:
    data = _load_object((workspace / "result.json").read_text(encoding="utf-8"))
    error = data.get("error")
    if isinstance(error, dict):
        code, message, status = error.get("code"), error.get("message"), data.get("http_status")
        if isinstance(code, str) and isinstance(message, str) and type(status) is int and WORKER_ERROR_STATUSES.get(code) == status:
            raise EvidencePreviewError(code, message, status, error.get("request_id"))
        raise _worker_failed()
    status, matches, size = data.get("status"), data.get("matches"), data.get("size")
    if (not isinstance(status, str) or status not in READABLE_STATUSES or not isinstance(matches, list)
            or (status == "ready") != (bool(matches) or unmarked) or (unmarked and matches)
            or type(size) is not int or not 0 < size <= MAX_SOURCE_MEMBER_BYTES):
        raise _worker_failed()
    if any(not isinstance(point, list) or len(point) != 3 or any(type(value) is not int for value in point)
           or point[0] < 1 or point[1] < 0 or point[2] < 0 for point in matches):
        raise _worker_failed()
    with (workspace / "preview.pdf").open("rb") as stream:
        pdf = stream.read(size + 1)
    if len(pdf) != size or b"%PDF-" not in pdf[:1024]:
        raise _worker_failed()
    return pdf, [tuple(point) for point in matches], status


def _load_object(value: str | None) -> dict:
    try:
        data = json.loads(value or "{}")
    except (TypeError, ValueError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}


def _clean_text(value) -> str:
    return "" if value is None or isinstance(value, (dict, list)) else str(value).strip()


def _normalize_quote(value) -> str:
    return re.sub(r"\s+", " ", _clean_text(value))
