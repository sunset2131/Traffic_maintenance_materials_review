from dataclasses import dataclass


class SettingsError(ValueError):
    def __init__(self, message, *, fields=None, status=422):
        super().__init__(message)
        self.fields = fields or {}
        self.status = status


@dataclass(frozen=True)
class Field:
    label: str
    default: object
    group: str
    apply_action: str = "live"
    secret: bool = False
    advanced: bool = False
    minimum: int | None = None
    maximum: int | None = None
    status: str = "available"

    @property
    def type(self):
        return {bool: "boolean", int: "integer"}.get(type(self.default), "string")

    def parse(self, value):
        if self.type == "boolean":
            if type(value) is bool:
                return value
            if isinstance(value, str):
                normalized = value.strip().lower()
                if normalized in {"1", "true", "yes", "y", "on"}:
                    return True
                if normalized in {"0", "false", "no", "n", "off"}:
                    return False
            raise ValueError("请输入 true 或 false。")
        if self.type == "integer":
            if type(value) not in {int, str}:
                raise ValueError("请输入整数。")
            number = int(value)
            if self.minimum is not None and number < self.minimum:
                raise ValueError(f"最小值为 {self.minimum}。")
            if self.maximum is not None and number > self.maximum:
                raise ValueError(f"最大值为 {self.maximum}。")
            return number
        if not isinstance(value, str) or len(value) > 4096 or any(char in value for char in "\r\n\0"):
            raise ValueError("请输入有效的单行文本。")
        value = value.strip()
        if self.secret and not value:
            raise ValueError("请输入新凭证，或选择恢复文件配置。")
        return value


GROUPS = {
    "review_ai": "审核 AI",
    "asset_qa": "资产问答 AI",
    "mail": "邮件通道",
    "notifications": "通知策略",
    "document_tools": "通用文档解析服务",
    "review": "审核与任务",
    "deployment": "部署参数",
}

FIELDS = {}


def _define(group, rows, *, action="live", advanced=False, status="available"):
    for key, label, default, *bounds in rows:
        minimum, maximum = (bounds + [None, None])[:2]
        FIELDS[key] = Field(
            label, default, group, action, key.endswith(("_API_KEY", "_PASSWORD")) or key == "DATABASE_URL",
            advanced, minimum, maximum, status,
        )


