"""Versioned asset projections; no original report or workbook is modified."""
from __future__ import annotations

import re
from collections import Counter
from datetime import datetime
from itertools import islice

from sqlalchemy import delete, insert, select
from sqlalchemy.orm import load_only

from db.models import AssetDocumentBlock, AssetDocumentTerm, AssetFact, AssetIndex, AssetKey, K8SWorkbookExtraction, ReviewRun, WorkbookExtraction
from services.asset_common import decode, encode, field, ip_keys, normalize, scrub, secret_key, vendor_field, vendor_name
from services.domain_catalog import stored_review_domain
from services.review_domain_state import latest_run_ids, run_domain_condition

INDEX_VERSION = 6
DOCUMENT_BYTE_LIMIT = 20 * 1024 * 1024
DOCUMENT_BLOCK_LIMIT = 10000
DOCUMENT_TERM_LIMIT = 200000
DOCUMENTS_READABLE = ("ready", "partial")
KINDS = {"物理主机清单": "host", "云主机清单": "host", "数据库及特殊服务器": "database", "交维设备清单": "host", "中间件清单": "middleware", "证书清单": "certificate", "文件系统规划": "disk", "接口信息": "interface", "用户规划": "user"}
KINDS.update(dict.fromkeys(("容器资产清单", "容器K8S资产清单"), "container"))


INDEX_LOCK_KEY = 713041920


def begin_asset_write(db):
    from sqlalchemy import text
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": INDEX_LOCK_KEY})
    else:
        db.execute(text("BEGIN IMMEDIATE"))


def run_columns():
    return load_only(ReviewRun.id, ReviewRun.system_id, ReviewRun.run_no, ReviewRun.review_type, ReviewRun.domain, ReviewRun.review_domain)


def ensure_indexes(db, system_id=None, run_ids=None):
    query = select(ReviewRun).options(run_columns())
    if system_id is not None:
        query = query.where(ReviewRun.system_id == system_id)
    if run_ids is not None:
        query = query.where(ReviewRun.id.in_(run_ids))
    query = query.where(~ReviewRun.id.in_(select(AssetIndex.run_id)))
    added = []
    for run in db.scalars(query.order_by(ReviewRun.id).limit(100)):
        index = AssetIndex(run_id=run.id, system_id=run.system_id, review_domain=stored_review_domain(run.review_domain, run.domain), version=INDEX_VERSION)
        db.add(index)
        added.append(run.id)
    return added


def visible_indexes(db, system_id=None, review_domain=None, run_ids=None):
    query = select(AssetIndex).join(ReviewRun, ReviewRun.id == AssetIndex.run_id)
    if system_id is not None:
        query = query.where(AssetIndex.system_id == system_id)
    if run_ids:
        query = query.where(AssetIndex.run_id.in_(run_ids))
    else:
        from sqlalchemy import case, func
        category = func.coalesce(ReviewRun.review_domain, ReviewRun.domain)
        canonical = case((category == "BM", "B"), (category == "OS", "S-OS"), else_=category)
        ranked = select(ReviewRun.id.label("id"), func.row_number().over(partition_by=(ReviewRun.system_id, canonical), order_by=(ReviewRun.run_no.desc(), ReviewRun.id.desc())).label("position")).subquery()
        query = query.where(AssetIndex.run_id.in_(select(ranked.c.id).where(ranked.c.position == 1)))
    if review_domain and review_domain != "all":
        query = query.where(AssetIndex.review_domain == review_domain)
    return list(db.scalars(query))


def workbook_is_current(db, run, row):
    if row.status == "ready":
        return True
    if row.status != "inherited":
        return False
    if run.review_type not in {"recheck", "force_pass"}:
        return False
    category = stored_review_domain(run.review_domain, run.domain)
    boundary = db.scalar(select(ReviewRun).options(run_columns()).where(ReviewRun.system_id == run.system_id, run_domain_condition(category), ReviewRun.run_no <= run.run_no, ReviewRun.review_type == "full").order_by(ReviewRun.run_no.desc()).limit(1))
    source = db.get(ReviewRun, row.source_run_id) if row.source_run_id else None
    return bool(source and (boundary is None or source.run_no >= boundary.run_no))


