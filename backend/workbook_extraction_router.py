"""Run-scoped standardized workbook extraction APIs."""
import logging

from fastapi import APIRouter, HTTPException, Query, Request, Response

from db.session import SessionLocal
from services.monitor_command_service import generate_monitor_commands
from services.workbook_extraction_service import enqueue_summary_retry, list_run_extractions

router = APIRouter(tags=["标准清单信息"])
logger = logging.getLogger(__name__)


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
