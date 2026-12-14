"""Serve the built frontend and stream same-origin API requests to the backend."""
import logging
import asyncio
import ipaddress
import os
import time
import uuid
from contextlib import asynccontextmanager
from html.parser import HTMLParser
from http.cookiejar import CookieJar, DefaultCookiePolicy
from pathlib import Path
from urllib.parse import unquote, urlsplit

import httpx
from starlette.applications import Starlette
from starlette.background import BackgroundTask
from starlette.middleware.gzip import GZipMiddleware
from starlette.requests import ClientDisconnect, Request
from starlette.responses import JSONResponse, StreamingResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from config import BACKEND_PORT, BASE_DIR, PROXY_READ_TIMEOUT, UPLOAD_IDLE_TIMEOUT
from services.runtime_settings.boundary import proxy_authority, proxy_client_address

logger = logging.getLogger(__name__)
HOP_HEADERS = {
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
    "te", "trailer", "transfer-encoding", "upgrade",
}
PROXY_METHODS = ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]


class NoProxyCookies(DefaultCookiePolicy):
    def set_ok(self, cookie, request):
        return False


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
            response.headers["Referrer-Policy"] = "no-referrer"
        elif path.replace("\\", "/").startswith("assets/"):
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response


class FrontendEntryParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.scripts = []
        self.links = []

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if tag == "script" and attrs.get("src"):
            self.scripts.append(attrs["src"])
        if tag == "link" and attrs.get("rel") in {"stylesheet", "modulepreload", "preload"} and attrs.get("href"):
            self.links.append(attrs["href"])


def check_frontend_build(dist_dir=None):
    dist_dir = (Path(dist_dir) if dist_dir is not None else BASE_DIR / "frontend" / "dist").resolve()
    index = dist_dir / "index.html"
    if not index.is_file():
        raise RuntimeError("Frontend build is missing. Publish frontend/dist or run project.bat --build-frontend.")

    parser = FrontendEntryParser()
    parser.feed(index.read_text(encoding="utf-8-sig"))
    local_scripts = [
        source for source in parser.scripts if not (urlsplit(source).scheme or urlsplit(source).netloc)
    ]
    if not local_scripts:
        raise RuntimeError(f"No local frontend entry script in {index}")
    for source in [*local_scripts, *parser.links]:
        url = urlsplit(source)
        if url.scheme or url.netloc:
            continue
        asset = (dist_dir / unquote(url.path).removeprefix("/smc/").lstrip("/")).resolve()
        if not asset.is_relative_to(dist_dir) or not asset.is_file():
            raise RuntimeError(f"Missing or invalid frontend asset {source!r} referenced by {index}")
    return dist_dir


async def _send_cancellable_request(client, upstream_request, receive, body_sent):
    async def wait_for_disconnect():
        # The request body stream is the only reader until it finishes.
        await body_sent.wait()
        while (await receive())["type"] != "http.disconnect":
            pass

    upstream = asyncio.create_task(client.send(upstream_request, stream=True))
    disconnect = asyncio.create_task(wait_for_disconnect())
    try:
        done, _ = await asyncio.wait((upstream, disconnect), return_when=asyncio.FIRST_COMPLETED)
        if disconnect in done:
            disconnect.result()
            raise ClientDisconnect()
        return upstream.result()
    except BaseException:
        upstream.cancel()
        response = (await asyncio.gather(upstream, return_exceptions=True))[0]
        if isinstance(response, httpx.Response):
            await response.aclose()
        raise
    finally:
        disconnect.cancel()
        await asyncio.gather(disconnect, return_exceptions=True)


