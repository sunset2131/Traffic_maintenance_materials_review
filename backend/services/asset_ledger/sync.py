"""Validate immutable workbook snapshots and synchronize fixed asset tables."""
from __future__ import annotations

import hashlib
import json
import logging
import unicodedata
from datetime import datetime

from sqlalchemy import select, text

from db.models import K8SWorkbookExtraction, ReviewRun, System, WorkbookExtraction
from services.asset_ledger.registry import NEW_OS_TABLES, REGISTRY_VERSION, TABLES, WORKBOOK_TABLES, normalize_header
from services.asset_ledger import validation
from services.domain_catalog import business_domain, rule_family, stored_review_domain
from services.review_domain_lock import lock_domain
from services.workbook_extraction_service import TEMPLATES, match_workbook_path, workbook_candidates
from services.material_workbooks import TEMPLATE_VERSION

logger = logging.getLogger(__name__)


class LedgerSyncError(Exception):
    def __init__(self, code: str, table_code: str | None = None):
        super().__init__(code)
        self.code = code
        self.table_code = table_code


ERROR_STATES = {"schema_mismatch", "validation_failed", "failed", "stale"}


class LedgerValidationError(LedgerSyncError):
    def __init__(self, problems, snapshot=None):
        super().__init__(problems[0]["code"], problems[0]["table_code"])
        self.detail = validation.summarize(problems)
        self.snapshot = snapshot


def _json(value, default):
    try:
        result = json.loads(value) if isinstance(value, str) else value
    except (TypeError, json.JSONDecodeError):
        return default
    return result if isinstance(result, type(default)) else default


def _audit(db, run: ReviewRun):
    category = stored_review_domain(run.review_domain, run.domain)
    values = {
        "app.operator": "系统审核导入",
        "app.source_system": "交维审核系统",
        "app.reason": f"导入审核轮次 {run.id} 的已验证材料快照",
        "app.request_id": f"asset-ledger-run-{run.id}",
        "app.source_type": "import",
        "app.expected_version": "",
    }
    for key, value in values.items():
        db.execute(text("SELECT set_config(:key, :value, true)"), {"key": key, "value": value})


def enqueue_sync(db, run: ReviewRun, *, force: bool = False):
    if db.get_bind().dialect.name != "postgresql":
        return None
    category = stored_review_domain(run.review_domain, run.domain)
    conflict = "status='pending', error_code=NULL, updated_at=now()" if force else "status = CASE WHEN asset.asset_ledger_sync_jobs.status = 'succeeded' THEN 'succeeded' ELSE 'pending' END, error_code = CASE WHEN asset.asset_ledger_sync_jobs.status = 'succeeded' THEN asset.asset_ledger_sync_jobs.error_code ELSE NULL END, updated_at = now()"
    result = db.execute(text(f"""
        INSERT INTO asset.asset_ledger_sync_jobs(system_id, review_domain, run_id, status, created_at, updated_at)
        VALUES (:system, :domain, :run, 'pending', now(), now())
        ON CONFLICT (run_id) DO UPDATE SET {conflict}
        RETURNING id, status
    """), {"system": run.system_id, "domain": category, "run": run.id}).mappings().one()
    return dict(result)


def claim_sync_job(session_factory):
    with session_factory() as db:
        row = db.execute(text("""
            SELECT id, run_id FROM asset.asset_ledger_sync_jobs
            WHERE status='pending'
            ORDER BY id
            LIMIT 1 FOR UPDATE SKIP LOCKED
        """)).first()
        if row is None:
            db.commit()
            return None
        db.execute(text("UPDATE asset.asset_ledger_sync_jobs SET status='building', attempt_count=attempt_count+1, error_code=NULL, updated_at=now() WHERE id=:id"), {"id": row.id})
        db.commit()
        return row.id, row.run_id


