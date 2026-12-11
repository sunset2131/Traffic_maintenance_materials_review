"""
全局配置文件
敏感信息通过环境变量读取，开发阶段可创建 .env 文件配合使用
"""
import os
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from types import MappingProxyType

from services.runtime_settings.catalog import SettingsError
from services.runtime_settings.document_service_settings import (
    CONFIG_INVALID,
    DEPLOYMENT_URL,
    DOCUMENT_SERVICE_FIELDS,
    SNAPSHOT_KEYS,
    TOKEN_FIELD,
    URL_FIELD,
    resolve_document_settings,
)
from services.runtime_settings.env_file import read_env_file

# --- 项目根路径 ---
BASE_DIR = Path(__file__).resolve().parent.parent  # AI-1/
BACKEND_DIR = Path(__file__).resolve().parent       # AI-1/backend/
STARTUP_ENV = MappingProxyType(dict(os.environ))
_settings_provider = None
_settings_context = ContextVar("runtime_settings", default=None)


def configure_settings_provider(provider):
    global _settings_provider
    _settings_provider = provider


def settings_values():
    active = _settings_context.get()
    return dict(active if active is not None else (_settings_provider() if _settings_provider else {}))


def document_service_settings():
    """Read one active snapshot or the validated startup deployment pair."""
    active = settings_values()
    if not DOCUMENT_SERVICE_FIELDS.isdisjoint(active) or not SNAPSHOT_KEYS.isdisjoint(active):
        return active
    return _deployment_document_settings


def setting(name, fallback=None):
    active = _settings_context.get()
    if active is None and _settings_provider is not None:
        active = _settings_provider()
    return active.get(name, fallback) if active is not None else fallback


@contextmanager
def settings_scope(values=None):
    active = MappingProxyType(settings_values() if values is None else dict(values))
    token = _settings_context.set(active)
    try:
        yield active
    finally:
        _settings_context.reset(token)


def _load_root_env() -> None:
    """Load root .env without overriding real environment variables."""
    env_path = BASE_DIR / ".env"
    if not env_path.exists():
        return

    for raw_line in env_path.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        # Resolve document settings from their original source layers below.
        if key and key.upper() not in DOCUMENT_SERVICE_FIELDS:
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


def _database_from_env() -> str:
    raw_url = os.environ.get("DATABASE_URL", "").strip()
    if raw_url.startswith(("postgres://", "postgresql://")):
        return "postgresql+psycopg://" + raw_url.split("://", 1)[1]
    return raw_url


_load_root_env()

try:
    _document_values = resolve_document_settings(STARTUP_ENV, read_env_file(BASE_DIR / ".env").values).snapshot()
except SettingsError:
    _document_values = {URL_FIELD: "", TOKEN_FIELD: "", CONFIG_INVALID: True, DEPLOYMENT_URL: ""}
_deployment_document_settings = MappingProxyType(_document_values)

