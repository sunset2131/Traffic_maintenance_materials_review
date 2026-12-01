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

from config import AI_TOTAL_TIMEOUT, setting, settings_scope
from services.process_control import InstanceLock, OwnedProcess, _closing

logger = logging.getLogger(__name__)


class ModelRequestError(RuntimeError):
    def __init__(self, result):
        super().__init__("response_format unsupported" if result.get("unsupported") else result.get("error_type", "ModelRequestError"))
        self.status_code = result.get("status_code")


@settings_scope()
def execute_model_request(kwargs, *, purpose="review", attempt=1):
    timeout = setting("AI_TOTAL_TIMEOUT", AI_TOTAL_TIMEOUT)
    review = bool(os.environ.get("REVIEW_TASK_ID"))
    slots = [InstanceLock(f"ai-review-{position}") for position in range(3)] if review else [InstanceLock("ai-summary")]
    started = time.monotonic()
    logger.info("ai_slot_wait_started task_id=%s purpose=%s attempt=%s model=%s", os.environ.get("REVIEW_TASK_ID"), purpose, attempt, kwargs["model"])
    acquired = None
    try:
        while acquired is None:
            if _closing.is_set():
                raise RuntimeError("服务正在停止")
            for slot in slots:
                if slot.acquire():
                    acquired = slot
                    break
                slot.close()
            if acquired is None:
                if time.monotonic() - started > timeout:
                    raise TimeoutError("等待 AI 并发槽超时")
                time.sleep(0.1)
        wait_ms = round((time.monotonic() - started) * 1000)
        started = time.monotonic()
        logger.info("ai_request_started task_id=%s purpose=%s attempt=%s model=%s slot_wait_ms=%s", os.environ.get("REVIEW_TASK_ID"), purpose, attempt, kwargs["model"], wait_ms)
        with tempfile.TemporaryDirectory(prefix="review-ai-", dir=os.environ.get("REVIEW_WORKSPACE_PARENT")) as temporary:
            source, output = Path(temporary) / "request.json", Path(temporary) / "response.json"
            source.write_text(json.dumps(kwargs, ensure_ascii=False), encoding="utf-8")
            with OwnedProcess("ai", [str(source), str(output)], input_timeout=min(10, timeout)) as process:
                try:
                    process.wait(max(0, timeout - (time.monotonic() - started)))
                except subprocess.TimeoutExpired as exc:
                    raise TimeoutError("AI 请求超过整体响应时限") from exc
                result = json.loads(output.read_text(encoding="utf-8"))
        if "error_type" in result:
            raise ModelRequestError(result)
        response = ChatCompletion.model_validate(result["response"])
        logger.info("ai_request_finished task_id=%s model=%s elapsed_ms=%s response_characters=%s", os.environ.get("REVIEW_TASK_ID"), kwargs["model"], round((time.monotonic() - started) * 1000), sum(len(choice.message.content or "") for choice in response.choices))
        return response
    except Exception as exc:
        logger.warning("ai_request_failed task_id=%s model=%s elapsed_ms=%s error_type=%s", os.environ.get("REVIEW_TASK_ID"), kwargs["model"], round((time.monotonic() - started) * 1000), type(exc).__name__)
        raise
    finally:
        for slot in slots:
            slot.close()