def run_sync_job(session_factory, job_id: int, run_id: int):
    with session_factory() as db:
        try:
            run = db.get(ReviewRun, run_id)
            if run is None:
                raise LedgerSyncError("REVIEW_RUN_NOT_FOUND")
            _audit(db, run)
            result = sync_run(db, run_id)
            has_errors = any(item.get("status") in ERROR_STATES for item in result.get("tables", []))
            db.execute(text("UPDATE asset.asset_ledger_sync_jobs SET status=:status, error_code=:error, updated_at=now() WHERE id=:id"), {"id": job_id, "status": "failed" if has_errors else "succeeded", "error": "TABLE_SYNC_ERRORS" if has_errors else None})
            db.execute(text("""
                INSERT INTO asset.asset_projection_jobs(system_id,review_domain,updated_at)
                VALUES (:system,:domain,clock_timestamp())
                ON CONFLICT(system_id,review_domain) DO UPDATE SET updated_at=EXCLUDED.updated_at
            """), {"system": result["system_id"], "domain": result["review_domain"]})
            db.commit()
            logger.info("asset_ledger_sync_finished job_id=%s run_id=%s status=%s", job_id, run_id, "failed" if has_errors else "succeeded")
        except LedgerSyncError as error:
            db.rollback()
            _finish_failed(session_factory, job_id, error.code)
            logger.warning("asset_ledger_sync_rejected job_id=%s run_id=%s code=%s table_code=%s", job_id, run_id, error.code, error.table_code)
        except Exception as error:
            db.rollback()
            _finish_failed(session_factory, job_id, "ASSET_LEDGER_SYNC_FAILED")
            logger.warning("asset_ledger_sync_failed job_id=%s run_id=%s error_type=%s", job_id, run_id, type(error).__name__)


def _finish_failed(session_factory, job_id: int, code: str):
    with session_factory() as db:
        db.execute(text("UPDATE asset.asset_ledger_sync_jobs SET status='failed', error_code=:code, updated_at=now() WHERE id=:id"), {"code": code, "id": job_id})
        db.commit()


def retry_sync_job(db, run_id: int):
    row = db.execute(text("UPDATE asset.asset_ledger_sync_jobs SET status='pending', error_code=NULL, updated_at=now() WHERE run_id=:run AND status IN ('failed','building') RETURNING id,status"), {"run": run_id}).mappings().first()
    if row:
        return dict(row)
    return None


