"""Move the ZIP filename override and retire local conversion settings."""

from alembic import op


revision = "20261212_02"
down_revision = "20261212_01"
branch_labels = None
depends_on = None


def _move_encoding(source, target):
    # Never move secrets. A value already saved in the destination wins.
    op.get_bind().exec_driver_sql("""
        INSERT INTO runtime_settings.groups AS dest (key, version, values_json, secrets_json)
        SELECT %s, 1, jsonb_build_object('ZIP_FILENAME_ENCODING', values_json->'ZIP_FILENAME_ENCODING'), '{}'::jsonb
        FROM runtime_settings.groups
        WHERE key = %s AND values_json ? 'ZIP_FILENAME_ENCODING'
        ON CONFLICT (key) DO UPDATE
        SET values_json = dest.values_json || excluded.values_json, version = dest.version + 1
        WHERE NOT (dest.values_json ? 'ZIP_FILENAME_ENCODING')
    """, (target, source))


def upgrade():
    _move_encoding("document_tools", "review")
    op.execute("""
        UPDATE runtime_settings.groups
        SET values_json = values_json - ARRAY[
            'ZIP_FILENAME_ENCODING', 'LIBREOFFICE_PATH', 'ANTIWORD_PATH', 'ANTIWORD_MAP',
            'OFFICE_AUTOMATION_ENABLED', 'OFFICE_AUTOMATION_TIMEOUT'
        ], version = version + 1
        WHERE key = 'document_tools' AND values_json ?| ARRAY[
            'ZIP_FILENAME_ENCODING', 'LIBREOFFICE_PATH', 'ANTIWORD_PATH', 'ANTIWORD_MAP',
            'OFFICE_AUTOMATION_ENABLED', 'OFFICE_AUTOMATION_TIMEOUT'
        ]
    """)


def downgrade():
    # Restore retired machine paths from the pre-upgrade backup, not guessed defaults.
    _move_encoding("review", "document_tools")
    op.execute("""
        UPDATE runtime_settings.groups
        SET values_json = values_json - 'ZIP_FILENAME_ENCODING', version = version + 1
        WHERE key = 'review' AND values_json ? 'ZIP_FILENAME_ENCODING'
    """)
