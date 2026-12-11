"""Run-scoped standardized workbook extraction APIs."""
import json
import logging
from typing import Literal

from fastapi import APIRouter, HTTPException, Path, Query, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import load_only
from starlette.concurrency import run_in_threadpool

from config import MATERIAL_PRIVACY_REDACTION_ENABLED, setting
from db.session import SessionLocal
from db.models import ReviewRun, System, WorkbookExtraction
from services.domain_catalog import ReviewDomainError, category_fields, normalize_review_domain_filter, stored_review_domain
from services.report_export import ReportExportLimitError, report_response_headers, sanitize_filename_component, system_display_name
from services.workbook_export import build_extractions_xlsx, build_monitor_xlsx
from services.monitor_command_service import generate_monitor_commands, monitor_sheet_candidate
from services.source_evidence import EvidencePreviewError, _archive_for_run
from services.topology_image import TOPOLOGY_SHEET
from services.workbook_extraction_service import (
    WorkbookRowPage, enqueue_summary_retry, extraction_summary, list_run_extractions, read_topology_picture, row_matches_search,
)
from services.request_runtime import run_heavy

router = APIRouter(tags=["标准清单信息"])
logger = logging.getLogger(__name__)
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
HeaderView = Literal["original", "current"]


def _download_snapshot(system_id, run_id, export_type, review_domain=None):
    with SessionLocal() as db:
        options = {"sheet_filter": monitor_sheet_candidate, "keep_sheet_positions": True} if export_type == "monitor-commands" else {}
        result = list_run_extractions(db, system_id, run_id, review_domain=review_domain, **options)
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
    scope = "全部域" if result.get("review_domain") == "all" else f"{result.get('review_domain')}-第{result['run_no']}轮"
    filename = f"{prefix}-{scope}-{export_type}.xlsx"
    headers = report_response_headers(filename, result["review_run_id"], "xlsx")
    return Response(content=content, media_type=XLSX_MIME, headers=headers)


@router.get("/systems/{system_id}/monitor-commands.xlsx", summary="下载监控命令参考表")
async def download_monitor_commands(system_id: int, run_id: int | None = Query(None, ge=1), review_domain: str | None = Query(None)):
    return await run_heavy(_download_snapshot, system_id, run_id, "monitor-commands", review_domain)


@router.get("/systems/{system_id}/extractions.xlsx", summary="下载材料提取信息表")
async def download_extractions(system_id: int, run_id: int | None = Query(None, ge=1), review_domain: str | None = Query(None)):
    return await run_heavy(_download_snapshot, system_id, run_id, "extractions", review_domain)


