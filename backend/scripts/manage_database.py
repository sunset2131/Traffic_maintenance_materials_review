"""Upgrade or check the PostgreSQL schema selected by DATABASE_URL."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import text
from db.models import ACTIVE_UPLOAD_STATUSES
from db.schema import SchemaStateError, require_current_schema, upgrade_schema
from db.session import engine


def pending(database):
    """One read-only snapshot for local operators. Never return row content."""
    statement = text("""
        WITH summaries AS (
            SELECT review_run_id, status, lease_expires_at,
                   notification_requested AND NOT notification_dispatched AS notify, true AS milestone
            FROM review_milestone_summaries
            UNION ALL
            SELECT review_run_id, summary_status, summary_lease_expires_at, false, false
            FROM workbook_extractions WHERE summary_inherited IS NOT TRUE
        ), work AS (
            SELECT s.*, r.ai_quarantined AS isolated FROM summaries s
            JOIN review_runs r ON r.id = s.review_run_id
            WHERE s.status IN ('pending', 'generating') OR s.notify
        )
        SELECT
            (SELECT count(*) FROM review_tasks WHERE status IN ('queued','running')) AS tasks,
            (SELECT count(*) FROM review_uploads WHERE status = ANY(:active)) AS uploads,
            (SELECT count(*) FROM asset.asset_ledger_sync_jobs WHERE status IN ('pending','building')) AS ledger,
            (SELECT count(*) FROM review_runs WHERE ai_quarantined) AS quarantined_runs,
            count(*) FILTER (WHERE milestone AND status IN ('pending','generating')) AS milestones,
            count(*) FILTER (WHERE NOT milestone) AS assets,
            count(*) FILTER (WHERE status='generating' AND lease_expires_at <= now() AT TIME ZONE 'UTC') AS expired_leases,
            count(*) FILTER (WHERE notify) AS notifications,
            count(*) FILTER (WHERE NOT isolated) AS unisolated
        FROM work
    """)
    with database.begin() as connection:
        connection.exec_driver_sql("SET TRANSACTION READ ONLY")
        result = dict(connection.execute(statement, {"active": list(ACTIVE_UPLOAD_STATUSES)}).mappings().one())
    result["blocking"] = sum(result[k] for k in ("tasks", "uploads", "ledger", "unisolated"))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("upgrade", "check", "pending"))
    args = parser.parse_args()
    try:
        if engine.dialect.name != "postgresql":
            raise ValueError("请先通过 DATABASE_URL 指定 PostgreSQL。")
        if args.action == "upgrade":
            upgrade_schema(engine)
        require_current_schema(engine)
        if args.action == "pending":
            print(json.dumps(pending(engine), sort_keys=True))
            return
        print("PostgreSQL schema: OK")
    except SchemaStateError as error:
        print(f"数据库操作失败：{error}", file=sys.stderr)
        raise SystemExit(1)
    except Exception as error:
        print(f"数据库操作失败（{type(error).__name__}），请检查连接配置、权限及数据库版本。", file=sys.stderr)
        raise SystemExit(1)
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
