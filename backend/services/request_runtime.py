"""Admission before multipart parsing and independent heavy-request workers."""
from __future__ import annotations

import asyncio
import contextvars
import json
import logging
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

from fastapi import HTTPException
from starlette.responses import JSONResponse
from starlette.formparsers import MultiPartException
from starlette.concurrency import run_in_threadpool

from config import API_HEAVY_CONCURRENCY, API_UPLOAD_CONCURRENCY, REVIEW_MAX_UPLOAD_BYTES, UPLOAD_IDLE_TIMEOUT, setting, settings_scope

logger = logging.getLogger(__name__)
_timings = contextvars.ContextVar("request_timings", default=None)
_heavy_pool = ThreadPoolExecutor(max_workers=API_HEAVY_CONCURRENCY, thread_name_prefix="api-heavy")
_heavy_slots = threading.BoundedSemaphore(API_HEAVY_CONCURRENCY)
_heavy_waiters = threading.BoundedSemaphore(API_HEAVY_CONCURRENCY * 4)
_MULTIPART_OVERHEAD_BYTES = 1024 * 1024


def record_sql_elapsed(seconds):
    timings = _timings.get()
    if timings is not None:
        timings["sql"].append(seconds)


def _is_streamed_review_upload(path: str, method: str) -> bool:
    return method == "PUT" and path.startswith("/api/review-uploads/") and path.endswith("/content")


def _multipart_request_limit() -> int:
    return setting("REVIEW_MAX_UPLOAD_BYTES", REVIEW_MAX_UPLOAD_BYTES) + _MULTIPART_OVERHEAD_BYTES


async def _acquire_heavy_slot(wait_timeout):
    if _heavy_slots.acquire(blocking=False):
        return True
    if wait_timeout <= 0 or not _heavy_waiters.acquire(blocking=False):
        return False
    try:
        deadline = time.monotonic() + wait_timeout
        while time.monotonic() < deadline:
            await asyncio.sleep(min(0.01, max(0, deadline - time.monotonic())))
            if _heavy_slots.acquire(blocking=False):
                return True
        return False
    finally:
        _heavy_waiters.release()


async def run_heavy(function, *arguments, wait_timeout=0):
    started = time.monotonic()
    acquired = await _acquire_heavy_slot(wait_timeout)
    timings = _timings.get()
    if timings is not None:
        timings["wait"].append(time.monotonic() - started)
    if not acquired:
        raise HTTPException(429, detail={"code": "HEAVY_REQUEST_BUSY", "message": "文件处理繁忙，请稍后重试。"}, headers={"Retry-After": "5"})
    context = contextvars.copy_context()

    def execute():
        try:
            return context.run(function, *arguments)
        finally:
            _heavy_slots.release()

    try:
        future = _heavy_pool.submit(execute)
    except BaseException:
        _heavy_slots.release()
        raise
    return await asyncio.shield(asyncio.wrap_future(future))


class UploadLimitExceeded(MultiPartException):
    pass


class UploadIdleTimeout(MultiPartException):
    pass


