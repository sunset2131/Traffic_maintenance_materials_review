"""Delete selected review records from a stopped SQLite deployment, after a backup."""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from contextlib import closing
from datetime import datetime
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from db.models import ReviewRun, ReviewTask, ReviewUpload, System
from services.domain_catalog import normalize_review_domain
from services.review_domain_state import run_domain_condition
from services.review_store import _refresh_system_domain_state


REFERENCE_COLUMNS = {
    "base_run_id", "source_run_id", "summary_source_run_id", "source_draft_id",
    "profile_id", "root_delivery_id", "parent_delivery_id", "related_delivery_id",
}


def identifier(value):
    return '"' + value.replace('"', '""') + '"'


def find_run(db, system_name, run_no, system_id=None):
    query = select(ReviewRun).join(System).where(
        (System.system_alias == system_name) | (System.system_name == system_name),
        ReviewRun.run_no == run_no,
    )
    if system_id is not None:
        query = query.where(System.id == system_id)
    runs = db.scalars(query).all()
    if len(runs) != 1:
        raise ValueError(f"必须精确匹配一条记录，实际匹配 {len(runs)} 条；请核对名称、总轮次或指定 --system-id。")
    return runs[0]


def delete_records(db, roots):
    connection = db.connection()
    if not connection.connection.driver_connection.in_transaction:
        connection.exec_driver_sql("BEGIN IMMEDIATE")
    connection.exec_driver_sql("PRAGMA defer_foreign_keys=ON")
    tables = [row[0] for row in connection.exec_driver_sql(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
    )]
    foreign_keys = []
    for table in tables:
        for foreign_key in connection.exec_driver_sql(f"PRAGMA foreign_key_list({identifier(table)})"):
            if foreign_key[1] != 0:
                raise ValueError("不支持复合外键，已停止删除。")
            foreign_keys.append((table, foreign_key[3], foreign_key[2], foreign_key[4] or "id"))
    selected = {table: set(row_ids) for table, row_ids in roots.items() if row_ids}
    changed = True
    while changed:
        changed = False
        for child, column, parent, parent_column in foreign_keys:
            if parent not in selected or column in REFERENCE_COLUMNS:
                continue
            if parent_column != "id":
                raise ValueError("遇到非 ID 外键，已停止删除。")
            for parent_id in tuple(selected[parent]):
                rows = connection.exec_driver_sql(
                    f"SELECT id FROM {identifier(child)} WHERE {identifier(column)} = ?", (parent_id,)
                )
                for row in rows:
                    child_ids = selected.setdefault(child, set())
                    if row[0] not in child_ids:
                        child_ids.add(row[0])
                        changed = True
    if selected.get("systems", set()) != roots.get("systems", set()):
        raise ValueError("删除范围异常包含系统主体，已停止删除。")
    for child, column, parent, parent_column in foreign_keys:
        if parent not in selected or column not in REFERENCE_COLUMNS:
            continue
        if parent_column != "id":
            raise ValueError("遇到非 ID 外键，已停止删除。")
        for parent_id in selected[parent]:
            connection.exec_driver_sql(
                f"UPDATE {identifier(child)} SET {identifier(column)} = NULL WHERE {identifier(column)} = ?",
                (parent_id,),
            )
    for table, row_ids in reversed(list(selected.items())):
        for row_id in row_ids:
            connection.exec_driver_sql(f"DELETE FROM {identifier(table)} WHERE id = ?", (row_id,))
    db.expire_all()
    return {table: len(row_ids) for table, row_ids in selected.items()}


def refresh_system(db, system_id):
    system = db.get(System, system_id)
    latest = db.scalar(select(ReviewRun).where(ReviewRun.system_id == system.id).order_by(
        ReviewRun.run_no.desc(), ReviewRun.id.desc()
    ).limit(1))
    if latest is not None:
        system.domain = latest.domain
        system.review_domain = latest.review_domain
    else:
        system.domain = "未知"
        system.review_domain = None
    system.latest_run_id = latest.id if latest else None
    system.latest_status = latest.status if latest else None
    system.latest_score = latest.average_score if latest else None
    system.latest_review_at = latest.created_at if latest else None
    _refresh_system_domain_state(db, system)
    db.flush()


def check_foreign_keys(db):
    violations = db.connection().exec_driver_sql("PRAGMA foreign_key_check").fetchmany(5)
    if violations:
        raise ValueError(f"外键检查失败，所有修改将回滚：{violations}")


