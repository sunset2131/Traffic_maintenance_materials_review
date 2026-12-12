"""Compare two verified archive members inside the bounded evidence worker."""
from __future__ import annotations

import difflib
from pathlib import Path, PurePosixPath
import unicodedata
import zipfile

from config import REVIEW_MAX_UPLOAD_BYTES, setting
from services import material_archive as documents
from services import document_service_client as client
from services import source_evidence as evidence
from services.source_evidence import EvidencePreviewError as ReadingError


def _members(row, deadline):
    if not row["path"]:
        raise ReadingError("archive_missing", "对比所需的原始档案缺失，无法判断是否沿用。")
    path = Path(row["path"])
    if path.stat().st_size > setting("REVIEW_MAX_UPLOAD_BYTES", REVIEW_MAX_UPLOAD_BYTES):
        raise ReadingError("document_limit_exceeded", "档案超过读取上限。")
    return documents._scan_archive(path.parent, {"path": str(path), "run_id": row["id"]}, deadline)


def _validate(member):
    if member["sensitive"] or any(evidence.sensitive_member(n) for n in (member["identity"][0], member["file"])):
        raise ReadingError("sensitive_source", "账号及口令文件不提供正文对比。")
    if documents._member_error(member) or not evidence._relative_source(member["identity"][0]):
        raise ReadingError("source_missing", "对比来源不可读取。")
    if member["identity"][3] > client.UPLOAD_LIMIT:
        raise ReadingError("document_limit_exceeded", "材料超过文档服务读取限制。")


def _pair(source, comparison, deadline):
    chain = comparison["chain"]
    if "selected" in chain[0]:
        # Item catalogs already paired exact paths, possibly under different wrapper names.
        # _read_member verifies the stamp and member identity again on each opened descriptor.
        def selected(row):
            member = dict(row["selected"], archive=Path(row["path"]), source_run_id=row["id"])
            member["identity"] = tuple(member["identity"])
            member["stamp"] = tuple(member["stamp"])
            _validate(member)
            return member

        return selected(chain[1]), selected(chain[0])
    origin = next(row for row in chain if row["id"] == comparison["origin"])
    origin_members = _members(origin, deadline)
    with zipfile.ZipFile(source.archive) as archive:
        matches = evidence._matching_members(archive, source, deadline)
    if len(matches) != 1:
        raise ReadingError("source_ambiguous", "原件存在多个同名候选，无法配对。")
    name, info = matches[0]
    key = unicodedata.normalize("NFC", documents.canonical_path(name)).casefold()
    original = origin_members.get(key)
    if not original or original["identity"] != documents._identity(info):
        raise ReadingError("source_missing", "无法确认原件身份。")
    _validate(original)

    def lookup(row):
        members = origin_members if row is origin else _members(row, deadline)
        candidate = members.get(key)
        if candidate:
            _validate(candidate)
        return candidate

    current = lookup(chain[0])
    base = next((item for row in chain[1:] if (item := lookup(row))), None)
    return base, current


def changes(old, new):
    """Bound both the matching work and the amount sent to the DOM."""
    if max(old.count("\n"), new.count("\n")) > 30000:
        return {"lines": [], "limited": True}
    a, b = old.split("\n"), new.split("\n")
    prefix = 0
    while prefix < min(len(a), len(b)) and a[prefix] == b[prefix]:
        prefix += 1
    x, y = len(a), len(b)
    while x > prefix and y > prefix and a[x - 1] == b[y - 1]:
        x -= 1
        y -= 1
    coarse = (x - prefix) * (y - prefix) > 2_000_000
    if coarse:
        groups = [[("replace", 0, x - prefix, 0, y - prefix)]]
    else:
        groups = difflib.SequenceMatcher(None, a[prefix:x], b[prefix:y], autojunk=False).get_grouped_opcodes(2)

    lines = []
    limited = False

    def emit(left, right, text):
        nonlocal limited
        if len(text) > 500:
            limited = True
            text = text[:500] + "…"
        lines.append([left, right, text])

    for i in range(max(0, prefix - 2), prefix):
        emit(i + 1, i + 1, a[i])
    for group in groups:
        for tag, i, ii, j, jj in group:
            for k in range(i, ii):
                if len(lines) >= 400:
                    return {"lines": lines, "limited": True, "coarse": coarse}
                emit(prefix + k + 1, prefix + j + k - i + 1 if tag == "equal" else None, a[prefix + k])
            if tag != "equal":
                for k in range(j, jj):
                    if len(lines) >= 400:
                        return {"lines": lines, "limited": True, "coarse": coarse}
                    emit(None, prefix + k + 1, b[prefix + k])
    for k in range(min(2, len(a) - x)):
        emit(x + k + 1, y + k + 1, a[x + k])
    return {"lines": lines, "limited": limited, "coarse": coarse}


def compare(source, comparison, workspace, deadline, parse, authorize):
    chain = comparison["chain"]
    try:
        base, current = _pair(source, comparison, deadline)
        result = {
            "base_run_no": chain[0].get("base_run_no", chain[1]["run_no"]), "current_run_no": chain[0]["run_no"],
            "previous_run_no": next((r["run_no"] for r in chain if base and r["id"] == base["source_run_id"]), None),
        }
        if not current:
            if not base:
                raise ReadingError("source_missing", "未找到可比对的材料。")
            return {**result, "status": "inherited"}
        if not base:
            return {**result, "status": "no_baseline"}
        left, right = documents._read_member(base), documents._read_member(current)
    except documents.ArchiveGap:
        raise ReadingError("source_ambiguous", "档案成员冲突或档案发生变化，无法安全配对。") from None
    except TimeoutError:
        raise ReadingError("service_unavailable", "读取档案超时。", 503) from None
    if not left or not right:
        raise ReadingError("markdown_empty", "对比材料中存在空文件。")
    if left == right:
        return {**result, "status": "identical"}
    for pos, (side, member, data) in enumerate((("before", base, left), ("after", current, right))):
        path = workspace / (side + member["suffix"])
        path.write_bytes(data)
        authorize(pos)
        result[side] = parse(path, PurePosixPath(member["file"]).name, deadline)
    old, new = result["before"]["markdown"], result["after"]["markdown"]
    if old == new:
        return {**result, "status": "same_text"}
    return {**result, "status": "changed", **changes(old, new)}
