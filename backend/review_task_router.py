"""HTTP routes for asynchronous review task submission and status."""
from __future__ import annotations

import json
import logging
import os
import time
import uuid
from pathlib import Path

import anyio

from fastapi import APIRouter, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from starlette.formparsers import MultiPartException
from starlette.requests import ClientDisconnect

from config import REVIEW_MAX_UPLOAD_BYTES, UPLOAD_DIR, setting
from db.session import SessionLocal, read_sessions
from db.models import System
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
from services.review_upload_service import (
    ReviewUploadError,
    UploadPreflight,
    begin_upload,
    cancel_upload,
    create_upload,
    fail_upload,
    get_upload,
    get_upload_status,
    queue_review_task,
    set_validating,
    stage_upload_confirmation,
    update_progress,
    upload_to_dict,
    validate_zip_file,
    _validate_upload_identity,
)
from services.request_runtime import UploadIdleTimeout, UploadLimitExceeded
from services.system_identity import SystemIdentityError, name_conflicts, validate_system_name
from services.system_identity import ensure_new_name


router = APIRouter()
logger = logging.getLogger(__name__)
UPLOAD_CHUNK_BYTES = 1024 * 1024
TEMP_UPLOAD_MAX_AGE_SECONDS = 24 * 60 * 60


@router.get("/systems/name-conflicts")
def check_system_name(system_name: str = Query(..., min_length=1, max_length=200)):
    try:
        name = validate_system_name(system_name)
    except SystemIdentityError as exc:
        raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": str(exc)}) from exc
    with SessionLocal() as db:
        return JSONResponse(content={"items": name_conflicts(db, name)}, headers={"Cache-Control": "no-store"})


@router.post("/review-uploads", status_code=201)
async def create_review_upload(payload: dict, request: Request):
    task_type = payload.get("task_type")
    system_id = payload.get("system_id")
    base_run_id = payload.get("base_run_id")
    file_name = Path(str(payload.get("file_name") or "")).name
    file_size = payload.get("file_size")
    contacts = payload.get("contacts")
    domain = payload.get("domain")
    system_name = payload.get("system_name")
    if task_type == "new_full":
        try:
            contacts = validate_contacts_payload(contacts or [])
        except ContactValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
    elif contacts not in (None, []):
        raise HTTPException(status_code=400, detail="已有系统上传不允许提交负责人信息。")
    try:
        upload = await run_in_threadpool(
            _create_upload,
            task_type,
            system_id,
            base_run_id,
            file_name,
            file_size,
            contacts,
            domain,
            system_name,
            payload.get("material_domain_action"),
            payload.get("source_review_domain"),
            payload.get("source_base_run_id"),
        )
    except ReviewUploadError as exc:
        _raise_upload_error(exc)
    return JSONResponse(
        status_code=201,
        content={"upload": upload_to_dict(upload)},
        headers={"Location": f"/api/review-uploads/{upload.id}", "Cache-Control": "no-store"},
    )


