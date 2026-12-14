import asyncio
import json
import os
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from secrets import token_hex, token_urlsafe
from urllib.parse import urlsplit

import httpx
from sqlalchemy import delete, insert, select
from sqlalchemy.exc import IntegrityError

from db.auth_models import goc_sessions as sessions
from services.goc_users import IdentityConflict, provision


SESSION_TTL = 8 * 60 * 60
_TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_-]{43}")


class AuthError(ValueError):
    def __init__(self, status, code, message):
        super().__init__(message)
        self.status = status
        self.code = code


def login_required():
    return AuthError(401, "AUTH_REQUIRED", "请从 GOC 菜单重新进入。")


def unavailable():
    return AuthError(503, "AUTH_UNAVAILABLE", "登录服务暂不可用，请稍后从 GOC 重新进入。")


def _bad_response():
    return AuthError(502, "GOC_BAD_RESPONSE", "鉴权服务响应异常，请联系管理员。")


def unique_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate field")
    return result


def _identity(body):
    result = json.loads(body.decode("utf-8"), object_pairs_hook=unique_object)
    if not isinstance(result, dict) or set(result) != {"user_id", "username", "display_name"}:
        raise _bad_response()
    for key, value in result.items():
        if key == "user_id" and value is None:
            continue
        if not isinstance(value, str) or not value.strip() or not value.isprintable():
            raise _bad_response()
    return result


async def verify_snc_token(token, *, transport=None):
    base = os.getenv("GOC_AUTH_SERVICE_URL", "http://goc-auth:8000").rstrip("/")
    key = os.getenv("GOC_AUTH_CLIENT_KEY", "")
    try:
        parsed = urlsplit(base)
        if (parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.port == 0
                or parsed.username is not None or parsed.path or parsed.query or parsed.fragment
                or len(key) < 32 or not all(33 <= ord(c) <= 126 for c in key)):
            raise unavailable()
        async with asyncio.timeout(8), httpx.AsyncClient(
            timeout=8, follow_redirects=False, trust_env=False, transport=transport
        ) as client:
            async with client.stream("POST", base + "/v1/auth/verify", json={"snc_token": token},
                                     headers={"Authorization": "Bearer " + key, "Accept-Encoding": "identity"}) as res:
                if res.status_code in (401, 503):
                    raise unavailable()
                if res.status_code == 504:
                    raise AuthError(504, "GOC_TIMEOUT", "GOC 验证超时，请重新进入。")
                if res.status_code not in (200, 403, 502) or res.headers.get("content-encoding", "identity") != "identity":
                    raise _bad_response()
                body = bytearray()
                async for part in res.aiter_bytes():
                    if len(body) + len(part) > 256 * 1024:
                        raise _bad_response()
                    body.extend(part)
                if res.status_code != 200:
                    error = json.loads(body, object_pairs_hook=unique_object)
                    if res.status_code == 403 and error == {"detail": {"code": "GOC_TOKEN_INVALID"}}:
                        raise AuthError(401, "GOC_TOKEN_INVALID", "GOC 登录已失效，请从菜单重新进入。")
                    if res.status_code == 502 and error == {"detail": {"code": "GOC_UNAVAILABLE"}}:
                        raise AuthError(502, "GOC_UNAVAILABLE", "GOC 暂不可用，请稍后重新进入。")
                    raise _bad_response()
                return _identity(body)
    except AuthError:
        raise
    except (TimeoutError, httpx.TimeoutException):
        raise AuthError(504, "GOC_TIMEOUT", "登录服务响应超时，请重新进入。") from None
    except (OSError, httpx.HTTPError, httpx.InvalidURL):
        raise unavailable() from None
    except (ValueError, RecursionError):
        raise _bad_response() from None


@dataclass(frozen=True)
class Session:
    digest: str
    user_id: str | None
    username: str
    display_name: str
    upload_tag: str = ""


def read_session(session_factory, token):
    if not token or not _TOKEN_PATTERN.fullmatch(token):
        return None
    digest = sha256(token.encode("ascii")).hexdigest()
    with session_factory() as db:
        row = db.execute(select(sessions).where(
            sessions.c.digest == digest, sessions.c.expires_at > datetime.now(UTC),
        )).mappings().one_or_none()
        return Session(digest, row["user_id"], row["username"], row["display_name"], row["upload_tag"]) if row else None


def issue(session_factory, identity):
    identity = {**identity, "username": identity["username"].strip()}
    if not identity["username"]:
        raise _bad_response()
    token = token_urlsafe(32)
    tag = token_hex(16)
    digest = sha256(token.encode("ascii")).hexdigest()
    now = datetime.now(UTC)
    try:
        with session_factory.begin() as db:
            db.execute(delete(sessions).where(sessions.c.expires_at <= now))
            local_id = provision(db, **identity, now=now)
            db.execute(insert(sessions).values(
                digest=digest, expires_at=now + timedelta(seconds=SESSION_TTL),
                local_user_id=local_id, upload_tag=tag, **identity,
            ))
    except (IntegrityError, IdentityConflict) as exc:
        if isinstance(exc, IntegrityError):
            constraint = getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
            if constraint != "uq_goc_users_goc_user_id":
                raise
        raise AuthError(409, "GOC_IDENTITY_CONFLICT", "登录身份与已有账号不一致，请联系管理员核实。") from None
    return Session(digest, **identity, upload_tag=tag), token, SESSION_TTL


def logout(session_factory, session):
    if session is not None:
        with session_factory.begin() as db:
            db.execute(delete(sessions).where(sessions.c.digest == session.digest))
