"""Preview or enqueue rebuildable asset indexes; never rerun reviews."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import func, select

from db.models import AssetIndex, ReviewRun
from db.schema import require_current_schema
from db.session import SessionLocal, engine
from services.asset_index import ensure_indexes
from services.asset_qa_service import begin_asset_write


def main():
    parser = argparse.ArgumentParser(description="默认只预检；--apply 创建索引任务，不调用审核/AI/邮件。")
    parser.add_argument("--system-id", type=int)
    parser.add_argument("--run-id", type=int)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--retry-failed", action="store_true", help="仅将失败索引重新排队，不覆盖已有就绪结果")
    args = parser.parse_args()
    if engine.dialect.name != "postgresql":
        parser.error("资产索引需要 PostgreSQL。")
    require_current_schema(engine)
    with SessionLocal() as db:
        query = select(ReviewRun.id)
        if args.system_id:
            query = query.where(ReviewRun.system_id == args.system_id)
        if args.run_id:
            query = query.where(ReviewRun.id == args.run_id)
        ids = list(db.scalars(query))
        print(f"匹配审核轮次：{len(ids)}；模式：{'创建任务' if args.apply else '只读预检'}")
    if args.apply:
        for offset in range(0, len(ids), 100):
            with SessionLocal() as db:
                begin_asset_write(db)
                added = ensure_indexes(db, run_ids=ids[offset:offset + 100])
                retried = 0
                if args.retry_failed:
                    for index in db.scalars(select(AssetIndex).where(AssetIndex.run_id.in_(ids[offset:offset + 100]), AssetIndex.status == "failed")):
                        index.status, index.error_code, index.lease_token = "pending", None, None
                        retried += 1
                db.commit()
                print(f"新增索引任务：{len(added)}，失败重排：{retried}")
    print("原始审核和材料未修改。启用 ASSET_QA_ENABLED 后后台处理排队索引。")


if __name__ == "__main__":
    main()
