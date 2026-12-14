"""Killable model requests with crash-safe, cross-process admission."""
from __future__ import annotations

import json
import logging
import os
import subprocess
import tempfile
import time
from pathlib import Path

from openai.types.chat import ChatCompletion

from config import AI_TOTAL_TIMEOUT, AIOS_MAX_CONCURRENCY
from services.aios_client import ModelRequestError, PURPOSES
from services.process_control import InstanceLock, OwnedProcess, _closing

logger = logging.getLogger(__name__)


def request_deadline():
    end = time.monotonic() + AI_TOTAL_TIMEOUT
    return min(end, float(os.environ.get("REVIEW_TASK_DEADLINE", end)))


def remaining(end):
    seconds = end - time.monotonic()
    if seconds < 0.001:
        raise ModelRequestError("BUDGET_EXHAUSTED")
    if _closing.is_set():
        raise ModelRequestError("CLIENT_DISCONNECTED")
    return seconds


def _acquire(prefix, count):
    for position in range(count):
        slot = InstanceLock(f"ai-{prefix}-{position}")
        if slot.acquire():
            return slot
        slot.close()
    return None


def execute_model_request(messages, *, purpose, deadline=None, before_send=None):
    if purpose not in PURPOSES:
        raise ModelRequestError("INVALID_REQUEST")
    end = min(request_deadline(), deadline if deadline is not None else float("inf"))
    review = purpose in {"classification", "extract", "scoring"}
    local = total = None
    started = time.monotonic()
    code = "AIOS_UNAVAILABLE"
    try:
        while True:
            remaining(end)
            local = _acquire("review", 3) if review else _acquire("summary", 1)
            if local:
                total = _acquire("global", AIOS_MAX_CONCURRENCY)
                if total:
                    break
                local.close()
                local = None
            time.sleep(min(0.05, remaining(end)))
        with tempfile.TemporaryDirectory(prefix="review-ai-", dir=os.environ.get("REVIEW_WORKSPACE_PARENT")) as temporary:
            source, output = Path(temporary)/"request.json", Path(temporary)/"response.json"
            source.write_text(json.dumps(dict(messages=messages, purpose=purpose, deadline=end),
                                         ensure_ascii=False, allow_nan=False), encoding="utf-8")
            if before_send:
                before_send()
            with OwnedProcess("ai", [str(source), str(output)], settings={},
                              input_timeout=min(10, remaining(end))) as process:
                process.wait(remaining(end))
                result = json.loads(output.read_text(encoding="utf-8"))
        remaining(end)
        if "error" in result:
            raise ModelRequestError(result["error"])
        response = ChatCompletion.model_validate(result["response"])
        code = "OK"
        return response
    except ModelRequestError as exc:
        code = exc.code
        raise
    except (subprocess.TimeoutExpired, TimeoutError):
        code = "BUDGET_EXHAUSTED"
        raise ModelRequestError(code) from None
    except Exception:
        raise ModelRequestError() from None
    finally:
        if total:
            total.close()
        if local:
            local.close()
        logger.info("purpose=%s elapsed_ms=%s code=%s", purpose, round((time.monotonic()-started)*1000), code)