def _public_origin():
    public_origin = os.environ.get("FRONTEND_PUBLIC_ORIGIN", "").lower()
    mode = os.environ.get("FRONTEND_TLS_ENABLED")
    if mode is None and not public_origin:
        return ""  # Native launcher without a fixed public origin.
    if mode not in (None, "true", "false"):
        raise ValueError("TLS_ENABLED must be true or false.")
    scheme = "http" if mode == "false" else "https"
    origin = urlsplit(public_origin)
    if os.getenv("FRONTEND_BEHIND_PROXY") == "true":
        if mode != "false" or not os.getenv("SETTINGS_TRUSTED_PROXY_CIDRS", "").strip():
            raise ValueError("External Nginx requires the HTTP listener and trusted proxy CIDRs.")
        if origin.scheme in {"http", "https"}:
            scheme = origin.scheme
    if (origin.scheme != scheme or not origin.hostname or origin.username is not None
            or origin.port == 0 or origin.netloc.endswith(":")
            or any(c.isspace() or c == "\\" for c in public_origin)
            or public_origin != f"{scheme}://{origin.netloc}"):
        raise ValueError(f"PUBLIC_ORIGIN must match TLS_ENABLED: {scheme}://host[:port] without a path.")
    return public_origin


def _tls_files():
    cert = os.environ.get("FRONTEND_TLS_CERT") or None
    key = os.environ.get("FRONTEND_TLS_KEY") or None
    origin = _public_origin()
    external_tls = os.getenv("FRONTEND_BEHIND_PROXY") == "true"
    if bool(cert) != bool(key) or (origin.startswith("https://") and not cert and not external_tls):
        raise RuntimeError("Provide the frontend TLS certificate and private key together.")
    if (origin.startswith("http://") or external_tls) and cert:
        raise RuntimeError("Remove frontend TLS files when TLS_ENABLED=false.")
    return cert, key


