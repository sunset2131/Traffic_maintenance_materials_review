"""Rebuildable search facts sourced only from current authoritative ledger rows."""
from datetime import datetime

from sqlalchemy import delete, select, text

from db.models import AssetFact, AssetIndex, AssetKey, ReviewRun
from services.asset_common import decode, encode, field
from services.asset_ledger.registry import allowed_tables
from services.asset_ledger.sync import ERROR_STATES
from services.review_domain_lock import lock_domain
from services.material_workbooks import TEMPLATE_VERSION

KINDS = {"system_profile": "system", "system_operations": "owner", "physical_host": "host", "cloud_host": "host", "os_device": "host", "database_server": "database", "filesystem_plan": "disk", "user_plan": "user", "os_host_account": "user", "middleware": "middleware", "interface": "interface", "k8s_service": "container", "certificate": "certificate"}


def build_current_ledger_assets(db, index):
    from services.asset_index import INDEX_VERSION, fact_keys
    if db.get_bind().dialect.name != "postgresql":
        return False
    latest = db.execute(text("SELECT id FROM review_runs WHERE system_id=:system AND coalesce(review_domain,domain)=:domain ORDER BY run_no DESC,id DESC LIMIT 1"), {"system": index.system_id, "domain": index.review_domain}).scalar_one_or_none()
    if latest != index.run_id:
        return False
    run = db.get(ReviewRun, index.run_id)
    report = decode(run.raw_report_json, {}) if run else {}
    current = report.get("template_version") == TEMPLATE_VERSION
    job_state = db.execute(text("SELECT status FROM asset.asset_ledger_sync_jobs WHERE run_id=:run"), {"run": index.run_id}).scalar_one_or_none() if current else None
    instances = db.execute(text("SELECT table_code,status FROM asset.asset_ledger_workbook_instances WHERE system_id=:system AND review_domain=:domain"), {"system": index.system_id, "domain": index.review_domain}).all()
    has_rows = db.execute(text("SELECT 1 FROM asset.asset_projection_jobs WHERE system_id=:system AND review_domain=:domain"), {"system": index.system_id, "domain": index.review_domain}).first()
    if not current and not instances and not has_rows:
        return False
    db.execute(delete(AssetFact).where(AssetFact.index_id == index.id))
    total, truncated = 0, False
    for code, item in allowed_tables(index.review_domain).items():
        if index.review_domain == "S-OS" and code == "os_device" and current and any(
                row.table_code in {"physical_host", "cloud_host"} and row.status == "ready" for row in instances):
            continue
        rows = db.execute(text(f'SELECT * FROM asset."{item["table"]}" WHERE system_id=:system AND review_domain=:domain AND record_status=\'active\' ORDER BY id LIMIT :limit'), {"system": index.system_id, "domain": index.review_domain, "limit": max(1, 10001 - total)}).mappings()
        for row in rows:
            if total >= 10000:
                truncated = True
                break
            data = {label: row[column] for label, column in item["fields"]}
            kind = KINDS.get(code, "asset")
            name = field(data, "域名", "中间件名称", "主机名", "名称", "服务名称", "接口名称", "用户名", "帐号名", "层级", "系统名称") or item["sheet"]
            source = {"source_run_id": row["source_run_id"], "review_run_id": index.run_id, "review_domain": index.review_domain,
                      "source_file": row["source_file"], "sheet": row["source_sheet"] or item["sheet"], "row_number": row["source_row_number"],
                      "extraction_status": "ledger", "table_code": code, "ledger_record_id": row["id"], "ledger_version": row["version"], "index_version": index.version}
            fact = AssetFact(index_id=index.id, source_run_id=row["source_run_id"] or index.run_id, kind=kind, name=str(name)[:1024], data_json=encode(data), source_json=encode(source))
            db.add(fact)
            db.flush()
            db.add_all(AssetKey(fact_id=fact.id, key_type=key_type, value=value) for key_type, value in fact_keys(kind, name, data) if value)
            total += 1
    previous = decode(index.coverage_json, {})
    index.coverage_json = encode({**previous, "projection_version": INDEX_VERSION, "authority": "asset_ledger", "facts": total, "truncated": truncated,
                                 "ledger_tables": {row.table_code: row.status for row in instances}})
    required = {"os_device", "os_host_account"} if index.review_domain == "S-OS" else {"system_profile"}
    state_map = {row.table_code: row.status for row in instances}
    if current and index.review_domain == "S-OS":
        required = {"system_profile", "os_host_account"}
    host_missing = current and index.review_domain == "S-OS" and not any(state_map.get(code) == "ready" for code in ("physical_host", "cloud_host"))
    validation_failed = current and any((item.get("workbook_validation") or {}).get("status") == "failed" for item in report.get("check_results", ()))
    index.assets_status = "partial" if (truncated or host_missing or validation_failed or current and job_state != "succeeded"
                                         or any(state_map.get(code) != "ready" for code in required)
                                         or any(row.status in ERROR_STATES for row in instances)) else "ready"
    index.updated_at = datetime.utcnow()
    return True


def refresh_projection(session_factory):
    from services.asset_index import build_assets, ensure_indexes
    with session_factory() as db:
        job = db.execute(text("SELECT system_id,review_domain,updated_at FROM asset.asset_projection_jobs ORDER BY updated_at LIMIT 1")).first()
        if job is None:
            return False
        lock_domain(db, job.system_id, job.review_domain)
        job = db.execute(text("SELECT system_id,review_domain,updated_at FROM asset.asset_projection_jobs WHERE system_id=:system AND review_domain=:domain FOR UPDATE SKIP LOCKED"), {"system": job.system_id, "domain": job.review_domain}).first()
        if job is None:
            return False
        run_id = db.execute(text("SELECT id FROM review_runs WHERE system_id=:system AND coalesce(review_domain,domain)=:domain ORDER BY run_no DESC,id DESC LIMIT 1"), {"system": job.system_id, "domain": job.review_domain}).scalar_one_or_none()
        if run_id:
            ensure_indexes(db, run_ids=[run_id])
            db.flush()
            index = db.scalar(select(AssetIndex).where(AssetIndex.run_id == run_id).with_for_update())
            index.version += 1
            build_assets(db, index)
        db.execute(text("DELETE FROM asset.asset_projection_jobs WHERE system_id=:system AND review_domain=:domain AND updated_at=:updated"), {"system": job.system_id, "domain": job.review_domain, "updated": job.updated_at})
        db.commit()
        return True