def sync_run(db, run_id: int, *, domain_locked=False):
    run = db.get(ReviewRun, run_id)
    if run is None:
        raise LedgerSyncError("REVIEW_RUN_NOT_FOUND")
    if db.get_bind().dialect.name != "postgresql":
        raise LedgerSyncError("POSTGRESQL_REQUIRED")
    category = stored_review_domain(run.review_domain, run.domain)
    system = db.get(System, run.system_id)
    if system is None:
        raise LedgerSyncError("SYSTEM_NOT_FOUND")
    if not domain_locked:
        lock_domain(db, system.id, category)
    db.expire_all()
    run = db.get(ReviewRun, run_id)
    if run is None:
        raise LedgerSyncError("REVIEW_RUN_NOT_FOUND")
    system = db.get(System, run.system_id)
    if system is None:
        raise LedgerSyncError("SYSTEM_NOT_FOUND")
    _audit(db, run)
    workbook_rows = db.scalars(select(WorkbookExtraction).where(WorkbookExtraction.review_run_id == run.id)).all()
    by_kind = {row.workbook_type: row for row in workbook_rows}
    k8s_row = db.scalar(select(K8SWorkbookExtraction).where(K8SWorkbookExtraction.review_run_id == run.id))
    kinds = {"B": "BM", "M": "BM", "S": "S", "S-OS": "OS"}.get(category)
    if kinds is None:
        raise LedgerSyncError("UNSUPPORTED_DOMAIN")
    workbook_types = {"BM": {"assets": by_kind.get("assets"), "interfaces": by_kind.get("interfaces"), "k8s": k8s_row},
                      "S": {"assets": by_kind.get("assets"), "interfaces": by_kind.get("interfaces"), "k8s": k8s_row},
                      "OS": {"devices": by_kind.get("devices"), "accounts": by_kind.get("accounts")}}[kinds]
    assets = by_kind.get("assets")
    current = _json(run.raw_report_json, {}).get("template_version") == TEMPLATE_VERSION
    profile_source = by_kind.get("devices") if current and kinds == "OS" else assets
    profile_kind = "devices" if current and kinds == "OS" else "assets"
    assets_error = []
    if _current(profile_source, run) and _path_matches(run, profile_source, profile_kind):
        info = validation.find_sheet(_json(profile_source.comparison_json, []), "system_profile")
        assets_error = validation.inspect_table(info or {}, "system_profile",
                                                allowed_domains=_allowed_domains(run), strict=info is not None, current=current)
    all_results = []
    for workbook_kind, table_codes in WORKBOOK_TABLES.items():
        if workbook_kind not in workbook_types:
            continue
        snapshot = workbook_types[workbook_kind]
        if current and run.review_type == "recheck" and (snapshot is None or snapshot.status == "inherited"):
            continue
        if current and workbook_kind == "devices":
            table_codes = NEW_OS_TABLES
        for table_code in table_codes:
            item = TABLES[table_code]
            if category not in item["domains"]:
                continue
            instance = db.execute(text("SELECT last_synced_run_id, source_file FROM asset.asset_ledger_workbook_instances WHERE system_id=:system AND review_domain=:domain AND table_code=:table"), {"system": system.id, "domain": category, "table": table_code}).first()
            newer = instance.last_synced_run_id if instance else None
            previous = db.get(ReviewRun, newer) if newer else None
            if previous and (previous.run_no, previous.id) > (run.run_no, run.id):
                all_results.append({"table_code": table_code, "status": "skipped", "error_code": "NEWER_SNAPSHOT_EXISTS"})
                continue
            try:
                with db.begin_nested():
                    if current and table_code == "k8s_service":
                        embedded = validation.find_sheet(_json(getattr(assets, "comparison_json", None), []), table_code)
                        if _current(assets, run) and embedded and validation.inspect_table(embedded, table_code)["rows"]:
                            raise LedgerValidationError([validation.duplicate_k8s_finding()], assets)
                        state = _sync_sheet(db, system, run, snapshot, workbook_kind, table_code, current=True)
                    elif table_code == "k8s_service":
                        state = _sync_container(db, system, run, assets, snapshot, assets_error,
                                                instance.source_file if instance else None)
                    elif workbook_kind == profile_kind and assets_error and assets_error["violations"]:
                        raise LedgerValidationError(assets_error["violations"])
                    elif workbook_kind == profile_kind and assets_error and assets_error["schema_mismatch"]:
                        state = _set_instance(db, system.id, run, table_code, "schema_mismatch", snapshot, "系统信息", [], "HEADER_MISMATCH")
                    elif workbook_kind == profile_kind and table_code in {"system_profile", "system_operations"}:
                        state = _sync_system_info(db, system, run, snapshot, table_code, workbook_kind, current=current)
                    else:
                        state = _sync_sheet(db, system, run, snapshot, workbook_kind, table_code, current=current)
            except LedgerValidationError as error:
                state = _set_instance(db, system.id, run, table_code, "validation_failed", error.snapshot or snapshot,
                                      error.detail["violations"][0]["sheet"] or item["sheet"], [], error.code,
                                      error_detail=error.detail)
            except LedgerSyncError as error:
                state = _set_instance(db, system.id, run, table_code, "schema_mismatch", snapshot, item["sheet"], [], error.code)
            all_results.append({"table_code": table_code, **state})
    return {"run_id": run.id, "system_id": system.id, "review_domain": category, "tables": all_results}


def _current(snapshot, run):
    return snapshot is not None and snapshot.status == "ready" and snapshot.source_run_id == run.id


