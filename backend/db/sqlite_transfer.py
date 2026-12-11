"""Read-only source snapshots and verified import into an empty PostgreSQL."""
from __future__ import annotations

import hashlib
import importlib
import json
import logging
import math
import sqlite3
import tempfile
from contextlib import closing, contextmanager
from datetime import date, datetime
from pathlib import Path

from sqlalchemy import Boolean, DateTime, Float, Integer, String, create_engine, func, inspect, select, text
from sqlalchemy.exc import IntegrityError

from db.models import ACTIVE_UPLOAD_STATUSES, Base
from db import handover_models
from db.schema import require_current_schema
from db.transactions import COORDINATOR_LOCK_KEY

logger = logging.getLogger(__name__)

class TransferError(ValueError):
    pass


def check_sqlite(connection, *, repair_missing_summary_source=False):
    if connection.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
        raise TransferError("SQLite 完整性检查失败。")
    violations = []
    for violation in connection.execute("PRAGMA foreign_key_check"):
        table_name, row_id, parent, foreign_key_id = violation
        if repair_missing_summary_source and table_name == "workbook_extractions" and parent == "review_runs":
            keys = connection.execute('PRAGMA foreign_key_list("workbook_extractions")').fetchall()
            if any(key[0] == foreign_key_id and key[3] == "summary_source_run_id" and key[4] == "id" for key in keys):
                continue
        violations.append(violation)
        if len(violations) == 5:
            break
    if violations:
        raise TransferError(f"SQLite 存在孤立外键，表/行号：{[(row[0], row[1]) for row in violations]}")
    existing = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    for table_name, states in (("review_tasks", ("queued", "running")), ("review_uploads", ACTIVE_UPLOAD_STATUSES)):
        if table_name in existing:
            placeholders = ",".join("?" for state in states)
            if connection.execute(f'SELECT 1 FROM "{table_name}" WHERE status IN ({placeholders}) LIMIT 1', states).fetchone():
                raise TransferError(f"{table_name} 仍有活动记录，请先完成/取消上传及审核并停止服务。")


@contextmanager
def prepared_source(source_path: Path, backup_path: Path | None = None, *, repair_missing_summary_source=False):
    source_path = source_path.resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="review-sqlite-transfer-") as directory:
        working_path = Path(directory) / "working.db"
        with closing(sqlite3.connect(source_path.as_uri() + "?mode=ro", uri=True)) as original:
            check_sqlite(original, repair_missing_summary_source=repair_missing_summary_source)
            with closing(sqlite3.connect(str(working_path))) as working:
                original.backup(working)
            if backup_path is not None:
                backup_path = backup_path.resolve()
                if backup_path == source_path or backup_path.exists():
                    raise TransferError("备份路径已存在或与源库相同，请指定新的备份文件名。")
                backup_path.parent.mkdir(parents=True, exist_ok=True)
                with backup_path.open("xb"):
                    pass
                with closing(sqlite3.connect(str(backup_path))) as backup:
                    original.backup(backup)
        working_engine = create_engine(f"sqlite:///{working_path.as_posix()}")
        initializer = importlib.import_module("db.init_db")
        original_engine, original_path = initializer.engine, initializer.DATABASE_PATH
        try:
            initializer.engine, initializer.DATABASE_PATH = working_engine, working_path
            logger.info("检查和升级 SQLite 工作副本；原始文件保持只读。")
            initializer.upgrade_legacy_sqlite()
            yield working_engine
        finally:
            initializer.engine, initializer.DATABASE_PATH = original_engine, original_path
            working_engine.dispose()


def repair_summary_references(source, *, enabled=False):
    repairs = []
    with source.begin() as connection:
        rows = connection.exec_driver_sql(
            "SELECT id, summary_source_run_id FROM workbook_extractions "
            "WHERE summary_source_run_id IS NOT NULL AND NOT EXISTS "
            "(SELECT 1 FROM review_runs WHERE review_runs.id = workbook_extractions.summary_source_run_id) "
            "ORDER BY id"
        ).mappings().all()
        if rows and not enabled:
            raise TransferError(
                f"workbook_extractions id={rows[0]['id']} 的 summary_source_run_id 引用不存在的轮次；"
                "确认后可加 --repair-missing-summary-source，仅在迁移副本中清空失效概述来源引用，保留概述正文。"
            )
        for row in rows:
            connection.execute(text("UPDATE workbook_extractions SET summary_source_run_id = NULL WHERE id = :id"), {"id": row["id"]})
            repair = {"table": "workbook_extractions", "id": row["id"], "column": "summary_source_run_id", "old_value": row["summary_source_run_id"], "new_value": None}
            repairs.append(repair)
            logger.warning("迁移副本修复：table=workbook_extractions id=%s summary_source_run_id=%s -> NULL；保留概述正文", row["id"], row["summary_source_run_id"])
    return repairs