def _extraction_response(system_id, run_id, mode="full", workbook_type=None, sheet_name=None, offset=0, limit=100, query="", review_domain=None, source_review_domain=None, header_view="original"):
    source_domain = normalize_review_domain_filter(source_review_domain)
    search = query.strip().casefold()
    try:
        with SessionLocal() as db:
            if mode in {"summary", "rows", "metadata"}:
                sheet_filter = (lambda _kind, sheet: sheet.get("name") == sheet_name) if mode == "rows" else None
                row_page = WorkbookRowPage(offset, limit, search, source_domain) if mode == "rows" else None
                result = list_run_extractions(db, system_id, run_id, summary_only=mode == "summary",
                                              metadata_only=mode == "metadata", workbook_type=workbook_type,
                                              review_domain=review_domain, header_view=header_view,
                                              header_sheet_name=sheet_name, sheet_filter=sheet_filter, row_page=row_page)
            else:
                result = list_run_extractions(db, system_id, run_id, review_domain=review_domain)
    except ReviewDomainError:
        raise
    except Exception:
        logger.exception("读取标准清单提取结果失败: system_id=%s run_id=%s", system_id, run_id)
        raise
    if result is None:
        raise HTTPException(status_code=404, detail={"code": "SYSTEM_NOT_FOUND", "message": "系统不存在。"})
    if result.get("not_found"):
        raise HTTPException(status_code=404, detail={"code": "REVIEW_RUN_NOT_FOUND", "message": "该系统下审核轮次不存在。"})
    category = {key: result[key] for key in ("domain", "review_domain", "system_type")}
    category.update({key: result[key] for key in ("review_domains", "business_domains", "system_types", "source_runs", "domain_run_no") if key in result})
    if mode == "metadata":
        result["summary"] = extraction_summary(result)
        for workbook in result["workbooks"].values():
            workbook["sheets"] = [
                {
                    "name": sheet["name"],
                    "headers": sheet.get("headers", []),
                    "row_count": sheet.get("row_count", len(sheet.get("rows", []))),
                    **({"headers_projected": True} if sheet.get("headers_projected") else {}),
                    **({"images": sheet.get("images", []),
                        "image_preview_restricted": setting("MATERIAL_PRIVACY_REDACTION_ENABLED", MATERIAL_PRIVACY_REDACTION_ENABLED)}
                       if sheet["name"] == TOPOLOGY_SHEET else {}),
                }
                for sheet in workbook["sheets"]
            ]
    elif mode == "summary":
        result = {"system_id": result["system_id"], "review_run_id": result["review_run_id"], "run_no": result["run_no"], "summary": extraction_summary(result)}
    elif mode == "rows":
        workbook = result["workbooks"].get(workbook_type)
        sheet = next((sheet for sheet in (workbook or {}).get("sheets", []) if sheet["name"] == sheet_name), None)
        if sheet is None:
            raise HTTPException(404, detail={"code": "EXTRACTION_SHEET_NOT_FOUND", "message": "工作簿或工作表不存在。"})
        rows = sheet.get("rows", [])
        if "filtered_row_count" in sheet:
            row_count, total, page_rows = sheet["row_count"], sheet["filtered_row_count"], rows
        else:
            scoped_rows = [row for row in rows if (row.get("source_review_domain") or result["review_domain"]) == source_domain] if source_domain not in (None, "all") else rows
            matches = [row for row in scoped_rows if row_matches_search(row, search)] if search else scoped_rows
            row_count, total, page_rows = len(rows), len(matches), matches[offset:offset + limit]
        result = {"system_id": result["system_id"], "review_run_id": result["review_run_id"], "run_no": result["run_no"], "workbook_type": workbook_type, "sheet_name": sheet_name, "headers": sheet.get("headers", []), "row_count": row_count, "total": total, "offset": offset, "limit": limit, "source_review_domain": source_domain or "all", "rows": page_rows}
        if sheet.get("headers_projected"):
            result["headers_projected"] = True
    if mode == "full":
        result["summary"] = extraction_summary(result)
    result.update(category)
    return JSONResponse(result, headers={"Cache-Control": "no-store"})


@router.get("/systems/{system_id}/extractions")
async def get_system_extractions(system_id: int, run_id: int | None = Query(None, ge=1), review_domain: str | None = Query(None)):
    return await run_heavy(_extraction_response, system_id, run_id, "full", None, None, 0, 100, "", review_domain)


@router.get("/systems/{system_id}/extractions/metadata")
async def get_extraction_metadata(system_id: int, run_id: int | None = Query(None, ge=1), review_domain: str | None = Query(None), header_view: HeaderView = "original"):
    return await run_heavy(_extraction_response, system_id, run_id, "metadata", None, None, 0, 100, "", review_domain, None, header_view)


@router.get("/systems/{system_id}/extractions/rows")
async def get_extraction_rows(system_id: int, workbook_type: str = Query(..., pattern="^(interfaces|assets|k8s|devices|accounts)$"), sheet_name: str = Query(..., min_length=1, max_length=200), run_id: int | None = Query(None, ge=1), offset: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=200), q: str = Query("", max_length=200), review_domain: str | None = Query(None), source_review_domain: str | None = Query(None), header_view: HeaderView = "original"):
    return await run_heavy(_extraction_response, system_id, run_id, "rows", workbook_type, sheet_name, offset, limit, q, review_domain, source_review_domain, header_view)