def row_data(headers, values):
    data = {}
    for position, value in enumerate(values):
        header = str(headers[position] or "").strip() if position < len(headers) else ""
        if not header or secret_key(header):
            continue
        key = header if header not in data else f"{header} [{position + 1}]"
        data[key] = scrub(value)
    return data


def workbook_sheets(workbook):
    sheets = list(decode(workbook.sheets_json, []))
    if getattr(workbook, "workbook_type", None) == "assets":
        sections = decode(workbook.summary_input_json, [])
        for section in sections if isinstance(sections, list) else []:
            if isinstance(section, dict) and section.get("section") == "operations":
                sheets.append({"name": "系统信息·运维层级", "headers": section.get("headers", []), "rows": [{"row_number": None, "values": values} for values in section.get("rows", [])]})
            elif isinstance(section, dict) and section.get("section") == "system":
                sheets.append({"name": "系统信息·基本信息", "headers": section.get("headers", []), "rows": [{"row_number": None, "values": values} for values in section.get("rows", [])]})
    return sheets


def fact_keys(kind, name, data):
    keys = {("name", normalize(name)[:512])}
    for header, value in data.items():
        normalized = normalize(header)
        if vendor_field(header) and value not in (None, ""):
            keys.add(("vendor", vendor_name(value)[:512]))
        if re.search(r"负责人|主管|联系人|姓名|维护人员", header):
            for token in re.split(r"[\s,，;；/、&()（）:：|]+", str(value or "")):
                if token and len(token) <= 128 and not re.search(r"\d|@", token):
                    keys.add(("person", normalize(token)))
        if ("ip" in normalized and not any(word in normalized for word in ("网段", "外接存储ip"))) or normalized in {"服务器", "主机", "主机名", "名称", "服务器名称", "主机名/主机组"}:
            keys.update(("ip", address) for address in ip_keys(value))
        if normalized in {"主机名", "名称", "服务器", "服务器名称", "主机名/主机组"}:
            for token in re.split(r"[,，;；、\n]+", str(value or "")):
                token = normalize(token)
                if token and not ip_keys(token):
                    keys.add(("host", token[:512]))
    return keys


