"""Bounded, on-demand reading of a single archived evidence member."""
from __future__ import annotations

import json
import os
import re
import time
import zipfile
from pathlib import Path, PurePosixPath
from threading import BoundedSemaphore

from config import REVIEW_MAX_UPLOAD_BYTES, document_service_settings, setting, settings_values
from services import document_service_client as client
from services import source_evidence as evidence
from services.process_control import OwnedProcess
from services.runtime_settings.document_service_settings import DOCUMENT_SERVICE_FIELDS, SNAPSHOT_KEYS
from services.source_evidence import EvidencePreviewError as ReadingError

MAX_MARKDOWN_BYTES = 2 * 1024 * 1024
_slot = BoundedSemaphore(1)
_WARNINGS = {
    "WORD_PART_UNAVAILABLE", "WORD_BLOCK_SKIPPED", "PDF_TABLE_SKIPPED",
    "PDF_PAGE_NO_TEXT", "XLSX_ATTACHMENT_POSITION_UNAVAILABLE",
}


def _busy(request_id=None):
    return ReadingError("markdown_busy", "文档服务正在处理其他任务，请稍后重试。", 429, request_id)


def _remaining(deadline):
    left = deadline - time.monotonic()
    if left <= 0:
        raise ReadingError("service_unavailable", "读取正文超时，请稍后重试。", 503)
    return left


def _prepare_file(source, workspace, deadline):
    with source.archive.open("rb") as archive:
        if os.fstat(archive.fileno()).st_size > setting("REVIEW_MAX_UPLOAD_BYTES", REVIEW_MAX_UPLOAD_BYTES):
            raise ReadingError("archive_missing", "原始材料压缩包超过大小限制。")
        with zipfile.ZipFile(archive) as zipped:
            members = evidence._matching_members(zipped, source, deadline)
            if len(members) != 1:
                raise ReadingError("source_ambiguous", "无法唯一确定来源文件，请核对原始材料。")
            name, info = members[0]
            if any(evidence.sensitive_member(path) for path in (source.path, info.orig_filename, name)):
                raise ReadingError("sensitive_source", "账号及口令文件不提供正文下载。")
            if any(ord(c) < 32 for c in name) or not evidence._relative_source(info.orig_filename):
                raise ReadingError("source_missing", "档案成员路径无效。")
            suffix = PurePosixPath(name).suffix.lower()
            if suffix not in {".txt", ".pdf", ".docx", ".xlsx"}:
                raise ReadingError("unsupported_format", "该格式不支持正文阅读。")
            if info.file_size > client.UPLOAD_LIMIT:
                raise ReadingError("document_limit_exceeded", "文件超过文档服务处理限制。")
            data = evidence._read_source_member(zipped, info, name)
    path = workspace / ("material" + suffix)
    path.write_bytes(data)
    return path, PurePosixPath(name).name


def _has_visible_text(blocks):
    # Generated page headings, sheet names and attachment labels alone aren't body text.
    pending = [blocks]
    while pending:
        for block in pending.pop():
            if block.get("hidden") or block["type"] in {"image", "attachment"}:
                continue
            if block["type"] in {"paragraph", "text", "cell"} and block.get("text", "").strip():
                return True
            if block.get("children"):
                pending.append(block["children"])
    return False


def _parse(path, name, deadline):
    try:
        result = client.parse_document(
            path, values=document_service_settings(), include_markdown=True,
            remaining_budget=_remaining(deadline), fail_fast=True,
        )
    except client.DocumentServiceError as exc:
        if exc.code in {"DOCUMENT_SERVICE_ADMISSION_BUSY", "CALLER_BUSY", "SERVICE_BUSY"}:
            raise _busy(exc.request_id) from None
        if exc.code in {"RESULT_LIMIT_EXCEEDED", "INPUT_LIMIT_EXCEEDED", "UPLOAD_TOO_LARGE"}:
            raise ReadingError("document_limit_exceeded", "超过文档服务处理限制。", request_id=exc.request_id) from None
        if exc.code in {"DOCUMENT_NO_USABLE_CONTENT", "PDF_NO_TEXT_LAYER"}:
            raise ReadingError("markdown_empty", "未提取到可阅读的正文。", request_id=exc.request_id) from None
        if exc.category == "processing_timeout":
            raise ReadingError("processing_timeout", "该文件解析超时。", request_id=exc.request_id) from None
        if exc.category == "material" and exc.code != "UNSUPPORTED_FORMAT":
            raise ReadingError("document_unreadable", exc.file_hint, request_id=exc.request_id) from None
        raise evidence._service_preview_error(exc, path) from None
    doc = result["doc"]
    markdown = doc["markdown"]
    if not doc["text"].strip() or not markdown.strip() or not _has_visible_text(result["blocks"]):
        raise ReadingError("markdown_empty", "未提取到可阅读的正文。", request_id=result["request_id"])
    if len(markdown.encode("utf-8")) > MAX_MARKDOWN_BYTES:
        raise ReadingError("markdown_too_large", "正文超过 2 MiB 阅读上限。", request_id=result["request_id"])
    warnings = {w["code"] if w["code"] in _WARNINGS else "DOCUMENT_WARNING" for w in result["warnings"]}
    return {
        "file_name": re.sub(r"[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]", "", name)[:255],
        "format": doc["format"], "markdown": markdown, "warnings": sorted(warnings),
        "request_id": result["request_id"],
    }


