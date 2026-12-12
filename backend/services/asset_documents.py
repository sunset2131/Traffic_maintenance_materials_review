"""Build a bounded document candidate from the ZIPs of a claimed review run."""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import tempfile
import time
import unicodedata
import zipfile
from collections import OrderedDict
from pathlib import Path, PurePosixPath, PureWindowsPath

from sqlalchemy import and_, or_, select

from config import (
    ASSET_INDEX_TIMEOUT_SECONDS, REVIEW_FILE_TIMEOUT, UPLOAD_DIR,
    document_service_settings, setting, settings_scope, settings_values,
)
from db.models import ReviewRun, ReviewTask
from pipeline.archive_handler import ZIP_METADATA_FILE, _fix_filename, _should_ignore, _zip_datetime, is_legacy_office_file
from pipeline.doc_parser import SUPPORTED_EXTS
from services.asset_common import scrub, secret_key
from services.asset_index import DOCUMENT_BLOCK_LIMIT, DOCUMENT_BYTE_LIMIT
from services.document_service_client import DocumentServiceError
from services.domain_catalog import stored_review_domain
from services.material_workbooks import account_filename
from services.review_domain_state import run_domain_condition

MAX_ARCHIVE_ENTRIES = 5000
MAX_ARCHIVE_BYTES = 500 * 1024 * 1024
MAX_MEMBER_BYTES = 100 * 1024 * 1024
MAX_REPORTED_ERRORS = 200
_SENSITIVE_PATH = re.compile(r"账号|账户|口令|密码")
# These warnings omit text or structured rows that a published index may already contain.
_INCOMPLETE_PARSE_WARNINGS = {"WORD_PART_UNAVAILABLE", "WORD_BLOCK_SKIPPED", "PDF_TABLE_SKIPPED"}
_OPTIONAL_TXT = {
    "6.安全加固服务/6.3 定级备案材料、ICP备案材料（外网系统涉及）.txt",
    "5.资产配置管理/5.3 定级备案材料、ICP备案材料（外网系统涉及）.txt",
}


def source_archives(db, run):
    category = stored_review_domain(run.review_domain, run.domain)
    rows = db.execute(
        select(
            ReviewRun.id, ReviewRun.domain_run_no, ReviewRun.review_type, ReviewTask.id.label("task_id"),
            ReviewTask.source_file_path, ReviewTask.base_run_id,
        )
        .outerjoin(ReviewTask, and_(
            ReviewTask.review_run_id == ReviewRun.id,
            ReviewTask.system_id == ReviewRun.system_id,
            ReviewTask.status == "succeeded",
            or_(
                and_(ReviewRun.review_type == "full", ReviewTask.task_type.in_(("new_full", "existing_full"))),
                and_(ReviewRun.review_type == "recheck", ReviewTask.task_type == "recheck"),
            ),
        ))
        .where(
            ReviewRun.system_id == run.system_id,
            run_domain_condition(category),
            (ReviewRun.run_no < run.run_no) | ((ReviewRun.run_no == run.run_no) & (ReviewRun.id <= run.id)),
        )
        .order_by(ReviewRun.run_no.desc(), ReviewRun.id.desc())
    )
    selected = []
    for row in rows:
        selected.append(row)
        if row.review_type == "full":
            break
    chain = []
    previous = None
    for row in reversed(selected):
        missing_base = row.review_type == "recheck" and row.base_run_id is not None and (
            previous is None or row.base_run_id != previous.id
        )
        missing_run = previous is not None and previous.domain_run_no is not None and row.domain_run_no is not None and (
            row.domain_run_no > previous.domain_run_no + 1
        )
        if (previous is None and row.review_type != "full") or missing_base or missing_run:
            chain.append({"run_id": row.id, "type": "gap", "base_run_id": row.base_run_id})
        if row.review_type != "force_pass":
            chain.append({
                "run_id": row.id, "type": row.review_type, "task_id": row.task_id,
                "path": row.source_file_path,
            })
        previous = row
    return chain


class ArchiveGap(ValueError):
    pass


