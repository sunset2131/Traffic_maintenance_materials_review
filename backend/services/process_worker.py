"""Child entry point; never imports the HTTP application or starts consumers."""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path


def main():
    gate = Path(os.environ["REVIEW_START_GATE"])
    deadline = time.monotonic() + 30
    while not gate.exists():
        if time.monotonic() >= deadline:
            raise RuntimeError("工作进程归属握手超时")
        time.sleep(0.02)
    from services.review_observability import configure_logging
    configure_logging()
    operation, *arguments = sys.argv[1:]
    if operation == "review":
        from db.session import SessionLocal, engine
        from services.review_observability import TaskProgress
        from services.review_task_runner import run_review_task
        with TaskProgress(SessionLocal, int(arguments[0])):
            run_review_task(SessionLocal, int(arguments[0]))
        engine.dispose()
    elif operation == "parse":
        from pipeline.doc_parser import parse_file_bundle
        source, relative, output = arguments
        result = parse_file_bundle(source, relative)
        Path(output).write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    elif operation == "ai":
        from openai import OpenAI
        from config import AI_API_KEY, AI_BASE_URL, AI_TIMEOUT
        source, output = arguments
        kwargs = json.loads(Path(source).read_text(encoding="utf-8"))
        try:
            with OpenAI(api_key=AI_API_KEY, base_url=AI_BASE_URL, timeout=AI_TIMEOUT, max_retries=0) as client:
                response = client.chat.completions.create(**kwargs)
            result = {"response": response.model_dump(mode="json")}
        except Exception as exc:
            result = {"error_type": type(exc).__name__, "status_code": getattr(exc, "status_code", None), "unsupported": any(marker in str(exc).lower() for marker in ("response_format", "json_object", "unknown parameter", "extra_forbidden"))}
        Path(output).write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    else:
        raise ValueError("未知工作进程操作")


if __name__ == "__main__":
    main()