def _allowed_domains(run):
    report = _json(run.raw_report_json, {})
    if (not run.review_domain and str(run.domain).upper() == "BM") or report.get("asset_domain_policy") == "legacy_bm":
        return ("B", "M")
    return (business_domain(stored_review_domain(run.review_domain, run.domain)),)


def _sync_container(db, system, run, assets, standalone, assets_error, previous_source):
    code = "k8s_service"
    inner = validation.find_sheet(_json(getattr(assets, "sheets_json", None), []), code)
    separate = validation.find_sheet(_json(getattr(standalone, "sheets_json", None), []), code)
    inner_current = inner and _current(assets, run) and _path_matches(run, assets, "assets")
    separate_current = separate and _current(standalone, run) and _path_matches(run, standalone, "k8s")
    inner_rows = validation.inspect_table(inner, code)["rows"] if inner_current else []
    separate_rows = validation.inspect_table(separate, code)["rows"] if separate_current else []
    inner_schema_ok = inner_current and validation.header_fields(code, inner["headers"]) is not None
    separate_schema_ok = separate_current and validation.header_fields(code, separate["headers"]) is not None
    if inner_current and not inner_schema_ok and (inner_rows or not separate_schema_ok or not separate_rows):
        return _set_instance(db, system.id, run, code, "schema_mismatch", assets, inner["name"], [], "HEADER_MISMATCH")
    if separate_current and not separate_schema_ok:
        return _set_instance(db, system.id, run, code, "schema_mismatch", standalone, separate["name"], [], "HEADER_MISMATCH")
    if inner_rows and separate_rows:
        raise LedgerValidationError([validation.duplicate_k8s_finding()], assets)
    if separate_rows:
        return _sync_sheet_rows(db, system, run, code, standalone, separate["name"], separate["headers"], separate["rows"])
    if inner_current:
        if assets_error and assets_error["violations"]:
            raise LedgerValidationError(assets_error["violations"], assets)
        if assets_error and assets_error["schema_mismatch"]:
            return _set_instance(db, system.id, run, code, "schema_mismatch", assets, inner["name"], [], "HEADER_MISMATCH")
        if inner_rows or standalone is None or separate_current:
            return _sync_sheet_rows(db, system, run, code, assets, inner["name"], inner["headers"], inner["rows"])
    if standalone is not None:
        return _sync_sheet(db, system, run, standalone, "k8s", code)
    belongs_to_assets = previous_source and match_workbook_path(previous_source, TEMPLATES[stored_review_domain(run.review_domain, run.domain)]["assets"], "assets", fallback=True)
    if assets is not None and (inner or (belongs_to_assets and assets.status in {"inherited", "stale", "failed", "ambiguous"})):
        status = "stale" if assets.status in {"inherited", "stale"} else "failed" if assets.status in {"failed", "ambiguous"} else "schema_mismatch"
        return _set_instance(db, system.id, run, code, status, assets, inner and inner["name"], [],
                             assets.error_code or ("SOURCE_PATH_MISMATCH" if status == "schema_mismatch" else "SOURCE_NOT_CURRENT"))
    return _set_instance(db, system.id, run, code, "absent", None, None, [], None)


