"""Extend the ledger for the current material templates."""

from alembic import op
import sqlalchemy as sa


revision = "20261203_03"
down_revision = "20261203_02"
branch_labels = None
depends_on = None

SHARED_HOST = (
    ("resource_pool", "资源池"), ("pod_name", "所属POD"), ("management_ip", "管理IP"),
    ("dmz_host_status", "是否属于DMZ域"), ("centralized_4a_status", "是否接入数智化部4A"),
    ("external_storage_type", "外接存储类型"), ("external_storage_ip", "外接存储IP"),
    ("business_cluster_info", "业务集群信息"), ("outage_impact_modules", "宕机影响的其他应用模块"),
    ("single_point_failure_impact", "单点故障是否影响业务"),
)
ADDITIONS = (
    ("physical_host", "asset_physical_hosts", SHARED_HOST + (
        ("os_type_version", "操作系统类型及版本"), ("hardware_vendor", "硬件维保厂商"),
        ("hardware_vendor_contact", "硬件维保联系人及电话"), ("hardware_maintenance_end", "硬件维保结束日期"),
    )),
    ("cloud_host", "asset_cloud_hosts", SHARED_HOST),
    ("network_mapping", "asset_network_mappings", (("vip", "VIP"),)),
    ("os_host_account", "asset_os_host_accounts", (
        ("sequence_no", "序号"), ("home_path", "路径目录"),
        ("environment_variables", "环境变量"), ("remarks", "备注"),
    )),
)
OS_SHARED_TABLES = (
    "asset_system_profiles", "asset_system_operations", "asset_inventory_overviews",
    "asset_physical_hosts", "asset_cloud_hosts", "asset_database_sources",
)


def upgrade():
    connection = op.get_bind()
    inspector = sa.inspect(connection)
    catalog = []
    for code, table, fields in ADDITIONS:
        existing = {column["name"] for column in inspector.get_columns(table, schema="asset")}
        for column, label in fields:
            if column not in existing:
                op.add_column(table, sa.Column(column, sa.Text()), schema="asset")
            catalog.append({"code": code, "column": column, "label": label})
    connection.execute(sa.text("""
        INSERT INTO asset.asset_field_catalog(table_code, field_code, field_label, sql_type, filterable, writable, sensitive)
        VALUES (:code, :column, :label, 'TEXT', true, true, false)
        ON CONFLICT (table_code, field_code) DO NOTHING
    """), catalog)
    for table in OS_SHARED_TABLES:
        name = f"ck_{table}_allowed"
        op.drop_constraint(name, table, schema="asset", type_="check")
        op.create_check_constraint(name, table, "review_domain IN ('B','M','S','S-OS')", schema="asset")


def downgrade():
    raise RuntimeError("Restore a verified backup rather than dropping ledger fields and history.")
