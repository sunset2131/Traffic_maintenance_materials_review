"""Run-scoped standardized workbook extraction APIs."""
import logging

from fastapi import APIRouter, HTTPException, Query, Request, Response

from db.session import SessionLocal
from db.models import System
from services.report_export import ReportExportLimitError, report_response_headers, sanitize_filename_component, system_display_name
from services.workbook_export import build_extractions_xlsx, build_monitor_xlsx
from services.monitor_command_service import generate_monitor_commands
from services.workbook_extraction_service import enqueue_summary_retry, list_run_extractions
from services.request_runtime import run_heavy

router = APIRouter(tags=["标准清单信息"])
logger = logging.getLogger(__name__)
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _download_snapshot(system_id, run_id, export_type):
    with SessionLocal() as db:
        result = list_run_extractions(db, system_id, run_id)
        if result is None:
            raise HTTPException(status_code=404, detail={"code": "SYSTEM_NOT_FOUND", "message": "系统不存在。"})
        if result.get("not_found"):
            raise HTTPException(status_code=404, detail={"code": "REVIEW_RUN_NOT_FOUND", "message": "该系统下审核轮次不存在。"})
        name = system_display_name(db.get(System, system_id))
    try:
        if export_type == "monitor-commands":
            content = build_monitor_xlsx(generate_monitor_commands(result), name)
        else:
            content = build_extractions_xlsx(result, name)
    except ReportExportLimitError as exc:
        raise HTTPException(status_code=422, detail={"code": "XLSX_EXPORT_LIMIT_EXCEEDED", "message": str(exc)}) from exc
    prefix = sanitize_filename_component(name) or f"system-{system_id}"
    filename = f"{prefix}-第{result['run_no']}轮-{export_type}.xlsx"
    headers = report_response_headers(filename, result["review_run_id"], "xlsx")
    return Response(content=content, media_type=XLSX_MIME, headers=headers)


@router.get("/systems/{system_id}/monitor-commands.xlsx", summary="下载监控命令参考表")
async def download_monitor_commands(system_id: int, run_id: int | None = Query(None, ge=1)):
    return await run_heavy(_download_snapshot, system_id, run_id, "monitor-commands")


@router.get("/systems/{system_id}/extractions.xlsx", summary="下载材料提取信息表")
async def download_extractions(system_id: int, run_id: int | None = Query(None, ge=1)):
    return await run_heavy(_download_snapshot, system_id, run_id, "extractions")


@router.get("/systems/{system_id}/extractions")
def get_system_extractions(system_id: int, response: Response, run_id: int | None = Query(None, ge=1)):
    try:
        with SessionLocal() as db:
            result = list_run_extractions(db, system_id, run_id)
    except Exception:
        logger.exception("读取标准清单提取结果失败: system_id=%s run_id=%s", system_id, run_id)
        raise
    if result is None:
        raise HTTPException(status_code=404, detail={"code": "SYSTEM_NOT_FOUND", "message": "系统不存在。"})
    if result.get("not_found"):
        raise HTTPException(status_code=404, detail={"code": "REVIEW_RUN_NOT_FOUND", "message": "该系统下审核轮次不存在。"})
    response.headers["Cache-Control"] = "no-store"
    return result


@router.get("/systems/{system_id}/monitor-commands", summary="按审核轮次生成双 Shell 监控参考命令")
def get_system_monitor_commands(system_id: int, response: Response, run_id: int | None = Query(None, ge=1)):
    """只读已提取清单，不调用 AI、不执行命令；缺参返回待填模板。"""
    try:
        with SessionLocal() as db:
            result = list_run_extractions(db, system_id, run_id)
    except Exception:
        logger.exception("生成监控命令参考失败: system_id=%s run_id=%s", system_id, run_id)
        raise
    if result is None:
        raise HTTPException(status_code=404, detail={"code": "SYSTEM_NOT_FOUND", "message": "系统不存在。"})
    if result.get("not_found"):
        raise HTTPException(status_code=404, detail={"code": "REVIEW_RUN_NOT_FOUND", "message": "该系统下审核轮次不存在。"})
    response.headers["Cache-Control"] = "no-store"
    return generate_monitor_commands(result)


@router.post("/systems/{system_id}/runs/{run_id}/extractions/assets-summary/retry", status_code=202)
def retry_asset_summary(system_id: int, run_id: int, request: Request):
    manager = getattr(request.app.state, "workbook_summary_manager", None)
    if manager is None or not manager.ready:
        raise HTTPException(status_code=503, detail={"code": "EXTRACTION_SUMMARY_WORKER_UNAVAILABLE", "message": "系统概述后台服务暂不可用。"})
    with SessionLocal() as db:
        result = enqueue_summary_retry(db, system_id, run_id)
        if result is None:
            raise HTTPException(status_code=404, detail={"code": "REVIEW_RUN_NOT_FOUND", "message": "该系统下审核轮次不存在。"})
        if isinstance(result, str):
            raise HTTPException(status_code=409, detail={"code": "ASSET_EXTRACTION_UNAVAILABLE", "message": "该轮没有可用于生成概述的资产清单。"})
        payload = {"status": result.summary_status, "system_id": system_id, "review_run_id": run_id}
    if payload["status"] == "pending":
        manager.wake()
    return payload