def _sync_system_info(db, system, run, snapshot, table_code, kind="assets", *, current=False):
    if not _current(snapshot, run):
        state = "stale" if snapshot and snapshot.status in {"inherited", "stale"} else "failed" if snapshot and snapshot.status in {"failed", "ambiguous"} else "absent"
        return _set_instance(db, system.id, run, table_code, state, snapshot, None, [],
                             getattr(snapshot, "error_code", None))
    if not _path_matches(run, snapshot, kind):
        return _set_instance(db, system.id, run, table_code, "schema_mismatch", snapshot, None, [], "SOURCE_PATH_MISMATCH")
    sheets = _json(snapshot.comparison_json, [])
    info = next((sheet for sheet in sheets if normalize_header(sheet.get("name")) == normalize_header("系统信息")), None)
    if info is None:
        return _set_instance(db, system.id, run, table_code, "schema_mismatch", snapshot, None, [], "SYSTEM_INFO_SHEET_MISSING")
    headers = info.get("headers") or []
    rows = info.get("rows") or []
    if table_code == "system_profile":
        selected = [row for row in rows if int(row.get("row_number", 0)) == 2]
    else:
        if not any(any(validation.is_effective_value(value) for value in row.get("values") or [])
                   for row in rows if row.get("row_number", 0) >= 4):
            return _set_instance(db, system.id, run, table_code, "absent", snapshot, "系统信息", [], None)
        header_rows = [
            row for row in rows
            if row.get("values") and normalize_header(row["values"][0]) == normalize_header("层级")
        ]
        if len(header_rows) != 1 or header_rows[0].get("row_number") != 4:
            return _set_instance(db, system.id, run, table_code, "schema_mismatch", snapshot, "系统信息", [], "HEADER_MISMATCH")
        selected = [row for row in rows if int(row.get("row_number", 0)) >= 5]
        headers = header_rows[0]["values"]
    return _sync_sheet_rows(db, system, run, table_code, snapshot, "系统信息", headers, selected, current=current)


def _sync_sheet(db, system, run, snapshot, workbook_kind, table_code, *, current=False):
    if snapshot is None:
        return _set_instance(db, system.id, run, table_code, "absent", None, None, [], None)
    if snapshot.status != "ready" or snapshot.source_run_id != run.id:
        state = "stale" if snapshot.status in {"stale", "inherited"} else "failed" if snapshot.status in {"failed", "ambiguous"} else "absent"
        return _set_instance(db, system.id, run, table_code, state, snapshot, None, [], getattr(snapshot, "error_code", None) or ("SOURCE_NOT_CURRENT" if state == "stale" else None))
    if not _path_matches(run, snapshot, workbook_kind):
        return _set_instance(db, system.id, run, table_code, "schema_mismatch", snapshot, None, [], "SOURCE_PATH_MISMATCH")
    sheets = _json(snapshot.sheets_json, [])
    sheet = validation.find_sheet(sheets, table_code)
    if sheet is None:
        return _set_instance(db, system.id, run, table_code, "absent", snapshot, None, [], None)
    return _sync_sheet_rows(db, system, run, table_code, snapshot, sheet.get("name"), sheet.get("headers") or [], sheet.get("rows") or [], current=current)


def _sync_sheet_rows(db, system, run, table_code, snapshot, sheet_name, headers, rows, *, current=False):
    fields = validation.header_fields(table_code, headers, current=current)
    if fields is None:
        return _set_instance(db, system.id, run, table_code, "schema_mismatch", snapshot, sheet_name, [], "HEADER_MISMATCH")
    return _sync_rows(db, system, run, table_code, snapshot, sheet_name, headers, rows, fields, current=current)


def _path_matches(run, snapshot, kind):
    expected = TEMPLATES[stored_review_domain(run.review_domain, run.domain)][kind]
    source = str(snapshot.source_file or "")
    if _json(run.raw_report_json, {}).get("template_version") == TEMPLATE_VERSION:
        return workbook_candidates(source.replace("\\", "/"), rule_family(stored_review_domain(run.review_domain, run.domain)), kind) == "new"
    return match_workbook_path(source, expected, kind) or match_workbook_path(source, expected, kind, fallback=True)


def _headers_match(actual, fields):
    expected = expected_headers_for(fields)
    normalized = [_normalize_expected(value) for value in actual]
    while normalized and not normalized[-1]:
        normalized.pop()
    if normalized and normalized[0] == normalize_header("分类") and not expected[0]:
        normalized[0] = ""
    return tuple(normalized) == expected and len(set(normalized)) == len(normalized)


def expected_headers_for(fields):
    return tuple(_normalize_expected(label) for label, _ in fields)


def _normalize_expected(value):
    text_value = normalize_header(value)
    text_value = text_value.replace("（选填）", "").replace("(选填)", "")
    return text_value


