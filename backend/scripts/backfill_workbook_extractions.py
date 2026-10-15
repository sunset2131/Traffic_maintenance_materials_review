"""Backfill standardized workbook snapshots from retained review ZIPs."""
from __future__ import annotations

import argparse
import json
import logging
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select

from config import DATABASE_PATH, UPLOAD_DIR
from db.init_db import init_db
from db.models import ReviewRun, ReviewTask, WorkbookExtraction
from db.session import SessionLocal
from services.workbook_extraction_service import (
    TEMPLATES,
    _failed,
    extract_workbooks,
    stage_inherited_extractions,
    stage_run_extractions,
)

logger = logging.getLogger("workbook_backfill")


def _archive_for_task(task: ReviewTask) -> Path | None:
    root = UPLOAD_DIR.resolve()
    archive = (root / task.source_file_path).resolve()
    try:
        archive.relative_to(root)
    except ValueError:
        return None
    return archive if archive.is_file() and archive.suffix.lower() == ".zip" else None


def _latest_same_domain_run_id(db, run: ReviewRun) -> int | None:
    previous = db.execute(select(ReviewRun).where(ReviewRun.system_id == run.system_id, ReviewRun.run_no < run.run_no).order_by(ReviewRun.run_no.desc()).limit(1)).scalar_one_or_none()
    if previous is None or previous.domain != run.domain:
        return None
    boundary = db.execute(select(ReviewRun.run_no).where(ReviewRun.system_id == run.system_id, ReviewRun.run_no < run.run_no, ReviewRun.domain != run.domain).order_by(ReviewRun.run_no.desc()).limit(1)).scalar_one_or_none() or 0
    return db.execute(select(ReviewRun.id).where(ReviewRun.system_id == run.system_id, ReviewRun.domain == run.domain, ReviewRun.run_no > boundary, ReviewRun.run_no < run.run_no).order_by(ReviewRun.run_no.desc()).limit(1)).scalar_one_or_none()


def _same_domain_interval_contains(db, run: ReviewRun, source_run_id: int) -> bool:
    source = db.get(ReviewRun, source_run_id)
    if source is None or source.system_id != run.system_id or source.domain != run.domain or source.run_no >= run.run_no:
        return False
    boundary = db.execute(select(ReviewRun.run_no).where(ReviewRun.system_id == run.system_id, ReviewRun.run_no < run.run_no, ReviewRun.domain != run.domain).order_by(ReviewRun.run_no.desc()).limit(1)).scalar_one_or_none() or 0
    return source.run_no > boundary


def _backup_database() -> Path | None:
    if DATABASE_PATH is None or not DATABASE_PATH.is_file():
        return None
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target = DATABASE_PATH.with_name(f"{DATABASE_PATH.stem}-before-workbook-backfill-{stamp}{DATABASE_PATH.suffix}")
    suffix = 1
    while target.exists():
        target = DATABASE_PATH.with_name(f"{DATABASE_PATH.stem}-before-workbook-backfill-{stamp}-{suffix}{DATABASE_PATH.suffix}")
        suffix += 1
    source_connection = sqlite3.connect(str(DATABASE_PATH))
    try:
        backup_connection = sqlite3.connect(str(target))
        try:
            source_connection.backup(backup_connection)
        finally:
            backup_connection.close()
    finally:
        source_connection.close()
    return target


