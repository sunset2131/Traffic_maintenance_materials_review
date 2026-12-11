"""Resolve saved review evidence to safely annotated source-document previews."""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath

try:
    # PyMuPDF's current import name avoids the unrelated package published as ``fitz``.
    import pymupdf as fitz
except ModuleNotFoundError:  # pragma: no cover - compatibility with older PyMuPDF releases
    import fitz
from sqlalchemy import select
from sqlalchemy.orm import Session

from config import MATERIAL_PRIVACY_REDACTION_ENABLED, UPLOAD_DIR, setting, settings_scope
from db.models import ReviewItem, ReviewRun, ReviewTask
from pipeline.archive_handler import _fix_filename, sanitize_os_account_workbook_bytes
from services.material_workbooks import account_filename
from services.material_privacy import redact_material_payload
from services.runtime_settings.document_tools import resolve_document_tools


MAX_SOURCE_MEMBER_BYTES = 100 * 1024 * 1024
CONVERSION_TIMEOUT_SECONDS = 45
SUPPORTED_PREVIEW_SUFFIXES = {".pdf", ".doc", ".docx", ".xls", ".xlsx"}
TEXT_ONLY_SUFFIXES = {".txt"}


class EvidencePreviewError(Exception):
    def __init__(self, status: str, message: str, http_status: int = 409):
        super().__init__(message)
        self.status = status
        self.message = message
        self.http_status = http_status


@dataclass(frozen=True)
class EvidencePreviewSource:
    archive: Path
    filename: str
    quote: str


@settings_scope()
def list_item_evidence(db: Session, run_id: int, item_id: int) -> dict:
    redact_sensitive = setting("MATERIAL_PRIVACY_REDACTION_ENABLED", MATERIAL_PRIVACY_REDACTION_ENABLED)
    run, item = _load_run_item(db, run_id, item_id)
    item_data = _item_data(item)
    fields = item_data.get("fields")
    evidences = []
    if isinstance(fields, dict):
        for field_name, raw_entry in fields.items():
            if not isinstance(raw_entry, dict):
                continue
            evidence = _clean_text(raw_entry.get("evidence"))
            source_name = _clean_text(raw_entry.get("source"))
            evidence_run_id = _resolve_evidence_run(db, run, item_data, source_name, evidence) if evidence else None
            display_entry = redact_material_payload(raw_entry, redact_sensitive_values=redact_sensitive)
            evidence_id = hashlib.sha256(f"{item.id}:{field_name}:{evidence}".encode("utf-8")).hexdigest()[:24]
            evidences.append({
                "id": evidence_id,
                "field_name": redact_material_payload(str(field_name), redact_sensitive_values=redact_sensitive),
                "value": _clean_text(display_entry.get("value")),
                "source_file_name": PurePosixPath(_clean_text(display_entry.get("source")).replace("\\", "/")).name,
                "evidence": _clean_text(display_entry.get("evidence")),
                "evidence_run_id": evidence_run_id,
                "status": "privacy_redacted" if redact_sensitive else _initial_status(db, evidence_run_id, source_name, evidence),
            })
    return {"run_id": run.id, "item_id": item.id, "item_name": item.item_name, "evidences": evidences}


