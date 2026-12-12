"""Resolve a document-service credential only at the base URL that owns it."""

import re
from dataclasses import dataclass, field

from .document_service_target import normalize_base_url


URL_FIELD = "DOCUMENT_SERVICE_URL"
TOKEN_FIELD = "DOCUMENT_SERVICE_TOKEN"
DOCUMENT_SERVICE_FIELDS = frozenset({URL_FIELD, TOKEN_FIELD})
COMPOSE_TOKEN_FIELD = "DOCUMENT_SERVICE_DEFAULT_TOKEN"
COMPOSE_URL = "http://document-service:8000"
CONFIG_INVALID = "_DOCUMENT_SERVICE_CONFIG_INVALID"
SNAPSHOT_KEYS = frozenset({CONFIG_INVALID})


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
    errors: dict[str, str]

    def snapshot(self):
        return {
            URL_FIELD: self.url,
            TOKEN_FIELD: self.token if not self.errors else "",
            CONFIG_INVALID: bool(self.errors),
        }

    def sources(self):
        return {URL_FIELD: self.url_source, TOKEN_FIELD: self.token_source}


def resolve_document_settings(process_env, file_values, overrides=None):
    overrides = overrides if overrides is not None else {}
    # Treat the bundled service as a file default. Never complete a partial
    # deployment pair or lock the two fields that administrators can edit.
    bundled_token = process_env.get(COMPOSE_TOKEN_FIELD)
    if (bundled_token and DOCUMENT_SERVICE_FIELDS.isdisjoint(process_env)
            and DOCUMENT_SERVICE_FIELDS.isdisjoint(file_values)):
        file_values = {URL_FIELD: COMPOSE_URL, TOKEN_FIELD: bundled_token}
    raw_url, url_source = _select(URL_FIELD, process_env, file_values, overrides)
    raw_token, token_source = _select(TOKEN_FIELD, process_env, file_values, overrides)
    url = _normalized_url(raw_url)
    errors = {}

    if raw_url != "" and not url:
        errors[URL_FIELD] = "请填写有效的内网服务基址。"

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
            elif bound_url != url or (token == bundled_token and url != COMPOSE_URL):
                errors[TOKEN_FIELD] = "当前 Token 未绑定此服务基址。"

    return DocumentServiceSettings(url, token, url_source, token_source, errors)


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
