"""Retire the search cache without changing ledger writes or history."""
from alembic import op


revision = "20261212_03"
down_revision = "20261212_02"
branch_labels = None
depends_on = None


_ENQUEUE = """      INSERT INTO asset.asset_projection_jobs(system_id,review_domain,updated_at)
      VALUES(coalesce(NEW.system_id,OLD.system_id),coalesce(NEW.review_domain,OLD.review_domain),clock_timestamp())
      ON CONFLICT(system_id,review_domain) DO UPDATE SET updated_at=EXCLUDED.updated_at;
"""


def upgrade():
    # Preserve the installed audit function, including its security and search_path.
    # Fail atomically if the deployment has customized the projection statement.
    connection = op.get_bind()
    definition = connection.exec_driver_sql(
        "SELECT pg_get_functiondef('asset.audit_ledger_row()'::regprocedure)"
    ).scalar_one().replace("\r\n", "\n")
    if definition.count(_ENQUEUE) != 1 or definition.count("asset_projection_jobs") != 1:
        raise RuntimeError("台账审计函数与预期版本不一致，未移除检索表。")
    connection.exec_driver_sql(definition.replace(_ENQUEUE, "").replace("%", "%%"))
    op.drop_table("asset_projection_jobs", schema="asset")
    for table in ("asset_document_terms", "asset_document_blocks", "asset_keys", "asset_facts", "asset_indexes"):
        op.drop_table(table, schema="public")


def downgrade():
    raise RuntimeError("请恢复升级前的数据库备份及配套代码。")
