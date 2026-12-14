"""
Database initialization helpers.
"""
import logging
import json
import re

from sqlalchemy import inspect, select, text

from config import DATA_DIR

from .models import Base
from .session import engine
from . import handover_models  # noqa: F401 - register handover tables in metadata
from services.domain_catalog import business_domain, canonical_review_domain
from services.system_service import normalize_system_name

logger = logging.getLogger(__name__)
DATABASE_PATH = None


def init_db() -> None:
    """Check the application schema; injected legacy engines are for offline fixtures."""
    if engine.dialect.name == "postgresql":
        from .schema import require_current_schema
        require_current_schema(engine)
        logger.info("数据库: PostgreSQL（schema 已验证）")
        return
    upgrade_legacy_sqlite()


def upgrade_legacy_sqlite() -> None:
    """Upgrade an explicitly injected SQLite copy for historical imports."""
    if engine.dialect.name != "sqlite":
        raise ValueError("旧库升级只接受 SQLite 工作副本。")
    db_dir = DATABASE_PATH.parent if DATABASE_PATH is not None else DATA_DIR
    db_dir.mkdir(parents=True, exist_ok=True)
    _preserve_legacy_handover_tables()
    Base.metadata.create_all(bind=engine)
    _migrate_review_progress()
    _migrate_review_domains()
    _migrate_domain_replacement()
    _migrate_upload_fields()
    _migrate_milestone_requested_version()
    _migrate_workbook_extractions()
    _migrate_system_alias()
    _migrate_system_identity_names()
    _migrate_continuous_handover_email()
    _migrate_system_review_summaries()
    # create_all skips every index when a prior interrupted migration already
    # created the table. Create declared indexes independently for recovery.
    for table in Base.metadata.sorted_tables:
        for index in table.indexes:
            index.create(bind=engine, checkfirst=True)
    if DATABASE_PATH is not None:
        logger.info("数据库文件: %s", DATABASE_PATH)


def _migrate_domain_replacement() -> None:
    with engine.begin() as connection:
        for table in ("review_uploads", "review_tasks", "review_runs"):
            columns = {column["name"] for column in inspect(connection).get_columns(table)}
            additions = {"material_domain_action": "VARCHAR(24)", "source_review_domain": "VARCHAR(8)", "source_base_run_id": "INTEGER"}
            if table == "review_runs":
                additions["ai_quarantined"] = "BOOLEAN NOT NULL DEFAULT 1"
            if table != "review_uploads":
                additions["domain_switch_applied"] = "BOOLEAN NOT NULL DEFAULT 0"
            for name, definition in additions.items():
                if name not in columns:
                    connection.exec_driver_sql(f'ALTER TABLE "{table}" ADD COLUMN "{name}" {definition}')


def _migrate_review_progress() -> None:
    if engine.dialect.name != "sqlite":
        return
    additions = {
        "phase": "VARCHAR(64)", "phase_label": "VARCHAR(128)", "current_file": "VARCHAR(1024)",
        "completed_files": "INTEGER", "total_files": "INTEGER", "completed_items": "INTEGER",
        "total_items": "INTEGER", "last_progress_at": "DATETIME", "heartbeat_at": "DATETIME",
    }
    with engine.begin() as connection:
        columns = {column["name"] for column in inspect(connection).get_columns("review_tasks")}
        for name, definition in additions.items():
            if name not in columns:
                connection.exec_driver_sql(f'ALTER TABLE review_tasks ADD COLUMN "{name}" {definition}')
        run_columns = {column["name"] for column in inspect(connection).get_columns("review_runs")}
        if "summary_cache_json" not in run_columns:
            connection.exec_driver_sql("ALTER TABLE review_runs ADD COLUMN summary_cache_json TEXT")
        connection.exec_driver_sql("UPDATE review_runs SET summary_cache_json = CASE WHEN json_valid(merged_report_json) THEN json_extract(merged_report_json, '$.summary') ELSE '{}' END WHERE summary_cache_json IS NULL")