# --- 上传 & 输出 ---
BACKEND_HOST = os.environ.get("BACKEND_HOST", "127.0.0.1")
BACKEND_PORT = int(os.environ.get("BACKEND_PORT", "8000"))
UPLOAD_DIR = _path_from_env("UPLOAD_DIR", "uploads")
OUTPUT_DIR = _path_from_env("OUTPUT_DIR", "outputs")
DATA_DIR = BASE_DIR / "data"
DATABASE_URL = _database_from_env()
DATABASE_POOL_SIZE = max(1, _int_from_env("DATABASE_POOL_SIZE", 5))
DATABASE_MAX_OVERFLOW = max(0, _int_from_env("DATABASE_MAX_OVERFLOW", 5))
DATABASE_RESERVED_READ_CONNECTIONS = max(0, _int_from_env("DATABASE_RESERVED_READ_CONNECTIONS", 3))
DATABASE_CONNECT_TIMEOUT = max(1, _int_from_env("DATABASE_CONNECT_TIMEOUT", 10))
DATABASE_POOL_TIMEOUT = max(1, _int_from_env("DATABASE_POOL_TIMEOUT", 10))
DATABASE_LOCK_TIMEOUT_MS = max(1000, _int_from_env("DATABASE_LOCK_TIMEOUT_MS", 10000))
REVIEW_MAX_UPLOAD_BYTES = _int_from_env("REVIEW_MAX_UPLOAD_BYTES", 200 * 1024 * 1024)
REVIEW_MAX_QUEUED_TASKS = _int_from_env("REVIEW_MAX_QUEUED_TASKS", 20)
BACKEND_RELOAD = _bool_from_env("BACKEND_RELOAD", False)
REVIEW_TASK_TIMEOUT = max(60, _int_from_env("REVIEW_TASK_TIMEOUT", 3600))
REVIEW_FILE_TIMEOUT = max(10, _int_from_env("REVIEW_FILE_TIMEOUT", 300))
DOCUMENT_SERVICE_URL = _deployment_document_settings[URL_FIELD]
DOCUMENT_SERVICE_TOKEN = _deployment_document_settings[TOKEN_FIELD]
API_UPLOAD_CONCURRENCY = max(1, _int_from_env("API_UPLOAD_CONCURRENCY", 2))
API_HEAVY_CONCURRENCY = max(1, _int_from_env("API_HEAVY_CONCURRENCY", 2))
UPLOAD_CREATED_TTL = max(30, _int_from_env("UPLOAD_CREATED_TTL", 900))
UPLOAD_IDLE_TIMEOUT = max(10, _int_from_env("UPLOAD_IDLE_TIMEOUT", 120))
UPLOAD_VALIDATING_TTL = max(30, _int_from_env("UPLOAD_VALIDATING_TTL", 300))
PROXY_READ_TIMEOUT = max(30, _int_from_env("PROXY_READ_TIMEOUT", 300))
LOG_DIR = _path_from_env("LOG_DIR", "outputs/logs")
DEBUG_REVIEW_ENDPOINTS_ENABLED = _bool_from_env("DEBUG_REVIEW_ENDPOINTS_ENABLED", False)
# 一次审核内检查项并行上限。任务队列仍是全库单 Worker；1 表示检查项串行。
REVIEW_ITEM_CONCURRENCY = max(1, min(_int_from_env("REVIEW_ITEM_CONCURRENCY", 3), 8))
MATERIAL_CLASSIFICATION_ENABLED = _bool_from_env("MATERIAL_CLASSIFICATION_ENABLED", True)
MATERIAL_CLASSIFICATION_CONCURRENCY = max(1, min(_int_from_env("MATERIAL_CLASSIFICATION_CONCURRENCY", 4), 8))
MATERIAL_CLASSIFICATION_CHUNK_SIZE = max(500, min(_int_from_env("MATERIAL_CLASSIFICATION_CHUNK_SIZE", 6000), 20000))
MATERIAL_CLASSIFICATION_MAX_CHUNKS = max(1, min(_int_from_env("MATERIAL_CLASSIFICATION_MAX_CHUNKS", 200), 1000))