def _member_path(name):
    normalized = name.replace("\\", "/")
    path = PurePosixPath(normalized)
    if path.is_absolute() or PureWindowsPath(normalized).drive or any(ord(char) < 32 for char in normalized):
        raise ArchiveGap("ARCHIVE_MEMBER_PATH_UNSAFE")
    parts = [part.rstrip(" .") for part in path.parts]
    if not parts or any(not part or ":" in part for part in parts):
        raise ArchiveGap("ARCHIVE_MEMBER_PATH_UNSAFE")
    return "/".join(path.parts)


def canonical_path(name):
    parts = [part.rstrip(" .") for part in _member_path(name).split("/")]
    for position, part in enumerate(parts):
        if re.match(r"^\d+[.．、 -]", part):
            return "/".join(parts[position:])
    return "/".join(parts)


def _archive_stamp(stream):
    value = os.fstat(stream.fileno())
    return (value.st_dev, value.st_ino, value.st_size, value.st_mtime_ns)


def _identity(entry):
    return (entry.orig_filename, entry.header_offset, entry.CRC, entry.file_size, entry.flag_bits,
            entry.compress_type, entry.compress_size, entry.external_attr)


def _scan_archive(root, item, deadline, *, catalog_dirs=None):
    """Catalog mode keeps full paths and unsupported files, including skipped legacy Office names."""
    if item.get("type") == "gap":
        raise ArchiveGap("SOURCE_CHAIN_INCOMPLETE")
    if not item.get("path"):
        raise ArchiveGap("ARCHIVE_MISSING")
    path = (root / item["path"]).resolve()
    if root not in path.parents:
        raise ArchiveGap("ARCHIVE_PATH_UNSAFE")
    if not path.is_file():
        raise ArchiveGap("ARCHIVE_MISSING")
    with path.open("rb") as stream, zipfile.ZipFile(stream) as archive:
        stamp = _archive_stamp(stream)
        entries = archive.infolist()
        if len(entries) > MAX_ARCHIVE_ENTRIES or sum(entry.file_size for entry in entries) > MAX_ARCHIVE_BYTES:
            raise ArchiveGap("ARCHIVE_LIMIT")
        seen, additions = set(), {}
        for ordinal, entry in enumerate(entries):
            if time.monotonic() >= deadline:
                raise TimeoutError()
            if "\x00" in entry.orig_filename:
                raise ArchiveGap("ARCHIVE_MEMBER_PATH_UNSAFE")
            repaired = _fix_filename(entry)
            member = _member_path(repaired)
            directory = entry.is_dir() or repaired.endswith("\\")
            if catalog_dirs is not None:
                if _should_ignore(repaired.replace("\\", "/")):
                    continue
                # Match the directory tree created by archive_handler before domain detection.
                if directory or ("/" in member and not is_legacy_office_file(member)):
                    catalog_dirs.add(member if directory else member.rsplit("/", 1)[0])
            if directory:
                continue
            canonical = canonical_path(member) if catalog_dirs is None else member
            suffix = PurePosixPath(canonical).suffix.lower()
            if PurePosixPath(member).name.startswith("~$"):
                continue
            if catalog_dirs is None and suffix not in SUPPORTED_EXTS and not is_legacy_office_file(member):
                continue
            key = unicodedata.normalize("NFC", canonical).casefold()
            if key in seen:
                raise ArchiveGap("ARCHIVE_MEMBER_CONFLICT")
            seen.add(key)
            additions[key] = {
                "file": member, "canonical_path": canonical, "suffix": suffix,
                "source_run_id": item["run_id"], "archive": path, "stamp": stamp, "ordinal": ordinal,
                "identity": _identity(entry), "modified_at": _zip_datetime(entry),
                "sensitive": bool(_SENSITIVE_PATH.search(unicodedata.normalize("NFKC", member)) or account_filename(repaired)),
            }
        return additions


def _read_member(item):
    with item["archive"].open("rb") as stream, zipfile.ZipFile(stream) as archive:
        if _archive_stamp(stream) != item["stamp"]:
            raise ArchiveGap("ARCHIVE_CHANGED")
        entries = archive.infolist()
        if item["ordinal"] >= len(entries) or _identity(entry := entries[item["ordinal"]]) != item["identity"]:
            raise ArchiveGap("ARCHIVE_CHANGED")
        with archive.open(entry) as source:
            content = source.read(MAX_MEMBER_BYTES + 1)
        if len(content) != entry.file_size:
            raise ArchiveGap("ARCHIVE_MEMBER_UNREADABLE")
        return content


