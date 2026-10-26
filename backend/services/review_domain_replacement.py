"""Remove a source domain only inside the target review publication transaction."""
import logging

from sqlalchemy import delete, select, text, update

from db import handover_models
from db.models import Base, ReviewRun, ReviewTask, ReviewUpload
from services.asset_ledger.registry import TABLES
from services.review_domain_state import run_domain_condition
from services.review_domain_lock import lock_domain, try_lock_domain_mail
from services.review_store import _refresh_system_domain_state

logger = logging.getLogger(__name__)

REFERENCE_COLUMNS = {"base_run_id", "source_run_id", "summary_source_run_id", "source_draft_id",
                     "profile_id", "root_delivery_id", "parent_delivery_id", "related_delivery_id"}
OWNED_TABLES = {
    "review_runs", "review_tasks", "review_uploads", "review_items", "review_notifications",
    "review_milestone_summaries", "workbook_extractions", "k8s_workbook_extractions",
    "asset_indexes", "asset_facts", "asset_keys", "asset_document_blocks", "asset_document_terms",
    "system_information_profiles", "handover_email_drafts", "handover_email_recipients",
    "handover_email_attachments", "handover_email_inline_images", "handover_recipient_import_previews",
    "handover_email_deliveries", "handover_email_delivery_events", "handover_email_delivery_recipients",
}


def remove_source_domain(db, system, source_domain, *, current_task_id, error_type):
    lock_domain(db, system.id, source_domain)
    if not try_lock_domain_mail(db, system.id, source_domain):
        raise error_type("REVIEW_DOMAIN_EMAIL_BUSY", "源材料域正在发送审核邮件，请稍后重新提交。")
    run_ids = set(db.scalars(select(ReviewRun.id).where(
        ReviewRun.system_id == system.id, run_domain_condition(source_domain),
    )))
    pending_mail = db.scalar(select(handover_models.HandoverEmailDelivery.id).join(
        handover_models.HandoverEmailDraft,
        handover_models.HandoverEmailDelivery.draft_id == handover_models.HandoverEmailDraft.id,
    ).where(handover_models.HandoverEmailDraft.review_run_id.in_(run_ids),
            handover_models.HandoverEmailDelivery.status == "pending").limit(1))
    if pending_mail is not None:
        raise error_type("REVIEW_DOMAIN_EMAIL_BUSY", "源材料域存在发送中或待对账的邮件，请处理后重新提交。")
    selected = {"review_runs": run_ids}
    for model in (ReviewTask, ReviewUpload):
        category = model.requested_review_domain
        legacy = model.requested_domain
        legacy_names = {"B": ("B", "BM"), "S-OS": ("S-OS", "OS")}.get(source_domain, (source_domain,))
        query = select(model.id).where(model.system_id == system.id,
                                      (category == source_domain) | (category.is_(None) & legacy.in_(legacy_names)))
        if model is ReviewTask:
            query = query.where(model.id != current_task_id)
        selected[model.__tablename__] = set(db.scalars(query))
    tables = {table.name: table for table in Base.metadata.sorted_tables if table.schema is None and table.name in OWNED_TABLES}
    edges = [(table, column, foreign_key.column.table.name) for table in tables.values()
             for column in table.columns for foreign_key in column.foreign_keys]
    changed = True
    while changed:
        changed = False
        for table, column, parent in edges:
            if parent not in selected or column.name in REFERENCE_COLUMNS:
                continue
            found = set(db.scalars(select(table.c.id).where(column.in_(selected[parent]))))
            existing = selected.setdefault(table.name, set())
            if found - existing:
                existing.update(found)
                changed = True
    paths = set()
    object_ids = set()
    for name in ("handover_email_attachments", "handover_email_inline_images"):
        table = tables[name]
        object_ids.update(db.scalars(select(table.c.content_object_id).where(table.c.id.in_(selected.get(name, set())))))
    for table_name, names in {"review_tasks": ("source_file_path",), "review_uploads": ("source_file_path", "temp_file_path")}.items():
        table = tables[table_name]
        for name in names:
            paths.update(value for value in db.scalars(select(table.c[name]).where(table.c.id.in_(selected[table_name]))) if value)
    if db.get_bind().dialect.name == "postgresql":
        _remove_ledger(db, system.id, source_domain, current_task_id)
    for table, column, parent in edges:
        if parent in selected and column.nullable:
            db.execute(update(table).where(column.in_(selected[parent])).values({column.name: None}))
    pending = {name for name, identifiers in selected.items() if identifiers}
    while pending:
        leaves = [name for name in pending if not any(
            table.name in pending and parent == name and not column.nullable for table, column, parent in edges
        )]
        if not leaves:
            raise error_type("REVIEW_DOMAIN_CLEANUP_FAILED", "源材料域存在无法安全清理的关联，已保留原数据。")
        for name in leaves:
            table = tables[name]
            db.execute(delete(table).where(table.c.id.in_(selected[name])))
            pending.remove(name)
    db.flush()
    _refresh_system_domain_state(db, system)
    return {"uploads": paths, "content_object_ids": object_ids}


