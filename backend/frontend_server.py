"""Serve the built frontend and stream same-origin API requests to the backend."""
import logging
import os
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from starlette.applications import Starlette
from starlette.background import BackgroundTask
from starlette.middleware.gzip import GZipMiddleware
from starlette.requests import ClientDisconnect
from starlette.responses import JSONResponse, StreamingResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from config import BACKEND_PORT, BASE_DIR

logger = logging.getLogger(__name__)
HOP_HEADERS = {
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
    "te", "trailer", "transfer-encoding", "upgrade",
}
PROXY_METHODS = ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]


def _forward_headers(headers, *, exclude_host=False):
    excluded = HOP_HEADERS | {
        token.strip().lower() for token in headers.get("connection", "").split(",")
    }
    if exclude_host:
        excluded.add("host")
    return [
        (name, value) for name, value in headers.raw
        if name.decode("latin-1").lower() not in excluded
    ]


class FrontendFiles(StaticFiles):
    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        if response.headers.get("content-type", "").startswith("text/html"):
            response.headers["Cache-Control"] = "no-store"
        elif path.replace("\\", "/").startswith("assets/"):
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response


def create_frontend_app(dist_dir=None, api_target=None, transport=None):
    dist_dir = Path(dist_dir) if dist_dir is not None else BASE_DIR / "frontend" / "dist"
    if not (dist_dir / "index.html").is_file():
        raise RuntimeError("Frontend build is missing. Run npm.cmd run build in frontend first.")
    api_target = (api_target or os.environ.get("VITE_API_PROXY_TARGET") or f"http://127.0.0.1:{BACKEND_PORT}").rstrip("/")
    target_url = httpx.URL(api_target)
    if target_url.scheme not in {"http", "https"} or not target_url.host:
        raise ValueError("VITE_API_PROXY_TARGET must be an HTTP or HTTPS backend URL.")

    @asynccontextmanager
    async def lifespan(app):
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(connect=10, pool=5, read=None, write=None),
            limits=httpx.Limits(max_connections=100, max_keepalive_connections=30),
            trust_env=False, follow_redirects=False, transport=transport,
        ) as client:
            app.state.proxy_client = client
            yield

    async def proxy_api(request):
        started = time.monotonic()
        request_id = uuid.uuid4().hex
        raw_path = request.scope["raw_path"].decode("ascii")
        query = request.scope["query_string"].decode("ascii")
        target = api_target + raw_path + ("?" + query if query else "")
        upstream_request = request.app.state.proxy_client.build_request(
            request.method, target,
            headers=_forward_headers(request.headers, exclude_host=True),
            content=request.stream(),
        )
        try:
            upstream_request.headers["X-Request-ID"] = request_id
            upstream = await request.app.state.proxy_client.send(upstream_request, stream=True)
        except ClientDisconnect:
            logger.info("proxy_client_disconnected request_id=%s method=%s path=%s elapsed_ms=%s", request_id, request.method, raw_path, round((time.monotonic() - started) * 1000))
            return JSONResponse(
                {"detail": {"code": "UPLOAD_CLIENT_DISCONNECTED", "message": "客户端已断开上传连接。"}},
                status_code=499,
                headers={"X-Request-ID": request_id},
            )
        except httpx.RequestError as error:
            logger.warning("proxy_failed request_id=%s path=%s error_type=%s elapsed_ms=%s", request_id, raw_path, type(error).__name__, round((time.monotonic() - started) * 1000))
            return JSONResponse(
                {"code": "PROXY_POOL_TIMEOUT" if isinstance(error, httpx.PoolTimeout) else "PROXY_CONNECTION_FAILED", "detail": "后端连接失败或连接繁忙，请稍后重试。"},
                status_code=503 if isinstance(error, httpx.PoolTimeout) else 502,
            )
        elapsed_ms = round((time.monotonic() - started) * 1000)
        if upstream.status_code >= 400 or elapsed_ms >= 1000 or "review-tasks" not in raw_path:
            logger.info("proxy_headers_received request_id=%s path=%s status=%s elapsed_ms=%s", request_id, raw_path, upstream.status_code, elapsed_ms)
        response = StreamingResponse(
            upstream.aiter_raw(), status_code=upstream.status_code,
            background=BackgroundTask(upstream.aclose),
        )
        response.raw_headers = _forward_headers(upstream.headers)
        return response

    static_app = GZipMiddleware(FrontendFiles(directory=dist_dir, html=True), minimum_size=1024)
    return Starlette(
        lifespan=lifespan,
        routes=[
            Route("/api", proxy_api, methods=PROXY_METHODS),
            Route("/api/{path:path}", proxy_api, methods=PROXY_METHODS),
            Mount("/", app=static_app),
        ],
    )


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        create_frontend_app(),
        host=os.environ.get("FRONTEND_HOST", "127.0.0.1"),
        port=int(os.environ.get("FRONTEND_PORT", "8000")),
    )
