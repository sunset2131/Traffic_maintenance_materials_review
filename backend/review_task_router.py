"""HTTP routes for asynchronous review task submission and status."""
from __future__ import annotations

import json
import os
import time
import uuid
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from config import REVIEW_MAX_UPLOAD_BYTES, UPLOAD_DIR
from db.session import SessionLocal
from services.contact_service import ContactValidationError, validate_contacts_payload
from services.recheck_service import RecheckNotFoundError, RecheckStateError, get_recheck_basis
from services.review_task_service import (
    ReviewTaskError,
    create_review_task,
    get_review_task,
    list_review_tasks,
    mark_task_failed,
    preflight_task_submission,
    review_task_to_dict,
)


router = APIRouter()
UPLOAD_CHUNK_BYTES = 1024 * 1024
TEMP_UPLOAD_MAX_AGE_SECONDS = 24 * 60 * 60


@router.post("/review/full")
async def submit_new_full_review(
    request: Request,
    file: UploadFile = File(...),
    contacts_json: str = Form(...),
):
    try:
        contacts = validate_contacts_payload(json.loads(contacts_json))
    except json.JSONDecodeError:
        raise HTTPException(status_code=400, detail="负责人 JSON 格式不正确")
    except ContactValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return await _submit_task(
        request=request,
        file=file,
        task_type="new_full",
        request_payload={"contacts": contacts},
    )


@router.post("/systems/{system_id}/review/full")
async def submit_existing_full_review(system_id: int, request: Request, file: UploadFile = File(...)):
    return await _submit_task(
        request=request,
        file=file,
        task_type="existing_full",
        system_id=system_id,
    )


@router.post("/systems/{system_id}/recheck")
async def submit_recheck(system_id: int, request: Request, file: UploadFile = File(...)):
    manager = _manager(request)
    _require_manager(manager)
    try:
        basis = await run_in_threadpool(_recheck_basis, system_id)
    except RecheckNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except RecheckStateError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if not basis["needs_recheck"]:
        return {
            "status": "passed",
            "message": "该系统最新审核已通过，无需复审",
            "latest_run_id": basis["base_run_id"],
        }
    return await _submit_task(
        request=request,
        file=file,
        task_type="recheck",
        system_id=system_id,
        base_run_id=basis["base_run_id"],
    )


@router.get("/review-tasks/{task_id}")
async def read_review_task(task_id: int):
    result = await run_in_threadpool(_read_task, task_id)
    if result is None:
        raise HTTPException(status_code=404, detail="审核任务不存在")
    return JSONResponse(content={"task": result}, headers={"Cache-Control": "no-store"})


@router.get("/review-tasks")
async def read_review_tasks(
    active: bool | None = Query(default=None),
    recent: bool = Query(default=False),
    limit: int = Query(default=20, ge=1, le=100),
):
    if active is True and recent:
        raise HTTPException(status_code=400, detail="active 与 recent 不能同时为 true")
    use_active = not recent
    result = await run_in_threadpool(_list_tasks, use_active, limit)
    return JSONResponse(content=result, headers={"Cache-Control": "no-store"})