def _migrate_review_domains() -> None:
    if not str(engine.url).startswith("sqlite"):
        return
    with engine.begin() as connection:
        for table in ("systems", "review_runs"):
            columns = {column["name"] for column in inspect(connection).get_columns(table)}
            if "review_domain" not in columns:
                connection.exec_driver_sql(f'ALTER TABLE "{table}" ADD COLUMN "review_domain" VARCHAR(8)')
        run_columns = {column["name"] for column in inspect(connection).get_columns("review_runs")}
        if "domain_run_no" not in run_columns:
            connection.exec_driver_sql('ALTER TABLE "review_runs" ADD COLUMN "domain_run_no" INTEGER')
        system_columns = {column["name"] for column in inspect(connection).get_columns("systems")}
        if "review_domains_json" not in system_columns:
            connection.exec_driver_sql('ALTER TABLE "systems" ADD COLUMN "review_domains_json" TEXT')
        if "latest_runs_by_domain_json" not in system_columns:
            connection.exec_driver_sql('ALTER TABLE "systems" ADD COLUMN "latest_runs_by_domain_json" TEXT')
        if "review_summary_json" not in system_columns:
            connection.exec_driver_sql('ALTER TABLE "systems" ADD COLUMN "review_summary_json" TEXT')
        for table in ("review_uploads", "review_tasks"):
            columns = {column["name"] for column in inspect(connection).get_columns(table)}
            for name in ("requested_domain", "previous_domain", "requested_review_domain", "previous_review_domain"):
                if name not in columns:
                    connection.exec_driver_sql(f'ALTER TABLE "{table}" ADD COLUMN "{name}" VARCHAR(8)')
        for table in ("systems", "review_runs"):
            rows = connection.exec_driver_sql(f'SELECT id, domain, review_domain FROM "{table}"').all()
            for row_id, current_domain, review_domain in rows:
                category = canonical_review_domain(review_domain or current_domain)
                if (current_domain, review_domain) == (business_domain(category), category):
                    continue
                connection.exec_driver_sql(
                    f'UPDATE "{table}" SET domain = ?, review_domain = ? WHERE id = ?',
                    (business_domain(category), category, row_id),
                )
        for table in ("review_uploads", "review_tasks"):
            rows = connection.exec_driver_sql(
                f'SELECT id, requested_domain, previous_domain, requested_review_domain, previous_review_domain FROM "{table}"'
            ).all()
            for row_id, requested, previous, requested_review, previous_review in rows:
                target = canonical_review_domain(requested_review or requested) if requested_review or requested else None
                source = canonical_review_domain(previous_review or previous) if previous_review or previous else None
                values = (business_domain(target) if target else None, business_domain(source) if source else None, target, source)
                if (requested, previous, requested_review, previous_review) == values:
                    continue
                connection.exec_driver_sql(
                    f'UPDATE "{table}" SET requested_domain = ?, previous_domain = ?, requested_review_domain = ?, previous_review_domain = ? WHERE id = ?',
                    (*values, row_id),
                )
        run_schema = {column["name"] for column in inspect(connection).get_columns("review_runs")}
        counters = {}
        latest = {}
        if {"id", "system_id", "run_no", "domain", "review_domain", "domain_run_no"}.issubset(run_schema):
            rows = connection.exec_driver_sql(
                "SELECT id, system_id, run_no, domain, review_domain, domain_run_no FROM review_runs ORDER BY system_id, run_no, id"
            ).all()
            for run_id, system_id, run_no, domain, review_domain, domain_run_no in rows:
                category = canonical_review_domain(review_domain or domain)
                key = (system_id, category)
                next_no = counters.get(key, 0) + 1
                counters[key] = max(next_no, domain_run_no or 0)
                latest.setdefault(system_id, {})[category] = run_id
                if domain_run_no is None:
                    connection.exec_driver_sql(
                        "UPDATE review_runs SET domain_run_no = ? WHERE id = ?",
                        (next_no, run_id),
                    )
        systems = connection.exec_driver_sql("SELECT id, review_domains_json, latest_runs_by_domain_json FROM systems").all()
        for system_id, domains_json, runs_json in systems:
            values = latest.get(system_id, {})
            domains = sorted(values)
            encoded_domains = json.dumps(domains, ensure_ascii=False, separators=(",", ":"))
            encoded_runs = json.dumps(values, ensure_ascii=False, separators=(",", ":"))
            if domains_json != encoded_domains or runs_json != encoded_runs:
                connection.exec_driver_sql(
                    "UPDATE systems SET review_domains_json = ?, latest_runs_by_domain_json = ? WHERE id = ?",
                    (encoded_domains, encoded_runs, system_id),
                )


