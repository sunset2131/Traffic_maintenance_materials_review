import ipaddress
import json
import os
import re
from hashlib import sha256
from hmac import compare_digest
from threading import Lock
from time import monotonic
from urllib.parse import urlsplit

from fastapi import APIRouter, Request
from sqlalchemy.exc import SQLAlchemyError
from starlette._utils import get_route_path
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import MutableHeaders
from starlette.responses import JSONResponse

from services import authentication as auth
from services.runtime_settings.boundary import request_authority, request_client_address


router = APIRouter(prefix="/auth", tags=["登录认证"])
COOKIE = "goc_review_session"
COOKIE_PATH = "/smc_api"
_AUTH_PATHS = {("POST", "/api/auth/goc"), ("GET", "/api/auth/session"), ("POST", "/api/auth/logout")}
_SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
_LEDGER_TABLES = r"/api/asset-ledger/systems/[^/]+/domains/[^/]+/tables"
_LEDGER_RECORDS = _LEDGER_TABLES + r"/[^/]+/records"
_SERVICE_ROUTES = {
    "GET": re.compile(rf"/api/asset-ledger/(?:table-catalog|history|sync-status/[^/]+/[^/]+)|{_LEDGER_TABLES}|{_LEDGER_RECORDS}"),
    "POST": re.compile(rf"{_LEDGER_RECORDS}(?:/[^/]+/inactivate)?"),
    "PATCH": re.compile(rf"{_LEDGER_RECORDS}/[^/]+"),
}
_INTEGRATION_ROOT = "/api/integration/v1/"
_INTEGRATION_ROUTE = re.compile(
    r"/api/integration/v1/(?:systems|systems/\d+|systems/\d+/domains/(?:B|M|S|S-OS)/(?:review-summary|review-runs(?:/\d+(?:/items)?)?|assets/tables(?:/[a-z_]+/records)?))"
)
_INTEGRATION_DOC_PATHS = {"/docs", "/docs/oauth2-redirect", "/redoc", "/openapi.json"}
_attempt_lock = Lock()
_attempts = {}
_integration_attempts = {}


def _failure(error):
    headers = {"Cache-Control": "no-store"}
    if error.status == 429:
        headers["Retry-After"] = "60"
    return JSONResponse({"detail": {"code": error.code, "message": str(error)}}, status_code=error.status, headers=headers)


def _request_context(request):
    authority = request_authority(request)
    try:
        url = urlsplit(authority)
        host = url.hostname or ""
        url.port
    except ValueError:
        return False, ""
    if url.username or url.password or url.path or url.query or url.fragment or not host:
        return False, ""
    return url.scheme == "https", authority


def _allow_origin(request, authority):
    return request.headers.get("origin") == authority and bool(authority)