@settings_scope()
def resolve_evidence_preview(db: Session, run_id: int, item_id: int, evidence_id: str) -> EvidencePreviewSource:
    run, item = _load_run_item(db, run_id, item_id)
    if setting("MATERIAL_PRIVACY_REDACTION_ENABLED", MATERIAL_PRIVACY_REDACTION_ENABLED):
        raise EvidencePreviewError("privacy_redacted", "当前环境已启用材料脱敏，无法展示源文件原文。")
    item_data = _item_data(item)
    fields = item_data.get("fields")
    for field, raw in (fields.items() if isinstance(fields, dict) else ()):
        if not isinstance(raw, dict):
            continue
        quote = _clean_text(raw.get("evidence"))
        if hashlib.sha256(f"{item.id}:{field}:{quote}".encode("utf-8")).hexdigest()[:24] != evidence_id:
            continue
        source_run_id = _resolve_evidence_run(db, run, item_data, _clean_text(raw.get("source")), quote) if quote else None
        if not source_run_id:
            raise EvidencePreviewError("archive_missing", "无法确定证据对应的原始审核轮次。")
        archive = _archive_for_run(db, db.get(ReviewRun, source_run_id))
        entry = redact_material_payload(raw, redact_sensitive_values=False)
        filename = PurePosixPath(_clean_text(entry.get("source")).replace("\\", "/")).name
        return EvidencePreviewSource(archive, filename, _clean_text(entry.get("evidence")))
    raise EvidencePreviewError("evidence_missing", "找不到该条检查项证据。", 404)


@settings_scope()
def render_evidence_preview(source: EvidencePreviewSource) -> tuple[bytes, list[tuple[int, int, int]], str]:
    if setting("MATERIAL_PRIVACY_REDACTION_ENABLED", MATERIAL_PRIVACY_REDACTION_ENABLED):
        raise EvidencePreviewError("privacy_redacted", "当前环境已启用材料脱敏，无法展示源文件原文。")
    member, source_bytes = _read_source_member(source.archive, source.filename, source.quote)
    suffix = Path(member).suffix.lower()
    if suffix not in SUPPORTED_PREVIEW_SUFFIXES:
        if suffix in TEXT_ONLY_SUFFIXES:
            raise EvidencePreviewError("unsupported_format", "该格式目前只显示证据文本，不支持版式预览。")
        raise EvidencePreviewError("unsupported_format", "该文件格式不支持版式预览。")

    pdf_bytes = source_bytes if suffix == ".pdf" else _convert_office_to_pdf(source_bytes, suffix, Path(member).name)
    try:
        annotated, matches = _annotate_pdf(pdf_bytes, source.quote)
        return annotated, matches, "ready"
    except EvidencePreviewError as error:
        if error.status in {"evidence_not_found", "scanned_pdf_unsupported"}:
            return pdf_bytes, [], error.status
        raise


@settings_scope()
def build_evidence_preview(db: Session, run_id: int, item_id: int, evidence_id: str) -> tuple[bytes, list[tuple[int, int, int]], str]:
    return render_evidence_preview(resolve_evidence_preview(db, run_id, item_id, evidence_id))


def _load_run_item(db: Session, run_id: int, item_id: int) -> tuple[ReviewRun, ReviewItem]:
    run = db.get(ReviewRun, run_id)
    if run is None:
        raise EvidencePreviewError("run_missing", "审核记录不存在。", 404)
    item = db.execute(
        select(ReviewItem).where(ReviewItem.id == item_id, ReviewItem.run_id == run_id)
    ).scalar_one_or_none()
    if item is None:
        raise EvidencePreviewError("item_missing", "检查项不存在。", 404)
    return run, item