def _topology_picture_response(system_id: int, run_id: int, image_id: str):
    not_found = {"code": "TOPOLOGY_IMAGE_NOT_FOUND", "message": "找不到该轮的拓扑图。"}
    with SessionLocal() as db:
        snapshot = db.execute(select(WorkbookExtraction.source_file, WorkbookExtraction.metadata_json).where(
            WorkbookExtraction.system_id == system_id, WorkbookExtraction.review_run_id == run_id,
            WorkbookExtraction.source_run_id == run_id, WorkbookExtraction.workbook_type == "assets",
        )).one_or_none()
        run = db.get(ReviewRun, run_id, options=[load_only(ReviewRun.id, ReviewRun.system_id)])
        if run is None or run.system_id != system_id or not snapshot or not snapshot.source_file:
            raise HTTPException(404, detail=not_found)
        sheets = json.loads(snapshot.metadata_json or "[]")
        diagram = next((sheet for sheet in sheets if sheet["name"] == TOPOLOGY_SHEET), {})
        if not any(image["id"] == image_id for image in diagram.get("images", [])):
            raise HTTPException(404, detail=not_found)
        try:
            archive = _archive_for_run(db, run)
        except EvidencePreviewError as error:
            raise HTTPException(404, detail={"code": "TOPOLOGY_ARCHIVE_MISSING", "message": "原始材料压缩包已不可用。"}) from error
    result = read_topology_picture(archive, snapshot.source_file, image_id)
    if result is None:
        raise HTTPException(404, detail=not_found)
    descriptor, content = result
    return Response(content=content, media_type=descriptor["media_type"], headers={
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
    })


@router.get("/systems/{system_id}/runs/{run_id}/extractions/topology/{image_id}")
async def get_topology_picture(system_id: int, run_id: int, image_id: str = Path(pattern="^[0-9a-f]{64}$")):
    if setting("MATERIAL_PRIVACY_REDACTION_ENABLED", MATERIAL_PRIVACY_REDACTION_ENABLED):
        raise HTTPException(403, detail={"code": "TOPOLOGY_PREVIEW_RESTRICTED", "message": "当前环境已启用材料脱敏，无法查看拓扑原图。"})
    return await run_heavy(_topology_picture_response, system_id, run_id, image_id, wait_timeout=1)


@router.get("/systems/{system_id}/extractions/assets-summary")
async def get_extraction_summary(system_id: int, run_id: int | None = Query(None, ge=1), review_domain: str | None = Query(None)):
    return await run_in_threadpool(_extraction_response, system_id, run_id, "summary", None, None, 0, 100, "", review_domain)


def _monitor_response(system_id, run_id, review_domain=None):
    """只读已提取清单，不调用 AI、不执行命令；缺参返回待填模板。"""
    try:
        with SessionLocal() as db:
            result = list_run_extractions(db, system_id, run_id, review_domain=review_domain,
                                          sheet_filter=monitor_sheet_candidate, keep_sheet_positions=True)
    except ReviewDomainError:
        raise
    except Exception:
        logger.exception("生成监控命令参考失败: system_id=%s run_id=%s", system_id, run_id)
        raise
    if result is None:
        raise HTTPException(status_code=404, detail={"code": "SYSTEM_NOT_FOUND", "message": "系统不存在。"})
    if result.get("not_found"):
        raise HTTPException(status_code=404, detail={"code": "REVIEW_RUN_NOT_FOUND", "message": "该系统下审核轮次不存在。"})
    return JSONResponse(generate_monitor_commands(result), headers={"Cache-Control": "no-store"})


@router.get("/systems/{system_id}/monitor-commands", summary="按审核轮次生成双 Shell 监控参考命令")
async def get_system_monitor_commands(system_id: int, run_id: int | None = Query(None, ge=1), review_domain: str | None = Query(None)):
    return await run_heavy(_monitor_response, system_id, run_id, review_domain)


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
            raise HTTPException(status_code=409, detail={"code": "ASSET_EXTRACTION_UNAVAILABLE", "message": "该轮没有可用于生成概述的清单内容。"})
        run = db.get(ReviewRun, run_id)
        payload = {"status": result.summary_status, "system_id": system_id, "review_run_id": run_id, **category_fields(stored_review_domain(run.review_domain, run.domain))}
    if payload["status"] == "pending":
        manager.wake()
    return payload
