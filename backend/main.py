"""
交维材料 AI 审核系统 — FastAPI 入口
"""
import logging
import os
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, File, UploadFile, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from config import UPLOAD_DIR, OUTPUT_DIR
from pipeline.orchestrator import run as run_pipeline
from pipeline.archive_handler import extract_and_filter
from pipeline.domain_detector import detect_domain

# 日志配置
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期：启动时确保必要目录存在"""
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    logger.info(f"上传目录: {UPLOAD_DIR}")
    logger.info(f"输出目录: {OUTPUT_DIR}")
    yield


app = FastAPI(
    title="交维材料 AI 审核系统",
    description="上传交维材料压缩包，自动解析并生成 AI 审核报告",
    version="0.1.0",
    lifespan=lifespan,
)

# CORS 配置（开发阶段允许所有来源）
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/")
async def health_check():
    """健康检查"""
    return {"status": "ok", "service": "交维材料 AI 审核系统"}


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


# --- Day 1 测试接口（后续步骤完成后逐步扩展） ---

@app.post("/api/test/day1")
async def test_day1(file: UploadFile = File(...)):
    """
    Day 1 测试接口：解压 + 域识别。

    上传 ZIP 压缩包，返回：
    - 解压后的文件结构
    - 域识别结果（BM/S）
    - 检查项目录列表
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
    logger.info(f"[Day1 测试] 文件已保存: {saved_path}")

    # 步骤 1：解压 + 过滤
    extract_dir = extract_and_filter(zip_bytes)

    # 收集文件结构
    file_tree = []
    for root, dirs, files in os.walk(extract_dir):
        rel_root = os.path.relpath(root, extract_dir)
        if rel_root == ".":
            rel_root = ""
        for name in sorted(dirs) + sorted(files):
            full_path = os.path.join(root, name)
            is_dir = os.path.isdir(full_path)
            file_tree.append({
                "path": os.path.join(rel_root, name).replace("\\", "/"),
                "type": "dir" if is_dir else "file",
            })

    # 步骤 2：域识别
    domain_info = detect_domain(extract_dir)

    return {
        "test": "Day1 - 解压 + 域识别",
        "extract_dir": extract_dir,
        "file_tree": file_tree,
        "domain": domain_info["domain"],
        "system_name": domain_info["system_name"],
        "check_dirs": [
            {"name": cd["name"], "path": cd["path"]}
            for cd in domain_info["check_dirs"]
        ],
    }