@router.put("/review-uploads/{upload_id}/content", status_code=202, responses={200: {"description": "上传完成，等待确认跳过旧格式文件"}})
async def receive_review_upload(upload_id: str, request: Request):
    try:
        upload = await run_in_threadpool(_begin_upload, upload_id)
    except ReviewUploadError as exc:
        _raise_upload_error(exc)

    temp_path = UPLOAD_DIR / (upload.temp_file_path or "")
    final_path = UPLOAD_DIR / "review-tasks" / f"{upload.id}.zip"
    try:
        logger.info("开始接收上传: upload_id=%s file=%s bytes=%s", upload.id, upload.file_name, upload.file_size)
        await run_in_threadpool(temp_path.parent.mkdir, parents=True, exist_ok=True)
        received = await _stream_upload(request, upload, temp_path)
        await run_in_threadpool(_set_validating, upload_id, received)
        logger.info("上传接收完成，开始 ZIP 校验: upload_id=%s bytes=%s", upload_id, received)
        preflight = await run_in_threadpool(validate_zip_file, temp_path, upload.file_size)
        await run_in_threadpool(os.replace, temp_path, final_path)
        relative_path = final_path.relative_to(UPLOAD_DIR).as_posix()
        if preflight.legacy_office_files:
            pending_upload = await run_in_threadpool(_stage_upload_confirmation, upload_id, relative_path, received, preflight)
        else:
            task = await run_in_threadpool(_queue_upload, upload_id, relative_path, received)
    except UploadLimitExceeded:
        await run_in_threadpool(_fail_upload, upload_id, "REVIEW_UPLOAD_TOO_LARGE", "上传文件超过大小限制。")
        await run_in_threadpool(_unlink_if_exists, temp_path)
        raise HTTPException(status_code=413, detail={"code": "REVIEW_UPLOAD_TOO_LARGE", "message": "上传文件超过大小限制。"})
    except UploadIdleTimeout:
        await run_in_threadpool(_fail_upload, upload_id, "UPLOAD_IDLE_TIMEOUT", "上传长时间未收到数据，请重新上传。")
        await run_in_threadpool(_unlink_if_exists, temp_path)
        raise HTTPException(status_code=408, detail={"code": "UPLOAD_IDLE_TIMEOUT", "message": "上传长时间未收到数据，请重新上传。"})
    except (ClientDisconnect, MultiPartException, ConnectionError):
        await run_in_threadpool(_fail_upload, upload_id, "UPLOAD_CLIENT_DISCONNECTED", "上传连接已断开，请重新上传。")
        await run_in_threadpool(_unlink_if_exists, temp_path)
        raise HTTPException(status_code=499, detail={"code": "UPLOAD_CLIENT_DISCONNECTED", "message": "上传连接已断开，请重新上传。"})
    except ReviewUploadError as exc:
        await run_in_threadpool(_fail_finalized_upload, upload_id, temp_path, final_path, exc.code, exc.message)
        _raise_upload_error(exc)
    except OSError as exc:
        await run_in_threadpool(_fail_finalized_upload, upload_id, temp_path, final_path, "UPLOAD_STORAGE_FAILED", "上传文件保存失败，请检查服务器磁盘空间。")
        raise HTTPException(status_code=500, detail={"code": "UPLOAD_STORAGE_FAILED", "message": "上传文件保存失败，请检查服务器磁盘空间。"}) from exc
    except Exception as exc:
        logger.exception("上传会话处理失败: upload_id=%s", upload_id)
        await run_in_threadpool(_fail_finalized_upload, upload_id, temp_path, final_path, "REVIEW_UPLOAD_FAILED", "上传处理失败，请重新上传。")
        raise HTTPException(status_code=500, detail={"code": "REVIEW_UPLOAD_FAILED", "message": "上传处理失败，请重新上传。"}) from exc

    if preflight.legacy_office_files:
        return JSONResponse(
            content={"upload": pending_upload},
            headers={"Location": f"/api/review-uploads/{upload_id}", "Cache-Control": "no-store"},
        )
    return await _queued_upload_response(request, upload_id, task.id)


@router.post("/review-uploads/{upload_id}/confirm", status_code=202)
async def confirm_review_upload(upload_id: str, request: Request):
    try:
        task = await run_in_threadpool(_queue_upload, upload_id, confirmed=True)
    except ReviewUploadError as exc:
        _raise_upload_error(exc)
    return await _queued_upload_response(request, upload_id, task.id)


async def _queued_upload_response(request: Request, upload_id: str, task_id: int) -> JSONResponse:
    logger.info("材料上传审核已入队: upload_id=%s task_id=%s", upload_id, task_id)
    manager_warning = None
    manager = _manager(request)
    if manager is None or not manager.accepting:
        manager_warning = {
            "code": "REVIEW_TASK_MANAGER_UNAVAILABLE",
            "message": "文件已上传并入队，审核服务暂未唤醒，请稍后查询任务状态。",
        }
        logger.error("审核管理器不可用，保留已入队上传: upload_id=%s task_id=%s", upload_id, task_id)
    else:
        try:
            manager.wake()
        except Exception:
            manager_warning = {
                "code": "REVIEW_TASK_MANAGER_WAKE_FAILED",
                "message": "文件已上传并入队，审核服务暂未唤醒，请稍后查询任务状态。",
            }
            logger.exception("唤醒审核管理器失败: upload_id=%s task_id=%s", upload_id, task_id)
    response_content = {"upload": await run_in_threadpool(_read_upload, upload_id), "task": await run_in_threadpool(_read_task, task_id)}
    if manager_warning is not None:
        response_content["warning"] = manager_warning
    return JSONResponse(
        status_code=202,
        content=response_content,
        headers={"Location": f"/api/review-tasks/{task_id}", "Cache-Control": "no-store"},
    )


@router.get("/review-uploads/{upload_id}")
async def read_review_upload(upload_id: str):
    result = await run_in_threadpool(_read_upload, upload_id)
    if result is None:
        raise HTTPException(status_code=404, detail={"code": "REVIEW_UPLOAD_NOT_FOUND", "message": "上传会话不存在。"})
    return JSONResponse(content={"upload": result}, headers={"Cache-Control": "no-store"})


@router.delete("/review-uploads/{upload_id}")
async def delete_review_upload(upload_id: str):
    try:
        upload = await run_in_threadpool(_cancel_upload, upload_id)
    except ReviewUploadError as exc:
        _raise_upload_error(exc)
    return JSONResponse(content={"upload": upload_to_dict(upload)}, headers={"Cache-Control": "no-store"})