def _member_error(item):
    _name, _offset, _crc, size, flags, _method, _compressed_size, attributes = item["identity"]
    if size > MAX_MEMBER_BYTES or len(item["file"]) > 1024:
        return "ARCHIVE_MEMBER_LIMIT"
    if flags & 1:
        return "ARCHIVE_MEMBER_ENCRYPTED"
    if stat.S_ISLNK(attributes >> 16):
        return "ARCHIVE_MEMBER_UNSAFE"
    return None


def _parse_member(item, directory, position, content, cache, settings, deadline):
    from pipeline.doc_parser import rebind_file_bundle
    from services.parse_subprocess import parse_file_subprocess

    name, suffix = scrub(item["file"]), item["suffix"]
    key = (hashlib.sha256(content).digest(), suffix)
    if key in cache:
        cache.move_to_end(key)
        return rebind_file_bundle(cache[key], name)
    with tempfile.TemporaryDirectory(prefix=f"file-{position}-", dir=directory) as temporary:
        source = Path(temporary) / ("material" + suffix)
        source.write_bytes(content)
        if item["modified_at"]:
            source.with_name(ZIP_METADATA_FILE).write_text(
                json.dumps({source.name: {"modified_at": item["modified_at"]}}), encoding="utf-8",
            )
        bundle = parse_file_subprocess(source, name, settings=settings, deadline=deadline, workspace=temporary)
    if not any(block.get("parse_error") for block in bundle["blocks"]):
        cache[key] = {"doc": None, "blocks": bundle["blocks"]}
        if len(cache) > 4:
            cache.popitem(last=False)
    return bundle


def _failure_details(code, status=None, request_id=None):
    details = {"code": code}
    if type(status) is int:
        details["status"] = status
    if isinstance(request_id, str) and re.fullmatch(r"[0-9a-f]{32}", request_id):
        details["request_id"] = request_id
    return details