class RequestRuntimeMiddleware:
    def __init__(self, app):
        self.app = app
        self.uploads = threading.BoundedSemaphore(API_UPLOAD_CONCURRENCY)
        self.reservations = {}

    def _expire_reservations(self):
        now = time.monotonic()
        for token, reservation in list(self.reservations.items()):
            if reservation[2] <= now:
                del self.reservations[token]
                self.uploads.release()

    async def _admission(self, scope, receive, send):
        self._expire_reservations()
        owner = self._session_owner(scope)
        if scope["method"] == "DELETE":
            token = scope["path"].rsplit("/", 1)[-1]
            reservation = self.reservations.get(token)
            if reservation is not None and reservation[3] == owner:
                del self.reservations[token]
                self.uploads.release()
            return await JSONResponse({"released": True})(scope, receive, send)
        if scope["method"] != "POST" or scope["path"] != "/api/upload-admissions":
            return await JSONResponse({"detail": "Not found"}, status_code=404)(scope, receive, send)
        try:
            body = bytearray()
            while True:
                message = await asyncio.wait_for(receive(), timeout=10)
                if message["type"] != "http.request":
                    return
                body.extend(message.get("body", b""))
                if len(body) > 4096:
                    raise ValueError("admission payload too large")
                if not message.get("more_body", False):
                    break
            payload = json.loads(body)
            path, method = payload["path"], payload["method"]
            length = payload.get("content_length")
            if not isinstance(path, str) or not path.startswith("/api/") or method not in {"POST", "PUT"}:
                raise ValueError("invalid upload target")
            if length is not None and (type(length) is not int or length < 0):
                raise ValueError("invalid content length")
        except (ValueError, KeyError, TypeError, asyncio.TimeoutError):
            return await JSONResponse({"detail": "Invalid upload admission"}, status_code=400)(scope, receive, send)
        if _is_streamed_review_upload(path, method):
            from review_task_router import _preflight_upload, ReviewUploadError
            try:
                upload = await run_in_threadpool(_preflight_upload, path.split("/")[-2])
            except ReviewUploadError as exc:
                return await JSONResponse({"detail": exc.detail()}, status_code=exc.status_code, headers=exc.headers)(scope, receive, send)
            if upload is None or upload["status"] != "created":
                return await JSONResponse({"detail": {"code": "REVIEW_UPLOAD_NOT_WRITABLE" if upload else "REVIEW_UPLOAD_NOT_FOUND", "message": "上传会话不存在或已结束，请重新创建。"}}, status_code=409 if upload else 404)(scope, receive, send)
            limit = upload["file_size"]
        else:
            limit = _multipart_request_limit()
        if length is not None and length > limit:
            return await JSONResponse({"detail": {"code": "REVIEW_UPLOAD_TOO_LARGE", "message": "上传请求超过大小限制。"}}, status_code=413)(scope, receive, send)
        self._expire_reservations()
        if method == "PUT" and any(reservation[:2] == (path, method) for reservation in self.reservations.values()):
            return await JSONResponse({"detail": {"code": "REVIEW_UPLOAD_ALREADY_ACTIVE", "message": "当前上传会话已预留接收名额。"}}, status_code=409)(scope, receive, send)
        if not self.uploads.acquire(blocking=False):
            return await JSONResponse({"detail": {"code": "UPLOAD_BUSY", "message": "上传接收繁忙，请稍后重试。"}}, status_code=429, headers={"Retry-After": "5"})(scope, receive, send)
        token = uuid.uuid4().hex
        self.reservations[token] = (path, method, time.monotonic() + 30, owner)
        return await JSONResponse({"token": token, "expires_in": 30}, status_code=201, headers={"Cache-Control": "no-store"})(scope, receive, send)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        trace = _timings.set({"sql": [], "wait": []})
        try:
            with settings_scope():
                return await self._handle_request(scope, receive, send)
        finally:
            _timings.reset(trace)

    @staticmethod
    def _session_owner(scope):
        session = scope.get("state", {}).get("auth_session")
        return session.digest if session else None

    async def _handle_request(self, scope, receive, send):
        if scope.get("path", "").startswith("/api/upload-admissions"):
            return await self._admission(scope, receive, send)
        started = time.monotonic()
        incoming_id = next((value.decode("ascii", errors="ignore") for name, value in scope.get("headers", []) if name == b"x-request-id"), "")
        request_id = incoming_id if len(incoming_id) == 32 and all(character in "0123456789abcdef" for character in incoming_id) else uuid.uuid4().hex
        path = scope.get("path", "")
        multipart = any(name == b"content-type" and b"multipart/form-data" in value.lower() for name, value in scope.get("headers", []))
        streamed_review_upload = _is_streamed_review_upload(path, scope["method"])
        upload = (scope["method"] in {"POST", "PUT"} and multipart) or streamed_review_upload
        request_limit = _multipart_request_limit() if upload and not streamed_review_upload else None
        idle_timeout = setting("UPLOAD_IDLE_TIMEOUT", UPLOAD_IDLE_TIMEOUT)
        acquired = False
        responded = False
        received = 0
        sent = 0
        headers_at = None
        status = 500
        exceeded = False
        timed_out = False
        limit_response = JSONResponse({"detail": {"code": "REVIEW_UPLOAD_TOO_LARGE", "message": "上传请求超过大小限制。"}}, status_code=413)
        timeout_response = JSONResponse({"detail": {"code": "UPLOAD_IDLE_TIMEOUT", "message": "上传长时间未收到数据，请重新上传。"}}, status_code=408)
        if upload:
            self._expire_reservations()
            token = next((value.decode("ascii", errors="ignore") for name, value in scope.get("headers", []) if name == b"x-upload-admission"), "")
            reservation = self.reservations.get(token) if token else None
            if token:
                if reservation is None or reservation[:2] != (path, scope["method"]) or reservation[3] != self._session_owner(scope):
                    return await JSONResponse({"detail": {"code": "UPLOAD_ADMISSION_EXPIRED", "message": "上传接收凭据已失效，请重试。"}}, status_code=409)(scope, receive, send)
                del self.reservations[token]
                acquired = True
            else:
                if any(reservation[:2] == (path, scope["method"]) for reservation in self.reservations.values()):
                    return await JSONResponse({"detail": {"code": "REVIEW_UPLOAD_ALREADY_ACTIVE", "message": "当前上传会话已预留接收名额。"}}, status_code=409)(scope, receive, send)
                acquired = self.uploads.acquire(blocking=False)
            if not acquired:
                return await JSONResponse({"detail": {"code": "UPLOAD_BUSY", "message": "上传接收繁忙，请稍后重试。"}}, status_code=429, headers={"Retry-After": "5"})(scope, receive, send)
            logger.info("upload_receive_started request_id=%s path=%s", request_id, path)

        async def limited_receive():
            nonlocal received, exceeded, timed_out
            try:
                message = await asyncio.wait_for(receive(), timeout=idle_timeout) if upload else await receive()
            except asyncio.TimeoutError as exc:
                timed_out = True
                raise UploadIdleTimeout("上传长时间未收到数据，请重新上传。") from exc
            if upload and message["type"] == "http.disconnect":
                raise MultiPartException("上传连接已断开。")
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if request_limit is not None and received > request_limit:
                    exceeded = True
                    raise UploadLimitExceeded("上传请求超过大小限制。")
            return message

        async def tracked_send(message):
            nonlocal responded, status, sent, headers_at
            if message["type"] == "http.response.start":
                if exceeded or timed_out:
                    replacement = limit_response if exceeded else timeout_response
                    message["status"] = replacement.status_code
                    message["headers"] = list(replacement.raw_headers)
                responded = True
                status = message["status"]
                headers_at = time.monotonic()
                message.setdefault("headers", []).append((b"x-request-id", request_id.encode()))
            elif message["type"] == "http.response.body" and (exceeded or timed_out):
                message["body"] = (limit_response if exceeded else timeout_response).body
                message["more_body"] = False
            if message["type"] == "http.response.body":
                sent += len(message.get("body", b""))
            await send(message)

        try:
            content_length = next((value for name, value in scope.get("headers", []) if name == b"content-length"), None)
            if upload and content_length is not None:
                try:
                    declared_size = int(content_length)
                except ValueError:
                    return await JSONResponse({"detail": "无效的 Content-Length"}, status_code=400)(scope, receive, tracked_send)
                if request_limit is not None and declared_size > request_limit:
                    exceeded = True
                    return await limit_response(scope, receive, tracked_send)
            await self.app(scope, limited_receive, tracked_send)
        except UploadLimitExceeded:
            if not responded:
                await JSONResponse({"detail": {"code": "REVIEW_UPLOAD_TOO_LARGE", "message": "上传请求超过大小限制。"}}, status_code=413)(scope, receive, tracked_send)
        except UploadIdleTimeout:
            if not responded:
                await JSONResponse({"detail": {"code": "UPLOAD_IDLE_TIMEOUT", "message": "上传长时间未收到数据，请重新上传。"}}, status_code=408)(scope, receive, tracked_send)
        finally:
            if acquired:
                self.uploads.release()
            elapsed = round((time.monotonic() - started) * 1000)
            if upload or status >= 400 or elapsed >= 1000 or "review-tasks" not in path:
                timings = _timings.get()
                route = getattr(scope.get("route"), "path", path)
                logger.info(
                    "request_finished request_id=%s method=%s path=%s status=%s received_bytes=%s response_bytes=%s "
                    "elapsed_ms=%s headers_ms=%s heavy_wait_ms=%s sql_count=%s sql_ms=%s",
                    request_id, scope["method"], route, status, received, sent, elapsed,
                    round((headers_at - started) * 1000) if headers_at else None,
                    round(sum(timings["wait"]) * 1000), len(timings["sql"]), round(sum(timings["sql"]) * 1000),
                )