class AuthenticationMiddleware:
    def __init__(self, app, session_factory):
        self.app = app
        self.session_factory = session_factory

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path, method = get_route_path(scope), scope["method"]
        is_api = path == "/api" or path.startswith("/api/")
        if (not is_api and path not in _INTEGRATION_DOC_PATHS) or (path == "/api/health" and method == "GET"):
            return await self.app(scope, receive, send)
        request = Request(scope)
        try:
            self._check_transport(request, path)
            if path.startswith(_INTEGRATION_ROOT) and not request.headers.get("authorization"):
                raise auth.login_required()
            if request.headers.get("authorization"):
                self._check_service(request, path)
            else:
                token = request.cookies.get(COOKIE)
                session = await run_in_threadpool(auth.read_session, self.session_factory, token) if token else None
                if (method, path) not in _AUTH_PATHS and session is None:
                    raise auth.login_required()
                # A different tab can exchange the browser cookie after the UI's
                # session check. This optional precondition never grants access.
                if path in ("/api/review-uploads", "/api/upload-admissions") or path.startswith("/api/review-uploads/"):
                    expected = request.headers.getlist("x-expected-upload-session")
                    if expected and (not session.upload_tag or expected != [session.upload_tag]):
                        raise auth.AuthError(409, "UPLOAD_SESSION_CHANGED", "登录会话已变化，请重新选择材料。")
                request.state.auth_session = session
        except auth.AuthError as error:
            return await _failure(error)(scope, receive, send)
        except SQLAlchemyError:
            response = _failure(auth.unavailable())
            if method == "POST" and (method, path) in _AUTH_PATHS:
                response = _cookie_response(request, error=auth.unavailable())
            return await response(scope, receive, send)

        async def no_cache(message):
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)["Cache-Control"] = "no-store"
            await send(message)

        return await self.app(scope, receive, no_cache)

    def _check_transport(self, request, path):
        secure, authority = _request_context(request)
        service = bool(request.headers.get("authorization"))
        if not secure and service and not path.startswith(_INTEGRATION_ROOT):
            raise auth.AuthError(403, "AUTH_HTTPS_REQUIRED", "台账服务凭证须通过 HTTPS 使用。")
        needs_origin = request.method not in _SAFE_METHODS and (not service or "origin" in request.headers)
        if not authority or (needs_origin and not _allow_origin(request, authority)):
            raise auth.AuthError(403, "AUTH_ORIGIN_FORBIDDEN", "请从平台当前地址发起请求。")

    def _check_service(self, request, path):
        if path.startswith(_INTEGRATION_ROOT):
            self._check_integration_service(request, path)
            return
        scheme, _, token = request.headers["authorization"].partition(" ")
        configured = os.environ.get("AUTH_ASSET_LEDGER_TOKEN", "")
        if scheme.lower() != "bearer" or len(configured) < 32 or not compare_digest(token.encode(), configured.encode()):
            raise auth.login_required()
        pattern = _SERVICE_ROUTES.get(request.method)
        if pattern is None or not pattern.fullmatch(path):
            raise auth.AuthError(403, "AUTH_SERVICE_SCOPE", "台账凭证无权访问该接口。")

    def _check_integration_service(self, request, path):
        if request.method != "GET" or not _INTEGRATION_ROUTE.fullmatch(path):
            raise auth.AuthError(403, "AUTH_SERVICE_SCOPE", "只读集成凭证无权访问该接口。")
        scheme, _, token = request.headers["authorization"].partition(" ")
        configured_tokens = [value.strip() for value in os.environ.get("AUTH_REVIEW_READ_TOKENS", "").split(",") if value.strip()]
        systems = _system_id_scope(os.environ.get("AUTH_REVIEW_READ_SYSTEM_IDS", ""))
        domains = {value.strip().upper() for value in os.environ.get("AUTH_REVIEW_READ_DOMAINS", "").split(",") if value.strip()}
        networks = _networks(os.environ.get("AUTH_REVIEW_READ_CIDRS", ""))
        if (scheme.lower() != "bearer" or not configured_tokens or systems == set() or not domains or not networks
                or not domains.issubset({"B", "M", "S", "S-OS"})
                or any(len(value) < 32 for value in configured_tokens)):
            raise auth.login_required()
        matched = any(compare_digest(token.encode(), value.encode()) for value in configured_tokens)
        if not matched:
            raise auth.login_required()
        address = request_client_address(request)
        try:
            client_ip = ipaddress.ip_address(address)
            client_ip = getattr(client_ip, "ipv4_mapped", None) or client_ip
        except ValueError:
            raise auth.AuthError(403, "AUTH_SERVICE_NETWORK", "调用来源不在授权网段内。") from None
        if not any(client_ip in network for network in networks):
            raise auth.AuthError(403, "AUTH_SERVICE_NETWORK", "调用来源不在授权网段内。")
        _limit_integration_request(sha256(token.encode()).hexdigest(), address)
        request.state.integration_scope = {"system_ids": systems, "domains": domains}


def _positive_ids(value):
    try:
        identifiers = {int(part.strip()) for part in value.split(",") if part.strip()}
    except ValueError:
        return set()
    return {identifier for identifier in identifiers if identifier > 0} if identifiers else set()


def _system_id_scope(value):
    if value.strip() == "*":
        return None
    return _positive_ids(value)