def backfill(apply: bool) -> dict:
    init_db()
    prepared = []
    with SessionLocal() as db:
        runs = db.execute(select(ReviewRun).order_by(ReviewRun.system_id, ReviewRun.run_no, ReviewRun.id)).scalars().all()
        for run in runs:
            existing = db.execute(select(WorkbookExtraction.id).where(WorkbookExtraction.review_run_id == run.id).limit(1)).scalar_one_or_none()
            if existing is not None:
                prepared.append({"run_id": run.id, "action": "skipped_existing"})
                continue
            if run.review_type == "force_pass":
                try:
                    report = json.loads(run.merged_report_json or "{}")
                except (TypeError, json.JSONDecodeError):
                    report = {}
                source_run_id = report.get("force_pass_base_run_id")
                if not isinstance(source_run_id, int):
                    source_run_id = _latest_same_domain_run_id(db, run)
                elif not _same_domain_interval_contains(db, run, source_run_id):
                    source_run_id = None
                prepared.append({"run_id": run.id, "action": "inherit", "source_run_id": source_run_id})
                continue

            task = db.execute(select(ReviewTask).where(ReviewTask.review_run_id == run.id)).scalar_one_or_none()
            archive = _archive_for_task(task) if task is not None else None
            if archive is None:
                parsed = {kind: _failed("SOURCE_ARCHIVE_MISSING", "未找到该轮审核保存的原始 ZIP，无法回填。", source_file=None) for kind in TEMPLATES.get(str(run.domain or "").upper(), {"interfaces": None, "assets": None})}
                prepared.append({"run_id": run.id, "action": "archive_missing", "parsed": parsed})
                continue
            try:
                parsed = extract_workbooks(archive.read_bytes(), run.domain)
                prepared.append({"run_id": run.id, "action": "parsed", "parsed": parsed})
            except Exception as exc:
                logger.error("历史清单读取失败: run_id=%s error_type=%s", run.id, type(exc).__name__)
                parsed = {kind: _failed("BACKFILL_READ_FAILED", "原始 ZIP 读取失败，无法回填。") for kind in TEMPLATES.get(str(run.domain or "").upper(), {"interfaces": None, "assets": None})}
                prepared.append({"run_id": run.id, "action": "archive_error", "parsed": parsed})

    backup = _backup_database() if apply else None
    if apply:
        with SessionLocal() as db:
            try:
                for entry in prepared:
                    run = db.get(ReviewRun, entry["run_id"])
                    if run is None:
                        continue
                    existing = db.execute(select(WorkbookExtraction.id).where(WorkbookExtraction.review_run_id == run.id).limit(1)).scalar_one_or_none()
                    if existing is not None:
                        entry["action"] = "skipped_existing" if entry["action"] != "skipped_existing" else entry["action"]
                        continue
                    if entry["action"] == "inherit":
                        source_run_id = entry.get("source_run_id")
                        if source_run_id is not None:
                            stage_inherited_extractions(db, source_run_id, run)
                        else:
                            missing = {kind: {"status": "missing"} for kind in TEMPLATES.get(str(run.domain or "").upper(), {"interfaces": None, "assets": None})}
                            stage_run_extractions(db, run, missing)
                    elif "parsed" in entry:
                        previous_run_id = _latest_same_domain_run_id(db, run)
                        stage_run_extractions(db, run, entry["parsed"], inherit_from_run_id=previous_run_id)
                    entry.pop("parsed", None)
                db.commit()
            except Exception:
                db.rollback()
                raise

    visible = []
    for entry in prepared:
        item = {key: value for key, value in entry.items() if key != "parsed"}
        if "parsed" in entry:
            item["workbooks"] = {
                kind: {
                    "status": workbook.get("status"),
                    "sheets": len(workbook.get("sheets", [])),
                    "rows": sum(len(sheet.get("rows", [])) for sheet in workbook.get("sheets", [])),
                    "error_code": workbook.get("error_code"),
                }
                for kind, workbook in entry["parsed"].items()
            }
        visible.append(item)
    summary = {"mode": "apply" if apply else "dry_run", "backup": str(backup) if backup else None, "runs": len(prepared), "results": visible}
    summary["counts"] = {action: sum(1 for entry in prepared if entry["action"] == action) for action in sorted({entry["action"] for entry in prepared})}
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Back up SQLite and persist missing extraction snapshots.")
    args = parser.parse_args()
    result = backfill(args.apply)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
