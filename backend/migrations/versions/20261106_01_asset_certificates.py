"""Add the fixed-schema certificate ledger table."""
from alembic import op
import sqlalchemy as sa

from services.asset_ledger.registry import TABLES, db_columns, history_fields


revision = "20261106_01"
down_revision = "20261103_01"
branch_labels = None
depends_on = None


def upgrade():
    code = "certificate"
    item = TABLES[code]
    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table(item["table"], schema="asset"):
        columns = [f'"{name}" {declaration}' for name, declaration in db_columns(code)]
        columns.extend([
            "CONSTRAINT ck_asset_certificates_domain CHECK (review_domain IN ('B','M','S','S-OS'))",
            "CONSTRAINT ck_asset_certificates_allowed CHECK (review_domain IN ('B','M','S'))",
            "CHECK (record_status IN ('active','inactive'))",
            "CHECK (version >= 1)",
            "CHECK (record_key_quality IN ('business','source_row'))",
            "PRIMARY KEY (id)",
            "CONSTRAINT fk_asset_certificates_system FOREIGN KEY (system_id) REFERENCES public.systems(id) ON DELETE CASCADE",
            "CONSTRAINT uq_asset_certificates_key UNIQUE (system_id, review_domain, record_key)",
        ])
        op.execute(f'CREATE TABLE asset."{item["table"]}" ({", ".join(columns)})')
        op.execute(f'CREATE INDEX IF NOT EXISTS "ix_{item["table"]}_scope_status" ON asset."{item["table"]}" (system_id, review_domain, record_status, id)')
        op.execute(f'ALTER TABLE asset."{item["table"]}" ALTER COLUMN record_key SET DEFAULT \'\', ALTER COLUMN record_key_quality SET DEFAULT \'source_row\'')
    for field_code, label in history_fields(code).items():
        op.execute(sa.text("INSERT INTO asset.asset_field_catalog(table_code, field_code, field_label, sql_type, filterable, writable, sensitive) VALUES (:table, :field, :label, :type, true, true, false) ON CONFLICT (table_code,field_code) DO UPDATE SET field_label=EXCLUDED.field_label,sql_type=EXCLUDED.sql_type,filterable=EXCLUDED.filterable,writable=EXCLUDED.writable,sensitive=EXCLUDED.sensitive").bindparams(table=code, field=field_code, label=label, type="TEXT"))
    op.execute(f'DROP TRIGGER IF EXISTS "tr_{item["table"]}_audit" ON asset."{item["table"]}"')
    op.execute(f'CREATE TRIGGER "tr_{item["table"]}_audit" BEFORE INSERT OR UPDATE OR DELETE ON asset."{item["table"]}" FOR EACH ROW EXECUTE FUNCTION asset.audit_ledger_row(\'{code}\')')
    cases = []
    for table_code, definition in TABLES.items():
        keys = ",".join("'" + key + "'" for key in definition["keys"])
        cases.append(f"WHEN '{table_code}' THEN ARRAY[{keys}]")
    op.execute("""
    CREATE OR REPLACE FUNCTION asset.business_key(code text, data jsonb) RETURNS text
    LANGUAGE plpgsql IMMUTABLE SET search_path=pg_catalog AS $$
    DECLARE keys text[]; key_name text; value text; payload text := '';
    BEGIN
      keys := CASE code """ + " ".join(cases) + """ ELSE NULL END;
      IF keys IS NULL THEN RAISE EXCEPTION 'ASSET_TABLE_INVALID'; END IF;
      FOREACH key_name IN ARRAY keys LOOP
        value := lower(btrim(data ->> key_name));
        IF value IS NULL OR value='' THEN RETURN NULL; END IF;
        payload := payload || length(value)::text || ':' || value;
      END LOOP;
      RETURN md5(code || ':' || payload);
    END $$
    """)
def downgrade():
    raise RuntimeError("Restore a verified backup rather than dropping certificate ledger data and its history.")
