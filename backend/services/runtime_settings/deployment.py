import os
from pathlib import Path
from urllib.parse import urlsplit

from sqlalchemy import create_engine
from sqlalchemy.engine import make_url

from db.schema import require_current_schema

from .boundary import validate_target
from .catalog import SettingsError


_FRONTEND_FIELDS = frozenset({"FRONTEND_HOST", "FRONTEND_PORT", "VITE_API_PROXY_TARGET", "PROXY_READ_TIMEOUT"})
_CONTAINER_MARKERS = (Path("/.dockerenv"), Path("/run/.containerenv"))
MANAGEMENT_HINTS = {
    "environment": "由容器环境变量控制，请修改部署配置并重新创建后端容器。",
    "frontend": "由前端容器控制，请在前端服务的部署配置中修改。",
    "build": "由镜像构建参数控制，请修改构建配置并重新构建镜像。",
}


def deployment_mode(startup_env):
    """Use the process snapshot taken before loading the editable settings file."""
    mode = startup_env.get("PLATFORM_DEPLOYMENT_MODE")
    if mode in ("compose", "container"):
        return mode
    if any(marker.is_file() for marker in _CONTAINER_MARKERS):
        return "container"
    return "native"


def managed_by(mode, key, field, bootstrap_source):
    if mode == "native" or field.group != "deployment":
        return None
    if field.apply_action == "rebuild":
        return "build"
    if key in _FRONTEND_FIELDS:
        return "frontend"
    if bootstrap_source == "process":
        return "environment"
    return None


def validate_deployment(values, previous, edited, root, bootstrap, *, separate_frontend=False):
    # Only native listeners share a port namespace. A stale frontend value in
    # the backend settings volume cannot describe a separate container.
    if (not separate_frontend and set(edited) & {"BACKEND_PORT", "FRONTEND_PORT"}
            and values["BACKEND_PORT"] == values["FRONTEND_PORT"]):
        raise SettingsError("前后端监听端口必须不同。", fields={
            "BACKEND_PORT": "与前端端口冲突。", "FRONTEND_PORT": "与后端端口冲突。",
        })
    for key in set(edited) & {"BACKEND_HOST", "FRONTEND_HOST"}:
        if not values[key] or any(char in values[key] for char in "/\\?#@ "):
            raise SettingsError("请输入有效监听地址。", fields={key: "监听地址无效。"})
    for key in set(edited) & {"UPLOAD_DIR", "OUTPUT_DIR", "LOG_DIR", "HANDOVER_ATTACHMENT_DIR"}:
        _validate_directory(key, values[key], root, bootstrap.get(key))
    if "DATABASE_URL" in edited and values["DATABASE_URL"] != previous["DATABASE_URL"]:
        _validate_database(values["DATABASE_URL"])
    if "VITE_API_PROXY_TARGET" in edited and values["VITE_API_PROXY_TARGET"]:
        target = values["VITE_API_PROXY_TARGET"]
        if urlsplit(target).path.rstrip("/"):
            raise SettingsError("代理地址须指向后端服务根路径。")
        validate_target("VITE_API_PROXY_TARGET", target)


def _validate_directory(key, value, root, bootstrap):
    try:
        candidate = (root / value).resolve(strict=True)
        approved = [root.resolve()]
        for item in os.environ.get("SETTINGS_DIRECTORY_ROOTS", "").split(os.pathsep):
            if item and Path(item).is_absolute():
                approved.append(Path(item).resolve())
        is_bootstrap = bootstrap and candidate == (root / bootstrap).resolve()
        if not candidate.is_dir() or not os.access(candidate, os.R_OK | os.W_OK):
            raise ValueError
        if not is_bootstrap and not any(candidate.is_relative_to(parent) for parent in approved):
            raise ValueError
    except (OSError, ValueError):
        raise SettingsError("目录不存在、不可访问或不在允许范围内。", fields={key: "请选择受信任的可写目录。"}) from None


def _validate_database(value):
    endpoint = validate_target("DATABASE_URL", value)
    try:
        url = make_url(value).set(drivername="postgresql+psycopg")
        engine = create_engine(url, connect_args={"hostaddr": endpoint.ip, "connect_timeout": 5}, hide_parameters=True)
        try:
            require_current_schema(engine)
        finally:
            engine.dispose()
    except Exception:
        raise SettingsError(
            "目标 PostgreSQL 无法连接或结构版本不匹配。请先在目标库完成迁移。",
            fields={"DATABASE_URL": "目标数据库尚未就绪。"},
        ) from None