def build_assets(db, index):
    from services.asset_ledger.projection import build_current_ledger_assets
    from services.asset_ledger import validation
    if build_current_ledger_assets(db, index):
        return
    run = db.get(ReviewRun, index.run_id)
    if run is None:
        return
    db.execute(delete(AssetFact).where(AssetFact.index_id == index.id))
    states, total = {}, 0
    rows = list(db.scalars(select(WorkbookExtraction).where(WorkbookExtraction.review_run_id == run.id)))
    rows += list(db.scalars(select(K8SWorkbookExtraction).where(K8SWorkbookExtraction.review_run_id == run.id)))
    container_sources = {
        getattr(workbook, "workbook_type", "k8s")
        for workbook in rows if workbook_is_current(db, run, workbook)
        for sheet in workbook_sheets(workbook)
        if validation.is_k8s_sheet_name(sheet.get("name")) and validation.inspect_table(sheet, "k8s_service")["rows"]
    }
    for workbook in rows:
        workbook_type = getattr(workbook, "workbook_type", "k8s")
        current = workbook_is_current(db, run, workbook)
        states[workbook_type] = {"status": workbook.status, "usable": current, "source_run_id": workbook.source_run_id}
        if not current:
            continue
        for sheet in workbook_sheets(workbook):
            kind = "user" if workbook_type == "accounts" else KINDS.get(sheet.get("name"), "owner" if sheet.get("name") == "系统信息·运维层级" else "system" if sheet.get("name") == "系统信息·基本信息" else "container" if workbook_type == "k8s" else "asset")
            if sheet.get("name") in {"系统信息", "填写说明"}:
                continue
            if kind == "container":
                if len(container_sources) > 1:
                    continue
                checked = validation.inspect_table(sheet, "k8s_service")
                if checked["violations"]:
                    continue
            for record in sheet.get("rows", []):
                data = row_data(sheet.get("headers", []), record.get("values", []))
                if not any(value not in (None, "") for value in data.values()):
                    continue
                if any(re.search(r"示例|模板示范|api\.systema\.com|获取用户信息接口", str(value or ""), re.I) for value in data.values()):
                    continue
                name = field(data, "域名", "帐号名", "账号名", "用户名", "账号", "帐号", "中间件名称", "主机名", "名称", "服务名称", "接口名称", "设备名称", "层级") or sheet.get("name", "资产")
                source = {"source_run_id": workbook.source_run_id, "review_run_id": run.id, "review_domain": index.review_domain, "source_file": workbook.source_file, "sheet": sheet.get("name"), "row_number": record.get("row_number"), "extraction_status": workbook.status, "index_version": index.version}
                if kind == "owner":
                    source["sheet"], source["section"] = "系统信息", "运维层级（历史提取片段未保留原行号）"
                elif kind == "system":
                    source["sheet"], source["section"] = "系统信息", "基本信息（历史提取片段未保留原行号）"
                fact = AssetFact(index_id=index.id, source_run_id=workbook.source_run_id or run.id, kind=kind, name=str(name)[:1024], data_json=encode(data), source_json=encode(source))
                db.add(fact)
                db.flush()
                for key_type, value in fact_keys(kind, name, data):
                    if value:
                        db.add(AssetKey(fact_id=fact.id, key_type=key_type, value=value))
                total += 1
                if total >= 10000:
                    index.assets_status = "partial"
                    previous = decode(index.coverage_json, {})
                    index.coverage_json = encode({**previous, "projection_version": INDEX_VERSION, "workbooks": states, "facts": total, "truncated": True})
                    index.updated_at = datetime.utcnow()
                    return
    index.assets_status = "ready" if len(container_sources) <= 1 and states and all(state["usable"] for state in states.values()) else "partial"
    previous = decode(index.coverage_json, {})
    previous.pop("truncated", None)
    index.coverage_json = encode({**previous, "projection_version": INDEX_VERSION, "workbooks": states, "facts": total})
    index.updated_at = datetime.utcnow()


def terms(text):
    text = str(text).casefold()
    result = set(re.findall(r"[a-z0-9_./:-]{2,128}", text))
    for word in re.findall(r"[\u4e00-\u9fff]+", text):
        result.update(word[position:position + width] for width in (2, 3, 4) for position in range(max(0, len(word) - width + 1)))
    return sorted(result)[:256]


def prepare_documents(blocks, coverage):
    prepared, retained, skipped = [], Counter(), set()
    term_count, byte_count = 0, 0
    members = [{**member} for member in coverage.get("members", [])]
    coverage = {"errors": [], "truncated": False, **coverage}
    for block in blocks:
        content = scrub(block["content"])
        if not content:
            continue
        path = scrub(block["path"])[:1024]
        source = (block["source_run_id"], path)
        size = len(content.encode("utf-8"))
        vocabulary = terms(content + " " + path) if not skipped else ()
        if (skipped or term_count + len(vocabulary) > DOCUMENT_TERM_LIMIT or byte_count + size > DOCUMENT_BYTE_LIMIT
                or len(prepared) >= DOCUMENT_BLOCK_LIMIT):
            coverage["truncated"] = True
            skipped.add(source)
            continue
        prepared.append(({
            "source_run_id": source[0], "file_path": path, "content": content,
            "location_json": encode(scrub(block.get("source_location", {}))),
        }, vocabulary))
        term_count += len(vocabulary)
        byte_count += size
        retained[source] += 1
    for member in members:
        source = (member["source_run_id"], member.get("file"))
        if source in skipped:
            member.update(status="truncated", blocks=retained[source])
    if "members" in coverage:
        coverage["members"] = members
    coverage.update(blocks=len(prepared), bytes=byte_count, terms=term_count,
                    source_run_ids=sorted({run_id for run_id, _ in retained}))
    return prepared, coverage


