"""Bounded document indexing in owned processes, separate from HTTP and review."""
from __future__ import annotations

import hashlib
import json
import re
import tempfile
import time
import zipfile
from pathlib import Path, PurePosixPath, PureWindowsPath

from sqlalchemy import select

from config import ASSET_INDEX_TIMEOUT_SECONDS, REVIEW_FILE_TIMEOUT, UPLOAD_DIR, setting, settings_scope
from db.models import ReviewRun, ReviewTask, ReviewUpload
from pipeline.archive_handler import _fix_filename, is_legacy_office_file
from pipeline.doc_parser import SUPPORTED_EXTS
from services.asset_common import scrub, secret_key
from services.asset_index import run_columns
from services.domain_catalog import stored_review_domain
from services.process_control import OwnedProcess
from services.review_domain_state import run_domain_condition


def source_archives(db, run):
    category = stored_review_domain(run.review_domain, run.domain)
    runs = list(db.scalars(select(ReviewRun).options(run_columns()).where(ReviewRun.system_id == run.system_id, run_domain_condition(category), ReviewRun.run_no <= run.run_no).order_by(ReviewRun.run_no.desc(), ReviewRun.id.desc())))
    chain = []
    for previous in runs:
        if previous.review_type != "force_pass":
            source = db.execute(
                select(ReviewTask.source_file_path, ReviewUpload.preflight_json.is_not(None))
                .outerjoin(ReviewUpload, ReviewUpload.review_task_id == ReviewTask.id)
                .where(ReviewTask.review_run_id == previous.id)
            ).first()
            chain.append({
                "run_id": previous.id,
                "path": source[0] if source else None,
                "type": previous.review_type,
                "exclude_legacy_office": bool(source and source[1]),
            })
        if previous.review_type == "full":
            break
    return list(reversed(chain))


def canonical_path(name):
    path = PurePosixPath(name.replace("\\", "/"))
    if path.is_absolute() or PureWindowsPath(str(path)).drive or ".." in path.parts or "\x00" in name:
        raise ValueError("UNSAFE_ARCHIVE_PATH")
    parts = list(path.parts)
    for position, part in enumerate(parts):
        if re.match(r"^\d+[.．、 -]", part):
            parts = parts[position:]
            break
    return "/".join(parts)


@settings_scope()
def build_document_payload(chain):
    started = time.monotonic()
    index_timeout = setting("ASSET_INDEX_TIMEOUT_SECONDS", ASSET_INDEX_TIMEOUT_SECONDS)
    file_timeout = setting("REVIEW_FILE_TIMEOUT", REVIEW_FILE_TIMEOUT)
    errors, manifest, blocks = [], {}, []
    root = UPLOAD_DIR.resolve()
    for item in chain:
        try:
            path = (root / (item["path"] or "")).resolve()
            path.relative_to(root)
            if not path.is_file():
                raise FileNotFoundError()
            with zipfile.ZipFile(path) as archive:
                entries = archive.infolist()
                if len(entries) > 5000 or sum(entry.file_size for entry in entries) > 500 * 1024 * 1024:
                    raise ValueError("ARCHIVE_LIMIT")
                seen = set()
                additions = {}
                for entry in entries:
                    if entry.file_size > 100 * 1024 * 1024 or entry.flag_bits & 1:
                        raise ValueError("ARCHIVE_MEMBER_LIMIT")
                    name = canonical_path(_fix_filename(entry))
                    if entry.is_dir() or Path(name).name.startswith("~$") or Path(name).suffix.lower() not in SUPPORTED_EXTS:
                        continue
                    if item.get("exclude_legacy_office") and is_legacy_office_file(name):
                        continue
                    if name.casefold() in seen:
                        raise ValueError("AMBIGUOUS_FILE")
                    seen.add(name.casefold())
                    additions[name.casefold()] = {"name": name, "archive": str(path), "member": entry.filename, "source_run_id": item["run_id"]}
                manifest.update(additions)
        except Exception as exc:
            errors.append({"source_run_id": item["run_id"], "code": type(exc).__name__, "scope": "archive"})
            manifest.clear()
    total_bytes, completed = 0, 0
    truncated = False
    with tempfile.TemporaryDirectory(prefix="asset-documents-") as temporary:
        directory = Path(temporary)
        cache = {}
        for item in manifest.values():
            if time.monotonic() - started > index_timeout - 2:
                errors.append({"code": "INDEX_TIMEOUT"})
                break
            name = item["name"]
            if re.search(r"账号|账户|口令|密码", name):
                continue
            try:
                with zipfile.ZipFile(item["archive"]) as archive:
                    content = archive.read(item["member"])
                digest = hashlib.sha256(content).hexdigest()
                cache_key = (digest, Path(name).suffix.lower())
                if cache_key not in cache:
                    source = directory / (digest + Path(name).suffix.lower())
                    output = directory / (digest + ".json")
                    source.write_bytes(content)
                    with OwnedProcess("parse", [str(source), name, str(output)]) as process:
                        process.wait(min(file_timeout, max(1, index_timeout - (time.monotonic() - started))))
                    cache[cache_key] = json.loads(output.read_text(encoding="utf-8"))
                parsed = cache[cache_key]
                file_blocks = parsed.get("blocks", [])
                if not any(block.get("content") for block in file_blocks):
                    errors.append({"file": name, "code": "NO_READABLE_TEXT", "source_run_id": item["source_run_id"]})
                for block in file_blocks:
                    if block.get("parse_error"):
                        errors.append({"file": name, "code": "PARSE_ERROR"})
                    if any(secret_key(header) for header in block.get("source_headers", [])) or any(secret_key(column.get("header", "")) for column in block.get("source_columns", [])):
                        continue
                    text = scrub(block.get("content", ""))
                    if len(text) > 200000:
                        text = text[:200000]
                        truncated = True
                    for offset in range(0, len(text), 1800):
                        segment = text[offset:offset + 2200]
                        total_bytes += len(segment.encode("utf-8"))
                        if total_bytes > 20 * 1024 * 1024 or len(blocks) >= 10000:
                            truncated = True
                            break
                        blocks.append({"path": scrub(name), "content": segment, "source_run_id": item["source_run_id"], "source_location": {**block.get("source_location", {}), "offset": offset}})
                completed += 1
            except Exception as exc:
                errors.append({"file": name, "source_run_id": item["source_run_id"], "code": type(exc).__name__})
            if total_bytes > 20 * 1024 * 1024 or len(blocks) >= 10000:
                break
    if len(errors) > 200:
        errors = errors[:200] + [{"code": "MORE_ERRORS"}]
    return {"blocks": blocks, "coverage": {"files": len(manifest), "completed": completed, "errors": errors, "truncated": truncated}}
