"""Validate or migrate a stopped SQLite deployment into an empty PostgreSQL."""
import argparse
import json
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from db.session import engine
from db.sqlite_transfer import TransferError, transfer
from db.schema import upgrade_schema


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path, help="原始 SQLite 文件；只读，不会修改。")
    parser.add_argument("--backup", type=Path, help="正式迁移必填：尚不存在的 SQLite 备份路径。")
    parser.add_argument("--apply", action="store_true", help="实际导入；不指定时只预检。")
    parser.add_argument("--init-schema", action="store_true", help="先显式初始化/升级 PostgreSQL 表结构；即使预检也会创建表，但不导入业务数据。")
    parser.add_argument("--allow-unmapped-tables", action="store_true", help="确认未映射旧表仅保留在 SQLite 备份中，不导入 PostgreSQL。")
    parser.add_argument("--repair-missing-summary-source", action="store_true", help="仅在临时迁移副本中清空指向不存在轮次的概述来源引用；保留概述正文及原始 SQLite。")
    return parser


def main():
    args = build_parser().parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        if engine.dialect.name != "postgresql":
            raise TransferError("实际 .env / DATABASE_URL 必须指向 PostgreSQL，不能仍为 SQLite。")
        if not args.source.is_file():
            raise TransferError("SQLite 源文件不存在，请从项目根目录运行并核对 --source。")
        if args.apply and args.backup is None:
            raise TransferError("正式迁移必须通过 --backup 指定新的 SQLite 备份文件。")
        if args.init_schema:
            print("正在显式初始化/升级 PostgreSQL 表结构……", flush=True)
            upgrade_schema(engine)
        print("模式：正式导入（先备份）" if args.apply else "模式：只读预检（不导入业务数据）", flush=True)
        print(json.dumps(transfer(args.source, engine, apply=args.apply, backup_path=args.backup, allow_unmapped_tables=args.allow_unmapped_tables, repair_missing_summary_source=args.repair_missing_summary_source), ensure_ascii=False, indent=2))
        print("迁移完成，计数和内容校验已通过。请核对服务器 .env 后启动服务。" if args.apply else "预检通过。确认表数量、unmapped_tables 和目标配置后，再使用 --backup ... --apply。", flush=True)
    except TransferError as error:
        print(str(error), file=sys.stderr)
        raise SystemExit(1)
    except Exception as error:
        print(f"迁移失败（{type(error).__name__}）；目标写入已回滚，未修改原始 SQLite。请检查权限、连接和源数据。", file=sys.stderr)
        raise SystemExit(1)
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
