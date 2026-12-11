"""Resolve a document-service credential only at the base URL that owns it."""

import re
from dataclasses import dataclass, field

from .document_service_target import normalize_base_url


URL_FIELD = "DOCUMENT_SERVICE_URL"
TOKEN_FIELD = "DOCUMENT_SERVICE_TOKEN"
DOCUMENT_SERVICE_FIELDS = frozenset({URL_FIELD, TOKEN_FIELD})
CONFIG_INVALID = "_DOCUMENT_SERVICE_CONFIG_INVALID"
DEPLOYMENT_URL = "_DOCUMENT_SERVICE_DEPLOYMENT_URL"
SNAPSHOT_KEYS = frozenset({CONFIG_INVALID, DEPLOYMENT_URL})


def validate_token(token: str) -> str:
    if not isinstance(token, str) or not re.fullmatch(r"[!-~]{1,4096}", token):
        raise ValueError("请输入不含空白的可打印 ASCII Token。")
    return token


def _normalized_url(raw):
    try:
        return normalize_base_url(raw)
    except ValueError:
        return ""


def _select(key, process_env, file_values, overrides):
    for source, layer in (("process", process_env), ("web", overrides), ("file", file_values)):
        if key in layer:
            return layer[key], source
    return "", "default"


@dataclass(frozen=True)
class DocumentServiceSettings:
    url: str
    token: str = field(repr=False)
    url_source: str
    token_source: str
    deployment_url: str
    errors: dict[str, str]

    def snapshot(self):
        return {
            URL_FIELD: self.url,
            TOKEN_FIELD: self.token if not self.errors else "",
            CONFIG_INVALID: bool(self.errors),
            DEPLOYMENT_URL: self.deployment_url,
        }

    def sources(self):
        return {URL_FIELD: self.url_source, TOKEN_FIELD: self.token_source}


def resolve_document_settings(process_env, file_values, overrides=None):
    overrides = overrides if overrides is not None else {}
    raw_url, url_source = _select(URL_FIELD, process_env, file_values, overrides)
    raw_token, token_source = _select(TOKEN_FIELD, process_env, file_values, overrides)
    url = _normalized_url(raw_url)
    deployment_url = _normalized_url(process_env.get(URL_FIELD, file_values.get(URL_FIELD, "")))
    errors = {}

    if raw_url != "" and not url:
        errors[URL_FIELD] = "请填写有效的内网服务基址。"
    elif url.startswith("http://") and url != deployment_url:
        errors[URL_FIELD] = "请使用内网 HTTPS 基址，或由部署授权 HTTP 基址。"
        url = ""

    if token_source == "web":
        record = raw_token if isinstance(raw_token, dict) else {}
        raw_token = record.get("token")
        bound_url = record.get("url")
    else:
        layer = process_env if token_source == "process" else file_values
        bound_url = _normalized_url(layer.get(URL_FIELD, ""))

    token = raw_token if isinstance(raw_token, str) else ""
    if raw_token != "" or url or token_source == "web":
        try:
            validate_token(raw_token)
        except ValueError:
            errors[TOKEN_FIELD] = "请填写不含空白的可打印 ASCII Token。"
        else:
            if not url:
                errors.setdefault(URL_FIELD, "请同时填写 Token 对应的服务基址。")
            elif bound_url != url:
                errors[TOKEN_FIELD] = "当前 Token 未绑定此服务基址。"

    return DocumentServiceSettings(url, token, url_source, token_source, deployment_url, errors)


def file_token_reused(previous, current):
    """Detect rebinding a file credential even when a web override masks the edit."""
    target = _normalized_url(current.get(URL_FIELD, ""))
    token = current.get(TOKEN_FIELD)
    return bool(
        target
        and target != _normalized_url(previous.get(URL_FIELD, ""))
        and token
        and token == previous.get(TOKEN_FIELD)
    )