_define("review_ai", (
    ("AI_BASE_URL", "服务地址", "https://api.xiaomimimo.com/v1"),
    ("AI_MODEL", "模型", "mimo-v2.5"),
    ("AI_API_KEY", "API Key", ""),
    ("AI_THINKING_TYPE", "思考模式", "enabled"),
    ("AI_REASONING_EFFORT", "推理强度", "low"),
))
_define("review_ai", (
    ("AI_TIMEOUT", "请求超时（秒）", 600, 1),
    ("AI_TOTAL_TIMEOUT", "请求整体超时（秒）", 600, 1),
    ("AI_MAX_RETRIES", "最多请求次数", 3, 1),
), advanced=True)
_define("asset_qa", (
    ("ASSET_QA_PAGE_ENABLED", "页面显示资产检索与问答功能", True),
    ("ASSET_QA_AI_BASE_URL", "服务地址", ""),
    ("ASSET_QA_AI_MODEL", "模型", ""),
    ("ASSET_QA_AI_API_KEY", "API Key", ""),
    ("ASSET_QA_AI_THINKING_TYPE", "思考模式", "enabled"),
    ("ASSET_QA_AI_REASONING_EFFORT", "推理强度", "low"),
))
_define("asset_qa", (
    ("ASSET_QA_AI_CONCURRENCY", "问答并发", 8, 1, 32),
    ("ASSET_QA_MAX_QUEUED", "问答排队上限", 32, 1),
    ("ASSET_QA_QUEUE_TIMEOUT_SECONDS", "排队超时（秒）", 30, 1),
    ("ASSET_QA_ANSWER_TIMEOUT_SECONDS", "回答超时（秒）", 120, 1),
    ("ASSET_QA_AI_REQUEST_TIMEOUT_SECONDS", "模型请求超时（秒）", 60, 1),
    ("ASSET_QA_MAX_MODEL_CALLS", "单次问答模型调用上限", 3, 1, 6),
), advanced=True)
_define("asset_qa", (("ASSET_QA_ENABLED", "启用资产问答", False),), action="restart")
_define("asset_qa", (
    ("ASSET_QA_SESSION_TTL_SECONDS", "历史会话有效期（秒）", 86400, 60),
    ("ASSET_QA_RETENTION_DAYS", "会话保留（天）", 7, 1),
), action="restart", advanced=True, status="deprecated")
_define("mail", (
    ("SMTP_HOST", "SMTP 服务器", ""),
    ("SMTP_PORT", "端口", 465, 1, 65535),
    ("SMTP_USERNAME", "登录用户名", ""),
    ("SMTP_PASSWORD", "登录密码", ""),
    ("SMTP_FROM", "发件地址", ""),
    ("SMTP_USE_SSL", "隐式 TLS（关闭时使用 STARTTLS）", True),
    ("SMTP_TIMEOUT", "连接超时（秒）", 30, 1),
))
_define("notifications", (("NOTIFICATION_ENABLED", "发送审核结果通知", False),))
FIELDS["DOCUMENT_SERVICE_URL"] = Field("服务接口地址", "", "document_tools")
FIELDS["DOCUMENT_SERVICE_TOKEN"] = Field("访问 Token", "", "document_tools", secret=True)
_define("document_tools", (
    ("LIBREOFFICE_PATH", "LibreOffice 路径", ""),
    ("ANTIWORD_PATH", "Antiword 路径", ""),
    ("ANTIWORD_MAP", "Antiword 字符映射", "UTF-8.txt"),
    ("OFFICE_AUTOMATION_ENABLED", "启用 Microsoft Office 自动化", True),
    ("OFFICE_AUTOMATION_TIMEOUT", "Office 转换超时（秒）", 60, 10),
    ("ZIP_FILENAME_ENCODING", "ZIP 文件名备用编码", "gbk"),
))
_define("review", (
    ("REVIEW_MAX_UPLOAD_BYTES", "上传大小上限（字节）", 209715200, 1),
    ("REVIEW_MAX_QUEUED_TASKS", "审核排队上限", 20, 1),
    ("REVIEW_TASK_TIMEOUT", "审核整体超时（秒）", 3600, 60),
    ("REVIEW_FILE_TIMEOUT", "单文件超时（秒）", 300, 10),
    ("REVIEW_ITEM_CONCURRENCY", "检查项并发", 3, 1, 8),
    ("MAX_TEXT_LENGTH", "单检查项文本长度", 8000, 1),
    ("MATERIAL_CLASSIFICATION_ENABLED", "启用 AI 材料分类", True),
    ("MATERIAL_CLASSIFICATION_CONCURRENCY", "材料分类并发", 4, 1, 8),
    ("MATERIAL_CLASSIFICATION_CHUNK_SIZE", "分类批次目标长度", 6000, 500, 20000),
    ("MATERIAL_CLASSIFICATION_MAX_CHUNKS", "分类最大批次", 200, 1, 1000),
    ("MATERIAL_PRIVACY_REDACTION_ENABLED", "敏感信息脱敏", True),
    ("ASSET_INDEX_TIMEOUT_SECONDS", "资产索引超时（秒）", 1800, 30),
    ("UPLOAD_CREATED_TTL", "待上传会话时限（秒）", 900, 30),
    ("UPLOAD_VALIDATING_TTL", "ZIP 校验时限（秒）", 300, 30),
), advanced=True)
_define("review", (
    ("API_UPLOAD_CONCURRENCY", "上传接收并发", 2, 1),
    ("API_HEAVY_CONCURRENCY", "重请求并发", 2, 1),
    ("UPLOAD_IDLE_TIMEOUT", "上传无数据时限（秒）", 120, 10),
    ("DEBUG_REVIEW_ENDPOINTS_ENABLED", "启用调试接口", False),
), action="restart", advanced=True)
_define("deployment", (
    ("BACKEND_HOST", "后端监听地址", "127.0.0.1"),
    ("BACKEND_PORT", "后端端口", 8000, 1, 65535),
    ("BACKEND_RELOAD", "后端自动重载", False),
    ("FRONTEND_HOST", "前端监听地址", "127.0.0.1"),
    ("FRONTEND_PORT", "前端端口", 8000, 1, 65535),
    ("VITE_API_PROXY_TARGET", "后端代理地址", ""),
    ("UPLOAD_DIR", "上传目录", "uploads"),
    ("OUTPUT_DIR", "输出目录", "outputs"),
    ("LOG_DIR", "日志目录", "outputs/logs"),
    ("DATABASE_URL", "PostgreSQL 连接", ""),
    ("DATABASE_POOL_SIZE", "数据库连接池容量", 5, 1),
    ("DATABASE_MAX_OVERFLOW", "数据库额外连接数", 5, 0),
    ("DATABASE_CONNECT_TIMEOUT", "数据库连接超时（秒）", 10, 1),
    ("DATABASE_POOL_TIMEOUT", "数据库等待连接超时（秒）", 10, 1),
    ("DATABASE_LOCK_TIMEOUT_MS", "数据库锁超时（毫秒）", 10000, 1000),
    ("PROXY_READ_TIMEOUT", "代理读取超时（秒）", 300, 30),
), action="restart")
_define("deployment", (("ENTITY_INFORMATION_ENABLED", "主体信息前端构建开关", False),), action="rebuild")
_define("deployment", (
    ("HANDOVER_DELIVERY_ENABLED", "启用主动交维邮件", False),
    ("HANDOVER_ALLOWED_CLIENT_CIDRS", "交维内网范围", ""),
    ("HANDOVER_TRUSTED_PROXY_CIDRS", "交维可信代理", ""),
    ("HANDOVER_ALLOWED_ORIGINS", "交维允许来源", ""),
    ("HANDOVER_ALLOW_NON_BROWSER_CLIENTS", "交维允许非浏览器请求", False),
    ("HANDOVER_AI_DIRECT_PREFILL_ENABLED", "交维 AI 自动预填", True),
    ("HANDOVER_PROFILE_AI_BASE_URL", "交维预填 AI 地址", ""),
    ("HANDOVER_PROFILE_AI_MODEL", "交维预填 AI 模型", ""),
    ("HANDOVER_PROFILE_AI_API_KEY", "交维预填 AI API Key", ""),
    ("HANDOVER_PROFILE_AI_ALLOWED_CIDRS", "交维预填 AI 网络范围", ""),
    ("HANDOVER_PROFILE_AI_TIMEOUT", "交维预填 AI 超时（秒）", 600, 1),
    ("HANDOVER_PROFILE_LEASE_SECONDS", "交维预填任务时限（秒）", 900, 1),
    ("HANDOVER_DEFAULT_TEMPLATE_VERSION", "交维默认模板版本", "v1"),
    ("HANDOVER_ATTACHMENT_DIR", "交维附件目录", "data/handover_attachments"),
    ("HANDOVER_MAX_SINGLE_CONTENT_BYTES", "交维单附件大小（字节）", 15728640, 1),
    ("HANDOVER_MAX_TOTAL_CONTENT_BYTES", "交维附件总大小（字节）", 20971520, 1),
    ("HANDOVER_MAX_HTML_BYTES", "交维正文大小（字节）", 5242880, 1),
    ("HANDOVER_RECIPIENT_IMPORT_MAX_BYTES", "交维收件人导入大小（字节）", 5242880, 1),
    ("HANDOVER_RECIPIENT_PREVIEW_TTL_SECONDS", "交维收件人预览时限（秒）", 900, 1),
    ("HANDOVER_REMOTE_IMAGE_ALLOWED_HOSTS", "交维远程图片主机", ""),
    ("HANDOVER_REMOTE_IMAGE_PRIVATE_HOSTS", "交维远程图片内网主机", ""),
    ("HANDOVER_REMOTE_IMAGE_MAX_REDIRECTS", "交维图片最大重定向次数", 3, 0),
    ("HANDOVER_REMOTE_IMAGE_CONNECT_TIMEOUT", "交维图片连接超时（秒）", 5, 1),
    ("HANDOVER_REMOTE_IMAGE_READ_TIMEOUT", "交维图片读取超时（秒）", 15, 1),
    ("HANDOVER_REPLY_TO", "交维邮件回复地址", ""),
), action="restart", advanced=True, status="inactive")

