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
    values = None
    if os.environ.get("REVIEW_SETTINGS_STDIN") == "1":
        try:
            with sys.stdin.buffer as stream:
                payload = json.loads(stream.read())
            values = payload["settings"]
            bootstrap_targets = payload["bootstrap_targets"]
            if not isinstance(values, dict) or (bootstrap_targets is not None and not isinstance(bootstrap_targets, dict)):
                raise ValueError()
        except (KeyError, OSError, TypeError, ValueError):
            raise RuntimeError("工作进程配置无效") from None
        _configure_worker_targets(bootstrap_targets)
    from config import settings_scope
    with settings_scope(values):
        _run(*sys.argv[1:])


def _configure_worker_targets(bootstrap_targets):
    from services.runtime_settings.boundary import configure_bootstrap_targets, restore_bootstrap_targets

    if bootstrap_targets is not None:
        restore_bootstrap_targets(bootstrap_targets)
        return
    from config import STARTUP_ENV
    from services.runtime_settings.catalog import FIELDS

    configure_bootstrap_targets({
        field: STARTUP_ENV.get(field, FIELDS[field].default)
        for field in ("AI_BASE_URL", "ASSET_QA_AI_BASE_URL", "HANDOVER_PROFILE_AI_BASE_URL")
    })


def _run(operation, *arguments):
    from services.review_observability import configure_logging
    configure_logging()
    if operation == "review":
        from db.session import SessionLocal, engine
        from services.review_observability import TaskProgress
        from services.review_task_runner import run_review_task
        with TaskProgress(SessionLocal, int(arguments[0])):
            run_review_task(SessionLocal, int(arguments[0]))
        engine.dispose()
    elif operation in {"parse", "parse-review"}:
        from pipeline.doc_parser import parse_file_bundle
        source, relative, output, *timing = arguments
        result = parse_file_bundle(
            source, relative, document_deadline=float(timing[0]) if timing else None,
        )
        output = Path(output)
        temporary = output.with_name(output.name + ".tmp")
        with temporary.open("w", encoding="utf-8") as stream:
            json.dump(result, stream, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        temporary.replace(output)
    elif operation == "asset-documents":
        from config import settings_values
        from services.asset_documents import build_document_payload
        source, output, deadline = arguments
        source, output = Path(source), Path(output)
        result = build_document_payload(
            json.loads(source.read_text(encoding="utf-8")), settings=settings_values(),
            deadline=float(deadline), workspace=source.parent,
        )
        temporary = output.with_suffix(".tmp")
        with temporary.open("w", encoding="utf-8") as stream:
            json.dump(result, stream, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        temporary.replace(output)
    elif operation == "evidence-preview":
        from services.source_evidence import run_evidence_preview_worker

        workspace, deadline = arguments
        run_evidence_preview_worker(Path(workspace), float(deadline))
    elif operation == "asset-qa-ai":
        from config import ASSET_QA_AI_API_KEY, ASSET_QA_AI_BASE_URL, ASSET_QA_AI_MODEL, setting
        from pipeline.ai_client import build_openai_client
        source, output = arguments
        kwargs = json.loads(Path(source).read_text(encoding="utf-8"))
        try:
            key = setting("ASSET_QA_AI_API_KEY", ASSET_QA_AI_API_KEY)
            url = setting("ASSET_QA_AI_BASE_URL", ASSET_QA_AI_BASE_URL)
            if not key or not url or kwargs.get("model") != setting("ASSET_QA_AI_MODEL", ASSET_QA_AI_MODEL):
                raise RuntimeError("ASSET_QA_AI_NOT_CONFIGURED")
            with build_openai_client("ASSET_QA_AI_BASE_URL", key, url, float(os.environ["ASSET_QA_WORKER_TIMEOUT"])) as client:
                response = client.chat.completions.create(**kwargs)
            result = {"content": response.choices[0].message.content or ""}
        except Exception as exc:
            result = {"error_type": type(exc).__name__, "status_code": getattr(exc, "status_code", None)}
        Path(output).write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    elif operation == "ai":
        from config import AI_API_KEY, AI_BASE_URL, AI_TIMEOUT, setting
        from pipeline.ai_client import build_openai_client
        source, output = arguments
        kwargs = json.loads(Path(source).read_text(encoding="utf-8"))
        try:
            with build_openai_client("AI_BASE_URL", setting("AI_API_KEY", AI_API_KEY), setting("AI_BASE_URL", AI_BASE_URL), setting("AI_TIMEOUT", AI_TIMEOUT)) as client:
                response = client.chat.completions.create(**kwargs)
            result = {"response": response.model_dump(mode="json")}
        except Exception as exc:
            result = {"error_type": type(exc).__name__, "status_code": getattr(exc, "status_code", None), "unsupported": any(marker in str(exc).lower() for marker in ("response_format", "json_object", "unknown parameter", "extra_forbidden"))}
        Path(output).write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    else:
        raise ValueError("未知工作进程操作")


if __name__ == "__main__":
    main()