@router.post("/review/full")
async def submit_new_full_review(
    request: Request,
    file: UploadFile = File(...),
    contacts_json: str = Form(...),
    domain: str | None = Form(default=None),
    system_name: str | None = Form(default=None),
    material_domain_action: str | None = Form(default=None),
    source_review_domain: str | None = Form(default=None),
    source_base_run_id: int | None = Form(default=None),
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
        requested_domain=domain,
        system_name=system_name,
        material_domain_action=material_domain_action,
        source_review_domain=source_review_domain,
        source_base_run_id=source_base_run_id,
    )


@router.post("/systems/{system_id}/review/full")
async def submit_existing_full_review(
    system_id: int, request: Request, file: UploadFile = File(...),
    domain: str | None = Form(default=None), base_run_id: int | None = Form(default=None),
    material_domain_action: str | None = Form(default=None),
    source_review_domain: str | None = Form(default=None),
    source_base_run_id: int | None = Form(default=None),
):
    return await _submit_task(
        request=request,
        file=file,
        task_type="existing_full",
        system_id=system_id,
        base_run_id=base_run_id,
        requested_domain=domain,
        material_domain_action=material_domain_action,
        source_review_domain=source_review_domain,
        source_base_run_id=source_base_run_id,
    )


@router.post("/systems/{system_id}/recheck")
async def submit_recheck(
    system_id: int, request: Request, file: UploadFile = File(...), review_domain: str | None = Query(default=None),
    material_domain_action: str | None = Form(default=None), source_review_domain: str | None = Form(default=None),
    source_base_run_id: int | None = Form(default=None),
):
    if any(value is not None for value in (material_domain_action, source_review_domain, source_base_run_id)):
        raise HTTPException(400, detail={"code": "REVIEW_DOMAIN_ACTION_INVALID", "message": "域操作参数仅适用于已有系统的重新完整审核。", "context": {}})
    manager = _manager(request)
    _require_manager(manager)
    try:
        basis = await run_in_threadpool(_recheck_basis, system_id, review_domain)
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
        requested_domain=review_domain or basis["previous_report"].get("review_domain"),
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
    requested_domain: str | None = None,
    system_name: str | None = None,
    material_domain_action: str | None = None,
    source_review_domain: str | None = None,
    source_base_run_id: int | None = None,
):
    if task_type != "existing_full" and any(value is not None for value in (material_domain_action, source_review_domain, source_base_run_id)):
        raise HTTPException(400, detail={"code": "REVIEW_DOMAIN_ACTION_INVALID", "message": "域操作参数仅适用于已有系统的重新完整审核。", "context": {}})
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
        # Preserve the legacy job result for archives the ZIP reader cannot open.
        preflight = await run_in_threadpool(validate_zip_file, temp_path, size, require_zip=False)
        if preflight.legacy_office_files:
            raise ReviewUploadError(
                409, "REVIEW_UPLOAD_CONFIRMATION_REQUIRED",
                "ZIP 含无法参与预审的旧格式文件，请通过上传会话提交并确认。",
                preflight.to_dict(),
            )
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
            requested_domain,
            system_name,
            material_domain_action,
            source_review_domain,
            source_base_run_id,
        )
    except ReviewUploadError as exc:
        await run_in_threadpool(_unlink_if_exists, temp_path)
        _raise_upload_error(exc)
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


def _create_upload(task_type, system_id, base_run_id, file_name, file_size, contacts, domain=None, system_name=None,
                   material_domain_action=None, source_review_domain=None, source_base_run_id=None):
    with SessionLocal() as db:
        return create_upload(
            db,
            task_type=task_type,
            system_id=system_id,
            base_run_id=base_run_id,
            file_name=file_name,
            file_size=file_size,
            contacts=contacts,
            domain=domain,
            system_name=system_name,
            material_domain_action=material_domain_action,
            source_review_domain=source_review_domain,
            source_base_run_id=source_base_run_id,
        )


def _begin_upload(upload_id: str):
    with SessionLocal() as db:
        return begin_upload(db, upload_id)


def _set_validating(upload_id: str, received: int):
    with SessionLocal() as db:
        return set_validating(db, upload_id, received)


def _fail_upload(upload_id: str, code: str, message: str):
    with SessionLocal() as db:
        return fail_upload(db, upload_id, code, message)


def _fail_finalized_upload(upload_id: str, temp_path: Path, final_path: Path, code: str, message: str) -> None:
    with SessionLocal() as db:
        upload = fail_upload(db, upload_id, code, message)
        _unlink_if_exists(temp_path)
        if upload is None or upload.status != "review_queued":
            _unlink_if_exists(final_path)