def create_frontend_app(dist_dir=None, api_target=None, transport=None):
    dist_dir = check_frontend_build(dist_dir)
    public_origin = _public_origin()
    behind_proxy = os.getenv("FRONTEND_BEHIND_PROXY") == "true"
    # Container-local setup uses the same listener as the public UI.
    local_origin = f"{urlsplit(public_origin).scheme}://localhost:{os.environ.get('FRONTEND_PORT', '8000')}"
    api_target = (api_target or os.environ.get("VITE_API_PROXY_TARGET") or f"http://127.0.0.1:{BACKEND_PORT}").rstrip("/")
    target_url = httpx.URL(api_target)
    if target_url.scheme not in {"http", "https"} or not target_url.host:
        raise ValueError("VITE_API_PROXY_TARGET must be an HTTP or HTTPS backend URL.")

    @asynccontextmanager
    async def lifespan(app):
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(connect=10, pool=5, read=PROXY_READ_TIMEOUT, write=UPLOAD_IDLE_TIMEOUT),
            limits=httpx.Limits(max_connections=100, max_keepalive_connections=30),
            trust_env=False, follow_redirects=False, transport=transport, cookies=CookieJar(policy=NoProxyCookies()),
        ) as client:
            app.state.proxy_client = client
            yield

    async def proxy_api(request):
        peer = request.client.host if request.client else ""
        host = request.headers.get("host", "").lower()
        protocol = request.headers.get("x-forwarded-proto", "")
        forwarded = request.headers.get("x-forwarded-for", "")
        if behind_proxy:
            # Only the configured edge may set the original scheme and a single client IP.
            authority = proxy_authority(peer, "", host, protocol)
            try:
                address = str(ipaddress.ip_address(forwarded))
            except ValueError:
                return JSONResponse({"detail": "Invalid proxy address"}, status_code=400)
            if not public_origin or authority != public_origin:
                return JSONResponse({"detail": "Invalid proxy origin"}, status_code=400)
        else:
            if public_origin:
                forwarded = protocol = ""
            authority = proxy_authority(peer, request.url.scheme, host, protocol)
            address = proxy_client_address(peer, forwarded)
            if protocol and not forwarded and authority.startswith(f"{protocol}://"):
                address = "unknown"
        if public_origin:
            local = request.client and request.client.host in {"127.0.0.1", "::1"}
            if authority != public_origin and not (local and authority == local_origin):
                return JSONResponse({"detail": "Invalid request host"}, status_code=400)
        external_api = request.url.path == "/smc_api" or request.url.path.startswith("/smc_api/")
        if external_api:
            raw = request.scope["raw_path"]
            if raw != b"/smc_api" and not raw.startswith(b"/smc_api/"):
                return JSONResponse({"detail": "Invalid API path"}, status_code=400)
            request = Request({**request.scope, "path": "/api" + request.scope["path"][8:],
                               "raw_path": b"/api" + raw[8:]}, receive=request.receive)
        started = time.monotonic()
        request_id = uuid.uuid4().hex
        raw_path = request.scope["raw_path"].decode("ascii")
        query = request.scope["query_string"].decode("ascii")
        target = api_target + raw_path + ("?" + query if query else "")
        content_type = request.headers.get("content-type", "").lower()
        upload = (request.method in {"POST", "PUT"} and "multipart/form-data" in content_type) or (request.method == "PUT" and raw_path.startswith("/api/review-uploads/") and raw_path.endswith("/content"))
        preview = (request.method == "GET" and request.url.path.startswith("/api/review-runs/")
                   and ("/evidence/" in request.url.path or "/materials/" in request.url.path)
                   and request.url.path.endswith(("/preview.pdf", "/markdown", "/comparison")))
        document_tools_test = (request.method == "POST" and not upload
                               and request.url.path == "/api/settings/groups/document_tools/test")
        body_sent = asyncio.Event() if preview or document_tools_test else None
        admission_token = None
        client = request.app.state.proxy_client

        async def upload_stream():
            iterator = request.stream().__aiter__()
            while True:
                try:
                    chunk = await asyncio.wait_for(anext(iterator), timeout=UPLOAD_IDLE_TIMEOUT)
                except StopAsyncIteration:
                    break
                yield chunk

        async def cancellable_stream():
            async for chunk in request.stream():
                yield chunk
            body_sent.set()

        content = request.stream()
        if upload:
            content = upload_stream()
        elif body_sent is not None:
            content = cancellable_stream()
        upstream_request = httpx.Request(
            request.method, target,
            headers=_forward_headers(request.headers, exclude_host=True),
            content=content,
        )
        for key in ("x-settings-client", "x-settings-authority", "forwarded", "x-forwarded-for",
                    "x-forwarded-host", "x-forwarded-proto", "x-upload-admission", "referer"):
            upstream_request.headers.pop(key, None)
        upstream_request.headers["x-settings-client"] = address or "unknown"
        upstream_request.headers["x-settings-authority"] = authority
        admission_headers = {name: upstream_request.headers[name] for name in (
            "cookie", "authorization", "origin", "x-settings-client", "x-settings-authority",
            "x-expected-upload-session",
        ) if name in upstream_request.headers}
        try:
            if raw_path.startswith("/api/upload-admissions"):
                return JSONResponse({"detail": "Not found"}, status_code=404)
            if upload:
                try:
                    content_length = int(request.headers["content-length"]) if "content-length" in request.headers else None
                except ValueError:
                    return JSONResponse({"detail": "无效的 Content-Length"}, status_code=400)
                admission = await client.send(httpx.Request(
                    "POST", api_target + "/api/upload-admissions", headers=admission_headers,
                    json={"path": request.url.path, "method": request.method, "content_length": content_length},
                ))
                if admission.status_code != 201:
                    headers = {"X-Request-ID": request_id}
                    if "retry-after" in admission.headers:
                        headers["Retry-After"] = admission.headers["retry-after"]
                    return JSONResponse(admission.json(), status_code=admission.status_code, headers=headers)
                admission_token = admission.json()["token"]
                upstream_request.headers["X-Upload-Admission"] = admission_token
            upstream_request.headers["X-Request-ID"] = request_id
            if body_sent is not None:
                upstream = await _send_cancellable_request(client, upstream_request, request.receive, body_sent)
            else:
                upstream = await client.send(upstream_request, stream=True)
        except asyncio.TimeoutError:
            return JSONResponse({"detail": {"code": "UPLOAD_IDLE_TIMEOUT", "message": "上传长时间未收到数据，请重新上传。"}}, status_code=408, headers={"X-Request-ID": request_id})
        except ClientDisconnect:
            logger.info("proxy_client_disconnected request_id=%s method=%s path=%s elapsed_ms=%s", request_id, request.method, raw_path, round((time.monotonic() - started) * 1000))
            if preview:
                return JSONResponse({"detail": "预览请求已取消。"}, status_code=499, headers={"X-Request-ID": request_id})
            if document_tools_test:
                return JSONResponse({"detail": "文档工具测试已取消。"}, status_code=499, headers={"X-Request-ID": request_id})
            return JSONResponse(
                {"detail": {"code": "UPLOAD_CLIENT_DISCONNECTED", "message": "客户端已断开上传连接。"}},
                status_code=499,
                headers={"X-Request-ID": request_id},
            )
        except httpx.RequestError as error:
            logger.warning("proxy_failed request_id=%s path=%s error_type=%s elapsed_ms=%s", request_id, raw_path, type(error).__name__, round((time.monotonic() - started) * 1000))
            return JSONResponse(
                {"code": "PROXY_POOL_TIMEOUT" if isinstance(error, httpx.PoolTimeout) else "PROXY_TIMEOUT" if isinstance(error, httpx.TimeoutException) else "PROXY_CONNECTION_FAILED", "detail": "后端连接失败或响应超时，请稍后查询状态。"},
                status_code=503 if isinstance(error, httpx.PoolTimeout) else 504 if isinstance(error, httpx.TimeoutException) else 502,
            )
        finally:
            if admission_token:
                try:
                    release = httpx.Request(
                        "DELETE", api_target + "/api/upload-admissions/" + admission_token, headers=admission_headers,
                    )
                    release.extensions["timeout"] = httpx.Timeout(5).as_dict()
                    await client.send(release)
                except httpx.RequestError:
                    logger.warning("proxy_admission_release_failed request_id=%s", request_id)
        elapsed_ms = round((time.monotonic() - started) * 1000)
        if upstream.status_code >= 400 or elapsed_ms >= 1000 or "review-tasks" not in raw_path:
            logger.info("proxy_headers_received request_id=%s path=%s status=%s elapsed_ms=%s", request_id, raw_path, upstream.status_code, elapsed_ms)
        async def response_stream():
            try:
                async for chunk in upstream.aiter_raw():
                    yield chunk
            finally:
                await upstream.aclose()

        response = StreamingResponse(response_stream(), status_code=upstream.status_code, background=BackgroundTask(upstream.aclose))
        response.raw_headers = _forward_headers(upstream.headers)
        location = response.headers.get("location", "")
        if external_api and location.startswith("/api/"):
            response.headers["location"] = "/smc_api/" + location[5:]
        return response

    frontend_files = FrontendFiles(directory=dist_dir, html=True)
    static_app = GZipMiddleware(frontend_files, minimum_size=1024)

    async def settings_page(request):
        return await frontend_files.get_response("index.html", request.scope)

    return Starlette(
        lifespan=lifespan,
        routes=[
            Route("/smc_api", proxy_api, methods=PROXY_METHODS),
            Route("/smc_api/{path:path}", proxy_api, methods=PROXY_METHODS),
            Route("/smc", settings_page, methods=["GET", "HEAD"]),
            Route("/smc/settings", settings_page, methods=["GET", "HEAD"]),
            Route("/smc/settings/", settings_page, methods=["GET", "HEAD"]),
            Mount("/smc", app=static_app),
            Route("/api", proxy_api, methods=PROXY_METHODS),
            Route("/api/{path:path}", proxy_api, methods=PROXY_METHODS),
            Route("/settings", settings_page, methods=["GET", "HEAD"]),
            Mount("/", app=static_app),
        ],
    )


if __name__ == "__main__":
    import uvicorn

    cert, key = _tls_files()
    uvicorn.run(
        create_frontend_app(),
        host=os.environ.get("FRONTEND_HOST", "127.0.0.1"),
        port=int(os.environ.get("FRONTEND_PORT", "8000")),
        proxy_headers=False,
        access_log=False,
        ssl_certfile=cert,
        ssl_keyfile=key,
    )