def _sync_rows(db, system, run, table_code, snapshot, sheet_name, headers, rows, fields=None, *, current=False):
    item = TABLES[table_code]
    fields = fields or item["fields"]
    imported = {}
    prepared = []
    violations = []
    allowed_domains = _allowed_domains(run) if table_code == "system_profile" else None
    for row in rows:
        row_number = int(row.get("row_number") or 0)
        values = list(row.get("values") or [])
        if validation.is_example_row(values):
            continue
        business = {column: None for _, column in item["fields"]}
        if any(value is not None and str(value).strip() for value in values[len(fields):]):
            raise LedgerSyncError("ROW_WIDTH_MISMATCH", table_code)
        for index, (header, column) in enumerate(fields):
            if _credential_header(header):
                raise LedgerSyncError("CREDENTIAL_FIELD_FORBIDDEN", table_code)
            raw = values[index] if index < len(values) else None
            if isinstance(raw, dict):
                raise LedgerSyncError("FORMULA_WITHOUT_CACHED_VALUE", table_code)
            business[column] = _string_value(raw)
        if validation.is_ignorable_row(table_code, values, business, current=current):
            continue
        problems, _ = validation.validate_record(table_code, business, sheet=sheet_name, row_number=row_number,
                                                allowed_domains=allowed_domains, current=current)
        if problems:
            violations.extend(problems)
            continue
        row_hash = hashlib.sha256(_canonical_json(business).encode("utf-8")).hexdigest()
        key, quality = _key(table_code, business, run, row_number, row_hash)
        if quality == "business":
            key = db.execute(text("SELECT asset.business_key(:code,CAST(:data AS jsonb))"), {"code": table_code, "data": _canonical_json(business)}).scalar_one()
        if key in imported:
            if current and table_code == "os_host_account":
                violations.append(validation.duplicate_business_key_finding(table_code, sheet_name, row_number, imported[key]))
                continue
            raise LedgerSyncError("DUPLICATE_BUSINESS_KEY", table_code)
        imported[key] = row_number
        prepared.append((key, quality, row_number, row_hash, business))
    if violations:
        raise LedgerValidationError(violations, snapshot)
    if current and not prepared:
        return _set_instance(db, system.id, run, table_code, "absent", snapshot, sheet_name, [], None)

    table_sql = f'asset."{item["table"]}"'
    db_columns = [column for _, column in item["fields"]]
    if current:
        present_columns = {column for _, column in fields}
        db_columns = [column for column in db_columns if column in present_columns]
    if table_code == "system_profile":
        db_columns = [column for column in db_columns if column != "system_name"] + ["system_name"]
    active_keys = []
    for key, quality, row_number, row_hash, business in prepared:
        existing = db.execute(text(f"SELECT id, version FROM {table_sql} WHERE system_id=:system AND review_domain=:domain AND record_key=:key FOR UPDATE"), {"system": system.id, "domain": stored_review_domain(run.review_domain, run.domain), "key": key}).first()
        metadata = {"record_key": key, "record_key_quality": quality, "source_extraction_id": snapshot.id,
                    "source_run_id": snapshot.source_run_id, "source_file": snapshot.source_file,
                    "source_sheet": sheet_name, "source_row_number": row_number, "source_row_hash": row_hash}
        data = {**business, **metadata, "system_id": system.id, "review_domain": stored_review_domain(run.review_domain, run.domain)}
        if existing:
            assignments = ",".join(f'"{column}"=:{column}' for column in db_columns + list(metadata))
            db.execute(text(f"UPDATE {table_sql} SET {assignments},record_status='active' WHERE id=:id"), {**data, "id": existing.id})
        else:
            columns = ["system_id", "review_domain", *db_columns, *metadata]
            binds = ",".join(f":{column}" for column in columns)
            quoted = ",".join(f'"{column}"' for column in columns)
            db.execute(text(f"INSERT INTO {table_sql} ({quoted}) VALUES ({binds})"), data)
        active_keys.append(key)

    domain = stored_review_domain(run.review_domain, run.domain)
    params = {"system": system.id, "domain": domain, "run": run.id}
    scope = "system_id=:system AND review_domain=:domain AND record_status='active'"
    if active_keys:
        binds = []
        for index, key in enumerate(active_keys):
            name = f"key_{index}"
            params[name] = key
            binds.append(f":{name}")
        scope += f" AND record_key NOT IN ({','.join(binds)})"
    if not current or run.review_type != "recheck":
        db.execute(text(f"UPDATE {table_sql} SET record_status='inactive' WHERE {scope}"), params)
    status = "ready" if prepared or not rows else "ready"
    signature = hashlib.sha256(_canonical_json([_normalize_expected(value) for value in headers]).encode()).hexdigest()
    return _set_instance(db, system.id, run, table_code, status, snapshot, sheet_name, prepared, None, signature)