def _stage_upload_confirmation(upload_id: str, relative_path: str, received: int, preflight: UploadPreflight) -> dict:
    with SessionLocal() as db:
        return stage_upload_confirmation(db, upload_id, relative_path, received, preflight)


def _queue_upload(upload_id: str, relative_path: str | None = None, received: int | None = None, *, confirmed: bool = False):
    with SessionLocal() as db:
        return queue_review_task(db, upload_id, relative_path, received, confirmed=confirmed)


def _cancel_upload(upload_id: str):
    with SessionLocal() as db:
        return cancel_upload(db, upload_id)


def _read_upload(upload_id: str) -> dict | None:
    with read_sessions(SessionLocal)() as db:
        return get_upload_status(db, upload_id)


def _preflight_upload(upload_id: str) -> dict | None:
    with SessionLocal() as db:
        upload = get_upload(db, upload_id)
        if upload is not None and upload.status == "created":
            try:
                _validate_upload_identity(db, upload.task_type, upload.system_id, upload.base_run_id, exclude_upload_id=upload_id)
                if upload.requested_system_name:
                    ensure_new_name(db, upload.requested_system_name, exclude_upload_id=upload.id)
            except (ReviewTaskError, SystemIdentityError) as exc:
                raise ReviewUploadError(exc.status_code, exc.code, exc.message, exc.context) from exc
        return upload_to_dict(upload) if upload is not None else None


async def _stream_upload(request: Request, upload, destination: Path) -> int:
    size_limit = upload.file_size
    declared_size = request.headers.get("content-length")
    if declared_size is not None and declared_size.isdecimal() and int(declared_size) > size_limit:
        raise ReviewUploadError(413, "REVIEW_UPLOAD_TOO_LARGE", "上传文件超过声明大小或系统限制。")
    received = 0
    last_update = time.monotonic()
    last_log = last_update
    async with await anyio.open_file(destination, "wb") as output:
        async for chunk in request.stream():
            if not chunk:
                continue
            received += len(chunk)
            if received > size_limit:
                raise ReviewUploadError(413, "REVIEW_UPLOAD_TOO_LARGE", "上传文件超过声明大小或系统限制。")
            for offset in range(0, len(chunk), UPLOAD_CHUNK_BYTES):
                await output.write(chunk[offset:offset + UPLOAD_CHUNK_BYTES])
            if time.monotonic() - last_update >= 0.5:
                await run_in_threadpool(_update_progress, upload.id, received)
                last_update = time.monotonic()
                if last_update - last_log >= 5:
                    logger.info("上传接收进度: upload_id=%s bytes=%s total=%s", upload.id, received, upload.file_size)
                    last_log = last_update
    await run_in_threadpool(_update_progress, upload.id, received)
    return received


def _update_progress(upload_id: str, received: int) -> None:
    with SessionLocal() as db:
        update_progress(db, upload_id, received)


def _raise_upload_error(exc: ReviewUploadError) -> None:
    raise HTTPException(status_code=exc.status_code, detail=exc.detail(), headers=exc.headers)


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


def _recheck_basis(system_id: int, review_domain: str | None = None) -> dict:
    with SessionLocal() as db:
        return get_recheck_basis(db, system_id, review_domain=review_domain)


def _create_task(
    task_type: str,
    system_id: int | None,
    base_run_id: int | None,
    filename: str,
    relative_path: str,
    size: int,
    request_payload: dict | None,
    requested_domain: str | None = None,
    system_name: str | None = None,
    material_domain_action: str | None = None,
    source_review_domain: str | None = None,
    source_base_run_id: int | None = None,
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
            requested_domain=requested_domain,
            requested_review_domain=requested_domain,
            system_name=system_name,
            material_domain_action=material_domain_action,
            source_review_domain=source_review_domain,
            source_base_run_id=source_base_run_id,
        )


def _read_task(task_id: int) -> dict | None:
    with read_sessions(SessionLocal)() as db:
        return get_review_task(db, task_id)


def _list_tasks(active: bool, limit: int) -> dict:
    with read_sessions(SessionLocal)() as db:
        return list_review_tasks(db, active=active, limit=limit)


def _copy_upload(source, destination: Path) -> int:
    size_limit = setting("REVIEW_MAX_UPLOAD_BYTES", REVIEW_MAX_UPLOAD_BYTES)
    source.seek(0)
    total = 0
    try:
        with destination.open("wb") as output:
            while True:
                chunk = source.read(UPLOAD_CHUNK_BYTES)
                if not chunk:
                    break
                total += len(chunk)
                if total > size_limit:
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