def _migrate_system_review_summaries() -> None:
    from sqlalchemy.orm import Session
    from services.review_store import _refresh_system_domain_state
    from .models import System
    with Session(engine) as db:
        for system in db.scalars(select(System).where(System.review_summary_json.is_(None))):
            _refresh_system_domain_state(db, system)
        db.commit()


def _migrate_upload_fields() -> None:
    if engine.dialect.name != "sqlite":
        return
    with engine.begin() as connection:
        for table in ("review_uploads", "review_tasks"):
            columns = {column["name"] for column in inspect(connection).get_columns(table)}
            for name in ("requested_system_name", "requested_normalized_name"):
                if name not in columns:
                    connection.exec_driver_sql(f'ALTER TABLE "{table}" ADD COLUMN "{name}" VARCHAR(255)')
            if table == "review_uploads" and "preflight_json" not in columns:
                connection.exec_driver_sql("ALTER TABLE review_uploads ADD COLUMN preflight_json TEXT")


def _migrate_milestone_requested_version() -> None:
    if not str(engine.url).startswith("sqlite"):
        return
    with engine.connect() as connection:
        connection.exec_driver_sql("BEGIN IMMEDIATE")
        try:
            columns = {column["name"] for column in inspect(connection).get_columns("review_milestone_summaries")}
            if "ai_claim_id" not in columns:
                connection.exec_driver_sql("ALTER TABLE review_milestone_summaries ADD COLUMN ai_claim_id VARCHAR(32)")
            if "requested_prompt_version" not in columns:
                connection.execute(text("ALTER TABLE review_milestone_summaries ADD COLUMN requested_prompt_version VARCHAR(64)"))
            if "notification_requested" not in columns:
                connection.execute(text("ALTER TABLE review_milestone_summaries ADD COLUMN notification_requested BOOLEAN NOT NULL DEFAULT 0"))
            if "notification_dispatched" not in columns:
                connection.execute(text("ALTER TABLE review_milestone_summaries ADD COLUMN notification_dispatched BOOLEAN NOT NULL DEFAULT 0"))
            connection.commit()
        except Exception:
            connection.rollback()
            raise


def _migrate_system_alias() -> None:
    """Add the nullable display alias to an existing SQLite systems table."""
    if not str(engine.url).startswith("sqlite"):
        return
    inspector = inspect(engine)
    if "systems" not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns("systems")}
    if "system_alias" in columns:
        return
    with engine.begin() as connection:
        connection.execute(text("ALTER TABLE systems ADD COLUMN system_alias VARCHAR(255)"))


def _migrate_system_identity_names() -> None:
    if engine.dialect.name != "sqlite":
        return
    with engine.begin() as connection:
        columns = {column["name"] for column in inspect(connection).get_columns("systems")}
        if "normalized_alias" not in columns:
            connection.exec_driver_sql("ALTER TABLE systems ADD COLUMN normalized_alias VARCHAR(255)")
        rows = connection.exec_driver_sql("SELECT id, system_name, normalized_name, system_alias, normalized_alias FROM systems").all()
        for row_id, name, normalized_name, alias, normalized_alias in rows:
            values = (normalize_system_name(name), normalize_system_name(alias) if alias else None)
            if (normalized_name, normalized_alias) != values:
                connection.exec_driver_sql("UPDATE systems SET normalized_name = ?, normalized_alias = ? WHERE id = ?", (*values, row_id))