def delete_run(db, run):
    system_id = run.system_id
    counts = delete_records(db, {"review_runs": {run.id}})
    refresh_system(db, system_id)
    check_foreign_keys(db)
    return counts


def select_targets(db, args):
    if args.run_no is not None:
        run = find_run(db, args.system_name, args.run_no, args.system_id)
        return {"review_runs": {run.id}}, run.system_id, {
            "system_id": run.system_id, "run_id": run.id, "run_no": run.run_no,
            "review_domain": run.review_domain or run.domain,
            "source_file_name": run.source_file_name, "created_at": str(run.created_at),
        }
    query = select(System).where(
        (System.system_alias == args.system_name) | (System.system_name == args.system_name)
    )
    if args.system_id is not None:
        query = query.where(System.id == args.system_id)
    systems = db.scalars(query.order_by(System.created_at.asc(), System.id.asc())).all()
    if args.older_duplicate:
        if args.system_id is not None or len(systems) != 2:
            raise ValueError("删除较早的同名系统必须匹配到两个系统，且不能同时指定 --system-id。")
        older, newer = systems
        return {"systems": {older.id}}, None, {
            "delete_system_id": older.id, "delete_created_at": str(older.created_at),
            "keep_system_id": newer.id, "keep_created_at": str(newer.created_at),
        }
    if len(systems) != 1:
        raise ValueError(f"必须精确匹配一个系统，实际匹配 {len(systems)} 个；请指定 --system-id。")
    system = systems[0]
    category = normalize_review_domain(args.review_domain)
    runs = db.scalars(select(ReviewRun).where(
        ReviewRun.system_id == system.id, run_domain_condition(category)
    )).all()
    roots = {"review_runs": {run.id for run in runs}}
    for model in (ReviewTask, ReviewUpload):
        condition = func.coalesce(model.requested_review_domain, model.requested_domain) == category
        query = select(model.id).where(model.system_id == system.id, condition)
        if model is ReviewTask:
            query = query.where(model.review_run_id.is_(None) | model.review_run_id.in_(roots["review_runs"]))
        roots[model.__tablename__] = set(db.scalars(query).all())
    return roots, system.id, {
        "system_id": system.id, "review_domain": category,
        "runs": [{"id": run.id, "run_no": run.run_no} for run in runs],
        "direct_targets": {table: sorted(row_ids) for table, row_ids in roots.items()},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--system-name", required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--run-no", type=int, help="系统总轮次 run_no，不是域内轮次")
    mode.add_argument("--review-domain", choices=("B", "M", "S", "S-OS"), help="删除该材料域的全部审核记录，保留系统主体")
    mode.add_argument("--older-duplicate", action="store_true", help="两个同名系统中删除创建更早的一个")
    parser.add_argument("--system-id", type=int)
    parser.add_argument("--apply", action="store_true", help="备份后实际删除；默认仅预览")
    args = parser.parse_args()
    database = args.database.resolve(strict=True)
    engine = create_engine(f"sqlite:///{database.as_posix()}")
    try:
        with Session(engine) as db:
            db.connection().exec_driver_sql("PRAGMA foreign_keys=ON")
            db.connection().exec_driver_sql("BEGIN IMMEDIATE" if args.apply else "BEGIN")
            existing_violations = db.connection().exec_driver_sql("PRAGMA foreign_key_check").fetchmany(5)
            if existing_violations:
                raise ValueError(f"数据库已有外键异常，请先处理：{existing_violations}")
            roots, refresh_id, details = select_targets(db, args)
            print(json.dumps(details, ensure_ascii=False, indent=2))
            if not args.apply:
                print("仅预览，数据库未修改。停止项目服务后，加 --apply 执行删除。")
                return
            backup = database.with_name(
                f"{database.stem}-before-delete-run-{datetime.now():%Y%m%d-%H%M%S}-{uuid4().hex[:8]}.db"
            )
            with closing(sqlite3.connect(str(database))) as source, closing(sqlite3.connect(str(backup))) as target:
                source.backup(target)
            print(f"数据库备份：{backup}")
            db.connection().exec_driver_sql("PRAGMA defer_foreign_keys=ON")
            counts = delete_records(db, roots)
            if refresh_id is not None:
                refresh_system(db, refresh_id)
            check_foreign_keys(db)
            db.commit()
            print("删除完成：" + json.dumps(counts, ensure_ascii=False))
            print("其他轮次不重新编号，上传压缩包和报告文件保留。")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