@settings_scope()
def build_document_payload(chain, *, settings=None, deadline=None, workspace=None):
    if settings is None:
        settings = {**settings_values(), **document_service_settings()}
    if deadline is None:
        deadline = time.monotonic() + setting("ASSET_INDEX_TIMEOUT_SECONDS", ASSET_INDEX_TIMEOUT_SECONDS)
    file_timeout = settings.get("REVIEW_FILE_TIMEOUT", setting("REVIEW_FILE_TIMEOUT", REVIEW_FILE_TIMEOUT))
    errors, manifest, blocks, outcomes = [], {}, [], []
    root = UPLOAD_DIR.resolve()
    fatal_error = None
    for item in chain:
        try:
            manifest.update(_scan_archive(root, item, deadline))
        except TimeoutError:
            fatal_error = {"code": "ASSET_INDEX_TIMEOUT"}
            break
        except (OSError, ValueError, RuntimeError, zipfile.BadZipFile) as exc:
            code = str(exc) if isinstance(exc, ArchiveGap) else "ARCHIVE_INVALID"
            errors.append({"source_run_id": item["run_id"], "code": code, "scope": "archive"})
            manifest.clear()

    total_bytes, completed = 0, 0
    truncated, global_limit = False, False
    cache = OrderedDict()
    for position, item in enumerate(manifest.values()):
        outcome = {"source_run_id": item["source_run_id"], "status": "pending"}
        outcomes.append(outcome)
        if item["sensitive"]:
            outcome["status"] = "sensitive_excluded"
            continue
        outcome["file"] = scrub(item["file"])
        if item["canonical_path"] != item["file"]:
            outcome["canonical_path"] = scrub(item["canonical_path"])
        if problem := _member_error(item):
            outcome["status"] = "material_error"
            errors.append({"file": outcome["file"], "source_run_id": item["source_run_id"], "code": problem})
            continue
        if is_legacy_office_file(item["file"]):
            outcome["status"] = "legacy_office"
            errors.append({"file": outcome["file"], "source_run_id": item["source_run_id"], "code": "LEGACY_OFFICE_SKIPPED"})
            continue
        if fatal_error:
            outcome["status"] = "not_processed"
            continue
        if global_limit or total_bytes >= DOCUMENT_BYTE_LIMIT or len(blocks) >= DOCUMENT_BLOCK_LIMIT:
            outcome["status"] = "truncated"
            truncated = True
            continue
        file_deadline = min(deadline, time.monotonic() + file_timeout)
        if file_deadline <= time.monotonic():
            fatal_error = {"code": "ASSET_INDEX_TIMEOUT", "file": outcome["file"], "source_run_id": item["source_run_id"]}
            outcome["status"] = "not_processed"
            continue
        origin = {"file": outcome["file"], "source_run_id": item["source_run_id"]}
        try:
            content = _read_member(item)
        except (OSError, RuntimeError, ValueError, zipfile.BadZipFile) as exc:
            code = str(exc) if isinstance(exc, ArchiveGap) else "ARCHIVE_MEMBER_UNREADABLE"
            if isinstance(exc, FileNotFoundError) or code == "ARCHIVE_CHANGED":
                fatal_error = {**origin, "code": "ASSET_INDEX_SOURCE_CHANGED"}
                outcome["status"] = "attempt_error"
                continue
            errors.append({**origin, "code": code})
            outcome["status"] = "material_error"
            continue
        if not content and item["canonical_path"] in _OPTIONAL_TXT:
            outcome["status"] = "optional_placeholder"
            continue
        try:
            parsed = _parse_member(item, workspace, position, content, cache, settings, file_deadline)
        except DocumentServiceError as exc:
            fatal_error = {**origin, **_failure_details(exc.code, exc.status, exc.request_id)}
            outcome["status"] = "attempt_error"
            continue
        finally:
            del content
        completed += 1
        before, hidden, file_error, file_truncated = len(blocks), False, False, False
        incomplete_parse = False
        for block in parsed["blocks"]:
            if warning := block.get("parse_warning"):
                if warning in _INCOMPLETE_PARSE_WARNINGS:
                    incomplete_parse = True
                    errors.append({**origin, "code": warning, "source_location": scrub(block.get("source_location", {}))})
                continue
            if code := block.get("parse_error"):
                file_error = True
                details = _failure_details(code, block.get("parse_error_status"), block.get("request_id"))
                if isinstance(hint := block.get("parse_error_hint"), str):
                    details["parse_error_hint"] = scrub(hint)
                errors.append({**origin, **details, "source_location": scrub(block.get("source_location", {}))})
                continue
            if (any(secret_key(header) for header in block.get("source_headers", []))
                    or any(secret_key(column.get("header", "")) for column in block.get("source_columns", []))):
                hidden = True
                continue
            content = scrub(block.get("content", ""))
            if len(content) > 200000:
                content = content[:200000]
                file_truncated = True
            for offset in range(0, len(content), 1800):
                segment = content[offset:offset + 2200]
                size = len(segment.encode("utf-8"))
                if total_bytes + size > DOCUMENT_BYTE_LIMIT or len(blocks) >= DOCUMENT_BLOCK_LIMIT:
                    file_truncated = global_limit = True
                    break
                total_bytes += size
                blocks.append({"path": origin["file"], "content": segment, "source_run_id": item["source_run_id"],
                               "source_location": {**scrub(block.get("source_location", {})), "offset": offset}})
            if global_limit:
                break
        if file_truncated:
            truncated = True
            outcome["status"] = "truncated"
        elif file_error:
            outcome["status"] = "material_error"
        elif incomplete_parse:
            outcome["status"] = "partial"
        elif len(blocks) > before:
            outcome["status"] = "indexed"
        elif hidden:
            outcome["status"] = "sensitive_excluded"
        else:
            errors.append({**origin, "code": "NO_READABLE_TEXT"})
            outcome["status"] = "material_error"
        if len(blocks) > before:
            outcome["blocks"] = len(blocks) - before
        if hidden:
            outcome["sensitive_blocks_excluded"] = True
    if fatal_error:
        errors.insert(0, fatal_error)
    if len(errors) > MAX_REPORTED_ERRORS:
        errors = errors[:MAX_REPORTED_ERRORS] + [{"code": "MORE_ERRORS", "count": len(errors) - MAX_REPORTED_ERRORS}]
    return {"blocks": blocks, "error_code": fatal_error["code"] if fatal_error else None,
            "coverage": {"files": len(manifest), "completed": completed, "errors": errors,
                         "members": outcomes, "truncated": truncated}}
