"""Preview or enqueue authoritative asset-ledger imports from saved snapshots."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select, text

from db.models import ReviewRun
from db.schema import require_current_schema
from db.session import SessionLocal, engine
from services.asset_ledger.sync import enqueue_sync
from services.domain_catalog import stored_review_domain


def main():
    parser = argparse.ArgumentParser(description="正式台账回填默认只预检；--apply 才创建异步同步任务。")
    parser.add_argument("--system-id", type=int)
    parser.add_argument("--domain", choices=("B", "M", "S", "S-OS", "all"), default="all")
    parser.add_argument("--run-id", type=int)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if engine.dialect.name != "postgresql":
        parser.error("正式资产台账只支持 PostgreSQL。")
    require_current_schema(engine)
    with SessionLocal() as db:
        query = select(ReviewRun).order_by(ReviewRun.id)
        if args.system_id:
            query = query.where(ReviewRun.system_id == args.system_id)
        if args.run_id:
            query = query.where(ReviewRun.id == args.run_id)
        runs = [run for run in db.scalars(query) if args.domain == "all" or stored_review_domain(run.review_domain, run.domain) == args.domain]
        existing = set(db.scalars(text("SELECT run_id FROM asset.asset_ledger_sync_jobs")))
        print(f"匹配审核轮次：{len(runs)}；已有任务：{len(existing)}；模式：{'创建任务' if args.apply else '只读预检'}")
        for run in runs:
            category = stored_review_domain(run.review_domain, run.domain)
            print(f"run_id={run.id} system_id={run.system_id} domain={category} status={run.status} queued={'yes' if run.id in existing else 'no'}")
        if args.apply:
            for run in runs:
                enqueue_sync(db, run)
            db.commit()
            print(f"已创建台账同步任务：{len(runs) - len(existing.intersection({run.id for run in runs}))}")
    print("原始审核快照未修改；任务由独立台账 worker 异步处理。")


if __name__ == "__main__":
    main()
