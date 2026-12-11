"""Run an owned parser and validate its result before consuming it."""

import json
import os
from pathlib import Path, PurePosixPath
import subprocess
import tempfile
import time

from services.document_service_client import DocumentServiceError, UPSTREAM_ERRORS, _trusted_id
from services.process_control import OwnedProcess


_CLIENT_FAILURES = {
    "DOCUMENT_SERVICE_NOT_CONFIGURED", "DOCUMENT_SERVICE_CONFIG_INVALID", "DOCUMENT_SERVICE_UNREACHABLE",
    "DOCUMENT_SERVICE_TIMEOUT", "DOCUMENT_SERVICE_RESPONSE_INVALID", "DOCUMENT_SERVICE_FILE_UNREADABLE",
    "DOCUMENT_SERVICE_WORKER_TIMEOUT", "DOCUMENT_SERVICE_ADMISSION_UNAVAILABLE",
}
_DOCUMENT_FIELDS = {
    "file_time": dict, "file_time_candidates": list, "content_time": dict,
    "content_time_candidates": list, "content_time_ai_review": dict,
}


def parse_file_subprocess(file_path, relative_path, *, settings, deadline, operation="parse", workspace=None):
    """Use an absolute monotonic deadline and the caller's task settings snapshot."""
    relative_path = relative_path.replace("\\", "/")
    try:
        with tempfile.TemporaryDirectory(prefix="review-parser-", dir=workspace or os.environ.get("REVIEW_WORKSPACE_PARENT")) as directory:
            output = Path(directory) / "result.json"
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError
            arguments = [str(file_path), relative_path, str(output), str(deadline)]
            with OwnedProcess(operation, arguments, settings=settings, input_timeout=min(10, remaining)) as process:
                returncode = process.wait(max(0, deadline - time.monotonic()))
                if returncode != 0:
                    raise ValueError("invalid parser exit code")
                with output.open(encoding="utf-8") as stream:
                    result = json.load(stream)
            if not _valid_bundle(result, relative_path):
                raise ValueError("invalid parser result")
            if time.monotonic() >= deadline:
                raise TimeoutError
    except (subprocess.TimeoutExpired, TimeoutError):
        raise DocumentServiceError("DOCUMENT_SERVICE_WORKER_TIMEOUT") from None
    except Exception:
        raise DocumentServiceError("DOCUMENT_SERVICE_WORKER_FAILED") from None
    if failure := result.get("service_error"):
        raise DocumentServiceError(**failure)
    return result


def _valid_bundle(result, path):
    if not isinstance(result, dict) or not {"doc", "blocks"} <= result.keys():
        return False
    doc, blocks = result["doc"], result["blocks"]
    if "service_error" in result:
        return doc is None and blocks == [] and _valid_failure(result["service_error"])
    name = PurePosixPath(path).name
    if doc is not None and (not _valid_record(doc, path, name)
                            or not all(isinstance(doc.get(key), kind) for key, kind in _DOCUMENT_FIELDS.items())):
        return False
    return isinstance(blocks, list) and all(
        _valid_record(block, path, name) and isinstance(block.get("source_location"), dict)
        and (not block["content"] or (isinstance(block.get("block_id"), str) and bool(block["block_id"])))
        and ("request_id" not in block or _trusted_id(block["request_id"]) is not None)
        for block in blocks
    )


def _valid_record(record, path, name):
    return (isinstance(record, dict) and record.get("path") == path and record.get("file_name") == name
            and isinstance(record.get("content"), str))


def _valid_failure(failure):
    if not isinstance(failure, dict) or set(failure) != {"code", "status", "request_id"}:
        return False
    code, status, request_id = failure["code"], failure["status"], failure["request_id"]
    return (isinstance(code, str) and (status is None or (type(status) is int and 100 <= status <= 599))
            and (code in _CLIENT_FAILURES or (status, code) in UPSTREAM_ERRORS)
            and (request_id is None or _trusted_id(request_id) is not None))
