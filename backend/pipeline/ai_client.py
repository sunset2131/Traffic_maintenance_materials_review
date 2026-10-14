"""Shared OpenAI-compatible client for review-time model calls.

Caches whether the current endpoint accepts response_format=json_object, so a
unsupported-format probe is not paid on every check item.
"""
from __future__ import annotations

import logging
import threading

from openai import OpenAI

from config import AI_API_KEY, AI_BASE_URL, AI_MODEL, AI_TIMEOUT, openai_chat_extra_body

logger = logging.getLogger(__name__)

_client: OpenAI | None = None
_client_lock = threading.Lock()
_json_object_lock = threading.Lock()
_json_object_supported: bool | None = None

_UNSUPPORTED_MARKERS = (
    "response_format",
    "json_object",
    "json_schema",
    "unknown parameter",
    "unrecognized request argument",
    "extra_forbidden",
    "unexpected keyword",
)


def get_client() -> OpenAI:
    """Thread-safe lazy OpenAI client. Key is not validated until the first call."""
    global _client
    if _client is None:
        with _client_lock:
            if _client is None:
                _client = OpenAI(
                    api_key=AI_API_KEY,
                    base_url=AI_BASE_URL,
                    timeout=AI_TIMEOUT,
                    max_retries=0,
                )
    return _client


def json_object_supported() -> bool | None:
    """True/False after the first probe; None if the endpoint has not been probed."""
    return _json_object_supported


def reset_runtime_state() -> None:
    """Clear cached client and json_object probe result. Intended for tests."""
    global _client, _json_object_supported
    with _client_lock:
        with _json_object_lock:
            _client = None
            _json_object_supported = None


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
        "model": model or AI_MODEL,
        "messages": messages,
        "temperature": temperature,
        "extra_body": extra_body if extra_body is not None else openai_chat_extra_body(),
    }
    client = get_client()
    def request(**parameters):
        if request_budget is not None:
            if request_budget[0] <= 0:
                raise RuntimeError("AI 请求次数预算已耗尽")
            request_budget[0] -= 1
        logger.info("ai_attempt purpose=%s attempt=%s remaining=%s", purpose, attempt, request_budget[0] if request_budget else None)
        if not isinstance(client, OpenAI):
            return client.chat.completions.create(**parameters)
        from services.ai_execution import execute_model_request
        return execute_model_request(parameters, purpose=purpose, attempt=attempt)
    if not json_object or _json_object_supported is False:
        return request(**kwargs)

    try:
        response = request(
            response_format={"type": "json_object"},
            **kwargs,
        )
    except Exception as exc:
        if not _is_unsupported_json_object(exc):
            raise
        _remember_json_object_support(False)
        logger.warning(
            "当前模型接口不支持 response_format=json_object，后续请求将不再携带该参数: %s",
            type(exc).__name__,
        )
        return request(**kwargs)

    _remember_json_object_support(True)
    return response


def _remember_json_object_support(supported: bool) -> None:
    global _json_object_supported
    with _json_object_lock:
        if _json_object_supported is None:
            _json_object_supported = supported
        elif _json_object_supported is True and supported is False:
            _json_object_supported = False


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
