"""Add host handover status and middleware installation path to the asset ledger."""
from alembic import op
import sqlalchemy as sa


revision = "20261103_01"
down_revision = "20261026_01"
branch_labels = None
depends_on = None


def upgrade():
    additions = (
        ("asset_physical_hosts", "handover_status"),
        ("asset_physical_hosts", "mapped_ip"),
        ("asset_cloud_hosts", "handover_status"),
        ("asset_cloud_hosts", "mapped_ip"),
        ("asset_middlewares", "middleware_path"),
    )
    inspector = sa.inspect(op.get_bind())
    for table_name, column_name in additions:
        existing_columns = {column["name"] for column in inspector.get_columns(table_name, schema="asset")}
        if column_name not in existing_columns:
            op.add_column(table_name, sa.Column(column_name, sa.Text(), nullable=True), schema="asset")
    op.execute(sa.text("""
        INSERT INTO asset.asset_field_catalog(table_code, field_code, field_label, sql_type, filterable, writable, sensitive)
        VALUES
            ('physical_host', 'handover_status', '交维情况', 'TEXT', true, true, false),
            ('physical_host', 'mapped_ip', '映射IP', 'TEXT', true, true, false),
            ('cloud_host', 'handover_status', '交维情况', 'TEXT', true, true, false),
            ('cloud_host', 'mapped_ip', '映射IP', 'TEXT', true, true, false),
            ('middleware', 'middleware_path', '中间件路径', 'TEXT', true, true, false)
        ON CONFLICT (table_code, field_code) DO UPDATE
        SET field_label=EXCLUDED.field_label, sql_type=EXCLUDED.sql_type,
            filterable=EXCLUDED.filterable, writable=EXCLUDED.writable, sensitive=EXCLUDED.sensitive
    """))


def downgrade():
    raise RuntimeError("Restore a verified backup rather than dropping asset-ledger fields and their history.")