def _migrate_workbook_extractions() -> None:
    """Upgrade workbook snapshot columns and the supported workbook types."""
    if not str(engine.url).startswith("sqlite"):
        return
    inspector = inspect(engine)
    if "workbook_extractions" not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns("workbook_extractions")}
    additions = {
        "metadata_json": "TEXT NOT NULL DEFAULT '[]'",
        "comparison_json": "TEXT NOT NULL DEFAULT '[]'",
        "ai_claim_id": "VARCHAR(32)",
        "summary_inherited": "BOOLEAN NOT NULL DEFAULT 0",
        "summary_source_run_id": "INTEGER",
    }
    missing = [(name, definition) for name, definition in additions.items() if name not in columns]
    k8s_columns = set()
    if "k8s_workbook_extractions" in inspector.get_table_names():
        k8s_columns = {column["name"] for column in inspector.get_columns("k8s_workbook_extractions")}
    with engine.connect() as connection:
        connection.exec_driver_sql("BEGIN IMMEDIATE")
        try:
            for name, definition in missing:
                connection.execute(text(f'ALTER TABLE workbook_extractions ADD COLUMN "{name}" {definition}'))
            definition = connection.exec_driver_sql(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name='workbook_extractions'"
            ).scalar_one()
            updated = re.sub(
                r"workbook_type\s+IN\s*\(\s*'interfaces'\s*,\s*'assets'\s*\)",
                "workbook_type IN ('interfaces', 'assets', 'devices', 'accounts')",
                definition,
                flags=re.IGNORECASE,
            )
            if updated != definition:
                indexes = connection.exec_driver_sql(
                    "SELECT sql FROM sqlite_master WHERE tbl_name='workbook_extractions' "
                    "AND type IN ('index', 'trigger') AND sql IS NOT NULL"
                ).scalars().all()
                temporary_definition = re.sub(
                    r'^(CREATE TABLE\s+)(?:"workbook_extractions"|workbook_extractions)',
                    r'\1workbook_extractions_os_migration', updated, count=1, flags=re.IGNORECASE,
                )
                connection.exec_driver_sql(temporary_definition)
                column_names = ', '.join(f'"{column["name"]}"' for column in inspect(connection).get_columns("workbook_extractions"))
                connection.exec_driver_sql(
                    f"INSERT INTO workbook_extractions_os_migration ({column_names}) "
                    f"SELECT {column_names} FROM workbook_extractions"
                )
                connection.exec_driver_sql("DROP TABLE workbook_extractions")
                connection.exec_driver_sql("ALTER TABLE workbook_extractions_os_migration RENAME TO workbook_extractions")
                for index_definition in indexes:
                    connection.exec_driver_sql(index_definition)
            if "k8s_workbook_extractions" in inspector.get_table_names() and "metadata_json" not in k8s_columns:
                connection.execute(text("ALTER TABLE k8s_workbook_extractions ADD COLUMN metadata_json TEXT NOT NULL DEFAULT '[]'"))
            connection.commit()
        except Exception:
            connection.rollback()
            raise