# --- AI 服务配置（OpenAI 兼容接口）---
AI_API_KEY = os.environ.get("AI_API_KEY", "")
AI_BASE_URL = os.environ.get("AI_BASE_URL", "https://api.xiaomimimo.com/v1")
AI_MODEL = os.environ.get("AI_MODEL", "mimo-v2.5")
AI_TIMEOUT = int(os.environ.get("AI_TIMEOUT", "600"))       # 单次 AI 请求超时（秒）
AI_TOTAL_TIMEOUT = max(1, _int_from_env("AI_TOTAL_TIMEOUT", AI_TIMEOUT))
AI_MAX_RETRIES = int(os.environ.get("AI_MAX_RETRIES", "3")) # JSON 解析失败重试次数
ASSET_QA_ENABLED = _bool_from_env("ASSET_QA_ENABLED", False)
ASSET_QA_PAGE_ENABLED = _bool_from_env("ASSET_QA_PAGE_ENABLED", True)
ASSET_QA_AI_BASE_URL = os.environ.get("ASSET_QA_AI_BASE_URL", "")
ASSET_QA_AI_API_KEY = os.environ.get("ASSET_QA_AI_API_KEY", "")
ASSET_QA_AI_MODEL = os.environ.get("ASSET_QA_AI_MODEL", "")
ASSET_QA_AI_THINKING_TYPE = os.environ.get("ASSET_QA_AI_THINKING_TYPE", "enabled").strip()
ASSET_QA_AI_REASONING_EFFORT = os.environ.get("ASSET_QA_AI_REASONING_EFFORT", "low").strip()
ASSET_QA_AI_CONCURRENCY = max(1, min(32, _int_from_env("ASSET_QA_AI_CONCURRENCY", 8)))
ASSET_QA_MAX_QUEUED = max(1, _int_from_env("ASSET_QA_MAX_QUEUED", 32))
ASSET_QA_QUEUE_TIMEOUT_SECONDS = max(1, _int_from_env("ASSET_QA_QUEUE_TIMEOUT_SECONDS", 30))
ASSET_QA_ANSWER_TIMEOUT_SECONDS = max(1, _int_from_env("ASSET_QA_ANSWER_TIMEOUT_SECONDS", 120))
ASSET_QA_AI_REQUEST_TIMEOUT_SECONDS = max(1, _int_from_env("ASSET_QA_AI_REQUEST_TIMEOUT_SECONDS", 60))
ASSET_QA_MAX_MODEL_CALLS = max(1, min(6, _int_from_env("ASSET_QA_MAX_MODEL_CALLS", 3)))
ASSET_QA_SESSION_TTL_SECONDS = max(60, _int_from_env("ASSET_QA_SESSION_TTL_SECONDS", 86400))
ASSET_QA_RETENTION_DAYS = max(1, _int_from_env("ASSET_QA_RETENTION_DAYS", 7))
ASSET_INDEX_TIMEOUT_SECONDS = max(30, _int_from_env("ASSET_INDEX_TIMEOUT_SECONDS", 1800))
# Controls masking of sensitive values copied from uploaded review materials.
# Keep this enabled by default; disable only in trusted environments.
MATERIAL_PRIVACY_REDACTION_ENABLED = _bool_from_env("MATERIAL_PRIVACY_REDACTION_ENABLED", True)
# GLM-5.3 / GLM-5.3-FLASH 仅支持 max、high、low；GLM-5.3 不能关闭思考。
AI_THINKING_TYPE = os.environ.get("AI_THINKING_TYPE", "enabled").strip() or "enabled"
AI_REASONING_EFFORT = os.environ.get("AI_REASONING_EFFORT", "low").strip() or "low"


def openai_chat_extra_body() -> dict:
    """OpenAI 兼容请求体扩展：开启 GLM 思考并以轻度推理运行。"""
    return {
        "thinking": {"type": AI_THINKING_TYPE},
        "reasoning_effort": AI_REASONING_EFFORT,
    }


def asset_qa_chat_extra_body() -> dict:
    body = {}
    if ASSET_QA_AI_THINKING_TYPE:
        body["thinking"] = {"type": ASSET_QA_AI_THINKING_TYPE}
    if ASSET_QA_AI_REASONING_EFFORT:
        body["reasoning_effort"] = ASSET_QA_AI_REASONING_EFFORT
    return body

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

