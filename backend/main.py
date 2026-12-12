"""
交维材料 AI 审核系统 — FastAPI 入口
"""
import json
import asyncio
import logging
import os
import time
from contextlib import asynccontextmanager
from threading import Event
from typing import Annotated, Literal

from fastapi import FastAPI, File, UploadFile, HTTPException, Request, Query
from fastapi.responses import Response
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError

from config import (
    BACKEND_HOST,
    BACKEND_PORT,
    BACKEND_RELOAD,
    BASE_DIR,
    ENV_FILE,
    DATABASE_URL,
    DEBUG_REVIEW_ENDPOINTS_ENABLED,
    UPLOAD_DIR,
    OUTPUT_DIR,
    ASSET_QA_ENABLED,
    STARTUP_ENV,
    configure_settings_provider,
    setting,
    settings_scope,
)
from db.init_db import init_db
from db.models import ReviewMilestoneSummary, ReviewRun, System
from db.session import ReadSessionLocal, SessionLocal, engine, read_engine, read_sessions
from pipeline.orchestrator import run as run_pipeline
from pipeline.orchestrator import load_rules, match_check_items
from pipeline.archive_handler import extract_and_filter
from pipeline.domain_detector import detect_domain
from pipeline.doc_parser import parse_material_directory
from services.pdf_report import build_review_pdf
from services.report_export import (
    ReportExportLimitError,
    build_report_filename,
    report_response_headers,
)
from services.xlsx_report import build_review_xlsx
from services.material_privacy import redact_material_report
from services.contact_service import (
    ContactValidationError,
    list_system_contacts,
    replace_system_contacts,
)
from services.force_pass_service import ForcePassError, force_pass_system
from services.review_store import (
    get_review_run_detail,
    get_review_run_raw,
    get_system_runs,
    get_system_review_summary,
    list_system_review_items,
    list_systems,
    update_system_alias,
)
from services.source_evidence import (
    EvidencePreviewError,
    list_item_evidence,
    preview_deadline,
    render_evidence_preview_in_worker,
    resolve_evidence_preview,
    resolve_markdown,
)
from services.system_service import SystemAliasValidationError
from services.domain_catalog import ReviewDomainError, category_fields, stored_review_domain
from services.review_task_manager import ReviewTaskManager
from services.milestone_summary_manager import MilestoneSummaryManager
from services.workbook_summary_manager import WorkbookSummaryManager
from services.milestone_summary_service import ensure_milestone_summary, retry_milestone_summary
from services.milestone_timeline_service import MilestoneFeedError, get_milestone_event, list_milestone_feed, list_milestones
from services.review_task_service import recover_interrupted_tasks
from services.review_upload_service import recover_interrupted_uploads
from services.upload_expiry import cleanup_terminal_upload_archives, expire_uploads
from review_task_router import cleanup_stale_review_uploads, router as review_task_router
from address_book_router import router as address_book_router
from workbook_extraction_router import router as workbook_extraction_router
from material_template_router import router as material_template_router
import asset_router
import asset_ledger_router
from settings_router import router as settings_router
from auth_router import COOKIE, AuthenticationMiddleware, router as auth_router
from services import authentication, evidence_markdown, item_materials
from integration_router import router as integration_router
from services.runtime_settings.runtime import SettingsRuntime
from services.process_control import InstanceLock, start_process_runtime, stop_owned_processes
from services.request_runtime import RequestRuntimeMiddleware, run_heavy
from services.review_observability import configure_logging