def _item_data(item: ReviewItem) -> dict:
    try:
        data = json.loads(item.raw_item_json or "{}")
    except (TypeError, json.JSONDecodeError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    if not isinstance(data.get("fields"), dict):
        try:
            fields = json.loads(item.fields_json or "{}")
        except (TypeError, json.JSONDecodeError):
            fields = {}
        data["fields"] = fields if isinstance(fields, dict) else {}
    return data


def _resolve_evidence_run(db: Session, run: ReviewRun, item: dict, source: str, quote: str) -> int | None:
    explicit = item.get("evidence_run_id")
    if isinstance(explicit, int):
        explicit_run = db.get(ReviewRun, explicit)
        if explicit_run is not None and explicit_run.system_id == run.system_id:
            return explicit
    if run.review_type == "full":
        return run.id

    current = run
    visited = set()
    while current is not None:
        if current.id in visited:
            break
        visited.add(current.id)
        if current.review_type == "full":
            return current.id if _find_matching_item(_load_report(current.merged_report_json), item, source, quote) else None
        if current.review_type != "force_pass" and _find_matching_item(_load_report(current.raw_report_json), item, source, quote):
            return current.id
        base_id = _base_run_id(db, current)
        if not base_id or base_id in visited:
            break
        base = db.get(ReviewRun, base_id)
        if base is None or base.system_id != run.system_id:
            break
        current = base
    return None


def _base_run_id(db: Session, run: ReviewRun) -> int | None:
    report = _load_report(run.merged_report_json)
    value = report.get("force_pass_base_run_id")
    if isinstance(value, int):
        return value
    task = db.execute(select(ReviewTask).where(ReviewTask.review_run_id == run.id)).scalar_one_or_none()
    return task.base_run_id if task else None


def _find_matching_item(report: dict, requested: dict, source: str, quote: str) -> bool:
    for candidate in report.get("check_results") or []:
        if not isinstance(candidate, dict) or candidate.get("item_name") != requested.get("item_name"):
            continue
        for entry in (candidate.get("fields") or {}).values():
            if isinstance(entry, dict) and _same_source(entry.get("source"), source) and _normalize_quote(entry.get("evidence")) == _normalize_quote(quote):
                return True
    return False


def _same_source(left, right) -> bool:
    return PurePosixPath(str(left or "").replace("\\", "/")).name.casefold() == PurePosixPath(str(right or "").replace("\\", "/")).name.casefold()


def _initial_status(db: Session, run_id: int | None, source: str, evidence: str) -> str:
    if not evidence:
        return "evidence_missing"
    if not source:
        return "source_missing"
    if not run_id:
        return "archive_missing"
    run = db.get(ReviewRun, run_id)
    if not run:
        return "archive_missing"
    try:
        archive = _archive_path(db, run)
    except EvidencePreviewError as error:
        return error.status
    if not archive.is_file():
        return "archive_missing"
    suffix = Path(source).suffix.lower()
    if suffix not in SUPPORTED_PREVIEW_SUFFIXES and suffix not in TEXT_ONLY_SUFFIXES:
        return "unsupported_format"
    if suffix in TEXT_ONLY_SUFFIXES:
        return "unsupported_format"
    if suffix in {".doc", ".docx", ".xls", ".xlsx"} and not office_converter_available():
        return "conversion_failed"
    try:
        with zipfile.ZipFile(archive) as zipped:
            candidates = _matching_members(zipped, source)
        if not candidates:
            return "source_missing"
        if len(candidates) > 1:
            resolved = _members_matching_quote(archive, candidates, evidence)
            if len(resolved) != 1:
                return "source_ambiguous"
    except (OSError, zipfile.BadZipFile):
        return "archive_missing"
    return "ready"


def office_converter_available() -> bool:
    return bool(resolve_document_tools().libreoffice)


def _archive_for_run(db: Session, run: ReviewRun | None) -> Path:
    if run is None:
        raise EvidencePreviewError("archive_missing", "原始审核记录已不存在。")
    return _archive_path(db, run)


def _archive_path(db: Session, run: ReviewRun) -> Path:
    task = db.execute(select(ReviewTask).where(ReviewTask.review_run_id == run.id)).scalar_one_or_none()
    if task is None:
        raise EvidencePreviewError("archive_missing", "未找到该轮审核保存的原始材料。")
    root = UPLOAD_DIR.resolve()
    archive = (root / task.source_file_path).resolve()
    if not archive.is_relative_to(root) or archive.suffix.lower() != ".zip":
        raise EvidencePreviewError("archive_missing", "原始材料路径不可用。")
    if not archive.is_file():
        raise EvidencePreviewError("archive_missing", "原始材料压缩包已不存在。")
    return archive


def _matching_members(zipped: zipfile.ZipFile, source: str) -> list[zipfile.ZipInfo]:
    basename = PurePosixPath(source.replace("\\", "/")).name.casefold()
    matches = []
    for info in zipped.infolist():
        member = _fix_filename(info).replace("\\", "/")
        path = PurePosixPath(member)
        if path.is_absolute() or PureWindowsPath(member).is_absolute() or ".." in path.parts or "\x00" in member or info.is_dir():
            continue
        if path.name.casefold() == basename:
            matches.append(info)
    return matches


def _read_source_member(archive: Path, source: str, quote: str) -> tuple[str, bytes]:
    try:
        with zipfile.ZipFile(archive) as zipped:
            matches = _matching_members(zipped, source)
            if not matches:
                raise EvidencePreviewError("source_missing", "原始压缩包中找不到该来源文件。")
            if len(matches) > 1:
                matching_quotes = _members_matching_quote(archive, matches, quote)
                if len(matching_quotes) == 1:
                    matches = matching_quotes
                elif not matching_quotes:
                    raise EvidencePreviewError("source_ambiguous", "多个同名来源文件都无法与已保存证据唯一对应。")
                else:
                    raise EvidencePreviewError("source_ambiguous", "多个同名来源文件都包含该证据，无法安全确定。")
            member_info = matches[0]
            if member_info.flag_bits & 0x1:
                raise EvidencePreviewError("source_missing", "该来源文件无法读取。")
            if member_info.file_size > MAX_SOURCE_MEMBER_BYTES:
                raise EvidencePreviewError("conversion_failed", "来源文件超过预览大小限制。")
            member_name = _fix_filename(member_info).replace("\\", "/")
            with zipped.open(member_info) as member_stream:
                content = member_stream.read(MAX_SOURCE_MEMBER_BYTES + 1)
                if len(content) > MAX_SOURCE_MEMBER_BYTES or member_stream.read(1):
                    raise EvidencePreviewError("conversion_failed", "来源文件超过预览大小限制。")
            if account_filename(member_name):
                try:
                    content = sanitize_os_account_workbook_bytes(content, current="系统后台账号" in member_name)
                except Exception:
                    raise EvidencePreviewError("conversion_failed", "账号清单已屏蔽密码列，当前文件无法安全预览。") from None
    except EvidencePreviewError:
        raise
    except (OSError, zipfile.BadZipFile, RuntimeError, NotImplementedError):
        raise EvidencePreviewError("archive_missing", "原始压缩包无法读取。") from None
    if not content:
        raise EvidencePreviewError("source_missing", "来源文件内容为空。")
    return member_name, content


def _members_matching_quote(archive: Path, members: list[zipfile.ZipInfo], quote: str) -> list[zipfile.ZipInfo]:
    matched = []
    try:
        with zipfile.ZipFile(archive) as zipped:
            for info in members:
                if info.file_size > MAX_SOURCE_MEMBER_BYTES:
                    continue
                with zipped.open(info) as stream:
                    content = stream.read(MAX_SOURCE_MEMBER_BYTES + 1)
                member_name = _fix_filename(info).replace("\\", "/")
                if len(content) <= MAX_SOURCE_MEMBER_BYTES and account_filename(member_name):
                    try:
                        content = sanitize_os_account_workbook_bytes(content, current="系统后台账号" in member_name)
                    except Exception:
                        continue
                if len(content) <= MAX_SOURCE_MEMBER_BYTES and _content_contains_quote(content, Path(_fix_filename(info)).suffix.lower(), quote):
                    matched.append(info)
    except (OSError, zipfile.BadZipFile, RuntimeError, NotImplementedError):
        return []
    return matched


def _content_contains_quote(content: bytes, suffix: str, quote: str) -> bool:
    normalized_quote = _normalize_quote(quote)
    if not normalized_quote:
        return False
    try:
        if suffix == ".pdf":
            with fitz.open(stream=content, filetype="pdf") as document:
                return any(page.search_for(normalized_quote) for page in document)
        if suffix in {".doc", ".docx", ".xls", ".xlsx"}:
            converted = _convert_office_to_pdf(content, suffix, f"source{suffix}")
            with fitz.open(stream=converted, filetype="pdf") as document:
                return any(page.search_for(normalized_quote) for page in document)
    except Exception:
        return False
    return False


def _convert_office_to_pdf(content: bytes, suffix: str, filename: str) -> bytes:
    tools = resolve_document_tools(fallback_timeout=CONVERSION_TIMEOUT_SECONDS)
    executable = tools.libreoffice
    if not executable or suffix not in {".doc", ".docx", ".xls", ".xlsx"}:
        raise EvidencePreviewError("conversion_failed", "Office 预览转换器不可用。")
    with tempfile.TemporaryDirectory(prefix="review_preview_") as temp_name:
        temp = Path(temp_name)
        input_dir = temp / "input"
        output_dir = temp / "output"
        profile_dir = temp / "profile"
        input_dir.mkdir()
        output_dir.mkdir()
        input_path = input_dir / f"source{suffix}"
        input_path.write_bytes(content)
        command = [
            executable,
            "--headless",
            "--nologo",
            "--nodefault",
            "--nolockcheck",
            f"-env:UserInstallation={profile_dir.as_uri()}",
            "--convert-to",
            "pdf",
            "--outdir",
            str(output_dir),
            str(input_path),
        ]
        try:
            subprocess.run(command, check=True, capture_output=True, timeout=tools.timeout)
        except (OSError, subprocess.SubprocessError):
            raise EvidencePreviewError("conversion_failed", "Office 文件转换 PDF 失败。") from None
        result = output_dir / "source.pdf"
        if not result.is_file() or result.stat().st_size > MAX_SOURCE_MEMBER_BYTES:
            raise EvidencePreviewError("conversion_failed", "Office 文件未生成可用的 PDF 预览。")
        return result.read_bytes()


def _annotate_pdf(content: bytes, quote: str) -> tuple[bytes, list[tuple[int, int, int]]]:
    try:
        document = fitz.open(stream=content, filetype="pdf")
    except (fitz.FileDataError, ValueError):
        raise EvidencePreviewError("conversion_failed", "PDF 文件无法打开。") from None
    normalized = _normalize_quote(quote)
    if not normalized:
        document.close()
        raise EvidencePreviewError("evidence_missing", "该字段没有已保存的证据原句。")
    matches = []
    has_text = False
    for page_number, page in enumerate(document):
        page_text = page.get_text("text")
        has_text = has_text or bool(page_text.strip())
        rects = page.search_for(normalized, quads=False)
        if not rects and normalized != quote:
            rects = page.search_for(quote.strip(), quads=False)
        if rects:
            annotation = page.add_highlight_annot(rects)
            annotation.update()
            matches.extend((page_number + 1, max(0, round(rect.x0 - 50)), max(0, round(rect.y0 - 50))) for rect in rects)
    if not matches:
        document.close()
        if not has_text:
            raise EvidencePreviewError("scanned_pdf_unsupported", "PDF 没有可搜索的文本层，扫描件暂不支持自动定位。")
        raise EvidencePreviewError("evidence_not_found", "未能在源文件中精确找到已保存的证据原句。")
    result = document.tobytes(garbage=3, deflate=True)
    document.close()
    return result, matches


def _load_report(value: str | None) -> dict:
    try:
        report = json.loads(value or "{}")
    except (TypeError, json.JSONDecodeError):
        return {}
    return report if isinstance(report, dict) else {}


def _clean_text(value) -> str:
    if value is None or isinstance(value, (dict, list)):
        return ""
    return str(value).strip()


def _normalize_quote(value) -> str:
    return re.sub(r"\s+", " ", _clean_text(value)).strip()
