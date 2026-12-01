"""Store structured workbook validation failures."""
import sqlalchemy as sa
from alembic import op

revision = "20261202_01"
down_revision = "20261201_01"
branch_labels = None
depends_on = None


def upgrade():
    table = "asset_ledger_workbook_instances"
    columns = sa.inspect(op.get_bind()).get_columns(table, schema="asset")
    if not any(column["name"] == "error_detail_json" for column in columns):
        op.add_column(table, sa.Column("error_detail_json", sa.Text(), nullable=True), schema="asset")


def downgrade():
    raise RuntimeError("Restore a verified backup rather than dropping workbook validation history.")
