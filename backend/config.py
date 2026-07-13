"""
全局配置文件
敏感信息通过环境变量读取，开发阶段可创建 .env 文件配合使用
"""
import os
from pathlib import Path

# --- 项目根路径 ---
BASE_DIR = Path(__file__).resolve().parent.parent  # AI-1/
BACKEND_DIR = Path(__file__).resolve().parent       # AI-1/backend/


def _load_root_env() -> None:
    """Load root .env without overriding real environment variables."""
    env_path = BASE_DIR / ".env"
    if not env_path.exists():
        return

    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            os.environ.setdefault(key, value)


def _path_from_env(name: str, default: str) -> Path:
    value = os.environ.get(name, default)
    path = Path(value)
    if not path.is_absolute():
        path = BASE_DIR / path
    return path


def _env_first(names: tuple[str, ...], default: str = "") -> str:
    for name in names:
        value = os.environ.get(name)
        if value is not None:
            return value
    return default


def _bool_from_env(name: str, default: bool = False) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "y", "on"}


def _int_from_env(name: str, default: int) -> int:
    value = os.environ.get(name)
    if value is None:
        return default
    try:
        return int(value)
    except ValueError:
        return default


def _sqlite_url_for_path(path: Path) -> str:
    return f"sqlite:///{path.as_posix()}"


def _database_from_env() -> tuple[str, Path | None]:
    raw_url = (os.environ.get("DATABASE_URL") or "sqlite:///../data/ai_review.db").strip()

    if raw_url == "sqlite:///:memory:":
        return raw_url, None

    if raw_url.startswith("sqlite:////"):
        return raw_url, None

    if raw_url.startswith("sqlite:///"):
        raw_path = raw_url.removeprefix("sqlite:///")
        db_path = Path(raw_path)
        if not db_path.is_absolute():
            db_path = BACKEND_DIR / db_path
        db_path = db_path.resolve()
        return _sqlite_url_for_path(db_path), db_path

    return raw_url, None


_load_root_env()

# --- 上传 & 输出 ---
BACKEND_HOST = os.environ.get("BACKEND_HOST", "127.0.0.1")
BACKEND_PORT = int(os.environ.get("BACKEND_PORT", "8000"))
UPLOAD_DIR = _path_from_env("UPLOAD_DIR", "uploads")
OUTPUT_DIR = _path_from_env("OUTPUT_DIR", "outputs")
DATA_DIR = BASE_DIR / "data"
DATABASE_URL, DATABASE_PATH = _database_from_env()

# --- AI 服务配置（OpenAI 兼容接口）---
AI_API_KEY = os.environ.get("AI_API_KEY", "")
AI_BASE_URL = os.environ.get("AI_BASE_URL", "https://api.xiaomimimo.com/v1")
AI_MODEL = os.environ.get("AI_MODEL", "mimo-v2.5")
AI_TIMEOUT = int(os.environ.get("AI_TIMEOUT", "600"))       # 单次 AI 请求超时（秒）
AI_MAX_RETRIES = int(os.environ.get("AI_MAX_RETRIES", "3")) # JSON 解析失败重试次数

# --- 邮件通知配置 ---
# 真实密钥建议统一放在项目根目录 .env 中；SMTP_* 为第一版标准名。
# MAIL_* 为兼容旧本地配置的兜底别名。
NOTIFICATION_ENABLED = _bool_from_env("NOTIFICATION_ENABLED", False)
SMTP_HOST = _env_first(("SMTP_HOST", "MAIL_HOST"), "")
SMTP_PORT = _int_from_env("SMTP_PORT", _int_from_env("MAIL_PORT", 465))
SMTP_USERNAME = _env_first(("SMTP_USERNAME", "MAIL_USERNAME"), "")
SMTP_PASSWORD = _env_first(("SMTP_PASSWORD", "MAIL_PASSWORD"), "")
SMTP_FROM = _env_first(("SMTP_FROM", "MAIL_FROM"), SMTP_USERNAME)
SMTP_USE_SSL = _bool_from_env("SMTP_USE_SSL", True)
SMTP_TIMEOUT = _int_from_env("SMTP_TIMEOUT", 30)

# --- 文本处理 ---
MAX_TEXT_LENGTH = int(os.environ.get("MAX_TEXT_LENGTH", "8000"))  # 单检查项文本上限（字）

# --- 外部解析工具 ---
# .doc 旧 Word 格式解析依赖 antiword。为空时自动从 PATH 查找 antiword。
ANTIWORD_PATH = os.environ.get("ANTIWORD_PATH", "")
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