# 日志配置
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)
configure_logging()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期：启动时确保必要目录和数据库表存在"""
    coordinator = InstanceLock("coordinator")
    if not coordinator.acquire():
        coordinator.close()
        raise RuntimeError("同一数据库已有审核协调服务运行，禁止重复启动或增加 API workers")
    managers = []
    upload_housekeeper = None
    settings_housekeeper = None
    try:
        start_process_runtime()
        UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        init_db()
        runtime_settings = SettingsRuntime(
            SessionLocal, ENV_FILE, STARTUP_ENV,
            build_path=BASE_DIR / "frontend" / "dist" / "settings-build.json",
        )
        app.state.runtime_settings = runtime_settings
        configure_settings_provider(runtime_settings.live)
        settings_housekeeper = asyncio.create_task(_maintain_runtime_settings(runtime_settings))
        asset_engine = None
        ledger_engine = None
        if engine.dialect.name == "postgresql":
            from sqlalchemy import create_engine
            from sqlalchemy.orm import sessionmaker
            from services.asset_ledger.runtime import AssetLedgerRuntime
            ledger_engine = create_engine(DATABASE_URL, pool_size=1, max_overflow=0, pool_timeout=5, pool_pre_ping=True, hide_parameters=True, connect_args={"connect_timeout": 10, "options": "-c timezone=UTC -c statement_timeout=120000 -c lock_timeout=5000"})
            ledger_manager = AssetLedgerRuntime(sessionmaker(ledger_engine, expire_on_commit=False))
            managers.append(ledger_manager)
            ledger_manager.start()
        if ASSET_QA_ENABLED and engine.dialect.name == "postgresql":
            from sqlalchemy import create_engine
            from sqlalchemy.orm import sessionmaker
            from services.asset_runtime import AssetRuntime
            asset_engine = create_engine(DATABASE_URL, pool_size=2, max_overflow=0, pool_timeout=5, pool_pre_ping=True, hide_parameters=True, connect_args={"connect_timeout": 10, "options": "-c timezone=UTC -c statement_timeout=10000 -c lock_timeout=3000"})
            asset_router.SessionLocal = sessionmaker(asset_engine, expire_on_commit=False)
            asset_manager = AssetRuntime(asset_router.SessionLocal)
            managers.append(asset_manager)
            asset_manager.start()
        interrupted_uploads = recover_interrupted_uploads(SessionLocal)
        with SessionLocal() as db:
            cleanup_terminal_upload_archives(db)
        removed_uploads = cleanup_stale_review_uploads()
        interrupted_tasks = recover_interrupted_tasks(SessionLocal)
        milestone_summary_manager = MilestoneSummaryManager(SessionLocal)
        workbook_summary_manager = WorkbookSummaryManager(SessionLocal)
        review_task_manager = ReviewTaskManager(SessionLocal)
        app.state.milestone_summary_manager = milestone_summary_manager
        app.state.workbook_summary_manager = workbook_summary_manager
        app.state.review_task_manager = review_task_manager
        for manager in (milestone_summary_manager, workbook_summary_manager, review_task_manager):
            managers.append(manager)
            manager.start()
        logger.info("上传目录: %s；输出目录: %s", UPLOAD_DIR, OUTPUT_DIR)
        logger.info("清理审核临时上传: %s，恢复中断上传: %s，恢复中断任务: %s", removed_uploads, interrupted_uploads, interrupted_tasks)
        upload_housekeeper = asyncio.create_task(_maintain_upload_sessions())
        yield
    finally:
        if settings_housekeeper is not None:
            settings_housekeeper.cancel()
            try:
                await settings_housekeeper
            except asyncio.CancelledError:
                pass
        if upload_housekeeper is not None:
            upload_housekeeper.cancel()
            try:
                await upload_housekeeper
            except asyncio.CancelledError:
                pass
        stop_owned_processes()
        try:
            for manager in reversed(managers):
                manager.stop(wait=True)
            engine.dispose()
            if read_engine is not engine:
                read_engine.dispose()
            asset_router.SessionLocal = None
            if locals().get("asset_engine") is not None:
                asset_engine.dispose()
            if locals().get("ledger_engine") is not None:
                ledger_engine.dispose()
        finally:
            configure_settings_provider(None)
            coordinator.close()


def _expire_upload_sessions():
    with SessionLocal() as db:
        removed = expire_uploads(db)
        cleanup_terminal_upload_archives(db)
    if removed:
        logger.info("过期上传会话已释放: count=%s", removed)
    cleanup_stale_review_uploads()


async def _maintain_upload_sessions():
    while True:
        await asyncio.sleep(30)
        try:
            await run_in_threadpool(_expire_upload_sessions)
        except Exception:
            logger.exception("上传会话清理失败，将在下次重试")


async def _maintain_runtime_settings(runtime):
    while True:
        await asyncio.sleep(2)
        try:
            await run_in_threadpool(runtime.refresh, wait_for_stability=True)
        except Exception:
            logger.warning("设置文件重载失败，将在下次重试")


app = FastAPI(
    title="交维材料 AI 审核系统",
    description="上传交维材料压缩包，自动解析并生成 AI 审核报告",
    version="0.1.0",
    lifespan=lifespan,
)

app.include_router(review_task_router, prefix="/api")
app.include_router(address_book_router, prefix="/api")
app.include_router(workbook_extraction_router, prefix="/api")
app.include_router(material_template_router, prefix="/api")
app.include_router(asset_router.router, prefix="/api")
app.include_router(asset_ledger_router.router, prefix="/api")
app.include_router(settings_router, prefix="/api")
app.include_router(auth_router, prefix="/api")
app.include_router(integration_router, prefix="/api")
app.state.auth_session_factory = SessionLocal
app.add_middleware(RequestRuntimeMiddleware)
app.add_middleware(AuthenticationMiddleware, session_factory=ReadSessionLocal)


@app.get("/api/health", include_in_schema=False)
def readiness():
    status = "ok"
    status_code = 200
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except SQLAlchemyError:
        status = "unavailable"
        status_code = 503
    return JSONResponse(
        {"service": "regulatory-review", "status": status},
        status_code=status_code,
        headers={"Cache-Control": "no-store"},
    )


@app.get("/api/features", include_in_schema=False)
def app_features():
    backend_enabled = bool(ASSET_QA_ENABLED)
    page_enabled = bool(setting("ASSET_QA_PAGE_ENABLED"))
    return JSONResponse(
        {
            "asset_qa_enabled": backend_enabled,
            "asset_qa_page_enabled": page_enabled,
            "asset_qa_visible": backend_enabled and page_enabled,
        },
        headers={"Cache-Control": "no-store"},
    )


@app.get("/")
def health_check():
    """Minimal public liveness response; detailed readiness remains at /api/health."""
    return JSONResponse({"status": "ok"}, headers={"Cache-Control": "no-store"})


@app.post("/api/review")
async def review_archive(file: UploadFile = File(...)):
    """
    上传交维材料 ZIP 压缩包，执行 AI 审核并返回报告。

    Args:
        file: ZIP 格式压缩包（仅支持 .zip）

    Returns:
        审核报告 JSON
    """
    _require_debug_review_endpoints()
    # 校验文件类型
    if not file.filename or not file.filename.lower().endswith(".zip"):
        raise HTTPException(
            status_code=400,
            detail="仅支持 .zip 格式的压缩包",
        )

    # 读取文件内容
    zip_bytes = await file.read()

    if not zip_bytes:
        raise HTTPException(status_code=400, detail="上传文件为空")

    # 保存到 uploads/ 目录（用于问题排查）
    saved_name = f"{int(time.time())}_{file.filename}"
    saved_path = UPLOAD_DIR / saved_name
    await run_in_threadpool(saved_path.write_bytes, zip_bytes)
    logger.info(f"文件已保存: {saved_path}")

    # 执行审核管道
    try:
        report = await run_heavy(run_pipeline, zip_bytes)
    except NotImplementedError as e:
        # 管道中部分模块尚未实现时的友好提示
        raise HTTPException(
            status_code=501,
            detail={
                "error": "部分功能尚未实现",
                "detail": str(e),
                "hint": "后续开发阶段将逐步实现各模块",
            },
        )
    except Exception as e:
        logger.exception("审核管道执行失败")
        raise HTTPException(
            status_code=500,
            detail=f"审核处理失败: {str(e)}",
        )

    return redact_material_report(
        report,
        redact_sensitive_values=False,
    )


@app.get("/api/systems")
def get_system_list(
    domain: str | None = Query(default=None),
    review_domain: str | None = Query(default=None),
    system_type: str | None = Query(default=None),
):
    """获取已审核系统列表。"""
    with read_sessions(SessionLocal)() as db:
        try:
            result = list_systems(db, domain=domain, review_domain=review_domain, system_type=system_type)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    return JSONResponse(result)


@app.put("/api/systems/{system_id}/alias")
def update_system_display_alias(system_id: int, payload: dict):
    """Set or clear a system display alias."""
    if "alias" not in payload:
        raise HTTPException(status_code=400, detail="缺少系统别名字段 alias")
    try:
        with SessionLocal() as db:
            system = update_system_alias(db, system_id, payload.get("alias"))
    except SystemAliasValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.exception("系统别名保存失败: system_id=%s", system_id)
        raise HTTPException(status_code=500, detail=f"系统别名保存失败: {str(e)}")
    if system is None:
        raise HTTPException(status_code=404, detail="系统不存在")
    return system


@app.post("/api/systems/{system_id}/force-pass")
async def force_pass_system_review(system_id: int, request: Request, review_domain: str | None = Query(default=None)):
    return await run_heavy(_force_pass_system_response, system_id, review_domain)


def _force_pass_system_response(system_id: int, review_domain: str | None = None):
    return JSONResponse(_force_pass_system_review(system_id, review_domain), headers={"Cache-Control": "no-store"})


def _force_pass_system_review(system_id: int, review_domain: str | None = None):
    """Mark the latest failed review as passed and notify enabled contacts."""
    try:
        with SessionLocal() as db:
            result = force_pass_system(db, system_id, review_domain)
    except ForcePassError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)
    except ReviewDomainError:
        raise
    except Exception as e:
        logger.exception("人工确认通过失败: system_id=%s", system_id)
        raise HTTPException(status_code=500, detail=f"人工确认通过失败: {str(e)}")

    result["message"] = "已人工确认通过。"
    return result


@app.get("/api/systems/{system_id}/contacts")
def get_system_contacts(system_id: int):
    """获取某个系统的负责人列表。"""
    with read_sessions(SessionLocal)() as db:
        items = list_system_contacts(db, system_id)
    if items is None:
        raise HTTPException(status_code=404, detail="系统不存在")
    return {"items": items}


@app.put("/api/systems/{system_id}/contacts")
def update_system_contacts(system_id: int, payload: dict):
    """整体覆盖某个系统的负责人列表。"""
    try:
        with SessionLocal() as db:
            items = replace_system_contacts(
                db=db,
                system_id=system_id,
                contacts=payload.get("contacts"),
            )
    except ContactValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.exception("负责人保存失败: system_id=%s", system_id)
        raise HTTPException(status_code=500, detail=f"负责人保存失败: {str(e)}")

    if items is None:
        raise HTTPException(status_code=404, detail="系统不存在")
    return {"items": items}


@app.exception_handler(ReviewDomainError)
async def invalid_review_domain(_request: Request, exc: ReviewDomainError):
    return JSONResponse(status_code=400, content={"detail": {"code": "REVIEW_DOMAIN_INVALID", "message": str(exc)}})


@app.get("/api/systems/{system_id}/runs")
def get_system_run_history(system_id: int, review_domain: str | None = Query(default=None)):
    """获取某个系统的审核/复审历史。"""
    try:
        with read_sessions(SessionLocal)() as db:
            result = get_system_runs(db, system_id, review_domain)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if result is None:
        raise HTTPException(status_code=404, detail="系统不存在")
    return result


@app.get("/api/systems/{system_id}/review-summary")
def get_system_review_summary_endpoint(
    system_id: int,
    review_domain: str | None = Query(default="all"),
):
    with read_sessions(SessionLocal)() as db:
        result = get_system_review_summary(db, system_id, review_domain)
    if result is None:
        raise HTTPException(status_code=404, detail="系统不存在")
    return JSONResponse(result, headers={"Cache-Control": "no-store"})


@app.get("/api/systems/{system_id}/review-items")
async def get_system_review_items(
    system_id: int,
    review_domain: str | None = Query(default="all"),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=200),
    status: str | None = Query(default=None, pattern="^(passed|warning|failed)$"),
):
    def load_items():
        with SessionLocal() as db:
            result = list_system_review_items(db, system_id, review_domain, offset=offset, limit=limit, status=status)
        if result is None:
            raise HTTPException(status_code=404, detail="系统不存在")
        return JSONResponse(result, headers={"Cache-Control": "no-store"})
    return await run_heavy(load_items, wait_timeout=1)


@app.get("/api/review-runs/{run_id}")
async def get_review_run(run_id: int, view: Literal["compact"] | None = None):
    """获取某次审核的合并报告详情。"""
    return await run_heavy(_review_run_response, run_id, False, view == "compact", wait_timeout=1)


def _review_run_response(run_id: int, raw: bool, compact: bool = False):
    with SessionLocal() as db:
        if raw:
            result = get_review_run_raw(db, run_id)
        elif compact:
            result = get_review_run_detail(db, run_id, include_items=False)
        else:
            result = get_review_run_detail(db, run_id)
    if result is None:
        raise HTTPException(status_code=404, detail="审核记录不存在")
    return JSONResponse(result, headers={"Cache-Control": "no-store"})


@app.get("/api/review-runs/{run_id}/raw")
async def get_review_run_raw_report(run_id: int):
    """获取某次审核的原始 JSON 和合并后 JSON。"""
    return await run_heavy(_review_run_response, run_id, True, wait_timeout=1)


@app.get("/api/milestones")
async def get_milestone_timeline(
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    processing_status: str | None = Query(None, pattern="^(queued|running|succeeded|failed)$"),
    status: str | None = Query(None, pattern="^(passed|failed)$"),
    summary_status: str | None = Query(None, pattern="^(pending|generating|ready|failed)$"),
    review_domain: str | None = None,
    view: Literal["feed"] | None = None,
    cursor: Annotated[str | None, Query(max_length=4000)] = None,
    q: Annotated[str, Query(max_length=200)] = "",
    event_id: Annotated[list[str] | None, Query(max_length=30)] = None,
):
    if view == "feed":
        return await _read_milestone_feed(None, limit, processing_status, status, summary_status, review_domain, cursor, q, event_id)
    return await run_heavy(_milestone_response, None, limit, offset, processing_status, status, summary_status, review_domain, wait_timeout=1)


def _milestone_response(system_id, limit, offset, processing_status, status, summary_status, review_domain=None):
    with SessionLocal() as db:
        result = list_milestones(db, system_id=system_id, limit=limit, offset=offset,
                                 processing_status=processing_status, review_status=status,
                                 summary_status=summary_status, review_domain=review_domain)
    if result is None:
        raise HTTPException(status_code=404, detail="系统不存在")
    return JSONResponse(result, headers={"Cache-Control": "no-store"})


@app.get("/api/systems/{system_id}/milestones")
async def get_system_milestone_timeline(
    system_id: int,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    processing_status: str | None = Query(None, pattern="^(queued|running|succeeded|failed)$"),
    status: str | None = Query(None, pattern="^(passed|failed)$"),
    summary_status: str | None = Query(None, pattern="^(pending|generating|ready|failed)$"),
    review_domain: str | None = None,
    view: Literal["feed"] | None = None,
    cursor: Annotated[str | None, Query(max_length=4000)] = None,
    q: Annotated[str, Query(max_length=200)] = "",
    event_id: Annotated[list[str] | None, Query(max_length=30)] = None,
):
    if view == "feed":
        return await _read_milestone_feed(system_id, limit, processing_status, status, summary_status, review_domain, cursor, q, event_id)
    return await run_heavy(_milestone_response, system_id, limit, offset, processing_status, status, summary_status, review_domain, wait_timeout=1)


async def _read_milestone_feed(system_id, limit, processing_status, status, summary_status, review_domain, cursor, q, event_id):
    options = dict(system_id=system_id, limit=limit, cursor=cursor, q=q, event_ids=event_id or (),
                   processing_status=processing_status, review_status=status,
                   summary_status=summary_status, review_domain=review_domain)
    try:
        if q.strip():
            return await run_heavy(_milestone_feed_response, options, SessionLocal, wait_timeout=1)
        return await run_in_threadpool(_milestone_feed_response, options, read_sessions(SessionLocal))
    except MilestoneFeedError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


def _milestone_feed_response(options, session_factory):
    with session_factory() as db:
        result = list_milestone_feed(db, **options)
    if result is None:
        raise HTTPException(status_code=404, detail="系统不存在")
    return JSONResponse(result, headers={"Cache-Control": "no-store"})


@app.get("/api/milestones/events/{event_id}")
async def get_milestone_event_detail(event_id: str, system_id: int | None = None):
    def load_event():
        with SessionLocal() as db:
            result = get_milestone_event(db, event_id, system_id=system_id)
        if result is None:
            raise HTTPException(status_code=404, detail="进度事件不存在。")
        return JSONResponse(result, headers={"Cache-Control": "no-store"})

    try:
        return await run_heavy(load_event, wait_timeout=1)
    except MilestoneFeedError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@app.post("/api/review-runs/{run_id}/milestone-summary/retry", status_code=202)
async def retry_review_milestone_summary(run_id: int, request: Request):
    manager = getattr(request.app.state, "milestone_summary_manager", None)
    if manager is None or not manager.ready:
        raise HTTPException(status_code=503, detail="里程碑说明服务暂不可用")
    def enqueue():
        with SessionLocal() as db:
            if db.get(ReviewRun, run_id) is None:
                raise HTTPException(status_code=404, detail="审核记录不存在")
            previous = db.execute(select(ReviewMilestoneSummary).where(ReviewMilestoneSummary.review_run_id == run_id)).scalar_one_or_none()
            if previous is None:
                row = ensure_milestone_summary(db, db.get(ReviewRun, run_id))
                db.commit()
            elif previous.status == "failed":
                row = retry_milestone_summary(db, run_id)
            else:
                raise HTTPException(status_code=409, detail=f"当前说明状态为 {previous.status}，不可重试")
            return {"review_run_id": run_id, "summary_status": row.status}
    response = await run_in_threadpool(enqueue)
    manager.wake()
    return response


@app.get("/api/review-runs/{run_id}/items/{item_id}/evidence")
async def get_review_item_evidence(run_id: int, item_id: int):
    try:
        return await run_in_threadpool(_list_item_evidence, run_id, item_id)
    except EvidencePreviewError as exc:
        raise HTTPException(status_code=exc.http_status, detail=exc.detail()) from None


def _material_scope(run_id, item_id):
    with read_sessions(SessionLocal)() as db:
        return item_materials.snapshot(db, run_id, item_id)


@settings_scope()
def _list_item_materials(run_id, item_id):
    deadline = preview_deadline()
    return item_materials.listing(_material_scope(run_id, item_id), deadline)


@app.get("/api/review-runs/{run_id}/items/{item_id}/materials")
async def get_review_item_materials(run_id: int, item_id: int):
    try:
        result = await run_heavy(_list_item_materials, run_id, item_id)
        return JSONResponse(result, headers={"Cache-Control": "no-store"})
    except EvidencePreviewError as exc:
        raise HTTPException(status_code=exc.http_status, detail=exc.detail()) from None


@settings_scope()
def _build_item_material_preview(run_id, item_id, material_id, cancelled):
    if cancelled.is_set():
        return None
    deadline = preview_deadline()
    source, _, _ = item_materials.resolve(_material_scope(run_id, item_id), material_id, deadline)
    return render_evidence_preview_in_worker(source, deadline, cancelled)


@app.get("/api/review-runs/{run_id}/items/{item_id}/materials/{material_id}/preview.pdf")
async def get_review_item_material_preview(request: Request, run_id: int, item_id: int, material_id: str):
    return await _serve_preview(request, run_id, item_id, material_id, _build_item_material_preview)


@app.get("/api/review-runs/{run_id}/items/{item_id}/evidence/{evidence_id}/preview.pdf")
async def get_review_item_evidence_preview(request: Request, run_id: int, item_id: int, evidence_id: str):
    return await _serve_preview(request, run_id, item_id, evidence_id, _build_item_evidence_preview)


async def _serve_preview(request, run_id, item_id, evidence_id, build):
    cancelled = Event()
    disconnect = asyncio.create_task(_cancel_disconnected_preview(request, cancelled))
    try:
        result = await run_heavy(build, run_id, item_id, evidence_id, cancelled)
    except EvidencePreviewError as exc:
        raise HTTPException(status_code=exc.http_status, detail=exc.detail()) from None
    finally:
        cancelled.set()
        disconnect.cancel()
        await asyncio.gather(disconnect, return_exceptions=True)
    if result is None:
        return Response(status_code=204)
    pdf_bytes, matches, preview_status = result
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Cache-Control": "no-store",
            "X-Evidence-Matches": ",".join(f"{page}:{x}:{y}" for page, x, y in matches),
            "X-Evidence-Preview-Status": preview_status,
        },
    )


@app.get("/api/review-runs/{run_id}/items/{item_id}/evidence/{evidence_id}/markdown")
async def get_evidence_markdown(request: Request, run_id: int, item_id: int, evidence_id: str):
    return await _serve_reading(request, run_id, item_id, evidence_id, compare=False)


@app.get("/api/review-runs/{run_id}/items/{item_id}/evidence/{evidence_id}/comparison")
async def compare_evidence(request: Request, run_id: int, item_id: int, evidence_id: str):
    return await _serve_reading(request, run_id, item_id, evidence_id, compare=True)


@app.get("/api/review-runs/{run_id}/items/{item_id}/materials/{material_id}/markdown")
async def get_material_markdown(request: Request, run_id: int, item_id: int, material_id: str):
    return await _serve_reading(request, run_id, item_id, material_id, compare=False, material=True)


@app.get("/api/review-runs/{run_id}/items/{item_id}/materials/{material_id}/comparison")
async def compare_material(request: Request, run_id: int, item_id: int, material_id: str):
    return await _serve_reading(request, run_id, item_id, material_id, compare=True, material=True)


async def _serve_reading(request, run_id, item_id, evidence_id, *, compare, material=False):
    cancelled = Event()
    disconnect = asyncio.create_task(_cancel_disconnected_preview(request, cancelled))
    try:
        result = await run_heavy(
            _read_evidence_markdown, run_id, item_id, evidence_id, request.cookies.get(COOKIE),
            preview_deadline(), cancelled, compare, material,
        )
        return result if result is not None else Response(status_code=204)
    except EvidencePreviewError as exc:
        headers = {"Retry-After": "5"} if exc.http_status == 429 else None
        raise HTTPException(status_code=exc.http_status, detail=exc.detail(), headers=headers) from None
    finally:
        cancelled.set()
        disconnect.cancel()
        await asyncio.gather(disconnect, return_exceptions=True)


@settings_scope()
def _read_evidence_markdown(run_id, item_id, evidence_id, cookie, deadline, cancelled, compare=False, material=False):
    def authorize():
        try:
            session = authentication.read_session(ReadSessionLocal, cookie) if cookie else None
        except SQLAlchemyError:
            raise EvidencePreviewError("service_unavailable", "暂时无法核验登录状态。", 503) from None
        if session is None:
            raise EvidencePreviewError("AUTH_LOGIN_REQUIRED", "请重新登录。", 401)
        if session.limited:
            raise EvidencePreviewError("AUTH_PASSWORD_CHANGE_REQUIRED", "请先修改密码。", 403)

    if cancelled.is_set():
        return None
    if material:
        resolved = item_materials.resolve(_material_scope(run_id, item_id), evidence_id, deadline,
                                          markdown=True, compare=compare)
    else:
        with read_sessions(SessionLocal)() as db:
            resolved = resolve_markdown(db, run_id, item_id, evidence_id, compare=compare)
    source, origin_id, run_no = resolved[:3]
    comparison = {"origin": origin_id, "chain": resolved[3]} if compare else None
    result = evidence_markdown.read_in_worker(source, deadline, cancelled, authorize, comparison=comparison)
    if result is None or cancelled.is_set():
        return None
    return JSONResponse({
        "run_id": run_id, "item_id": item_id, "evidence_id": evidence_id,
        "evidence_run_id": origin_id, "evidence_run_no": run_no, **result,
    }, headers={"Cache-Control": "no-store"})


async def _cancel_disconnected_preview(request: Request, cancelled: Event) -> None:
    while (await request.receive())["type"] != "http.disconnect":
        pass
    cancelled.set()


def _list_item_evidence(run_id: int, item_id: int) -> dict:
    with read_sessions(SessionLocal)() as db:
        return list_item_evidence(db, run_id, item_id)


@settings_scope()
def _build_item_evidence_preview(run_id: int, item_id: int, evidence_id: str, cancelled: Event):
    if cancelled.is_set():
        return None
    deadline = preview_deadline()
    with read_sessions(SessionLocal)() as db:
        source = resolve_evidence_preview(db, run_id, item_id, evidence_id)
    return render_evidence_preview_in_worker(source, deadline, cancelled)


@app.get("/api/review-runs/{run_id}/report.pdf")
async def download_review_run_pdf(run_id: int):
    return await run_heavy(_download_review_run_pdf, run_id)


def _download_review_run_pdf(run_id: int):
    """下载某次审核的 PDF 报告。"""
    with SessionLocal() as db:
        run, system, merged_report = _load_review_export(db, run_id)
        db.expunge_all()
        db.close()

        try:
            pdf_bytes = build_review_pdf(run, merged_report)
        except RuntimeError as e:
            raise HTTPException(status_code=501, detail=str(e))
        except Exception as e:
            logger.exception("PDF 报告生成失败: run_id=%s", run_id)
            raise HTTPException(status_code=500, detail=f"PDF 报告生成失败: {str(e)}")

    filename = build_report_filename(system, run_id, "pdf", fallback=run)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers=report_response_headers(filename, run_id, "pdf"),
    )


@app.get("/api/review-runs/{run_id}/report.xlsx")
async def download_review_run_xlsx(run_id: int):
    return await run_heavy(_download_review_run_xlsx, run_id)


def _download_review_run_xlsx(run_id: int):
    """下载某次审核的 XLSX 报告。"""
    with SessionLocal() as db:
        run, system, merged_report = _load_review_export(db, run_id)
        db.expunge_all()
        db.close()
        try:
            xlsx_bytes = build_review_xlsx(run, merged_report)
        except ReportExportLimitError as e:
            logger.warning("XLSX 报告超过导出限制: run_id=%s", run_id)
            raise HTTPException(status_code=500, detail=str(e))
        except RuntimeError as e:
            raise HTTPException(status_code=501, detail=str(e))
        except Exception:
            logger.exception("XLSX 报告生成失败: run_id=%s", run_id)
            raise HTTPException(status_code=500, detail="XLSX 报告生成失败")

    filename = build_report_filename(system, run_id, "xlsx", fallback=run)
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers=report_response_headers(filename, run_id, "xlsx"),
    )


def _load_review_export(db, run_id: int) -> tuple[ReviewRun, System | None, dict]:
    run = db.get(ReviewRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="审核记录不存在")
    try:
        merged_report = json.loads(run.merged_report_json)
    except (json.JSONDecodeError, TypeError):
        logger.exception("审核记录 JSON 解析失败: run_id=%s", run_id)
        raise HTTPException(status_code=500, detail="审核记录 JSON 解析失败")
    if not isinstance(merged_report, dict):
        raise HTTPException(status_code=500, detail="审核记录 JSON 格式异常")
    merged_report.update(category_fields(stored_review_domain(getattr(run, "review_domain", None), run.domain)))
    merged_report = redact_material_report(
        merged_report,
        redact_sensitive_values=False,
    )
    return run, db.get(System, run.system_id), merged_report


# --- 开发测试接口（随代码进度自动扩展） ---

@app.post("/api/test/raw")
async def test_raw(file: UploadFile = File(...)):
    """
    最简测试：直接调用 orchestrator.run()，返回原始报告。
    用于快速验证管道代码是否生效（排除测试框架干扰）。
    """
    _require_debug_review_endpoints()
    if not file.filename or not file.filename.lower().endswith(".zip"):
        raise HTTPException(status_code=400, detail="仅支持 .zip 格式的压缩包")
    zip_bytes = await file.read()
    if not zip_bytes:
        raise HTTPException(status_code=400, detail="上传文件为空")
    return await run_heavy(run_pipeline, zip_bytes)




@app.post("/api/test/pipeline")
async def test_pipeline(file: UploadFile = File(...)):
    """
    开发测试接口：运行当前已实现的全量管道。

    每完成一个新模块，本接口自动覆盖新的处理步骤。
    返回各步骤的执行状态（implemented / stub / error），
    便于快速验证当前进度。

    当前已实现：
    - Step 1: ZIP 解压 + 临时文件过滤
    - Step 2: BM/S/OS 域识别 + 目录名标准化
    - Step 3: 规则匹配（rules.json）
    - Step 4: 文档解析（parse_material_directory，四格式）
    - Step 5: 完整管道（AI 提取 / 规则预判 / AI 决策 / 报告 → 待实现）
    """
    _require_debug_review_endpoints()
    if not file.filename or not file.filename.lower().endswith(".zip"):
        raise HTTPException(status_code=400, detail="仅支持 .zip 格式的压缩包")

    zip_bytes = await file.read()
    if not zip_bytes:
        raise HTTPException(status_code=400, detail="上传文件为空")

    # 保存
    saved_name = f"{int(time.time())}_{file.filename}"
    saved_path = UPLOAD_DIR / saved_name
    await run_in_threadpool(saved_path.write_bytes, zip_bytes)

    return await run_heavy(_test_pipeline_steps, zip_bytes)


def _test_pipeline_steps(zip_bytes):
    import tempfile
    from pipeline.archive_handler import material_workspace
    with tempfile.TemporaryDirectory(prefix="review-debug-") as workspace:
        token = material_workspace.set(workspace)
        try:
            return _run_test_pipeline_steps(zip_bytes)
        finally:
            material_workspace.reset(token)


def _run_test_pipeline_steps(zip_bytes):
    steps = {}

    # ---- Step 1: 解压 + 过滤 ----
    try:
        extract_dir = extract_and_filter(zip_bytes)
        steps["1_extract"] = {"status": "ok", "extract_dir": extract_dir}

        # 收集文件树
        file_tree = []
        for root, dirs, files in os.walk(extract_dir):
            rel_root = os.path.relpath(root, extract_dir)
            if rel_root == ".":
                rel_root = ""
            for name in sorted(dirs):
                file_tree.append({"path": os.path.join(rel_root, name).replace("\\", "/"), "type": "dir"})
            for name in sorted(files):
                file_tree.append({"path": os.path.join(rel_root, name).replace("\\", "/"), "type": "file"})
        steps["1_extract"]["file_count"] = len([f for f in file_tree if f["type"] == "file"])
        steps["1_extract"]["dir_count"] = len([f for f in file_tree if f["type"] == "dir"])
        steps["1_extract"]["file_tree"] = file_tree
    except Exception as e:
        steps["1_extract"] = {"status": "error", "detail": str(e)}
        return {"test": "pipeline", "steps": steps, "summary": "解压失败，管道中止"}

    # ---- Step 2: 域识别 ----
    try:
        domain_info = detect_domain(extract_dir)
        if domain_info["domain"] == "OS":
            from pipeline.archive_handler import sanitize_os_account_workbooks
            sanitize_os_account_workbooks(extract_dir)
        steps["2_domain"] = {
            "status": "ok",
            **category_fields(domain_info.get("review_domain") or domain_info["domain"]),
            "system_name": domain_info["system_name"],
            "check_dirs": [{"name": cd["name"]} for cd in domain_info["check_dirs"]],
        }
    except Exception as e:
        steps["2_domain"] = {"status": "error", "detail": str(e)}
        return {"test": "pipeline", "steps": steps, "summary": "域识别失败，管道中止"}

    # ---- Step 3: 规则匹配 ----
    try:
        rules = load_rules()
        items = match_check_items(domain_info["domain"], domain_info["check_dirs"], rules)
        steps["3_rules"] = {
            "status": "ok",
            **category_fields(domain_info.get("review_domain") or domain_info["domain"]),
            "total_rules": len(rules),
            "matched_items": len(items),
            "items": [
                {
                    "name": item["rule"]["name"],
                    "required_fields": item["rule"]["required_fields"],
                    "dir_path": item["dir"]["path"],
                }
                for item in items
            ],
        }
    except Exception as e:
        steps["3_rules"] = {"status": "error", "detail": str(e)}
        return {"test": "pipeline", "steps": steps, "summary": "规则匹配失败，管道中止"}

    # ---- Step 4: 文档解析（parse_material_directory 独立验证，不依赖下游 stub）----
    try:
        parse_results = []
        total_files_parsed = 0
        for item in items:
            check_dir_path = item["dir"]["path"]
            docs, _ = parse_material_directory(check_dir_path)
            files_info = [
                {
                    "file_name": d["file_name"],
                    "path": d["path"],
                    "len": len(d["content"]),
                }
                for d in docs
            ]
            parse_results.append({
                "item_name": item["rule"]["name"],
                "dir_path": check_dir_path,
                "file_count": len(docs),
                "files": files_info,
            })
            total_files_parsed += len(docs)
        steps["4_parse"] = {
            "status": "ok",
            "total_items": len(items),
            "total_files_parsed": total_files_parsed,
            "items": parse_results,
        }
    except Exception as e:
        steps["4_parse"] = {"status": "error", "detail": str(e)}

    # ---- Step 5: 完整管道（含占位模块） ----
    try:
        report = run_pipeline(zip_bytes)
        # 判断各模块是否已实现
        module_status = {}
        for decision in report.get("check_results", []):
            reason = decision.get("reason", "")
            if "尚未实现" in reason:
                module_status[decision.get("item_name", "?")] = "stub"
            else:
                module_status[decision.get("item_name", "?")] = "implemented"

        steps["5_pipeline"] = {
            "status": "ok",
            "module_status": module_status,
            "report": report,
        }
    except Exception as e:
        steps["5_pipeline"] = {"status": "error", "detail": str(e)}

    # ---- 汇总 ----
    implemented = sum(1 for s in steps.values() if s["status"] == "ok")
    pending = sum(1 for s in steps.values() if s["status"] == "stub")
    errors = sum(1 for s in steps.values() if s["status"] == "error")

    return {
        "test": "pipeline",
        "summary": f"已实现: {implemented}, 待实现: {pending}, 错误: {errors}",
        "steps": steps,
    }


def _require_debug_review_endpoints() -> None:
    if not DEBUG_REVIEW_ENDPOINTS_ENABLED:
        raise HTTPException(status_code=404, detail="调试审核接口未启用")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host=BACKEND_HOST, port=BACKEND_PORT, reload=BACKEND_RELOAD, proxy_headers=False)
