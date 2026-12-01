"""Add structured fields from the updated B/M/S asset workbook."""
from alembic import op
import sqlalchemy as sa


revision = "20261201_01"
down_revision = "20261106_01"
branch_labels = None
depends_on = None


HOST_FIELDS = (
    ("os_kernel_version", "操作系统内核版本"),
    ("memory_brand_frequency", "内存品牌/频率"),
    ("disk_type_brand", "硬盘类型/品牌"),
)
CLOUD_CAPACITY_FIELDS = (
    ("cpu_cores", "CPU (颗)"),
    ("memory_gb", "内存 (GB)"),
    ("internal_disk_gb", "内置盘（GB）"),
)
ADDITIONS = (
    ("system_profile", "asset_system_profiles", (
        ("architecture", "系统架构"),
        ("tier1_cloud_status", "是否一级云"),
        ("tier2_cloud_status", "是否二级云（包括x86、三水等）"),
        ("engineering_frequency_per_month", "工程频率/月"),
        ("system_users", "使用人"),
        ("support_channel", "保障渠道"),
        ("database_version", "数据库版本"),
    )),
    ("physical_host", "asset_physical_hosts", HOST_FIELDS),
    ("cloud_host", "asset_cloud_hosts", HOST_FIELDS + CLOUD_CAPACITY_FIELDS),
    ("filesystem_plan", "asset_filesystem_plans", (("ip_address", "IP地址"),)),
    ("user_plan", "asset_user_plans", (("ip_address", "IP地址"),)),
)


def upgrade():
    connection = op.get_bind()
    inspector = sa.inspect(connection)
    catalog_entries = []
    for table_code, table_name, fields in ADDITIONS:
        existing = {column["name"] for column in inspector.get_columns(table_name, schema="asset")}
        for column, label in fields:
            if column not in existing:
                op.add_column(table_name, sa.Column(column, sa.Text()), schema="asset")
            catalog_entries.append({"table": table_code, "field": column, "label": label})
        if table_code == "cloud_host":
            for column, _ in CLOUD_CAPACITY_FIELDS:
                derived = f"{column}_number"
                if derived not in existing:
                    op.add_column(table_name, sa.Column(derived, sa.Numeric()), schema="asset")
    connection.execute(sa.text("""
        INSERT INTO asset.asset_field_catalog
            (table_code, field_code, field_label, sql_type, filterable, writable, sensitive)
        VALUES (:table, :field, :label, 'TEXT', true, true, false)
        ON CONFLICT (table_code, field_code) DO UPDATE SET
            field_label=EXCLUDED.field_label, sql_type=EXCLUDED.sql_type,
            filterable=EXCLUDED.filterable, writable=EXCLUDED.writable, sensitive=EXCLUDED.sensitive
    """), catalog_entries)


def downgrade():
    raise RuntimeError("Restore a verified backup rather than dropping asset-ledger fields and their history.")
