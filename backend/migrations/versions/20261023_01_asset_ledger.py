"""Create the fixed-schema authoritative asset ledger."""
from alembic import op
import sqlalchemy as sa

from services.asset_ledger.registry import TABLES, NUMERIC_FIELDS, DATE_FIELDS, db_columns, history_fields

revision = "20261023_01"
down_revision = "20261020_02"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("CREATE SCHEMA IF NOT EXISTS asset")
    op.execute("DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='asset_ledger_importer') THEN CREATE ROLE asset_ledger_importer NOLOGIN; END IF; IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='asset_ledger_api') THEN CREATE ROLE asset_ledger_api NOLOGIN; END IF; END $$")
    op.execute("DO $$ BEGIN EXECUTE format('GRANT asset_ledger_importer, asset_ledger_api TO %I', current_user); END $$")
    op.create_table(
        "asset_ledger_workbook_instances",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("system_id", sa.BigInteger, nullable=False),
        sa.Column("review_domain", sa.String(8), nullable=False),
        sa.Column("table_code", sa.String(48), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("source_run_id", sa.BigInteger, nullable=True),
        sa.Column("source_extraction_id", sa.BigInteger, nullable=True),
        sa.Column("source_file", sa.Text), sa.Column("source_sheet", sa.Text),
        sa.Column("header_signature", sa.String(64)), sa.Column("registry_version", sa.Integer, nullable=False),
        sa.Column("first_seen_run_id", sa.BigInteger), sa.Column("last_synced_run_id", sa.BigInteger),
        sa.Column("row_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("error_code", sa.String(64)), sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("system_id", "review_domain", "table_code", name="uq_asset_ledger_instance"), schema="asset",
    )
    op.create_table(
        "asset_ledger_sync_jobs",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("system_id", sa.BigInteger, nullable=False), sa.Column("review_domain", sa.String(8), nullable=False),
        sa.Column("run_id", sa.BigInteger, nullable=False, unique=True), sa.Column("status", sa.String(24), nullable=False, server_default="pending"),
        sa.Column("attempt_count", sa.Integer, nullable=False, server_default="0"), sa.Column("error_code", sa.String(64)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        schema="asset",
    )
    op.create_index("ix_asset_ledger_sync_status", "asset_ledger_sync_jobs", ["status", "id"], schema="asset")
    op.create_table(
        "asset_field_catalog",
        sa.Column("table_code", sa.String(48), primary_key=True), sa.Column("field_code", sa.String(64), primary_key=True),
        sa.Column("field_label", sa.Text, nullable=False), sa.Column("sql_type", sa.String(32), nullable=False),
        sa.Column("filterable", sa.Boolean, nullable=False), sa.Column("writable", sa.Boolean, nullable=False),
        sa.Column("sensitive", sa.Boolean, nullable=False, server_default=sa.false()), schema="asset",
    )
    op.create_table(
        "asset_change_history",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("system_id", sa.BigInteger, nullable=False), sa.Column("system_name", sa.Text, nullable=False),
        sa.Column("review_domain", sa.String(8), nullable=False), sa.Column("table_code", sa.String(48), nullable=False),
        sa.Column("record_id", sa.BigInteger, nullable=False), sa.Column("record_key", sa.String(128), nullable=False),
        sa.Column("operation", sa.String(32), nullable=False), sa.Column("field_code", sa.String(64), nullable=False),
        sa.Column("field_label", sa.Text, nullable=False), sa.Column("old_value", sa.Text), sa.Column("new_value", sa.Text),
        sa.Column("source_type", sa.String(24), nullable=False), sa.Column("source_run_id", sa.BigInteger),
        sa.Column("source_file", sa.Text), sa.Column("source_sheet", sa.Text), sa.Column("source_row_number", sa.Integer),
        sa.Column("operator", sa.Text, nullable=False), sa.Column("source_system", sa.Text, nullable=False),
        sa.Column("reason", sa.Text, nullable=False), sa.Column("database_role", sa.Text, nullable=False),
        sa.Column("request_id", sa.Text, nullable=False), sa.Column("version", sa.Integer, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()), schema="asset",
    )
    op.create_index("ix_asset_change_history_lookup", "asset_change_history", ["system_id", "review_domain", "table_code", "created_at", "id"], schema="asset")
    op.create_index("ix_asset_change_history_record", "asset_change_history", ["table_code", "record_id", "created_at"], schema="asset")
    op.create_table("asset_write_requests",
        sa.Column("request_id", sa.String(128), primary_key=True),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("response_json", sa.Text, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False), schema="asset")
    op.create_table("asset_projection_jobs",
        sa.Column("system_id", sa.BigInteger, primary_key=True),
        sa.Column("review_domain", sa.String(8), primary_key=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False), schema="asset")
    cases = []
    for code, item in TABLES.items():
        keys = ",".join("'" + key + "'" for key in item["keys"])
        cases.append(f"WHEN '{code}' THEN ARRAY[{keys}]")
    op.execute("""
    CREATE FUNCTION asset.business_key(code text, data jsonb) RETURNS text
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
    op.execute("""
    CREATE FUNCTION asset.audit_ledger_row() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public,asset AS $$
    DECLARE old_row jsonb; new_row jsonb; meta record; prior text; current_value text;
      action_name text; source_kind text; audit_operator text; audit_source text; audit_reason text;
      request_value text; expected_value text; target_version integer; system_label text; field_value text;
      trusted boolean; derived jsonb := '{}'::jsonb; key_value text; field_name text;
    BEGIN
      audit_operator := nullif(btrim(current_setting('app.operator', true)), '');
      audit_source := nullif(btrim(current_setting('app.source_system', true)), '');
      audit_reason := nullif(btrim(current_setting('app.reason', true)), '');
      IF audit_operator IS NULL OR audit_source IS NULL OR audit_reason IS NULL THEN
        RAISE EXCEPTION 'ASSET_AUDIT_CONTEXT_REQUIRED' USING ERRCODE = '22023';
      END IF;
      request_value := coalesce(nullif(current_setting('app.request_id', true), ''), md5(clock_timestamp()::text || random()::text));
      source_kind := coalesce(nullif(current_setting('app.source_type', true), ''), 'direct');
      SELECT coalesce((SELECT rolsuper FROM pg_roles WHERE rolname=session_user),false) INTO trusted;
      IF source_kind='import' AND NOT trusted THEN
        trusted := coalesce(pg_has_role(session_user, to_regrole('asset_ledger_importer'), 'member'),false);
        IF NOT trusted THEN source_kind := 'direct'; END IF;
      ELSIF source_kind='api' AND NOT trusted THEN
        trusted := coalesce(pg_has_role(session_user, to_regrole('asset_ledger_api'), 'member'),false);
        IF NOT trusted THEN source_kind := 'direct'; END IF;
      ELSIF source_kind NOT IN ('import','api') THEN
        source_kind := 'direct';
      END IF;
      IF TG_OP = 'INSERT' THEN
        IF source_kind <> 'import' AND TG_TABLE_NAME='asset_system_profiles' THEN
          SELECT coalesce(nullif(s.system_alias,''), s.system_name) INTO NEW.system_name FROM public.systems s WHERE s.id=NEW.system_id;
        END IF;
        IF source_kind <> 'import' AND (NEW.source_run_id IS NOT NULL OR NEW.source_extraction_id IS NOT NULL
          OR NEW.source_file IS NOT NULL OR NEW.source_sheet IS NOT NULL OR NEW.source_row_number IS NOT NULL
          OR NEW.source_row_hash IS NOT NULL OR NEW.record_key <> '' OR NEW.version <> 1) THEN
          RAISE EXCEPTION 'ASSET_PROTECTED_COLUMN' USING ERRCODE='42501';
        END IF;
        IF NOT EXISTS (SELECT 1 FROM public.systems WHERE id=NEW.system_id) THEN
          RAISE EXCEPTION 'ASSET_SYSTEM_NOT_FOUND' USING ERRCODE='23503';
        END IF;
        key_value := asset.business_key(TG_ARGV[0],to_jsonb(NEW));
        IF key_value IS NOT NULL THEN NEW.record_key := key_value; NEW.record_key_quality := 'business';
        ELSIF source_kind <> 'import' THEN NEW.record_key := md5(clock_timestamp()::text || random()::text); NEW.record_key_quality := 'source_row'; END IF;
        NEW.version := 1;
        NEW.record_status := coalesce(NEW.record_status, 'active');
        NEW.created_at := now(); NEW.updated_at := now(); NEW.invalidated_at := NULL;
        new_row := to_jsonb(NEW);
        action_name := source_kind || '_insert';
        target_version := NEW.version;
      ELSE
        old_row := to_jsonb(OLD);
        expected_value := nullif(current_setting('app.expected_version', true), '');
        IF source_kind <> 'import' AND (expected_value IS NULL OR expected_value::integer <> OLD.version) THEN
          RAISE EXCEPTION 'ASSET_VERSION_CONFLICT' USING ERRCODE = '40001';
        END IF;
        IF TG_OP = 'DELETE' THEN
          new_row := '{}'::jsonb;
          action_name := source_kind || '_delete';
          target_version := OLD.version;
        ELSE
          IF NEW.system_id <> OLD.system_id OR NEW.review_domain <> OLD.review_domain
            OR (source_kind <> 'import' AND (NEW.record_key <> OLD.record_key OR NEW.record_key_quality <> OLD.record_key_quality
            OR NEW.source_extraction_id IS DISTINCT FROM OLD.source_extraction_id OR NEW.source_run_id IS DISTINCT FROM OLD.source_run_id
            OR NEW.source_file IS DISTINCT FROM OLD.source_file OR NEW.source_sheet IS DISTINCT FROM OLD.source_sheet
            OR NEW.source_row_number IS DISTINCT FROM OLD.source_row_number OR NEW.source_row_hash IS DISTINCT FROM OLD.source_row_hash))
            OR NEW.id <> OLD.id OR NEW.created_at <> OLD.created_at OR NEW.version <> OLD.version
            OR (source_kind <> 'import' AND NEW.invalidated_at IS DISTINCT FROM OLD.invalidated_at)
            OR (source_kind <> 'import' AND EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='asset' AND table_name=TG_TABLE_NAME AND column_name='system_name') AND to_jsonb(NEW)->>'system_name' IS DISTINCT FROM to_jsonb(OLD)->>'system_name')
            OR (source_kind <> 'import' AND EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='asset' AND table_name=TG_TABLE_NAME AND right(column_name,7) IN ('_number','_parsed') AND (to_jsonb(NEW)->>column_name) IS DISTINCT FROM (to_jsonb(OLD)->>column_name)))
            OR (source_kind <> 'import' AND TG_TABLE_NAME = 'asset_system_profiles' AND to_jsonb(NEW)->>'system_name' IS DISTINCT FROM to_jsonb(OLD)->>'system_name') THEN
            RAISE EXCEPTION 'ASSET_PROTECTED_COLUMN' USING ERRCODE = '42501';
          END IF;
          key_value := asset.business_key(TG_ARGV[0],to_jsonb(NEW));
          IF key_value IS NOT NULL THEN NEW.record_key := key_value; NEW.record_key_quality := 'business'; END IF;
          IF to_jsonb(NEW) = to_jsonb(OLD) THEN RETURN NEW; END IF;
          NEW.version := OLD.version + 1; NEW.updated_at := now();
          IF NEW.record_status = 'inactive' AND OLD.record_status <> 'inactive' THEN NEW.invalidated_at := now(); END IF;
          IF NEW.record_status = 'active' THEN NEW.invalidated_at := NULL; END IF;
          new_row := to_jsonb(NEW);
          action_name := source_kind || CASE WHEN NEW.record_status = 'inactive' AND OLD.record_status <> 'inactive' THEN '_inactivate' ELSE '_update' END;
          target_version := NEW.version;
        END IF;
      END IF;
      IF TG_OP <> 'DELETE' THEN
        FOR meta IN SELECT column_name FROM information_schema.columns WHERE table_schema='asset' AND table_name=TG_TABLE_NAME AND (right(column_name,7)='_number' OR right(column_name,7)='_parsed') LOOP
          field_name := left(meta.column_name,length(meta.column_name)-7);
          field_value := to_jsonb(NEW)->>field_name;
          IF right(meta.column_name,7)='_number' THEN
            IF field_value ~ '^[+-]?[0-9]{1,20}([.][0-9]{1,12})?$' THEN
              derived := derived || jsonb_build_object(meta.column_name,field_value::numeric);
            ELSE derived := derived || jsonb_build_object(meta.column_name,NULL); END IF;
          ELSE
            BEGIN
              IF field_value ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}($|T| )' THEN
                derived := derived || jsonb_build_object(meta.column_name,field_value::timestamptz);
              ELSE derived := derived || jsonb_build_object(meta.column_name,NULL); END IF;
            EXCEPTION WHEN datetime_field_overflow OR invalid_datetime_format THEN
              derived := derived || jsonb_build_object(meta.column_name,NULL);
            END;
          END IF;
        END LOOP;
        NEW := jsonb_populate_record(NEW,derived);
        new_row := to_jsonb(NEW);
      END IF;
      SELECT coalesce(nullif(s.system_alias,''), s.system_name) INTO system_label FROM public.systems s WHERE s.id = coalesce(NEW.system_id, OLD.system_id);
      FOR meta IN SELECT field_code, field_label FROM asset.asset_field_catalog WHERE table_code = TG_ARGV[0] LOOP
        prior := CASE WHEN TG_OP = 'INSERT' THEN NULL ELSE old_row ->> meta.field_code END;
        current_value := CASE WHEN TG_OP = 'DELETE' THEN NULL ELSE new_row ->> meta.field_code END;
        IF TG_OP = 'DELETE' OR prior IS DISTINCT FROM current_value THEN
          INSERT INTO asset.asset_change_history(system_id, system_name, review_domain, table_code, record_id, record_key,
            operation, field_code, field_label, old_value, new_value, source_type, source_run_id, source_file,
            source_sheet, source_row_number, operator, source_system, reason, database_role, request_id, version)
          VALUES (coalesce(NEW.system_id, OLD.system_id), coalesce(system_label, ''), coalesce(NEW.review_domain, OLD.review_domain),
            TG_ARGV[0], coalesce(NEW.id, OLD.id), coalesce(NEW.record_key, OLD.record_key), action_name, meta.field_code,
            meta.field_label, prior, current_value, source_kind, coalesce(NEW.source_run_id, OLD.source_run_id),
            coalesce(NEW.source_file, OLD.source_file), coalesce(NEW.source_sheet, OLD.source_sheet),
            coalesce(NEW.source_row_number, OLD.source_row_number), audit_operator, audit_source, audit_reason,
            session_user, request_value, target_version);
        END IF;
      END LOOP;
      INSERT INTO asset.asset_projection_jobs(system_id,review_domain,updated_at)
      VALUES(coalesce(NEW.system_id,OLD.system_id),coalesce(NEW.review_domain,OLD.review_domain),clock_timestamp())
      ON CONFLICT(system_id,review_domain) DO UPDATE SET updated_at=EXCLUDED.updated_at;
      IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
      RETURN NEW;
    END $$
    """)
    op.execute("CREATE FUNCTION asset.reject_history_mutation() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'ASSET_HISTORY_IMMUTABLE' USING ERRCODE = '42501'; END $$")
    op.execute("CREATE TRIGGER asset_history_immutable BEFORE UPDATE OR DELETE ON asset.asset_change_history FOR EACH ROW EXECUTE FUNCTION asset.reject_history_mutation()")

    for code, item in TABLES.items():
        columns = []
        for name, declaration in db_columns(code):
            columns.append(f'"{name}" {declaration}')
        columns.extend(["CONSTRAINT ck_" + item["table"] + "_domain CHECK (review_domain IN ('B','M','S','S-OS'))",
                        "CONSTRAINT ck_" + item["table"] + "_allowed CHECK (review_domain IN (" + ",".join("'" + domain + "'" for domain in item["domains"]) + "))",
                        "CHECK (record_status IN ('active','inactive'))", "CHECK (version >= 1)",
                        "CHECK (record_key_quality IN ('business','source_row'))", "PRIMARY KEY (id)",
                        "CONSTRAINT fk_" + item["table"] + "_system FOREIGN KEY (system_id) REFERENCES public.systems(id) ON DELETE CASCADE",
                        f'CONSTRAINT uq_{item["table"]}_key UNIQUE (system_id, review_domain, record_key)'])
        op.execute(f'CREATE TABLE asset."{item["table"]}" ({", ".join(columns)})')
        op.execute(f'CREATE INDEX "ix_{item["table"]}_scope_status" ON asset."{item["table"]}" (system_id, review_domain, record_status, id)')
        op.execute(f'ALTER TABLE asset."{item["table"]}" ALTER COLUMN record_key SET DEFAULT \'\', ALTER COLUMN record_key_quality SET DEFAULT \'source_row\'')
        for field_code, label in history_fields(code).items():
            writable = not (code == "system_profile" and field_code == "system_name")
            op.execute(sa.text("INSERT INTO asset.asset_field_catalog(table_code, field_code, field_label, sql_type, filterable, writable) VALUES (:table, :field, :label, :type, true, :writable)").bindparams(table=code, field=field_code, label=label, type="TEXT", writable=writable))
        op.execute(f'CREATE TRIGGER "tr_{item["table"]}_audit" BEFORE INSERT OR UPDATE OR DELETE ON asset."{item["table"]}" FOR EACH ROW EXECUTE FUNCTION asset.audit_ledger_row(\'{code}\')')
    op.execute("CREATE VIEW asset.asset_table_catalog AS SELECT table_code, field_code, field_label, sql_type, filterable, writable, sensitive FROM asset.asset_field_catalog")
    op.execute("REVOKE ALL ON ALL FUNCTIONS IN SCHEMA asset FROM PUBLIC")


def downgrade():
    raise RuntimeError("请使用已验证备份恢复，不自动删除资产台账及修改历史。")