def _networks(value):
    try:
        networks = [ipaddress.ip_network(part.strip(), strict=False) for part in value.split(",") if part.strip()]
    except ValueError:
        return []
    return networks


def _limit_integration_request(token_digest, address):
    now = monotonic()
    key = (token_digest, address)
    with _attempt_lock:
        for item, (started, _) in tuple(_integration_attempts.items()):
            if now - started >= 60:
                del _integration_attempts[item]
        started, count = _integration_attempts.get(key, (now, 0))
        if count >= 120 or (key not in _integration_attempts and len(_integration_attempts) >= 4096):
            raise auth.AuthError(429, "AUTH_RATE_LIMITED", "请求过于频繁，请稍后重试。")
        _integration_attempts[key] = (started, count + 1)


def _state(session=None):
    if session is None:
        return {"state": "anonymous"}
    return {"state": "authenticated", "username": session.username,
            "display_name": session.display_name, "user_id": session.user_id}


def _session_response(session):
    headers = {"Cache-Control": "no-store"}
    if session and session.upload_tag:
        headers["X-Upload-Session-Tag"] = session.upload_tag
    return JSONResponse(_state(session), headers=headers)


def _cookie_response(request, issued=None, error=None):
    response = _failure(error) if error else _session_response(issued[0] if issued else None)
    secure, _ = _request_context(request)
    options = dict(path=COOKIE_PATH, httponly=True, secure=secure, samesite="lax")
    if issued:
        response.set_cookie(COOKIE, issued[1], max_age=issued[2], **options)
    else:
        response.delete_cookie(COOKIE, **options)
    return response


async def _token(request):
    if request.headers.get("content-type", "").partition(";")[0].strip().lower() != "application/json":
        raise auth.AuthError(415, "AUTH_INVALID_INPUT", "请求须使用 JSON。")
    content = bytearray()
    async for piece in request.stream():
        if len(content) + len(piece) > 16384:
            raise auth.AuthError(413, "AUTH_INVALID_INPUT", "请求内容过长。")
        content.extend(piece)
    try:
        values = json.loads(content.decode("utf-8"), object_pairs_hook=auth.unique_object)
        if not isinstance(values, dict) or set(values) != {"snc_token"}:
            raise ValueError
        token = values["snc_token"]
        if (not isinstance(token, str) or not 1 <= len(token.encode()) <= 8192
                or not token.isprintable() or any(c.isspace() for c in token)):
            raise ValueError
        return token
    except (ValueError, RecursionError):
        raise auth.AuthError(400, "AUTH_INVALID_INPUT", "登录参数无效，请从 GOC 菜单重新进入。") from None


def _limit_attempt(address):
    now = monotonic()
    with _attempt_lock:
        for key, (started, _) in tuple(_attempts.items()):
            if now - started >= 60:
                del _attempts[key]
        started, count = _attempts.get(address, (now, 0))
        if count >= 120 or (address not in _attempts and len(_attempts) >= 1024):
            raise auth.AuthError(429, "AUTH_RATE_LIMITED", "请求过于频繁，请 1 分钟后再试。")
        _attempts[address] = (started, count + 1)


@router.post("/goc")
async def goc_login(request: Request):
    factory = request.app.state.auth_session_factory
    try:
        # Commit revocation separately: a failed exchange must not restore the old user.
        await run_in_threadpool(auth.logout, factory, request.state.auth_session)
        _limit_attempt(request_client_address(request))
        identity = await auth.verify_snc_token(await _token(request))
        issued = await run_in_threadpool(auth.issue, factory, identity)
        return _cookie_response(request, issued)
    except auth.AuthError as error:
        return _cookie_response(request, error=error)
    except SQLAlchemyError:
        return _cookie_response(request, error=auth.unavailable())


@router.get("/session")
def session_status(request: Request):
    return _session_response(request.state.auth_session)


@router.post("/logout")
def logout(request: Request):
    try:
        auth.logout(request.app.state.auth_session_factory, request.state.auth_session)
    except SQLAlchemyError:
        return _cookie_response(request, error=auth.unavailable())
    return _cookie_response(request)
