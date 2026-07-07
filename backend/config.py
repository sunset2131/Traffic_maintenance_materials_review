"""
全局配置文件
敏感信息通过环境变量读取，开发阶段可创建 .env 文件配合使用
"""
import os
from pathlib import Path

# --- 项目根路径 ---
BASE_DIR = Path(__file__).resolve().parent.parent  # AI-1/
BACKEND_DIR = Path(__file__).resolve().parent       # AI-1/backend/

# --- 上传 & 输出 ---
UPLOAD_DIR = BASE_DIR / "uploads"
OUTPUT_DIR = BASE_DIR / "outputs"

# --- AI 服务配置（OpenAI 兼容接口）---
AI_API_KEY = os.environ.get("AI_API_KEY", "sk-cc4ypv7z6mt26zfnpxtm2hsdna5zxqqepr915z2otaw4qnon")
AI_BASE_URL = os.environ.get("AI_BASE_URL", "https://api.xiaomimimo.com/v1")
AI_MODEL = os.environ.get("AI_MODEL", "mimo-v2.5")
AI_TIMEOUT = int(os.environ.get("AI_TIMEOUT", "60"))        # 请求超时（秒）
AI_MAX_RETRIES = int(os.environ.get("AI_MAX_RETRIES", "3")) # JSON 解析失败重试次数

# --- 文本处理 ---
MAX_TEXT_LENGTH = int(os.environ.get("MAX_TEXT_LENGTH", "8000"))  # 单检查项文本上限（字）

# --- 外部解析工具 ---
# .doc 旧 Word 格式解析依赖 antiword。为空时自动从 PATH 查找 antiword。
ANTIWORD_PATH = os.environ.get("ANTIWORD_PATH", "C:\\Program Files\\Git\\mingw64\\bin\\antiword.exe")
ANTIWORD_MAP = os.environ.get("ANTIWORD_MAP", "UTF-8.txt")

# --- 域识别 ---
# BM 域特有目录名（标准化后匹配，命中一个即判为 BM 域）
BM_SIGNATURE_DIRS = [
    "统一服务台",
    "巡检服务",
    "安全加固服务",
    "资源容量管理",
]

# --- 文件过滤 ---
# 解压时忽略的文件名前缀/后缀/名称
IGNORE_FILE_PREFIXES = ["~$", "."]
IGNORE_FILE_SUFFIXES = [".tmp"]
IGNORE_FILE_NAMES = ["Thumbs.db", ".DS_Store", "desktop.ini"]

# --- ZIP 文件名编码 ---
# Windows 系统创建的 ZIP 中文文件名通常以 GBK 编码存储
# 设为 'gbk' 可正确解码；如遇问题可改为 'utf-8' 或 'cp437'
ZIP_FILENAME_ENCODING = os.environ.get("ZIP_FILENAME_ENCODING", "gbk")