def replace_documents(db, index, prepared, coverage):
    db.execute(delete(AssetDocumentBlock).where(AssetDocumentBlock.index_id == index.id))
    if prepared:
        rows = [AssetDocumentBlock(index_id=index.id, **block) for block, _ in prepared]
        db.add_all(rows)
        db.flush()
        vocabularies = (
            {"block_id": row.id, "value": term}
            for row, (_, vocabulary) in zip(rows, prepared, strict=True)
            for term in vocabulary
        )
        while batch := list(islice(vocabularies, 2000)):
            db.execute(insert(AssetDocumentTerm).values(batch))
    previous = decode(index.coverage_json, {})
    previous.pop("documents_attempt", None)
    status = "partial" if coverage.get("errors") or coverage.get("truncated") else "ready"
    return status, encode({**previous, "documents": coverage})


def publish_documents(db, index, blocks, coverage):
    """Replace a snapshot inside the caller's transaction."""
    prepared, coverage = prepare_documents(blocks, coverage)
    index.documents_status, index.coverage_json = replace_documents(db, index, prepared, coverage)
    index.status = "ready"
    index.updated_at = datetime.utcnow()


def document_snapshot_status(index):
    if index.documents_status == "failed":
        published = decode(index.coverage_json, {}).get("documents")
        if isinstance(published, dict):
            return "partial" if published.get("errors") or published.get("truncated") else "ready"
    return index.documents_status


def index_states(db, system_id=None, review_domain=None, run_ids=None):
    indexes = visible_indexes(db, system_id, review_domain, run_ids)
    result = [{"index_id": index.id, "system_id": index.system_id, "review_run_id": index.run_id, "review_domain": index.review_domain, "assets_status": index.assets_status, "documents_status": document_snapshot_status(index), "coverage": decode(index.coverage_json, {}), "error_code": index.error_code} for index in indexes]
    source_ids = {state.get("source_run_id") for item in result for state in item["coverage"].get("workbooks", {}).values() if state.get("source_run_id")}
    existing = set(db.scalars(select(ReviewRun.id).where(ReviewRun.id.in_(source_ids))))
    for item in result:
        if any(state.get("source_run_id") not in existing for state in item["coverage"].get("workbooks", {}).values() if state.get("usable") and state.get("source_run_id")):
            item["assets_status"] = "partial"
            item["error_code"] = "ASSET_SOURCE_DELETED"
    document_sources = {identifier for item in result for identifier in item["coverage"].get("documents", {}).get("source_run_ids", [])}
    available_sources = set(db.scalars(select(ReviewRun.id).where(ReviewRun.id.in_(document_sources))))
    for item in result:
        if set(item["coverage"].get("documents", {}).get("source_run_ids", [])) - available_sources:
            item["documents_status"] = "partial"
            item["error_code"] = "ASSET_SOURCE_DELETED"
    query = select(ReviewRun).options(run_columns())
    if system_id:
        query = query.where(ReviewRun.system_id == system_id)
    if run_ids:
        query = query.where(ReviewRun.id.in_(run_ids))
    elif system_id:
        query = query.where(ReviewRun.id.in_(latest_run_ids(system_id, review_domain if review_domain != "all" else None)))
    else:
        from sqlalchemy import case, func
        category = func.coalesce(ReviewRun.review_domain, ReviewRun.domain)
        canonical = case((category == "BM", "B"), (category == "OS", "S-OS"), else_=category)
        ranked = select(ReviewRun.id.label("id"), func.row_number().over(partition_by=(ReviewRun.system_id, canonical), order_by=(ReviewRun.run_no.desc(), ReviewRun.id.desc())).label("position")).subquery()
        query = query.where(ReviewRun.id.in_(select(ranked.c.id).where(ranked.c.position == 1)))
    known = {index.run_id for index in indexes}
    for run in db.scalars(query):
        if review_domain and review_domain != "all" and stored_review_domain(run.review_domain, run.domain) != review_domain:
            continue
        if run.id not in known:
            result.append({"system_id": run.system_id, "review_run_id": run.id, "review_domain": stored_review_domain(run.review_domain, run.domain), "assets_status": "pending", "documents_status": "pending"})
    return result