def _validated_row(table, row):
    values = dict(row)
    identity = values.get("id", "?")
    for column in table.columns:
        value = values[column.name]
        location = f"{table.name} id={identity} 字段 {column.name}"
        if value is None:
            if not column.nullable:
                raise TransferError(f"{location} 不允许为空。")
            continue
        if isinstance(column.type, Boolean):
            if type(value) not in (bool, int) or value not in (0, 1):
                raise TransferError(f"{location} 不是有效布尔值。")
            values[column.name] = bool(value)
        elif isinstance(column.type, Integer):
            if type(value) is not int or not -(2 ** 31) <= value < 2 ** 31:
                raise TransferError(f"{location} 超出 PostgreSQL INTEGER 范围或类型不正确。")
        elif isinstance(column.type, Float):
            if type(value) not in (int, float) or not math.isfinite(value):
                raise TransferError(f"{location} 不是有限数值。")
            values[column.name] = float(value)
        elif isinstance(column.type, DateTime):
            try:
                parsed = datetime.fromisoformat(value) if isinstance(value, str) else value
                if not isinstance(parsed, datetime) or parsed.tzinfo is not None:
                    raise ValueError()
                values[column.name] = parsed
            except (TypeError, ValueError):
                raise TransferError(f"{location} 不是有效 UTC 无时区时间。") from None
        elif isinstance(column.type, String):
            if not isinstance(value, str) or "\x00" in value or (column.type.length and len(value) > column.type.length):
                raise TransferError(f"{location} 类型、长度或 NUL 字符不兼容。")
    return values


def source_rows(connection, table, batch_size=250):
    quoted = connection.dialect.identifier_preparer.quote
    columns = ", ".join(quoted(column.name) for column in table.columns)
    order = ", ".join(quoted(column.name) for column in table.primary_key)
    result = connection.exec_driver_sql(f"SELECT {columns} FROM {quoted(table.name)} ORDER BY {order}").mappings()
    while batch := result.fetchmany(batch_size):
        yield [_validated_row(table, row) for row in batch]


def _digest_row(digest, row):
    encoded = json.dumps(dict(row), ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=lambda value: value.isoformat() if isinstance(value, (datetime, date)) else str(value)).encode("utf-8")
    digest.update(len(encoded).to_bytes(8, "big"))
    digest.update(encoded)


def inspect_source(source):
    report = {}
    with source.connect() as connection:
        for table in Base.metadata.sorted_tables:
            actual = {column["name"] for column in inspect(connection).get_columns(table.name)}
            if not set(table.columns.keys()).issubset(actual):
                raise TransferError(f"升级后的源表 {table.name} 缺少必要字段，请先检查 SQLite 版本。")
            count, digest = 0, hashlib.sha256()
            for batch in source_rows(connection, table):
                for row in batch:
                    _digest_row(digest, row)
                    count += 1
            report[table.name] = {"count": count, "sha256": digest.hexdigest()}
            logger.info("源表预检完成：table=%s rows=%s", table.name, count)
        unknown = sorted(set(inspect(connection).get_table_names()) - set(Base.metadata.tables))
    return report, unknown