def _set_instance(db, system_id, run, table_code, status, snapshot, sheet_name, rows, error_code, signature=None, error_detail=None):
    existing = db.execute(text("SELECT first_seen_run_id FROM asset.asset_ledger_workbook_instances WHERE system_id=:system AND review_domain=:domain AND table_code=:table"), {"system": system_id, "domain": stored_review_domain(run.review_domain, run.domain), "table": table_code}).first()
    first_seen = existing.first_seen_run_id if existing else run.id
    db.execute(text("""
        INSERT INTO asset.asset_ledger_workbook_instances(system_id,review_domain,table_code,status,source_run_id,source_extraction_id,source_file,source_sheet,header_signature,registry_version,first_seen_run_id,last_synced_run_id,row_count,error_code,error_detail_json,updated_at)
        VALUES (:system,:domain,:table,:status,:source_run,:extraction,:file,:sheet,:signature,:registry,:first_seen,:last_synced,:count,:error,:detail,now())
        ON CONFLICT(system_id,review_domain,table_code) DO UPDATE SET status=EXCLUDED.status,source_run_id=EXCLUDED.source_run_id,source_extraction_id=EXCLUDED.source_extraction_id,source_file=EXCLUDED.source_file,source_sheet=EXCLUDED.source_sheet,header_signature=EXCLUDED.header_signature,registry_version=EXCLUDED.registry_version,last_synced_run_id=COALESCE(EXCLUDED.last_synced_run_id,asset.asset_ledger_workbook_instances.last_synced_run_id),row_count=EXCLUDED.row_count,error_code=EXCLUDED.error_code,error_detail_json=EXCLUDED.error_detail_json,updated_at=now()
    """), {"system": system_id, "domain": stored_review_domain(run.review_domain, run.domain), "table": table_code,
            "status": status, "source_run": getattr(snapshot, "source_run_id", None), "extraction": getattr(snapshot, "id", None),
            "file": getattr(snapshot, "source_file", None), "sheet": sheet_name, "signature": signature,
            "registry": REGISTRY_VERSION, "first_seen": first_seen, "last_synced": run.id if status == "ready" else None,
            "count": len(rows) if status == "ready" else 0, "error": error_code,
            "detail": _canonical_json(error_detail) if error_detail else None})
    return {"status": status, "row_count": len(rows) if status == "ready" else 0,
            "error_code": error_code, "error_detail": error_detail}


def _key(table_code, values, run, row_number, row_hash):
    if validation.business_identity(table_code, values) is not None:
        return None, "business"
    payload = _canonical_json([TABLES[table_code]["table"], run.id, row_number, row_hash])
    return hashlib.sha256(payload.encode()).hexdigest(), "source_row"


def _is_certificate_example(values):
    return validation.is_ignorable_row("certificate", values, validation.map_row(TABLES["certificate"]["fields"], values))


def _credential_header(value):
    normalized = normalize_header(value)
    return any(word in normalized for word in ("密码", "口令", "password", "secret", "token"))


def _string_value(value):
    if value is None:
        return None
    result = str(value).strip()
    return result or None


def _canonical_json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