async def _submit_task(
    *,
    request: Request,
    file: UploadFile,
    task_type: str,
    system_id: int | None = None,
    base_run_id: int | None = None,
    request_payload: dict | None = None,
):
    manager = _manager(request)
    _require_manager(manager)
    filename = Path(file.filename or "").name
    if not filename or not filename.lower().endswith(".zip"):
        raise HTTPException(status_code=400, detail="仅支持 .zip 格式的压缩包")

    try:
        await run_in_threadpool(_preflight, task_type, system_id, base_run_id)
    except ReviewTaskError as exc:
        _raise_task_error(exc)

    temp_dir = UPLOAD_DIR / "review-tasks" / ".tmp"
    final_dir = UPLOAD_DIR / "review-tasks"
    await run_in_threadpool(temp_dir.mkdir, parents=True, exist_ok=True)
    await run_in_threadpool(final_dir.mkdir, parents=True, exist_ok=True)
    token = uuid.uuid4().hex
    temp_path = temp_dir / f"{token}.upload"
    final_path = final_dir / f"{token}.zip"
    relative_path = final_path.relative_to(UPLOAD_DIR).as_posix()

    try:
        size = await run_in_threadpool(_copy_upload, file.file, temp_path)
        await run_in_threadpool(os.replace, temp_path, final_path)
        task = await run_in_threadpool(
            _create_task,
            task_type,
            system_id,
            base_run_id,
            filename,
            relative_path,
            size,
            request_payload,
        )
    except ReviewTaskError as exc:
        await run_in_threadpool(_unlink_if_exists, temp_path)
        await run_in_threadpool(_unlink_if_exists, final_path)
        _raise_task_error(exc)
    except Exception:
        await run_in_threadpool(_unlink_if_exists, temp_path)
        await run_in_threadpool(_unlink_if_exists, final_path)
        raise

    try:
        manager.wake()
    except Exception:
        await run_in_threadpool(
            mark_task_failed,
            SessionLocal,
            task.id,
            "REVIEW_TASK_INTERRUPTED",
            "审核任务管理器不可用，请重新提交。",
        )
        raise HTTPException(
            status_code=503,
            detail={
                "code": "REVIEW_TASK_MANAGER_UNAVAILABLE",
                "message": "审核任务管理器不可用。",
                "context": {"task_id": task.id},
            },
        )

    resource = review_task_to_dict(task)
    return JSONResponse(
        status_code=202,
        content={"task": resource},
        headers={
            "Location": f"/api/review-tasks/{task.id}",
            "Cache-Control": "no-store",
        },
    )


def _manager(request: Request):
    return getattr(request.app.state, "review_task_manager", None)


def _require_manager(manager) -> None:
    if manager is None or not manager.accepting:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "REVIEW_TASK_MANAGER_UNAVAILABLE",
                "message": "审核任务管理器不可用。",
                "context": {},
            },
        )


def _preflight(task_type: str, system_id: int | None, base_run_id: int | None) -> None:
    with SessionLocal() as db:
        preflight_task_submission(db, task_type, system_id, base_run_id)


def _recheck_basis(system_id: int) -> dict:
    with SessionLocal() as db:
        return get_recheck_basis(db, system_id)


def _create_task(
    task_type: str,
    system_id: int | None,
    base_run_id: int | None,
    filename: str,
    relative_path: str,
    size: int,
    request_payload: dict | None,
):
    with SessionLocal() as db:
        return create_review_task(
            db,
            task_type=task_type,
            system_id=system_id,
            base_run_id=base_run_id,
            source_file_name=filename,
            source_file_path=relative_path,
            source_file_size=size,
            request_payload=request_payload,
        )


def _read_task(task_id: int) -> dict | None:
    with SessionLocal() as db:
        return get_review_task(db, task_id)


def _list_tasks(active: bool, limit: int) -> dict:
    with SessionLocal() as db:
        return list_review_tasks(db, active=active, limit=limit)


def _copy_upload(source, destination: Path) -> int:
    source.seek(0)
    total = 0
    try:
        with destination.open("wb") as output:
            while True:
                chunk = source.read(UPLOAD_CHUNK_BYTES)
                if not chunk:
                    break
                total += len(chunk)
                if total > REVIEW_MAX_UPLOAD_BYTES:
                    raise ReviewTaskError(413, "REVIEW_UPLOAD_TOO_LARGE", "上传文件超过大小限制。")
                output.write(chunk)
    except Exception:
        _unlink_if_exists(destination)
        raise
    if total == 0:
        raise ReviewTaskError(400, "REVIEW_UPLOAD_EMPTY", "上传文件为空。")
    return total


def _unlink_if_exists(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def cleanup_stale_review_uploads() -> int:
    """Remove abandoned temporary uploads older than one day."""
    temp_dir = UPLOAD_DIR / "review-tasks" / ".tmp"
    if not temp_dir.exists():
        return 0
    cutoff = time.time() - TEMP_UPLOAD_MAX_AGE_SECONDS
    removed = 0
    for path in temp_dir.iterdir():
        try:
            if path.is_file() and path.stat().st_mtime < cutoff:
                path.unlink()
                removed += 1
        except OSError:
            continue
    return removed


def _raise_task_error(exc: ReviewTaskError) -> None:
    raise HTTPException(
        status_code=exc.status_code,
        detail=exc.detail(),
        headers=exc.headers,
    )