# --- 确认交维邮件 ---
HANDOVER_DELIVERY_ENABLED = _bool_from_env("HANDOVER_DELIVERY_ENABLED", False)
HANDOVER_ALLOWED_CLIENT_CIDRS = os.environ.get("HANDOVER_ALLOWED_CLIENT_CIDRS", "")
HANDOVER_TRUSTED_PROXY_CIDRS = os.environ.get("HANDOVER_TRUSTED_PROXY_CIDRS", "")
HANDOVER_ALLOWED_ORIGINS = os.environ.get("HANDOVER_ALLOWED_ORIGINS", "")
HANDOVER_ALLOW_NON_BROWSER_CLIENTS = _bool_from_env("HANDOVER_ALLOW_NON_BROWSER_CLIENTS", False)
HANDOVER_AI_DIRECT_PREFILL_ENABLED = _bool_from_env("HANDOVER_AI_DIRECT_PREFILL_ENABLED", True)
HANDOVER_PROFILE_AI_BASE_URL = os.environ.get("HANDOVER_PROFILE_AI_BASE_URL", "")
HANDOVER_PROFILE_AI_MODEL = os.environ.get("HANDOVER_PROFILE_AI_MODEL", "")
HANDOVER_PROFILE_AI_API_KEY = os.environ.get("HANDOVER_PROFILE_AI_API_KEY", "")
HANDOVER_PROFILE_AI_ALLOWED_CIDRS = os.environ.get("HANDOVER_PROFILE_AI_ALLOWED_CIDRS", "")
HANDOVER_PROFILE_AI_TIMEOUT = _int_from_env("HANDOVER_PROFILE_AI_TIMEOUT", 600)
HANDOVER_PROFILE_LEASE_SECONDS = _int_from_env("HANDOVER_PROFILE_LEASE_SECONDS", 900)
HANDOVER_DEFAULT_TEMPLATE_VERSION = os.environ.get("HANDOVER_DEFAULT_TEMPLATE_VERSION", "v1")
HANDOVER_ATTACHMENT_DIR = _path_from_env("HANDOVER_ATTACHMENT_DIR", "data/handover_attachments")
HANDOVER_MAX_SINGLE_CONTENT_BYTES = _int_from_env("HANDOVER_MAX_SINGLE_CONTENT_BYTES", 15 * 1024 * 1024)
HANDOVER_MAX_TOTAL_CONTENT_BYTES = _int_from_env("HANDOVER_MAX_TOTAL_CONTENT_BYTES", 20 * 1024 * 1024)
HANDOVER_MAX_HTML_BYTES = _int_from_env("HANDOVER_MAX_HTML_BYTES", 2 * 1024 * 1024)
HANDOVER_RECIPIENT_IMPORT_MAX_BYTES = _int_from_env("HANDOVER_RECIPIENT_IMPORT_MAX_BYTES", 5 * 1024 * 1024)
HANDOVER_RECIPIENT_PREVIEW_TTL_SECONDS = _int_from_env("HANDOVER_RECIPIENT_PREVIEW_TTL_SECONDS", 900)
HANDOVER_REMOTE_IMAGE_ALLOWED_HOSTS = os.environ.get("HANDOVER_REMOTE_IMAGE_ALLOWED_HOSTS", "")
HANDOVER_REMOTE_IMAGE_PRIVATE_HOSTS = os.environ.get("HANDOVER_REMOTE_IMAGE_PRIVATE_HOSTS", "")
HANDOVER_REMOTE_IMAGE_MAX_REDIRECTS = _int_from_env("HANDOVER_REMOTE_IMAGE_MAX_REDIRECTS", 3)
HANDOVER_REMOTE_IMAGE_CONNECT_TIMEOUT = _int_from_env("HANDOVER_REMOTE_IMAGE_CONNECT_TIMEOUT", 5)
HANDOVER_REMOTE_IMAGE_READ_TIMEOUT = _int_from_env("HANDOVER_REMOTE_IMAGE_READ_TIMEOUT", 15)
HANDOVER_REPLY_TO = os.environ.get("HANDOVER_REPLY_TO", "")

# --- 文本处理 ---
MAX_TEXT_LENGTH = int(os.environ.get("MAX_TEXT_LENGTH", "8000"))  # 单检查项文本上限（字）

# --- 外部解析工具 ---
# .doc 旧 Word 格式解析依赖 antiword。为空时自动从 PATH 查找 antiword。
ANTIWORD_PATH = os.environ.get("ANTIWORD_PATH", "")
ANTIWORD_MAP = os.environ.get("ANTIWORD_MAP", "UTF-8.txt")
OFFICE_AUTOMATION_ENABLED = _bool_from_env("OFFICE_AUTOMATION_ENABLED", True)
OFFICE_AUTOMATION_TIMEOUT = max(10, _int_from_env("OFFICE_AUTOMATION_TIMEOUT", 60))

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