def _remove_ledger(db, system_id, domain, task_id):
    context = {"app.operator": "系统域切换", "app.source_system": "交维审核系统", "app.reason": "删除被替换材料域的正式台账",
               "app.request_id": f"domain-switch-{task_id}", "app.source_type": "import", "app.expected_version": ""}
    for key, value in context.items():
        db.execute(text("SELECT set_config(:key,:value,true)"), {"key": key, "value": value})
    for item in TABLES.values():
        db.execute(text(f'DELETE FROM asset."{item["table"]}" WHERE system_id=:system AND review_domain=:domain'), {"system": system_id, "domain": domain})
    for table in ("asset_ledger_workbook_instances", "asset_ledger_sync_jobs", "asset_projection_jobs"):
        db.execute(text(f'DELETE FROM asset."{table}" WHERE system_id=:system AND review_domain=:domain'), {"system": system_id, "domain": domain})


def cleanup_source_files(session_factory, candidates, upload_root):
    root = upload_root.resolve()
    for relative in candidates["uploads"]:
        path = (root / relative).resolve()
        if path == root or root not in path.parents:
            continue
        try:
            with session_factory() as db:
                referenced = db.scalar(select(ReviewTask.id).where(ReviewTask.source_file_path == relative).limit(1))
                referenced = referenced or db.scalar(select(ReviewUpload.id).where(
                    (ReviewUpload.source_file_path == relative) | (ReviewUpload.temp_file_path == relative)).limit(1))
                if referenced:
                    continue
            path.unlink(missing_ok=True)
        except OSError as error:
            logger.warning("domain_switch_file_cleanup_failed error_type=%s", type(error).__name__)
    from config import HANDOVER_ATTACHMENT_DIR
    from db.transactions import begin_write
    for identifier in candidates["content_object_ids"]:
        with session_factory() as db:
            begin_write(db)
            content = db.get(handover_models.HandoverContentObject, identifier)
            used = db.scalar(select(handover_models.HandoverEmailAttachment.id).where(handover_models.HandoverEmailAttachment.content_object_id == identifier).limit(1))
            used = used or db.scalar(select(handover_models.HandoverEmailInlineImage.id).where(handover_models.HandoverEmailInlineImage.content_object_id == identifier).limit(1))
            if content is None or used:
                continue
            root = HANDOVER_ATTACHMENT_DIR.resolve()
            path = (root / content.storage_key).resolve()
            if root not in path.parents:
                continue
            try:
                path.unlink(missing_ok=True)
            except OSError as error:
                logger.warning("domain_switch_content_cleanup_failed error_type=%s", type(error).__name__)
                continue
            db.delete(content)
            db.commit()
