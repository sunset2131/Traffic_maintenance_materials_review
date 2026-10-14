"""Admission before multipart parsing and independent heavy-request workers."""
from __future__ import annotations

import asyncio
import contextvars
import logging
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

from fastapi import HTTPException
from starlette.responses import JSONResponse
from starlette.formparsers import MultiPartException

from config import API_HEAVY_CONCURRENCY, API_UPLOAD_CONCURRENCY, REVIEW_MAX_UPLOAD_BYTES

logger = logging.getLogger(__name__)
_heavy_pool = ThreadPoolExecutor(max_workers=API_HEAVY_CONCURRENCY, thread_name_prefix="api-heavy")
_heavy_slots = threading.BoundedSemaphore(API_HEAVY_CONCURRENCY)


async def run_heavy(function, *arguments):
    if not _heavy_slots.acquire(blocking=False):
        raise HTTPException(429, detail={"code": "HEAVY_REQUEST_BUSY", "message": "文件处理繁忙，请稍后重试。"}, headers={"Retry-After": "5"})
    context = contextvars.copy_context()

    def execute():
        try:
            return context.run(function, *arguments)
        finally:
            _heavy_slots.release()

    future = _heavy_pool.submit(execute)
    return await asyncio.shield(asyncio.wrap_future(future))


class UploadLimitExceeded(MultiPartException):
    pass


class RequestRuntimeMiddleware:
    def __init__(self, app):
        self.app = app
        self.uploads = threading.BoundedSemaphore(API_UPLOAD_CONCURRENCY)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        started = time.monotonic()
        incoming_id = next((value.decode("ascii", errors="ignore") for name, value in scope.get("headers", []) if name == b"x-request-id"), "")
        request_id = incoming_id if len(incoming_id) == 32 and all(character in "0123456789abcdef" for character in incoming_id) else uuid.uuid4().hex
        path = scope.get("path", "")
        multipart = any(name == b"content-type" and b"multipart/form-data" in value.lower() for name, value in scope.get("headers", []))
        streamed_review_upload = scope["method"] == "PUT" and path.startswith("/api/review-uploads/") and path.endswith("/content")
        upload = (scope["method"] in {"POST", "PUT"} and multipart) or streamed_review_upload
        acquired = False
        responded = False
        received = 0
        status = 500
        exceeded = False
        limit_response = JSONResponse({"detail": {"code": "REVIEW_UPLOAD_TOO_LARGE", "message": "上传请求超过大小限制。"}}, status_code=413)
        if upload:
            acquired = self.uploads.acquire(blocking=False)
            if not acquired:
                return await JSONResponse({"detail": {"code": "UPLOAD_BUSY", "message": "上传接收繁忙，请稍后重试。"}}, status_code=429, headers={"Retry-After": "5"})(scope, receive, send)
            logger.info("upload_receive_started request_id=%s path=%s", request_id, path)

        async def limited_receive():
            nonlocal received, exceeded
            message = await receive()
            if upload and message["type"] == "http.disconnect":
                raise MultiPartException("上传连接已断开。")
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if upload and received > REVIEW_MAX_UPLOAD_BYTES + 1024 * 1024:
                    exceeded = True
                    raise UploadLimitExceeded("上传请求超过大小限制。")
            return message

        async def tracked_send(message):
            nonlocal responded, status
            if message["type"] == "http.response.start":
                if exceeded:
                    message["status"] = 413
                    message["headers"] = list(limit_response.raw_headers)
                responded = True
                status = message["status"]
                message.setdefault("headers", []).append((b"x-request-id", request_id.encode()))
            elif message["type"] == "http.response.body" and exceeded:
                message["body"] = limit_response.body
                message["more_body"] = False
            await send(message)

        try:
            content_length = next((value for name, value in scope.get("headers", []) if name == b"content-length"), None)
            if upload and content_length is not None:
                try:
                    declared_size = int(content_length)
                except ValueError:
                    return await JSONResponse({"detail": "无效的 Content-Length"}, status_code=400)(scope, receive, tracked_send)
                if declared_size > REVIEW_MAX_UPLOAD_BYTES + 1024 * 1024:
                    exceeded = True
                    return await limit_response(scope, receive, tracked_send)
            await self.app(scope, limited_receive, tracked_send)
        except UploadLimitExceeded:
            if not responded:
                await JSONResponse({"detail": {"code": "REVIEW_UPLOAD_TOO_LARGE", "message": "上传请求超过大小限制。"}}, status_code=413)(scope, receive, tracked_send)
        finally:
            if acquired:
                self.uploads.release()
            elapsed = round((time.monotonic() - started) * 1000)
            if upload or status >= 400 or elapsed >= 1000 or "review-tasks" not in path:
                logger.info("request_finished request_id=%s method=%s path=%s status=%s received_bytes=%s elapsed_ms=%s", request_id, scope["method"], path, status, received, elapsed)
