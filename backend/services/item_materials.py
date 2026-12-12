"""List and authorize files within one check item, without reading member bodies."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path, PurePosixPath
import unicodedata
import zipfile

from config import REVIEW_MAX_UPLOAD_BYTES, setting
from pipeline.domain_detector import _NUMBER_PREFIX_RE, normalize_dirname
from services import material_archive as documents, source_evidence as evidence
from services.evidence_comparison import _validate
from services.source_evidence import EvidencePreviewError as MaterialError


@dataclass(frozen=True)
class Archive:
    run_id: int
    run_no: int
    path: Path
    references: set[tuple[str, bool, bool]]
    issues: dict[str, str]


@dataclass(frozen=True)
class Scope:
    run_id: int
    run_no: int
    item_id: int
    item_name: str
    recheck: bool
    archives: list[Archive]


def _issues(data):
    result = {}
    for key, status in (("parse_warnings", "warning"), ("parse_errors", "error")):
        entries = data.get(key)
        for entry in entries if isinstance(entries, list) else ():
            path = entry.get("path") if isinstance(entry, dict) else entry
            if isinstance(path, str):
                result[path.replace("\\", "/")] = status
    return result


def snapshot(db, run_id, item_id):
    run, item = evidence._load_run_item(db, run_id, item_id)
    data = evidence._item_data(item)
    history = evidence._evidence_history(db, run, item, data)
    if not history or not history[-1].full:
        raise MaterialError("archive_missing", "审核基准链不完整，无法确定有效材料。")
    references = {row.id: set() for row in history}
    for field, entry in data["fields"].items():
        if not isinstance(entry, dict) or not evidence._clean_text(entry.get("evidence")):
            continue
        path = evidence._relative_source(evidence._clean_text(entry.get("source")))
        if path:
            resolved = evidence._resolve_origin(history, data.get("evidence_run_id"), field, entry, path, strict=True)
            if resolved:
                origin, target, exact = resolved
                references[origin.id].add((target.as_posix(), exact, True))
            else:
                # Historic reports can repeat a quotation across rounds without recording its origin.
                for row in history:
                    candidate = evidence._resolve_origin([row], None, field, entry, path)
                    if candidate:
                        _, target, exact = candidate
                        references[row.id].add((target.as_posix(), exact, False))
    archives = [Archive(row.id, row.run_no, evidence._archive_path(row.task),
                        references[row.id], _issues(row.report_item or {})) for row in history]
    return Scope(run.id, run.run_no, item.id, item.item_name, run.review_type == "recheck", archives)


def _folder(directories, members, name):
    # As in detect_domain, only a single unnumbered top-level directory is a wrapper.
    tops = {path.split("/", 1)[0] for path in directories}
    wrapper = next(iter(tops)) if len(tops) == 1 else ""
    prefix = wrapper + "/" if wrapper and not _NUMBER_PREFIX_RE.match(wrapper) else ""
    folders = set()
    for path in directories | {m["file"].rsplit("/", 1)[0] for m in members if "/" in m["file"]}:
        if path.startswith(prefix):
            folder = path[len(prefix):].split("/", 1)[0]
            if normalize_dirname(folder) == name:
                folders.add(prefix + folder + "/")
    if len(folders) > 1:
        raise MaterialError("source_ambiguous", "本轮存在多个同名检查项目录，无法确定材料归属。")
    return next(iter(folders), None)


def _references(members, references):
    paths = {m["file"] for m in members}
    result = {}
    for target, exact, certain in references:
        if exact:
            matches = [target] if target in paths else []
        else:
            suffix = "/" + target.casefold()
            matches = [path for path in paths if ("/" + path.casefold()).endswith(suffix)]
        if certain and len(matches) == 1:
            result[matches[0]] = True
        else:
            for path in matches:
                result.setdefault(path, None)
    return result


def _read_status(member):
    try:
        _validate(member)
    except MaterialError as exc:
        return exc.status
    if member["suffix"] not in {".docx", ".xlsx", ".pdf", ".txt"}:
        return "unsupported_format"
    return "ready"


def _scan(scope, archive, deadline):
    if archive.path.stat().st_size > setting("REVIEW_MAX_UPLOAD_BYTES", REVIEW_MAX_UPLOAD_BYTES):
        raise MaterialError("document_limit_exceeded", "原始档案超过读取上限。")
    directories = set()
    members = documents._scan_archive(archive.path.parent, {"path": str(archive.path), "run_id": archive.run_id},
                                      deadline, catalog_dirs=directories).values()
    folder = _folder(directories, members, scope.item_name)
    if not folder:
        return
    refs = _references(members, archive.references)
    for member in members:
        path = member["file"]
        if not path.startswith(folder):
            continue
        key = unicodedata.normalize("NFC", path[len(folder):]).casefold()
        member["run_no"] = archive.run_no
        member["referenced"] = refs.get(path, False)
        member["parse_status"] = archive.issues.get(path, "unknown")
        member["access"] = _read_status(member)
        yield key, member


def _versions(scope, deadline):
    active, previous = {}, {}
    try:
        for archive in scope.archives:
            evidence._remaining(deadline)
            for key, member in _scan(scope, archive, deadline):
                if key not in active:
                    active[key] = member
                    if len(active) > evidence.MAX_SOURCE_MEMBERS:
                        raise MaterialError("document_limit_exceeded", "检查项累计文件数超过读取上限。")
                elif active[key]["source_run_id"] == scope.run_id:
                    previous.setdefault(key, member)
    except documents.ArchiveGap as error:
        if str(error) == "ARCHIVE_LIMIT":
            raise MaterialError("document_limit_exceeded", "档案超出读取限制。") from None
        raise MaterialError("source_ambiguous", "档案成员路径冲突或不可用，无法确认材料。") from None
    except TimeoutError:
        raise MaterialError("service_unavailable", "读取档案超时。", 503) from None
    except (OSError, ValueError, zipfile.BadZipFile):
        raise MaterialError("archive_missing", "原始材料档案无法读取。") from None
    for key in sorted(active):
        yield active[key], previous.get(key)


def _binding(member):
    if member:
        return [member[k] for k in ("source_run_id", "file", "stamp", "ordinal", "identity")]


def _row(scope, member, base):
    binding = [scope.run_id, scope.item_id, _binding(member), _binding(base)]
    token = hashlib.sha256(json.dumps(binding).encode()).hexdigest()
    status = member["access"]
    md = "available" if status == "ready" else status
    if not evidence.EVIDENCE_MARKDOWN_ENABLED:
        md = "disabled"
    if member["suffix"] == ".txt" and status == "ready":
        status = "unsupported_format"
    parse = member["parse_status"]
    if member["access"] == "sensitive_source":
        parse = "restricted"
    elif member["access"] == "unsupported_format":
        parse = "unsupported"
    name = PurePosixPath(member["file"]).name
    return {
        "id": "mat_" + token, "file_name": name, "source_file_name": name, "path": member["file"],
        "evidence_run_id": member["source_run_id"], "evidence_run_no": member["run_no"],
        "inherited": member["source_run_id"] != scope.run_id, "referenced": member["referenced"],
        "status": status, "markdown_status": md, "parse_status": parse,
        "can_compare": bool(scope.recheck and md == "available" and base and base["access"] == "ready"),
    }


def listing(scope, deadline):
    return {
        "run_id": scope.run_id, "run_no": scope.run_no, "item_id": scope.item_id, "item_name": scope.item_name,
        "can_compare": scope.recheck and evidence.EVIDENCE_MARKDOWN_ENABLED,
        "materials": [_row(scope, member, base) for member, base in _versions(scope, deadline)],
    }


def resolve(scope, material_id, deadline, *, markdown=False, compare=False):
    if (markdown or compare) and not evidence.EVIDENCE_MARKDOWN_ENABLED:
        raise MaterialError("markdown_disabled", "正文阅读未启用。", 404)
    for member, base in _versions(scope, deadline):
        row = _row(scope, member, base)
        if row["id"] != material_id:
            continue
        status = row["markdown_status"] if markdown or compare else row["status"]
        if status not in {"ready", "available"}:
            raise MaterialError(status, "该材料受限、超过上限或不支持此展示方式。")
        source = evidence.EvidencePreviewSource(member["archive"], member["file"], None, True,
                                                member["stamp"], member["identity"])
        result = (source, member["source_run_id"], member["run_no"])
        if not compare:
            return result
        if not row["can_compare"]:
            raise MaterialError("comparison_unavailable", "该材料没有可供对比的前版。")
        # Already resolved by item-relative path. Never re-pair by basename or old folder number.
        chain = [{"id": m["source_run_id"], "run_no": m["run_no"], "path": str(m["archive"]),
                  "selected": {k: m[k] for k in ("file", "suffix", "identity", "ordinal", "stamp", "sensitive")}}
                 for m in (member, base)]
        chain[0]["base_run_no"] = scope.archives[1].run_no
        return (*result, chain)
    raise MaterialError("source_missing", "找不到该材料或档案已经变化，请刷新材料清单。", 404)
