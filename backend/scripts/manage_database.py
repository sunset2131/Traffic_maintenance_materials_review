"""Upgrade or check the PostgreSQL schema selected by DATABASE_URL."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from db.schema import SchemaStateError, require_current_schema, upgrade_schema
from db.session import engine


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("upgrade", "check"))
    args = parser.parse_args()
    try:
        if engine.dialect.name != "postgresql":
            raise ValueError("请先通过 DATABASE_URL 指定 PostgreSQL。")
        if args.action == "upgrade":
            upgrade_schema(engine)
        require_current_schema(engine)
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
