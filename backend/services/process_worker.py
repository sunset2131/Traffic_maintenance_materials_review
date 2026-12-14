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
        from services import aios_client
        if sys.argv[1] in {"review", "ai"}:
            aios_client._client_key = payload["adapter_key"]
        _configure_worker_targets(bootstrap_targets)
    from config import settings_scope
    with settings_scope(values):
        _run(*sys.argv[1:])


def _configure_worker_targets(bootstrap_targets):
    from services.runtime_settings.boundary import configure_bootstrap_targets, restore_bootstrap_targets

    if bootstrap_targets is not None:
        restore_bootstrap_targets(bootstrap_targets)
        return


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
    elif operation == "evidence-markdown":
        from services.evidence_markdown import run_markdown_worker

        workspace, deadline = arguments
        run_markdown_worker(Path(workspace), float(deadline))
    elif operation == "evidence-preview":
        from services.source_evidence import run_evidence_preview_worker

        workspace, deadline = arguments
        run_evidence_preview_worker(Path(workspace), float(deadline))
    elif operation == "ai":
        from services import aios_client
        source, output = arguments
        kwargs = json.loads(Path(source).read_text(encoding="utf-8"))
        try:
            result = {"response": aios_client.send(**kwargs, key=aios_client._client_key)}
        except aios_client.ModelRequestError as exc:
            result = {"error": exc.code}
        Path(output).write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    else:
        raise ValueError("未知工作进程操作")


if __name__ == "__main__":
    main()
