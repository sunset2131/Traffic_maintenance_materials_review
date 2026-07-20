"""
交维材料 AI 审核系统 — FastAPI 入口
"""
import json
import logging
import os
import time
from contextlib import asynccontextmanager

from fastapi import BackgroundTasks, FastAPI, File, Form, UploadFile, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from fastapi.responses import JSONResponse

from config import (
    BACKEND_HOST,
    BACKEND_PORT,
    DATABASE_URL,
    NOTIFICATION_ENABLED,
    UPLOAD_DIR,
    OUTPUT_DIR,
    HANDOVER_ALLOWED_ORIGINS,
    HANDOVER_ATTACHMENT_DIR,
)
from db.init_db import init_db
from db.models import ReviewRun, System
from db.session import SessionLocal
from pipeline.orchestrator import run as run_pipeline
from pipeline.orchestrator import load_rules, match_check_items
from pipeline.archive_handler import extract_and_filter
from pipeline.domain_detector import detect_domain
from pipeline.doc_parser import parse_directory
from services.pdf_report import build_review_pdf
from services.report_export import (
    ReportExportLimitError,
    build_report_filename,
    report_response_headers,
)
from services.xlsx_report import build_review_xlsx
from services.contact_service import (
    ContactValidationError,
    list_system_contacts,
    replace_system_contacts,
    validate_contacts_payload,
)
from services.notification_service import (
    list_review_run_notifications,
    send_review_run_notification,
)
from services.review_store import (
    get_review_run_detail,
    get_review_run_raw,
    get_system_runs,
    list_systems,
    save_full_review,
    save_full_review_for_system,
    update_system_alias,
)
from services.system_service import SystemAliasValidationError
from services.recheck_service import (
    RecheckNotFoundError,
    RecheckStateError,
    recheck_failed_items,
)
from services.handover_errors import HandoverError
from services.handover_config import delivery_config_status, profile_ai_config_status
from handover_router import router as handover_router

