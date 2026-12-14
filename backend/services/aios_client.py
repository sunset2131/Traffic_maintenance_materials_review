"""Fixed internal transport. No provider URL, SDK credential or caller-selected model."""
import json
import os
import re
import time

import httpx

ENDPOINT = "http://aios-adapter:8000/v1/chat/completions"
PURPOSES = frozenset({"classification", "extract", "scoring", "asset_summary",
                      "milestone_summary", "handover_prefill", "probe"})
# The child receives the client key separately on stdin, never via settings.
_client_key = os.environ.get("AIOS_CLIENT_KEY", "")
_ERRORS = {400: {"INVALID_REQUEST"}, 401: {"INTERNAL_AUTH"}, 413: {"REQUEST_TOO_LARGE"},
           429: {"ADAPTER_BUSY", "AIOS_RATE_LIMITED"}, 499: {"CLIENT_DISCONNECTED"},
           500: {"INTERNAL_ERROR"}, 502: {"AIOS_BAD_RESPONSE", "AIOS_UNAVAILABLE", "AIOS_ACCESS_DENIED"},
           503: {"CONFIG_NOT_READY"}, 504: {"BUDGET_EXHAUSTED"}}


class ModelRequestError(RuntimeError):
    def __init__(self, code="AIOS_UNAVAILABLE"):
        self.code = code
        super().__init__(code)


def configured():
    return bool(re.fullmatch("[0-9a-f]{64}", _client_key))


def unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError
    return result


def strict_json(data):
    def invalid(_):
        raise ValueError
    try:
        return json.loads(data, object_pairs_hook=unique, parse_constant=invalid)
    except RecursionError:
        raise ValueError from None


def _decode(status, raw):
    value = strict_json(raw.decode("utf-8"))
    if status != 200:
        code = value["detail"]["code"]
        raise ModelRequestError(code if code in _ERRORS.get(status, ()) else "AIOS_UNAVAILABLE")
    choice, = value["choices"]
    msg = choice["message"]
    if (set(value) != {"id","object","created","model","choices"} or
            value["object"] != "chat.completion" or value["model"] != "aios" or
            not isinstance(value["id"], str) or not value["id"] or type(value["created"]) is not int or
            set(choice) != {"index","finish_reason","message"} or type(choice["index"]) is not int or
            choice["index"] != 0 or choice["finish_reason"] != "stop" or
            set(msg) != {"role","content"} or msg["role"] != "assistant" or
            not isinstance(msg["content"], str) or not msg["content"].strip()):
        raise ValueError
    msg["content"].encode()
    return value


def send(messages, purpose, deadline, key, *, transport=None):
    if purpose not in PURPOSES or not re.fullmatch("[0-9a-f]{64}", key):
        raise ModelRequestError("CONFIG_NOT_READY")
    try:
        body = json.dumps(dict(messages=messages, model="aios", stream=False),
                          ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
        if len(body) > 2 * 1024 * 1024:
            raise ModelRequestError("REQUEST_TOO_LARGE")
        with httpx.Client(transport=transport, follow_redirects=False, trust_env=False) as client:
            remaining = int((deadline - time.monotonic()) * 1000)
            if remaining <= 0:
                raise ModelRequestError("BUDGET_EXHAUSTED")
            headers = {"Authorization":"Bearer " + key, "X-AI-Purpose":purpose,
                       "X-Timeout-Ms":str(remaining), "Content-Type":"application/json",
                       "Accept-Encoding":"identity"}
            with client.stream("POST", ENDPOINT, content=body, headers=headers, timeout=remaining/1000) as response:
                if (response.headers.get("content-type","").split(";")[0] != "application/json"
                        or response.headers.get("content-encoding","identity") != "identity"):
                    raise ValueError
                buf = bytearray()
                for chunk in response.iter_bytes():
                    if len(buf)+len(chunk) > 5*1024*1024:
                        raise ValueError
                    buf.extend(chunk)
                return _decode(response.status_code, buf)
    except (ValueError, TypeError, KeyError, IndexError):
        raise ModelRequestError("AIOS_BAD_RESPONSE") from None
    except httpx.TimeoutException:
        raise ModelRequestError("BUDGET_EXHAUSTED") from None
    except (httpx.HTTPError, OSError):
        raise ModelRequestError() from None
