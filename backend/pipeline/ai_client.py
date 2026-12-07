"""Shared OpenAI-compatible client for review-time model calls.

Caches whether the current endpoint accepts response_format=json_object, so a
unsupported-format probe is not paid on every check item.
"""
from __future__ import annotations

import hashlib
import json
import logging
import threading
from collections import OrderedDict
from urllib.parse import urlsplit
from uuid import uuid4

from openai import OpenAI

from config import AI_API_KEY, AI_BASE_URL, AI_MODEL, AI_TIMEOUT, openai_chat_extra_body, setting, settings_scope, settings_values

logger = logging.getLogger(__name__)

_client: _ReviewClient | None = None
_client_key: bytes | None = None
_client_lock = threading.Lock()
_json_object_lock = threading.Lock()
_json_object_support: OrderedDict[bytes, bool] = OrderedDict()

_UNSUPPORTED_MARKERS = (
    "response_format",
    "json_object",
    "json_schema",
    "unknown parameter",
    "unrecognized request argument",
    "extra_forbidden",
    "unexpected keyword",
)


def opencode_go_headers(base_url: str) -> dict[str, str]:
    url = urlsplit(base_url)
    if (
        url.scheme == "https"
        and url.netloc.lower() in {"opencode.ai", "opencode.ai:443"}
        and url.path.rstrip("/") == "/inference/go/openai/v1"
        and not (url.query or url.fragment)
    ):
        return {"User-Agent": "RegulatoryReview/1.0", "x-opencode-session": uuid4().hex}
    return {}


def build_openai_client(
    target_field, api_key, base_url, timeout, *, max_retries: int = 0, managed: bool | None = None,
) -> OpenAI:
    options = {}
    if managed is None:
        managed = bool(settings_values())
    if headers := opencode_go_headers(base_url):
        options["default_headers"] = headers
    if managed:
        from services.runtime_settings.boundary import ai_http_client, validate_target

        options["http_client"] = ai_http_client(validate_target(target_field, base_url))
    try:
        return OpenAI(api_key=api_key, base_url=base_url, timeout=timeout, max_retries=max_retries, **options)
    except Exception:
        if http_client := options.get("http_client"):
            http_client.close()
        raise


def _review_connection():
    return (
        setting("AI_API_KEY", AI_API_KEY),
        setting("AI_BASE_URL", AI_BASE_URL),
        setting("AI_TIMEOUT", AI_TIMEOUT),
    )


def _cache_key(*values):
    return hashlib.sha256(json.dumps(values, sort_keys=True).encode()).digest()


class _ReviewClient:
    def __init__(self, connection, managed):
        self._connection = connection
        self._managed = managed
        self._lock = threading.Lock()
        self._sdk = None

    @property
    def chat(self):
        with self._lock:
            if self._sdk is None:
                self._sdk = build_openai_client("AI_BASE_URL", *self._connection, managed=self._managed)
            return self._sdk.chat


@settings_scope()
def get_client() -> _ReviewClient:
    """Cache the client for the effective review connection."""
    global _client, _client_key
    connection = _review_connection()
    managed = bool(settings_values())
    key = _cache_key(managed, connection)
    with _client_lock:
        if key != _client_key:
            _client = _ReviewClient(connection, managed)
            _client_key = key
        return _client


def review_chat_extra_body():
    body = openai_chat_extra_body()
    return {
        **body,
        "thinking": {"type": setting("AI_THINKING_TYPE", body.get("thinking", {}).get("type"))},
        "reasoning_effort": setting("AI_REASONING_EFFORT", body.get("reasoning_effort")),
    }


def _capability_key(model, extra_body):
    return _cache_key(bool(settings_values()), _review_connection(), model, extra_body)


@settings_scope()
def json_object_supported() -> bool | None:
    """Return the probe result for the current default review request."""
    key = _capability_key(setting("AI_MODEL", AI_MODEL), review_chat_extra_body())
    with _json_object_lock:
        return _json_object_support.get(key)


def reset_runtime_state() -> None:
    """Clear cached client and json_object probe result. Intended for tests."""
    global _client, _client_key
    with _client_lock:
        with _json_object_lock:
            _client = None
            _client_key = None
            _json_object_support.clear()


@settings_scope()
def create_chat_completion(
    *,
    messages: list[dict],
    temperature: float = 0,
    json_object: bool = False,
    model: str | None = None,
    extra_body: dict | None = None,
    request_budget: list[int] | None = None,
    purpose: str = "review",
    attempt: int = 1,
):
    """Create a chat completion, optionally requesting JSON object output.

    When json_object is True and the endpoint rejects that parameter, the
    unsupported state is cached and this call (and later ones) omit it.
    Timeouts and other transport/server errors are not treated as unsupported.
    """
    kwargs = {
        "model": model or setting("AI_MODEL", AI_MODEL),
        "messages": messages,
        "temperature": temperature,
        "extra_body": extra_body if extra_body is not None else review_chat_extra_body(),
    }
    capability = _capability_key(kwargs["model"], kwargs["extra_body"])
    client = get_client()
    def request(**parameters):
        if request_budget is not None:
            if request_budget[0] <= 0:
                raise RuntimeError("AI 请求次数预算已耗尽")
            request_budget[0] -= 1
        logger.info("ai_attempt purpose=%s attempt=%s remaining=%s", purpose, attempt, request_budget[0] if request_budget else None)
        if not isinstance(client, _ReviewClient):
            return client.chat.completions.create(**parameters)
        from services.ai_execution import execute_model_request
        return execute_model_request(parameters, purpose=purpose, attempt=attempt)
    with _json_object_lock:
        supported = _json_object_support.get(capability)
    if not json_object or supported is False:
        return request(**kwargs)

    try:
        response = request(
            response_format={"type": "json_object"},
            **kwargs,
        )
    except Exception as exc:
        if not _is_unsupported_json_object(exc):
            raise
        _remember_json_object_support(capability, False)
        logger.warning(
            "当前模型接口不支持 response_format=json_object，后续请求将不再携带该参数: %s",
            type(exc).__name__,
        )
        return request(**kwargs)

    _remember_json_object_support(capability, True)
    return response


def _remember_json_object_support(key: bytes, supported: bool) -> None:
    with _json_object_lock:
        _json_object_support[key] = _json_object_support.get(key, True) and supported
        _json_object_support.move_to_end(key)
        if len(_json_object_support) > 32:
            _json_object_support.popitem(last=False)


def _is_unsupported_json_object(exc: BaseException) -> bool:
    status = getattr(exc, "status_code", None)
    if status in {401, 403, 408, 409, 429}:
        return False
    if isinstance(status, int) and status >= 500:
        return False

    name = type(exc).__name__.lower()
    if any(token in name for token in ("timeout", "connection", "ratelimit")):
        return False

    text = str(exc).lower()
    if any(token in text for token in ("timeout", "timed out", "connection")):
        return False
    return any(marker in text for marker in _UNSUPPORTED_MARKERS)