ALIASES = {key: (key, "MAIL_" + key[5:]) for key in (
    "SMTP_HOST", "SMTP_PORT", "SMTP_USERNAME", "SMTP_PASSWORD", "SMTP_FROM",
)}


def configured_value(layer, key):
    for name in ALIASES.get(key, (key,)):
        if name in layer:
            return layer[name], True
    return None, False


def resolve_values(process_env, file_values, overrides, *, document_service=None):
    from .document_service_settings import DOCUMENT_SERVICE_FIELDS, resolve_document_settings

    values, sources, errors = {}, {}, {}
    for key, field in FIELDS.items():
        if key in DOCUMENT_SERVICE_FIELDS:
            continue
        layers = [("process", process_env)]
        if field.apply_action == "live":
            layers.append(("web", overrides))
        layers.append(("file", file_values))
        for source, layer in layers:
            raw, found = configured_value(layer, key)
            if found:
                break
        else:
            source = "default"
            raw = field.default
            if key == "AI_TOTAL_TIMEOUT":
                raw = values["AI_TIMEOUT"]
        try:
            values[key] = "" if field.secret and raw == "" else field.parse(raw)
        except ValueError:
            errors[key] = "配置值无效或超出允许范围。"
            values[key] = field.default
        sources[key] = source
    if errors:
        raise SettingsError("配置校验失败。", fields=errors)
    if not values["SMTP_FROM"] and values["SMTP_USERNAME"]:
        values["SMTP_FROM"] = values["SMTP_USERNAME"]
    if document_service is None:
        document_service = resolve_document_settings(process_env, file_values, overrides)
    values.update(document_service.snapshot())
    sources.update(document_service.sources())
    return values, sources