def run_markdown_worker(workspace: Path, deadline: float):
    try:
        source = json.loads((workspace / "source.json").read_text(encoding="utf-8"))
        comparison = source.get("comparison")
        source = evidence.EvidencePreviewSource(Path(source["archive"]), source["path"], "", source["exact_path"],
                                                source.get("stamp"), source.get("identity"))

        def gate(index):
            (workspace / f"ready.{index}").touch()
            while not (workspace / f"authorized.{index}").exists():
                time.sleep(min(0.025, _remaining(deadline)))
            _remaining(deadline)

        try:
            if comparison:
                from services.evidence_comparison import compare
                result = compare(source, comparison, workspace, deadline, _parse, gate)
            else:
                path, name = _prepare_file(source, workspace, deadline)
                gate(0)
                result = _parse(path, name, deadline)
        except (OSError, zipfile.BadZipFile):
            raise ReadingError("archive_missing", "原始档案不可读。") from None
    except ReadingError as exc:
        result = {"error": exc.detail(), "status": exc.http_status}
    (workspace / "result.json").write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")


def read_in_worker(source, deadline, cancelled, authorize, *, comparison=None):
    if not _slot.acquire(blocking=False):
        raise _busy()
    try:
        snapshot = {k: v for k, v in settings_values().items() if k in evidence.PREVIEW_SETTINGS}
        keys = DOCUMENT_SERVICE_FIELDS | SNAPSHOT_KEYS
        snapshot.update({k: v for k, v in document_service_settings().items() if k in keys})
        with evidence._preview_workspace("review-read-") as workspace:
            (workspace / "source.json").write_text(json.dumps({
                "archive": str(source.archive), "path": source.path, "exact_path": source.exact_path,
                "stamp": source.stamp, "identity": source.identity,
                "comparison": comparison,
            }), encoding="utf-8")
            with OwnedProcess("evidence-markdown", [str(workspace), str(deadline)], settings=snapshot,
                              input_timeout=min(10, _remaining(deadline))) as process:
                authorized = 0
                while (exit_code := process.poll()) is None:
                    if cancelled.is_set():
                        return None
                    if authorized < (2 if comparison else 1) and (workspace / f"ready.{authorized}").exists():
                        authorize()
                        _remaining(deadline)
                        if cancelled.is_set():
                            return None
                        (workspace / f"authorized.{authorized}").touch()
                        authorized += 1
                    cancelled.wait(min(0.025, _remaining(deadline)))
            if cancelled.is_set():
                return None
            output = workspace / "result.json"
            limit = 6 * MAX_MARKDOWN_BYTES + 8192
            if exit_code or output.stat().st_size > (limit * 2 + 2_000_000 if comparison else limit):
                raise ValueError()
            result = json.loads(output.read_text(encoding="utf-8"))
            if "error" in result:
                error = result["error"]
                raise ReadingError(error["code"], error["message"], result["status"], error.get("request_id"))
            if comparison:
                if result["status"] in {"changed", "same_text"}:
                    if authorized != 2 or not all(client._trusted_id(result[k]["request_id"]) for k in ("before", "after")):
                        raise ValueError()
                elif authorized or result["status"] not in {"inherited", "no_baseline", "identical"}:
                    raise ValueError()
            elif not authorized or not client._trusted_id(result["request_id"]):
                raise ValueError()
            authorize()
            _remaining(deadline)
            return result
    except ReadingError:
        raise
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
        raise ReadingError("markdown_worker_failed", "读取正文失败，请联系管理员。", 502) from exc
    finally:
        _slot.release()