# 日志配置
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期：启动时确保必要目录和数据库表存在"""
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    HANDOVER_ATTACHMENT_DIR.mkdir(parents=True, exist_ok=True)
    init_db()
    logger.info(f"上传目录: {UPLOAD_DIR}")
    logger.info(f"输出目录: {OUTPUT_DIR}")
    logger.info(f"数据库连接: {DATABASE_URL}")
    yield


app = FastAPI(
    title="交维材料 AI 审核系统",
    description="上传交维材料压缩包，自动解析并生成 AI 审核报告",
    version="0.1.0",
    lifespan=lifespan,
)

# CORS 只允许精确配置来源；确认交维写接口还有独立 Origin/CIDR 边界。
handover_origins = [item.strip() for item in HANDOVER_ALLOWED_ORIGINS.split(",") if item.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=handover_origins,
    allow_credentials=bool(handover_origins),
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition"],
)


@app.exception_handler(HandoverError)
async def handover_error_handler(_request, exc: HandoverError):
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail()})


app.include_router(handover_router, prefix="/api")


@app.get("/")
async def health_check():
    """健康检查"""
    ready, missing = delivery_config_status()
    return {
        "status": "ok",
        "service": "交维材料 AI 审核系统",
        "review_service": "ok",
        "handover_delivery": "ready" if ready else "misconfigured",
        "handover_delivery_missing": missing,
        "handover_profile_ai": profile_ai_config_status(),
        "handover_storage": "ready" if HANDOVER_ATTACHMENT_DIR.exists() else "unavailable",
    }


@app.post("/api/review")
async def review_archive(file: UploadFile = File(...)):
    """
    上传交维材料 ZIP 压缩包，执行 AI 审核并返回报告。

    Args:
        file: ZIP 格式压缩包（仅支持 .zip）

    Returns:
        审核报告 JSON
    """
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
    saved_path.write_bytes(zip_bytes)
    logger.info(f"文件已保存: {saved_path}")

    # 执行审核管道
    try:
        report = run_pipeline(zip_bytes)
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

    return report


@app.post("/api/review/full")
async def review_archive_full(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    contacts_json: str = Form(...),
):
    """
    上传交维材料 ZIP 压缩包，执行完整审核并保存审核记录。

    Returns:
        {
            "system": {...},
            "run": {...},
            "report": {...}
        }
    """
    if not file.filename or not file.filename.lower().endswith(".zip"):
        raise HTTPException(
            status_code=400,
            detail="仅支持 .zip 格式的压缩包",
        )

    try:
        contacts = json.loads(contacts_json)
        contacts = validate_contacts_payload(contacts)
    except json.JSONDecodeError:
        raise HTTPException(status_code=400, detail="负责人 JSON 格式不正确")
    except ContactValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))

    zip_bytes = await file.read()
    if not zip_bytes:
        raise HTTPException(status_code=400, detail="上传文件为空")

    saved_name = f"{int(time.time())}_{file.filename}"
    saved_path = UPLOAD_DIR / saved_name
    saved_path.write_bytes(zip_bytes)
    logger.info(f"文件已保存: {saved_path}")

    try:
        report = run_pipeline(zip_bytes)
    except NotImplementedError as e:
        raise HTTPException(
            status_code=501,
            detail={
                "error": "部分功能尚未实现",
                "detail": str(e),
                "hint": "后续开发阶段将逐步实现各模块",
            },
        )
    except Exception as e:
        logger.exception("完整审核管道执行失败")
        raise HTTPException(
            status_code=500,
            detail=f"审核处理失败: {str(e)}",
        )

    try:
        with SessionLocal() as db:
            result = save_full_review(
                db=db,
                report=report,
                source_file_name=file.filename,
                source_file_size=len(zip_bytes),
            )
            system_id = result.get("system", {}).get("id")
            if not system_id:
                raise RuntimeError("审核结果未返回系统 ID")
            saved_contacts = replace_system_contacts(
                db=db,
                system_id=system_id,
                contacts=contacts,
            )
            if saved_contacts is None:
                raise RuntimeError("负责人保存失败：系统不存在")
            result["contacts"] = saved_contacts
            if _should_notify_first_full_review(result, saved_contacts):
                background_tasks.add_task(
                    _send_review_run_notification_background,
                    result["run"]["id"],
                )
            return result
    except Exception as e:
        logger.exception("审核结果保存失败")
        raise HTTPException(
            status_code=500,
            detail=f"审核结果保存失败: {str(e)}",
        )


def _should_notify_first_full_review(result: dict, contacts: list | None) -> bool:
    if not NOTIFICATION_ENABLED or not contacts:
        return False
    run = result.get("run") if isinstance(result, dict) else None
    if not isinstance(run, dict):
        return False
    return run.get("run_no") == 1 and run.get("review_type") == "full" and bool(run.get("id"))


def _send_review_run_notification_background(run_id: int) -> None:
    try:
        with SessionLocal() as db:
            send_review_run_notification(db, run_id)
    except Exception:
        logger.exception("审核通知后台发送失败: run_id=%s", run_id)


def _add_review_notification_task(background_tasks: BackgroundTasks, result: dict | None) -> None:
    if not NOTIFICATION_ENABLED or not isinstance(result, dict):
        return
    run = result.get("run")
    if not isinstance(run, dict) or not run.get("id"):
        return
    background_tasks.add_task(
        _send_review_run_notification_background,
        run["id"],
    )


@app.post("/api/systems/{system_id}/review/full")
async def review_existing_system_full(
    system_id: int,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
):
    """
    对已有系统重新执行完整审核，并保存为该系统的新一轮 full 历史记录。

    返回结构尽量保持与 /api/review/full 一致：
        {
            "system": {...},
            "run": {...},
            "report": {...}
        }
    """
    if not file.filename or not file.filename.lower().endswith(".zip"):
        raise HTTPException(
            status_code=400,
            detail="仅支持 .zip 格式的压缩包",
        )

    with SessionLocal() as db:
        if db.get(System, system_id) is None:
            raise HTTPException(status_code=404, detail="系统不存在")

    zip_bytes = await file.read()
    if not zip_bytes:
        raise HTTPException(status_code=400, detail="上传文件为空")

    saved_name = f"{int(time.time())}_{file.filename}"
    saved_path = UPLOAD_DIR / saved_name
    saved_path.write_bytes(zip_bytes)
    logger.info(f"重新完整审核文件已保存: {saved_path}")

    try:
        report = run_pipeline(zip_bytes)
    except NotImplementedError as e:
        raise HTTPException(
            status_code=501,
            detail={
                "error": "部分功能尚未实现",
                "detail": str(e),
                "hint": "后续开发阶段将逐步实现各模块",
            },
        )
    except Exception as e:
        logger.exception("重新完整审核管道执行失败")
        raise HTTPException(
            status_code=500,
            detail=f"审核处理失败: {str(e)}",
        )

    try:
        with SessionLocal() as db:
            result = save_full_review_for_system(
                db=db,
                system_id=system_id,
                report=report,
                source_file_name=file.filename,
                source_file_size=len(zip_bytes),
            )
            if result is None:
                raise HTTPException(status_code=404, detail="系统不存在")
            _add_review_notification_task(background_tasks, result)
            return result
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("重新完整审核结果保存失败")
        raise HTTPException(
            status_code=500,
            detail=f"审核结果保存失败: {str(e)}",
        )


@app.post("/api/systems/{system_id}/recheck")
async def recheck_system_failed_items(
    system_id: int,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
):
    """上传整改后的 ZIP，只复审目标系统最新审核中的未通过项。"""
    if not file.filename or not file.filename.lower().endswith(".zip"):
        raise HTTPException(
            status_code=400,
            detail="仅支持 .zip 格式的压缩包",
        )

    zip_bytes = await file.read()
    if not zip_bytes:
        raise HTTPException(status_code=400, detail="上传文件为空")

    saved_name = f"{int(time.time())}_{file.filename}"
    saved_path = UPLOAD_DIR / saved_name
    saved_path.write_bytes(zip_bytes)
    logger.info(f"复审文件已保存: {saved_path}")

    try:
        with SessionLocal() as db:
            result = recheck_failed_items(
                db=db,
                system_id=system_id,
                zip_bytes=zip_bytes,
                source_file_name=file.filename,
                source_file_size=len(zip_bytes),
            )
            _add_review_notification_task(background_tasks, result)
            return result
    except RecheckNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except RecheckStateError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except NotImplementedError as e:
        raise HTTPException(
            status_code=501,
            detail={
                "error": "部分功能尚未实现",
                "detail": str(e),
                "hint": "后续开发阶段将逐步实现各模块",
            },
        )
    except Exception as e:
        logger.exception("复审处理失败")
        raise HTTPException(
            status_code=500,
            detail=f"复审处理失败: {str(e)}",
        )


@app.get("/api/systems")
async def get_system_list():
    """获取已审核系统列表。"""
    with SessionLocal() as db:
        return list_systems(db)


@app.put("/api/systems/{system_id}/alias")
async def update_system_display_alias(system_id: int, payload: dict):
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


@app.get("/api/systems/{system_id}/contacts")
async def get_system_contacts(system_id: int):
    """获取某个系统的负责人列表。"""
    with SessionLocal() as db:
        items = list_system_contacts(db, system_id)
    if items is None:
        raise HTTPException(status_code=404, detail="系统不存在")
    return {"items": items}


@app.put("/api/systems/{system_id}/contacts")
async def update_system_contacts(system_id: int, payload: dict):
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


@app.get("/api/systems/{system_id}/runs")
async def get_system_run_history(system_id: int):
    """获取某个系统的审核/复审历史。"""
    with SessionLocal() as db:
        result = get_system_runs(db, system_id)
    if result is None:
        raise HTTPException(status_code=404, detail="系统不存在")
    return result


@app.get("/api/review-runs/{run_id}")
async def get_review_run(run_id: int):
    """获取某次审核的合并报告详情。"""
    with SessionLocal() as db:
        result = get_review_run_detail(db, run_id)
    if result is None:
        raise HTTPException(status_code=404, detail="审核记录不存在")
    return result


@app.get("/api/review-runs/{run_id}/raw")
async def get_review_run_raw_report(run_id: int):
    """获取某次审核的原始 JSON 和合并后 JSON。"""
    with SessionLocal() as db:
        result = get_review_run_raw(db, run_id)
    if result is None:
        raise HTTPException(status_code=404, detail="审核记录不存在")
    return result


@app.get("/api/review-runs/{run_id}/notifications")
async def get_review_run_notifications(run_id: int):
    """获取某次审核的邮件通知发送状态。"""
    with SessionLocal() as db:
        result = list_review_run_notifications(db, run_id)
    if result is None:
        raise HTTPException(status_code=404, detail="审核记录不存在")
    return result


@app.get("/api/review-runs/{run_id}/report.pdf")
async def download_review_run_pdf(run_id: int):
    """下载某次审核的 PDF 报告。"""
    with SessionLocal() as db:
        run, system, merged_report = _load_review_export(db, run_id)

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
    """下载某次审核的 XLSX 报告。"""
    with SessionLocal() as db:
        run, system, merged_report = _load_review_export(db, run_id)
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
    return run, db.get(System, run.system_id), merged_report


# --- 开发测试接口（随代码进度自动扩展） ---

@app.post("/api/test/raw")
async def test_raw(file: UploadFile = File(...)):
    """
    最简测试：直接调用 orchestrator.run()，返回原始报告。
    用于快速验证管道代码是否生效（排除测试框架干扰）。
    """
    if not file.filename or not file.filename.lower().endswith(".zip"):
        raise HTTPException(status_code=400, detail="仅支持 .zip 格式的压缩包")
    zip_bytes = await file.read()
    if not zip_bytes:
        raise HTTPException(status_code=400, detail="上传文件为空")
    return run_pipeline(zip_bytes)




@app.post("/api/test/pipeline")
async def test_pipeline(file: UploadFile = File(...)):
    """
    开发测试接口：运行当前已实现的全量管道。

    每完成一个新模块，本接口自动覆盖新的处理步骤。
    返回各步骤的执行状态（implemented / stub / error），
    便于快速验证当前进度。

    当前已实现：
    - Step 1: ZIP 解压 + 临时文件过滤
    - Step 2: BM/S 域识别 + 目录名标准化
    - Step 3: 规则匹配（rules.json）
    - Step 4: 文档解析（parse_directory，六格式）
    - Step 5: 完整管道（AI 提取 / 规则预判 / AI 决策 / 报告 → 待实现）
    """
    if not file.filename or not file.filename.lower().endswith(".zip"):
        raise HTTPException(status_code=400, detail="仅支持 .zip 格式的压缩包")

    zip_bytes = await file.read()
    if not zip_bytes:
        raise HTTPException(status_code=400, detail="上传文件为空")

    # 保存
    saved_name = f"{int(time.time())}_{file.filename}"
    saved_path = UPLOAD_DIR / saved_name
    saved_path.write_bytes(zip_bytes)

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
        steps["2_domain"] = {
            "status": "ok",
            "domain": domain_info["domain"],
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
            "domain": domain_info["domain"],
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

    # ---- Step 4: 文档解析（parse_directory 独立验证，不依赖下游 stub）----
    try:
        parse_results = []
        total_files_parsed = 0
        for item in items:
            check_dir_path = item["dir"]["path"]
            docs = parse_directory(check_dir_path)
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


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host=BACKEND_HOST, port=BACKEND_PORT, reload=True)
