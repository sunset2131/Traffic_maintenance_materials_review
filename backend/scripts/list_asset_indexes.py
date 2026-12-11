"""Read-only report of asset indexing status for every review run."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import func, select

from db.models import AssetIndex, ReviewRun, System
from db.schema import require_current_schema
from db.session import SessionLocal, engine
from services.asset_common import decode
from services.domain_catalog import stored_review_domain


def fetch_rows(system_id=None, review_domain=None):
    query = (
        select(
            ReviewRun.id.label("run_id"),
            ReviewRun.run_no,
            ReviewRun.status.label("review_status"),
            ReviewRun.domain,
            ReviewRun.review_domain,
            System.id.label("system_id"),
            System.system_name,
            System.system_alias,
            AssetIndex.id.label("index_id"),
            AssetIndex.status.label("index_status"),
            AssetIndex.assets_status,
            AssetIndex.documents_status,
            AssetIndex.version.label("index_version"),
            AssetIndex.coverage_json,
            AssetIndex.error_code,
            AssetIndex.updated_at,
        )
        .join(System, System.id == ReviewRun.system_id)
        .outerjoin(AssetIndex, AssetIndex.run_id == ReviewRun.id)
    )
    if system_id is not None:
        query = query.where(ReviewRun.system_id == system_id)
    if review_domain and review_domain != "all":
        category = func.coalesce(ReviewRun.review_domain, ReviewRun.domain)
        if review_domain == "B":
            query = query.where(category.in_(("B", "BM")))
        elif review_domain == "S-OS":
            query = query.where(category.in_(("S-OS", "OS")))
        else:
            query = query.where(category == review_domain)
    query = query.order_by(System.id, ReviewRun.run_no.desc(), ReviewRun.id.desc())

    with SessionLocal() as db:
        records = db.execute(query).mappings().all()

    rows = []
    for record in records:
        coverage = decode(record["coverage_json"], {}) if record["coverage_json"] else {}
        documents = coverage.get("documents", {}) if isinstance(coverage, dict) else {}
        attempt = coverage.get("documents_attempt") if isinstance(coverage, dict) else None
        rows.append(
            {
                "system_id": record["system_id"],
                "system_name": record["system_alias"] or record["system_name"],
                "review_run_id": record["run_id"],
                "run_no": record["run_no"],
                "review_domain": stored_review_domain(record["review_domain"], record["domain"]),
                "review_status": record["review_status"],
                "index_id": record["index_id"],
                "index_status": record["index_status"] or "not_created",
                "assets_status": record["assets_status"] or "not_created",
                "documents_status": record["documents_status"] or "not_created",
                "projection_version": coverage.get("projection_version") if isinstance(coverage, dict) else None,
                "document_blocks": documents.get("blocks") if isinstance(documents, dict) else None,
                "document_errors": documents.get("errors") if isinstance(documents, dict) else None,
                "document_attempt": attempt,
                "error_code": record["error_code"],
                "updated_at": record["updated_at"].isoformat(sep=" ") if record["updated_at"] else None,
            }
        )
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--system-id", type=int, help="只查询指定系统")
    parser.add_argument("--domain", choices=("all", "B", "M", "S", "S-OS"), default="all")
    parser.add_argument("--json", action="store_true", help="以 JSON 输出，便于重定向或进一步处理")
    args = parser.parse_args()
    try:
        if engine.dialect.name != "postgresql":
            raise ValueError("资产索引状态查询需要 PostgreSQL，请检查 DATABASE_URL。")
        require_current_schema(engine)
        rows = fetch_rows(args.system_id, args.domain)
        if args.json:
            print(json.dumps(rows, ensure_ascii=False, indent=2))
            return

        headers = ("系统", "域", "轮次", "审核", "索引ID", "台账", "文档", "投影版本", "文档块", "错误", "更新时间")
        values = [
            (
                row["system_name"], row["review_domain"], f"第{row['run_no']}轮 ({row['review_run_id']})",
                row["review_status"], row["index_id"] or "-", row["assets_status"], row["documents_status"],
                row["projection_version"] or "-", row["document_blocks"] if row["document_blocks"] is not None else "-",
                row["error_code"] or "-", row["updated_at"] or "-",
            )
            for row in rows
        ]
        widths = [max(len(str(headers[column])), *(len(str(row[column])) for row in values)) if values else len(headers[column]) for column in range(len(headers))]
        print(" | ".join(str(value).ljust(widths[position]) for position, value in enumerate(headers)))
        print("-+-".join("-" * width for width in widths))
        for row in values:
            print(" | ".join(str(value).ljust(widths[position]) for position, value in enumerate(row)))
        created = sum(row["index_id"] is not None for row in rows)
        terminal = {"ready", "partial", "failed"}
        finished = sum(row["index_id"] is not None and row["assets_status"] in terminal and row["documents_status"] in terminal for row in rows)
        print(f"共 {len(rows)} 个审核轮次；已创建索引 {created} 个；索引处理结束 {finished} 个；未创建索引 {len(rows) - created} 个。")
    except Exception as error:
        print(f"查询失败（{type(error).__name__}）：{error}", file=sys.stderr)
        raise SystemExit(1)
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
