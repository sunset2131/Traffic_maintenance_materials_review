import asyncio
import gzip
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from starlette.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from frontend_server import _tls_files, check_frontend_build, create_frontend_app


def with_admission(handler):
    async def backend(request):
        if request.url.path == "/api/upload-admissions":
            return httpx.Response(201, json={"token": "test-token"})
        if request.url.path.startswith("/api/upload-admissions/"):
            return httpx.Response(200, json={"released": True})
        return await handler(request)
    return backend


class ProxyBody(httpx.AsyncByteStream):
    def __init__(self, content):
        self.content = content
        self.closed = False

    async def __aiter__(self):
        yield self.content

    async def aclose(self):
        self.closed = True


class FrontendServerTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.dist = Path(self.directory.name) / "dist"
        self.dist.mkdir()
        (self.dist / "assets").mkdir()
        (self.dist / "index.html").write_text(
            '<div id="app"></div><script src="/assets/index-abc123.js"></script>',
            encoding="utf-8",
        )
        (self.dist / "assets" / "index-abc123.js").write_text(
            'console.log("built asset");' * 200, encoding="utf-8",
        )
        (Path(self.directory.name) / ".env").write_text("SECRET=private", encoding="utf-8")

    def test_public_listener_checks_host_and_replaces_forwarded_headers_in_both_modes(self):
        received = []

        async def backend(request):
            received.append(request.headers)
            return httpx.Response(200, stream=ProxyBody(b"ok"))

        for mode, scheme, port in (("true", "https", "8443"), ("false", "http", "8080")):
            origin = f"{scheme}://review.internal:9876"
            with self.subTest(mode=mode), patch.dict(
                "os.environ", FRONTEND_PUBLIC_ORIGIN=origin, FRONTEND_TLS_ENABLED=mode,
                FRONTEND_PORT=port, SETTINGS_TRUSTED_PROXY_CIDRS="10.0.0.0/8",
            ):
                received.clear()
                app = create_frontend_app(self.dist, "http://backend:8000", httpx.MockTransport(backend))
                with TestClient(app, base_url=origin, client=("10.2.0.5", 40000)) as client:
                    for host in ("review.internal", "other:9876", f"localhost:{port}"):
                        self.assertEqual(client.get("/api/health", headers={"host": host}).status_code, 400)
                    result = client.get("/api/health", headers={
                        "x-settings-client": "127.0.0.1", "x-forwarded-for": "127.0.0.1",
                        "x-settings-authority": "http://localhost",
                        "x-forwarded-proto": "https" if scheme == "http" else "http",
                    })
                    self.assertEqual(result.status_code, 200)
                self.assertEqual(len(received), 1)
                self.assertEqual(received[0]["x-settings-client"], "10.2.0.5")
                self.assertEqual(received[0]["x-settings-authority"], origin)
                with TestClient(app, base_url=f"{scheme}://localhost:{port}", client=("127.0.0.1", 40001)) as client:
                    self.assertEqual(client.get("/api/health").status_code, 200)
                self.assertEqual(received[-1]["x-settings-authority"], f"{scheme}://localhost:{port}")

    def test_smc_assets_and_trusted_external_tls_proxy(self):
        (self.dist / "index.html").write_text('<script src="/smc/assets/index-abc123.js"></script>', encoding="utf-8")
        received = []

        async def backend(request):
            received.append(request)
            return httpx.Response(200, stream=ProxyBody(b"ok"))

        with patch.dict("os.environ", FRONTEND_PUBLIC_ORIGIN="https://review.test:9443",
                        FRONTEND_TLS_ENABLED="false", FRONTEND_BEHIND_PROXY="true",
                        SETTINGS_TRUSTED_PROXY_CIDRS="10.2.0.1/32"):
            self.assertEqual(_tls_files(), (None, None))
            app = create_frontend_app(self.dist, "http://backend:8000", httpx.MockTransport(backend))
            headers = {"x-forwarded-proto": "https", "x-forwarded-for": "192.0.2.2",
                       "x-settings-client": "127.0.0.1", "x-settings-authority": "http://fake"}
            for peer in ("10.2.0.1", "10.2.0.2"):
                with TestClient(app, base_url="http://review.test:9443", client=(peer, 8989)) as client:
                    for path in ("/smc/", "/smc", "/smc/settings", "/smc/settings/"):
                        result = client.get(path + "?snc-token=mock")
                        self.assertEqual(result.status_code, 200)
                        self.assertEqual(result.headers["referrer-policy"], "no-referrer")
                        self.assertNotIn("mock", result.text)
                    self.assertEqual(client.get("/smc/assets/index-abc123.js").status_code, 200)
                    path = "/smc_api/auth/session"
                    self.assertEqual(client.get(path).status_code, 400)
                    self.assertEqual(client.get(path, headers={**headers, "host": "evil.test"}).status_code, 400)
                    actual = client.get(path, headers=headers)
                    self.assertEqual(actual.status_code, 200 if peer == "10.2.0.1" else 400)
            self.assertEqual(len(received), 1)
            self.assertEqual(received[0].headers["x-settings-authority"], "https://review.test:9443")
            self.assertEqual(received[0].headers["x-settings-client"], "192.0.2.2")
            self.assertEqual(received[0].url.path, "/api/auth/session")

    def test_http_requires_explicit_opt_in_and_matching_origin(self):
        for invalid in ("http://review.internal", "https://review.internal/path", "https://user@review.internal"):
            with patch.dict("os.environ", FRONTEND_PUBLIC_ORIGIN=invalid), self.assertRaises(ValueError):
                create_frontend_app(self.dist)
        for mode, origin in (
            ("true", "http://review.internal"), ("false", "https://review.internal"),
            ("off", "http://review.internal"), ("false", ""),
            ("false", "http://review.internal/path"), ("false", "http://user@review.internal"),
            ("false", "http://review.internal?debug"), ("false", "http://review.internal:"),
        ):
            with self.subTest(origin=origin), patch.dict(
                "os.environ", FRONTEND_TLS_ENABLED=mode, FRONTEND_PUBLIC_ORIGIN=origin,
            ), self.assertRaises(ValueError):
                create_frontend_app(self.dist)

    def test_listener_tls_files_and_legacy_defaults(self):
        files = {"FRONTEND_TLS_CERT": "/tls/server.crt", "FRONTEND_TLS_KEY": "/tls/server.key"}
        http = {"FRONTEND_PUBLIC_ORIGIN": "http://review.internal", "FRONTEND_TLS_ENABLED": "false"}
        https = {"FRONTEND_PUBLIC_ORIGIN": "https://review.internal"}
        for values in ({}, http):
            with patch.dict("os.environ", values, clear=True):
                self.assertEqual(_tls_files(), (None, None))
        for values in (files, {**https, **files}, {**https, **files, "FRONTEND_TLS_ENABLED": "true"}):
            with patch.dict("os.environ", values, clear=True):
                self.assertEqual(_tls_files(), ("/tls/server.crt", "/tls/server.key"))
        for values in (https, {**http, **files}, {"FRONTEND_TLS_CERT": "only-cert"}, {"FRONTEND_TLS_KEY": "only-key"}):
            with patch.dict("os.environ", values, clear=True), self.assertRaises(RuntimeError):
                _tls_files()

    def test_static_build_only_and_cache_policy(self):
        with TestClient(create_frontend_app(self.dist, "http://backend:8005")) as client:
            index = client.get("/")
            self.assertEqual(index.status_code, 200)
            self.assertEqual(index.headers["cache-control"], "no-store")
            self.assertNotIn("/@vite/client", index.text)
            settings = client.get("/settings")
            self.assertEqual(settings.status_code, 200)
            self.assertEqual(settings.headers["cache-control"], "no-store")
            self.assertEqual(index.text, settings.text)
            asset = client.get("/assets/index-abc123.js")
            self.assertEqual(asset.status_code, 200)
            self.assertEqual(asset.headers["content-encoding"], "gzip")
            self.assertIn("immutable", asset.headers["cache-control"])
            self.assertEqual(asset.text, (self.dist / "assets" / "index-abc123.js").read_text())
            self.assertEqual(client.head("/assets/index-abc123.js").content, b"")
            for path in ("/src/main.js", "/@vite/client", "/.env", "/%2e%2e/.env", "/assets/missing.js"):
                self.assertEqual(client.get(path).status_code, 404, path)

    def test_release_check_rejects_missing_entry_asset(self):
        (self.dist / "assets" / "index-abc123.js").unlink()
        with self.assertRaisesRegex(RuntimeError, "Missing or invalid frontend asset"):
            check_frontend_build(self.dist)

    def test_settings_proxy_replaces_untrusted_forwarded_headers(self):
        async def backend(request):
            payload = {
                "client": request.headers.get("x-settings-client"),
                "authority": request.headers.get("x-settings-authority"),
                "forwarded_for": request.headers.get("x-forwarded-for"),
            }
            return httpx.Response(200, stream=ProxyBody(json.dumps(payload).encode()))

        app = create_frontend_app(self.dist, "http://backend:8005", httpx.MockTransport(backend))
        with TestClient(app, base_url="http://192.168.1.2", client=("203.0.113.4", 5000)) as client:
            result = client.get("/api/settings", headers={
                "x-settings-client": "127.0.0.1",
                "x-settings-authority": "https://example.com",
                "x-forwarded-for": "127.0.0.1",
                "x-forwarded-proto": "https",
            })
            self.assertEqual(result.json(), {
                "client": "203.0.113.4", "authority": "http://192.168.1.2", "forwarded_for": None,
            })

    def test_upload_query_headers_and_backend_status_are_preserved(self):
        observed = {}
        body = ProxyBody(b'{"task_id":1}')

        @with_admission
        async def backend(request):
            observed["method"] = request.method
            observed["url"] = str(request.url)
            observed["headers"] = request.headers
            observed["body"] = await request.aread()
            return httpx.Response(
                202, headers={"content-type": "application/json", "connection": "keep-alive"},
                stream=body,
            )

        app = create_frontend_app(self.dist, "http://backend:8005", httpx.MockTransport(backend))
        upload = b"--test\r\nContent-Disposition: form-data; name=\"file\"; filename=\"test.zip\"\r\n\r\nZIP\r\n--test--\r\n"
        with TestClient(app) as client:
            response = client.post(
                "/api/review/full?name=%E6%B5%8B%E8%AF%95&active=true",
                content=upload,
                headers={
                    "content-type": "multipart/form-data; boundary=test",
                    "X-Handover-Request": "1", "Origin": "http://frontend:9089",
                    "connection": "keep-alive, x-remove", "x-remove": "private",
                },
            )
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.json(), {"task_id": 1})
        self.assertEqual(observed["method"], "POST")
        self.assertEqual(observed["url"], "http://backend:8005/api/review/full?name=%E6%B5%8B%E8%AF%95&active=true")
        self.assertEqual(observed["body"], upload)
        self.assertEqual(observed["headers"]["host"], "backend:8005")
        self.assertEqual(observed["headers"]["x-handover-request"], "1")
        self.assertEqual(observed["headers"]["origin"], "http://frontend:9089")
        self.assertNotIn("x-remove", observed["headers"])
        self.assertNotIn("connection", response.headers)
        self.assertTrue(body.closed)

    def test_download_compression_and_duplicate_cookies_are_preserved(self):
        compressed = gzip.compress(b"download" * 500)
        body = ProxyBody(compressed)

        async def backend(request):
            return httpx.Response(200, stream=body, headers=[
                ("content-encoding", "gzip"), ("content-type", "application/octet-stream"),
                ("content-length", str(len(compressed))),
                ("content-disposition", 'attachment; filename="report.pdf"'),
                ("set-cookie", "first=1"), ("set-cookie", "second=2"),
            ])

        app = create_frontend_app(self.dist, "http://backend:8005", httpx.MockTransport(backend))
        with TestClient(app) as client:
            response = client.get("/api/review-runs/1/pdf")
        self.assertEqual(response.content, b"download" * 500)
        self.assertEqual(response.headers["content-encoding"], "gzip")
        self.assertEqual(response.headers["content-length"], str(len(compressed)))
        self.assertEqual(response.headers.get_list("set-cookie"), ["first=1", "second=2"])
        self.assertEqual(response.headers["content-disposition"], 'attachment; filename="report.pdf"')
        self.assertTrue(body.closed)

    def test_raw_zip_put_and_cancel_delete_are_forwarded(self):
        observed = []

        @with_admission
        async def backend(request):
            observed.append((request.method, request.url.path, await request.aread(), request.headers.get("content-type")))
            return httpx.Response(202 if request.method == "PUT" else 200, stream=ProxyBody(b'{"upload":{"id":"session"}}'), headers={"content-type": "application/json"})

        app = create_frontend_app(self.dist, "http://backend:8005", httpx.MockTransport(backend))
        with TestClient(app) as client:
            uploaded = client.put("/api/review-uploads/session/content", content=b"ZIP bytes", headers={"Content-Type": "application/zip"})
            cancelled = client.delete("/api/review-uploads/session")
        self.assertEqual(uploaded.status_code, 202)
        self.assertEqual(cancelled.status_code, 200)
        self.assertEqual(observed[0], ("PUT", "/api/review-uploads/session/content", b"ZIP bytes", "application/zip"))
        self.assertEqual(observed[1][:3], ("DELETE", "/api/review-uploads/session", b""))

    def test_backend_errors_are_not_replaced_with_html(self):
        async def backend(request):
            return httpx.Response(404, stream=ProxyBody(b'{"detail":"missing"}'), headers={"content-type": "application/json"})

        app = create_frontend_app(self.dist, "http://backend:8005", httpx.MockTransport(backend))
        with TestClient(app) as client:
            response = client.get("/api/missing")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json(), {"detail": "missing"})

    def test_unavailable_backend_returns_502(self):
        async def backend(request):
            raise httpx.ConnectError("offline", request=request)

        app = create_frontend_app(self.dist, "http://backend:8005", httpx.MockTransport(backend))
        with TestClient(app) as client:
            response = client.get("/api/systems")
        self.assertEqual(response.status_code, 502)
        self.assertIn("后端连接失败", response.json()["detail"])

    def test_disconnected_upload_is_handled_and_proxy_remains_available(self):
        completed_requests = []

        @with_admission
        async def backend(request):
            await request.aread()
            completed_requests.append(request.method)
            return httpx.Response(200, stream=ProxyBody(b'{"upload":{"status":"cancelled"}}'), headers={"content-type": "application/json"})

        app = create_frontend_app(self.dist, "http://backend:8005", httpx.MockTransport(backend))

        async def exercise_disconnect():
            messages = iter([
                {"type": "http.request", "body": b"partial ZIP", "more_body": True},
                {"type": "http.disconnect"},
            ])
            sent = []

            async def receive():
                return next(messages)

            async def send(message):
                sent.append(message)

            scope = {
                "type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"},
                "http_version": "1.1", "method": "PUT", "scheme": "http",
                "path": "/api/review-uploads/session/content",
                "raw_path": b"/api/review-uploads/session/content", "query_string": b"",
                "root_path": "", "headers": [(b"content-type", b"application/zip")],
                "client": ("127.0.0.1", 12345), "server": ("frontend", 9089),
            }
            async with app.router.lifespan_context(app):
                await app(scope, receive, send)
                self.assertEqual(sent[0]["status"], 499)
                self.assertIn(b"UPLOAD_CLIENT_DISCONNECTED", sent[1]["body"])
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://frontend") as client:
                    cancelled = await client.delete("/api/review-uploads/session")
                    self.assertEqual(cancelled.status_code, 200)
                    self.assertEqual(cancelled.json()["upload"]["status"], "cancelled")

        asyncio.run(exercise_disconnect())
        self.assertEqual(completed_requests, ["DELETE"])

    def test_preview_disconnect_closes_upstream_before_headers_over_tcp(self):
        self._check_preview_disconnect("preview.pdf")

    def test_markdown_disconnect_closes_upstream_before_headers_over_tcp(self):
        self._check_preview_disconnect("markdown")
        self._check_preview_disconnect("comparison")

    def test_material_disconnect_closes_upstream(self):
        for suffix in ("preview.pdf", "markdown", "comparison"):
            self._check_preview_disconnect(suffix, "materials")

    def _check_preview_disconnect(self, suffix, collection="evidence"):
        async def exercise():
            started, closed = asyncio.Event(), asyncio.Event()

            async def backend(reader, writer):
                try:
                    headers = await reader.readuntil(b"\r\n\r\n")
                    if f"/slow/{suffix} ".encode() in headers:
                        started.set()
                        await reader.read()
                        closed.set()
                    else:
                        writer.write(
                            b"HTTP/1.1 200 OK\r\nContent-Type: application/pdf\r\nContent-Length: 3\r\n"
                            b"X-Evidence-Matches: 1:20:30\r\nX-Evidence-Preview-Status: ready\r\n\r\nPDF"
                        )
                        await writer.drain()
                finally:
                    writer.close()
                    await writer.wait_closed()

            server = await asyncio.start_server(backend, "127.0.0.1", 0)
            async with server:
                port = server.sockets[0].getsockname()[1]
                app = create_frontend_app(self.dist, f"http://127.0.0.1:{port}")
                path = f"/api/review-runs/1/items/2/{collection}/slow/{suffix}"
                scope = {
                    "type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"},
                    "http_version": "1.1", "method": "GET", "scheme": "http",
                    "path": path, "raw_path": path.encode(), "query_string": b"", "root_path": "",
                    "headers": [], "client": ("127.0.0.1", 12345), "server": ("frontend", 9089),
                }
                incoming = asyncio.Queue()
                incoming.put_nowait({"type": "http.request", "body": b"", "more_body": False})
                sent = []

                async def send(message):
                    sent.append(message)

                async with app.router.lifespan_context(app):
                    pending = asyncio.create_task(app(scope, incoming.get, send))
                    try:
                        await asyncio.wait_for(started.wait(), 3)
                    finally:
                        incoming.put_nowait({"type": "http.disconnect"})
                        await asyncio.wait_for(pending, 3)
                    await asyncio.wait_for(closed.wait(), 3)
                    self.assertEqual(sent[0]["status"], 499)
                    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://frontend") as client:
                        response = await client.get(path.replace("/slow/", "/ready/"))
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.content, b"PDF")
                    self.assertEqual(response.headers["X-Evidence-Matches"], "1:20:30")
                    self.assertEqual(response.headers["X-Evidence-Preview-Status"], "ready")

        asyncio.run(exercise())

    def test_document_tools_probe_disconnect_closes_upstream_after_forwarding_body(self):
        async def exercise():
            started, closed = asyncio.Event(), asyncio.Event()
            payload = b'{"mode":"saved","probe":"document_service"}'
            path = "/api/settings/groups/document_tools/test"
            received = []

            async def backend(reader, writer):
                try:
                    raw = await reader.readuntil(b"\r\n\r\n")
                    head, *headers = raw.lower().split(b"\r\n")
                    length = next(int(header.partition(b":")[2]) for header in headers
                                  if header.startswith(b"content-length:"))
                    body = await reader.readexactly(length)
                    received.append((head, body))
                    if body == payload:
                        started.set()
                        await reader.read()
                        closed.set()
                    else:
                        writer.write(b'HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n'
                                     b'Content-Length: 15\r\n\r\n{"status":"ok"}')
                        await writer.drain()
                finally:
                    writer.close()
                    await writer.wait_closed()

            server = await asyncio.start_server(backend, "127.0.0.1", 0)
            async with server:
                port = server.sockets[0].getsockname()[1]
                app = create_frontend_app(self.dist, f"http://127.0.0.1:{port}")
                scope = {
                    "type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"},
                    "http_version": "1.1", "method": "POST", "scheme": "http",
                    "path": path, "raw_path": path.encode(), "query_string": b"", "root_path": "",
                    "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(payload)).encode())],
                    "client": ("127.0.0.1", 12345), "server": ("frontend", 9089),
                }
                incoming = asyncio.Queue()
                incoming.put_nowait({"type": "http.request", "body": payload[:12], "more_body": True})
                incoming.put_nowait({"type": "http.request", "body": payload[12:], "more_body": False})
                sent = []

                async def send(message):
                    sent.append(message)

                async with app.router.lifespan_context(app):
                    pending = asyncio.create_task(app(scope, incoming.get, send))
                    try:
                        await asyncio.wait_for(started.wait(), 3)
                    finally:
                        incoming.put_nowait({"type": "http.disconnect"})
                        await asyncio.wait_for(pending, 3)
                    await asyncio.wait_for(closed.wait(), 3)
                    self.assertEqual(sent[0]["status"], 499)
                    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://frontend") as client:
                        response = await client.post(path, json={"mode": "saved"})
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.json(), {"status": "ok"})
                    head = b"post " + path.encode() + b" http/1.1"
                    self.assertEqual(received, [(head, payload), (head, b'{"mode":"saved"}')])

        asyncio.run(exercise())

    def test_missing_build_and_invalid_target_fail_fast(self):
        with self.assertRaisesRegex(RuntimeError, "build is missing"):
            create_frontend_app(self.dist / "missing", "http://backend:8005")
        with self.assertRaisesRegex(ValueError, "HTTP or HTTPS"):
            create_frontend_app(self.dist, "file:///private")

    def test_busy_backend_rejects_before_proxy_reads_upload_body_over_tcp(self):
        async def exercise():
            async def backend(reader, writer):
                try:
                    await reader.readuntil(b"\r\n\r\n")
                    content = b'{"detail":{"code":"UPLOAD_BUSY","message":"busy"}}'
                    writer.write(b"HTTP/1.1 429 Too Many Requests\r\nContent-Type: application/json\r\nRetry-After: 5\r\nConnection: close\r\nContent-Length: " + str(len(content)).encode() + b"\r\n\r\n" + content)
                    await writer.drain()
                finally:
                    writer.close()
                    await writer.wait_closed()

            server = await asyncio.start_server(backend, "127.0.0.1", 0)
            port = server.sockets[0].getsockname()[1]
            app = create_frontend_app(self.dist, f"http://127.0.0.1:{port}")
            sent = []

            async def receive():
                raise AssertionError("busy upload must not read browser ZIP body")

            async def send(message):
                sent.append(message)

            scope = {"type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"}, "http_version": "1.1", "method": "PUT", "scheme": "http", "path": "/api/review-uploads/session/content", "raw_path": b"/api/review-uploads/session/content", "query_string": b"", "root_path": "", "headers": [(b"content-type", b"application/zip"), (b"content-length", b"40000000")], "client": ("127.0.0.1", 1), "server": ("frontend", 9089)}
            try:
                async with app.router.lifespan_context(app):
                    await asyncio.wait_for(app(scope, receive, send), 2)
                self.assertEqual(sent[0]["status"], 429)
                self.assertIn(b"UPLOAD_BUSY", sent[1]["body"])
            finally:
                server.close()
                await server.wait_closed()
        asyncio.run(exercise())

    def test_proxy_read_timeout_returns_clear_504(self):
        async def backend(request):
            raise httpx.ReadTimeout("stalled", request=request)
        with TestClient(create_frontend_app(self.dist, "http://backend", httpx.MockTransport(backend))) as client:
            response = client.get("/api/systems")
        self.assertEqual(response.status_code, 504)
        self.assertEqual(response.json()["code"], "PROXY_TIMEOUT")


if __name__ == "__main__":
    unittest.main()