def _insert_batch(destination, table, batch):
    try:
        with destination.begin_nested():
            destination.execute(table.insert(), batch)
    except IntegrityError:
        for row in batch:
            try:
                with destination.begin_nested():
                    destination.execute(table.insert(), row)
            except IntegrityError as error:
                diagnostic = getattr(error.orig, "diag", None)
                constraint = getattr(diagnostic, "constraint_name", None) or "未知约束"
                sqlstate = getattr(error.orig, "sqlstate", None) or "未知"
                reason = {
                    "23503": "外键引用的记录不存在",
                    "23505": "唯一键重复",
                    "23514": "字段值不符合检查约束",
                    "23502": "必填字段为空",
                }.get(sqlstate, "数据完整性约束冲突")
                raise TransferError(
                    f"导入失败：table={table.name} id={row.get('id', '?')} "
                    f"constraint={constraint} SQLSTATE={sqlstate}；{reason}。"
                    "目标写入将全部回滚，原始 SQLite 保持不变。"
                ) from None
        raise TransferError(f"导入失败：table={table.name} 批量完整性约束冲突；目标写入将全部回滚。") from None


def import_source(source, target, expected):
    require_current_schema(target)
    tables = Base.metadata.sorted_tables
    with target.begin() as destination:
        if not destination.scalar(text("SELECT pg_try_advisory_xact_lock(:key)"), {"key": COORDINATOR_LOCK_KEY}):
            raise TransferError("目标数据库正在被应用使用，请先停止服务。")
        names = ", ".join(destination.dialect.identifier_preparer.quote(table.name) for table in tables)
        destination.exec_driver_sql(f"LOCK TABLE {names} IN ACCESS EXCLUSIVE MODE")
        for table in tables:
            if destination.scalar(select(func.count()).select_from(table)):
                raise TransferError(f"目标表 {table.name} 非空，禁止覆盖。")
        with source.connect() as origin:
            for table in tables:
                self_columns = {foreign_key.parent.name for foreign_key in table.foreign_keys if foreign_key.column.table is table}
                for batch in source_rows(origin, table):
                    _insert_batch(destination, table, [{name: None if name in self_columns else value for name, value in row.items()} for row in batch])
                if self_columns:
                    for batch in source_rows(origin, table):
                        for row in batch:
                            destination.execute(table.update().where(table.c.id == row["id"]).values(**{name: row[name] for name in self_columns}))
                digest, count = hashlib.sha256(), 0
                for row in destination.execute(select(table).order_by(*table.primary_key)).mappings():
                    _digest_row(digest, row)
                    count += 1
                if {"count": count, "sha256": digest.hexdigest()} != expected[table.name]:
                    raise TransferError(f"{table.name} 导入后的计数或内容校验失败。")
                logger.info("目标表导入并校验完成（待事务提交）：table=%s rows=%s", table.name, count)
        for table in tables:
            if isinstance(table.c.id.type, Integer):
                sequence = destination.scalar(text("SELECT pg_get_serial_sequence(:table, 'id')"), {"table": table.name})
                next_id = max(1, (destination.scalar(select(func.max(table.c.id))) or 0) + 1)
                quoted_sequence = ".".join(destination.dialect.identifier_preparer.quote(part.strip('"')) for part in sequence.split("."))
                destination.exec_driver_sql(f"ALTER SEQUENCE {quoted_sequence} RESTART WITH {next_id}")


def transfer(source_path, target, *, apply=False, backup_path=None, allow_unmapped_tables=False, repair_missing_summary_source=False):
    if target.dialect.name != "postgresql":
        raise TransferError("目标必须为 PostgreSQL。")
    require_current_schema(target)
    with target.connect() as connection:
        for table in Base.metadata.sorted_tables:
            if connection.scalar(select(func.count()).select_from(table)):
                raise TransferError(f"目标表 {table.name} 非空，禁止覆盖。")
    if apply and backup_path is None:
        raise TransferError("正式迁移必须显式指定新的 SQLite 备份文件。")
    with prepared_source(Path(source_path), Path(backup_path) if apply else None, repair_missing_summary_source=repair_missing_summary_source) as source:
        repairs = repair_summary_references(source, enabled=repair_missing_summary_source)
        with closing(sqlite3.connect(source.url.database)) as working:
            check_sqlite(working)
        report, unknown = inspect_source(source)
        if apply and unknown and not allow_unmapped_tables:
            raise TransferError("源库有未映射表，请先预检并确认仅保留于 SQLite 备份：" + ", ".join(unknown))
        if apply:
            import_source(source, target, report)
        return {"mode": "apply" if apply else "dry_run", "tables": report, "unmapped_tables": unknown, "repairs": repairs, "backup": str(backup_path) if apply else None}