def _migrate_continuous_handover_email() -> None:
    """Add and backfill the continuous-email columns on an existing SQLite DB."""
    if not str(engine.url).startswith("sqlite"):
        return
    inspector = inspect(engine)
    existing = set(inspector.get_table_names())
    if "handover_email_drafts" not in existing:
        return
    draft_columns = {column["name"] for column in inspector.get_columns("handover_email_drafts")}
    event_columns = (
        {column["name"] for column in inspector.get_columns("handover_email_delivery_events")}
        if "handover_email_delivery_events" in existing
        else set()
    )
    with engine.connect() as connection:
        connection.exec_driver_sql("BEGIN IMMEDIATE")
        try:
            prefill_policy_added = "prefill_policy" not in draft_columns
            if prefill_policy_added:
                connection.execute(text(
                    "ALTER TABLE handover_email_drafts ADD COLUMN "
                    "prefill_policy VARCHAR(32) NOT NULL DEFAULT 'template_only'"
                ))
            if "creation_mode" in draft_columns:
                if prefill_policy_added:
                    connection.execute(text("""
                        UPDATE handover_email_drafts
                        SET prefill_policy = CASE
                            WHEN creation_mode = 'ai' THEN 'legacy_high_only'
                            ELSE 'template_only'
                        END
                    """))
                else:
                    connection.execute(text("""
                        UPDATE handover_email_drafts
                        SET prefill_policy = CASE
                            WHEN creation_mode = 'ai' THEN 'legacy_high_only'
                            ELSE 'template_only'
                        END
                        WHERE prefill_policy IS NULL OR TRIM(prefill_policy) = ''
                    """))
            elif not prefill_policy_added:
                connection.execute(text("""
                    UPDATE handover_email_drafts SET prefill_policy = 'template_only'
                    WHERE prefill_policy IS NULL OR TRIM(prefill_policy) = ''
                """))
            if "is_current" not in draft_columns:
                connection.execute(text("ALTER TABLE handover_email_drafts ADD COLUMN is_current INTEGER NOT NULL DEFAULT 0"))
            connection.execute(text("UPDATE handover_email_drafts SET is_current = 0"))
            connection.execute(text("""
                UPDATE handover_email_drafts
                SET is_current = 1
                WHERE id IN (
                    SELECT COALESCE(
                        (SELECT active.id FROM handover_email_drafts AS active
                         WHERE active.review_run_id = runs.review_run_id AND active.status = 'active'
                         ORDER BY active.updated_at DESC, active.id DESC LIMIT 1),
                        (SELECT sent.id FROM handover_email_drafts AS sent
                         WHERE sent.review_run_id = runs.review_run_id AND sent.status = 'sent'
                         ORDER BY sent.updated_at DESC, sent.id DESC LIMIT 1)
                    )
                    FROM (SELECT DISTINCT review_run_id FROM handover_email_drafts) AS runs
                )
            """))
            duplicates = connection.execute(text("""
                SELECT review_run_id FROM handover_email_drafts
                WHERE is_current = 1 GROUP BY review_run_id HAVING COUNT(*) > 1
            """)).scalars().all()
            if duplicates:
                raise RuntimeError(f"交维邮件 current 回填产生重复审核轮次: {duplicates}")
            connection.execute(text("""
                CREATE UNIQUE INDEX IF NOT EXISTS uq_handover_current_draft_per_run
                ON handover_email_drafts (review_run_id) WHERE is_current = 1
            """))
            if "handover_email_delivery_events" in existing and "related_delivery_id" not in event_columns:
                connection.execute(text("""
                    ALTER TABLE handover_email_delivery_events
                    ADD COLUMN related_delivery_id INTEGER REFERENCES handover_email_deliveries(id)
                """))
            connection.commit()
        except Exception:
            connection.rollback()
            raise


def _preserve_legacy_handover_tables() -> None:
    """Keep the pre-spec prototype tables intact before creating v1 tables."""
    if not str(engine.url).startswith("sqlite"):
        return
    required_markers = {
        "handover_email_drafts": "html_body",
        "handover_email_recipients": "normalized_email",
        "handover_email_attachments": "content_object_id",
        "handover_email_deliveries": "snapshot_json",
        "handover_email_delivery_recipients": "normalized_email",
    }
    inspector = inspect(engine)
    existing = set(inspector.get_table_names())
    legacy = []
    for table, marker in required_markers.items():
        if table not in existing:
            continue
        columns = {column["name"] for column in inspector.get_columns(table)}
        if marker not in columns:
            legacy.append(table)
    with engine.begin() as connection:
        connection.execute(text("PRAGMA foreign_keys=OFF"))
        for table in legacy:
            target = f"legacy_20260714_{table}"
            if target in existing:
                raise RuntimeError(f"旧版交维表迁移目标已存在: {target}")
            connection.execute(text(f'ALTER TABLE "{table}" RENAME TO "{target}"'))
            logger.warning("保留旧版交维表: %s -> %s", table, target)

        # SQLite retains explicit index names globally after ALTER TABLE RENAME.
        # Drop only those lookup indexes on read-only legacy tables, keeping every
        # row and every table-level (sqlite_autoindex) uniqueness constraint.
        legacy_tables = connection.execute(
            text("SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'legacy_20260714_%'")
        ).scalars().all()
        for table in legacy_tables:
            index_names = connection.execute(
                text("SELECT name FROM sqlite_master WHERE type='index' AND tbl_name=:table AND sql IS NOT NULL"),
                {"table": table},
            ).scalars().all()
            for name in index_names:
                connection.execute(text(f'DROP INDEX IF EXISTS "{name}"'))
        connection.execute(text("PRAGMA foreign_keys=ON"))
