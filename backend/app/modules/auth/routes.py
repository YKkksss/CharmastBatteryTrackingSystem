from asyncio import Semaphore, to_thread
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from ipaddress import ip_address
from logging import getLogger
from secrets import token_urlsafe
from time import time
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import APIRouter, Request, Response
from psycopg import Error as DatabaseError, OperationalError
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.config import ConfigurationError, read_origins
from app.errors import ApiError, api_error_handler
from app.modules.auth.login_events import LoginAttempt
from app.modules.auth.permissions import STAFF_ROLES
from app.modules.auth.repository import (
    StaffSession,
    create_session,
    find_account,
    find_session,
    reserve_credential_attempt,
    revoke_session,
)
from app.modules.auth.security import COOKIE_TOKEN, cookie_digest, csrf_token, normalize_username, verify_csrf, verify_password
from app.modules.auth.platform_policy import load_policy
from app.modules.auth.login_questions import Answer, QuestionRequest, consume_question, decrypt_password, issue_question
from app.modules.auth.ses import mailbox
from app.responses import success


router = APIRouter(prefix="/api/v1/auth", tags=["员工认证"])
password_router = APIRouter(prefix="/api/v1/auth", tags=["员工认证"])
SESSION_COOKIE = "pbdmps_session"
PREAUTH_COOKIE = "pbdmps_preauth"
COOKIE_PATH = "/api/v1"
DEFAULT_LOCAL_AUTH_PORT = 3000
SESSION_SECONDS = 7 * 24 * 60 * 60
PREAUTH_SECONDS = 15 * 60
CSRF_SECONDS = 10 * 60


class UsernameBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=3, max_length=64)

    normalize_username_field = field_validator("username")(normalize_username)


class LoginBody(Answer):
    username: str = Field(min_length=3, max_length=254)
    encrypted_password: str = Field(min_length=124, max_length=5600, repr=False)

    @field_validator("username", mode="before")
    @classmethod
    def validate_username(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        return mailbox(value) if "@" in value else normalize_username(value)


def validate_password_text(value: str) -> str:
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError("密码必须为有效的文本。") from None
    return value


def password_slots(request: Request) -> Semaphore:
    slots = getattr(request.app.state, "auth_password_slots", None)
    if slots is None:
        request.app.state.auth_password_slots = slots = Semaphore(2)
    return slots


@asynccontextmanager
async def auth_connection(request: Request):
    try:
        async with request.app.state.database.pool.connection() as connection:
            yield connection
    except OperationalError:
        raise ApiError(503, "SERVICE_UNAVAILABLE", "员工认证服务暂时不可用，请稍后重试。") from None


def is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ip_address(host).is_loopback
    except ValueError:
        return False


def auth_context(request: Request, *, require_header: bool = False) -> tuple[str, bool]:
    settings = request.app.state.settings
    try:
        effective_origin, = read_origins(f"{request.url.scheme}://{request.url.netloc}", "Origin")
        host = request.url.hostname or ""
    except (ConfigurationError, ValueError):
        raise ApiError(403, "CSRF_INVALID", "请求来源无法验证。") from None

    secure = effective_origin.startswith("https://")
    if not secure and not (
        settings.allow_insecure_local_auth
        and is_loopback(host)
        and request.client is not None
        and is_loopback(request.client.host)
    ):
        raise ApiError(403, "HTTPS_REQUIRED", "员工认证必须通过 HTTPS。")

    allowed = settings.auth_origins or (effective_origin,)
    origins = request.headers.getlist("origin")
    if not origins and not require_header:
        if effective_origin in allowed:
            origins = [effective_origin]
        elif len(allowed) == 1:
            origins = list(allowed)
    if len(origins) != 1 or origins[0] not in allowed:
        raise ApiError(403, "CSRF_INVALID", "请求来源无法验证。")
    origin = origins[0]
    if secure != origin.startswith("https://") or (not secure and not is_loopback(urlsplit(origin).hostname or "")):
        raise ApiError(403, "CSRF_INVALID", "请求来源无法验证。")
    return origin, secure


def cookie_value(request: Request, key: str) -> str | None:
    value = request.cookies.get(key, "")
    return value if COOKIE_TOKEN.fullmatch(value) else None


def auth_cookie_names(request: Request, secure: bool) -> tuple[str, str]:
    port = request.app.state.settings.port
    if secure or port == DEFAULT_LOCAL_AUTH_PORT:
        return SESSION_COOKIE, PREAUTH_COOKIE
    return f"{SESSION_COOKIE}_{port}", f"{PREAUTH_COOKIE}_{port}"


def set_cookie(response: Response, key: str, value: str, max_age: int, secure: bool) -> None:
    response.set_cookie(
        key=key, value=value, max_age=max_age, path=COOKIE_PATH, secure=secure, httponly=True, samesite="lax",
    )


def clear_cookie(response: Response, key: str, secure: bool) -> None:
    response.delete_cookie(key=key, path=COOKIE_PATH, secure=secure, httponly=True, samesite="lax")


def require_csrf(request: Request, cookie: str | None, purpose: str, origin: str) -> None:
    tokens = request.headers.getlist("x-csrf-token")
    if cookie is None or len(tokens) != 1 or not verify_csrf(tokens[0], cookie, purpose, origin, int(time()), CSRF_SECONDS):
        raise ApiError(403, "CSRF_INVALID", "请求校验已失效，请刷新后再试。")


async def load_session(request: Request, cookie: str | None, touch: bool = False) -> StaffSession | None:
    if cookie is None:
        return None
    async with auth_connection(request) as connection:
        return await find_session(connection, cookie_digest(cookie), touch)


async def require_staff(request: Request) -> StaffSession:
    write = request.method not in {"GET", "HEAD", "OPTIONS"}
    origin, secure = auth_context(request, require_header=write)
    session_name, _ = auth_cookie_names(request, secure)
    cookie = cookie_value(request, session_name)
    session = await load_session(request, cookie, touch=True)
    if session is None:
        code = "SESSION_EXPIRED" if cookie else "SESSION_REQUIRED"
        raise ApiError(401, code, "请先登录员工后台。")
    if write:
        require_csrf(request, cookie, "session", origin)
    request.state.audit_session = session
    return session


async def staff_api_error_handler(request: Request, exc: ApiError) -> Response:
    attempt = getattr(request.state, "login_attempt", None)
    if attempt is not None and exc.code in {"INVALID_CREDENTIALS", "INVALID_PASSWORD_ENVELOPE"}:
        try:
            async with auth_connection(request) as connection:
                await attempt.record(connection, request, "failure")
        except (ApiError, DatabaseError):
            getLogger(__name__).warning("写入登录日志失败，关联编号 %s", request.state.request_id)
    session = getattr(request.state, "audit_session", None)
    account = getattr(request.state, "audit_login_account", None)
    access_denied = exc.code in {"ACCESS_DENIED", "PAGE_ACCESS_DENIED"}
    if (access_denied and session is not None) or (exc.code == "INVALID_CREDENTIALS" and account is not None):
        route = getattr(request.scope.get("route"), "path", None)
        details = exc.details or {}
        if access_denied:
            actor_id, actor_name, action = session.user_id, session.display_name, "permission_denied"
            outcome = "blocked"
        else:
            actor_id, actor_name, action = account.id, account.display_name, "login_failed"
            outcome = "failure"
        try:
            async with auth_connection(request) as connection:
                await connection.execute("""
                    INSERT INTO public.audit_events
                        (actor_id, actor_kind, actor_snapshot, object_kind, object_id, action, outcome, changes, correlation_id)
                    VALUES (%s, 'employee', %s, 'staff_request', %s, %s, %s, %s, %s)
                """, (actor_id, actor_name, request.state.request_id, action, outcome, Jsonb({
                    "method": request.method, "route": route, "missing_permissions": details.get("missing_permissions", []),
                    "missing_pages": details.get("missing_pages", []),
                }), UUID(request.state.request_id)))
        except (ApiError, DatabaseError):
            getLogger(__name__).warning("写入安全审计失败，关联编号 %s", request.state.request_id)
    return await api_error_handler(request, exc)


@router.get("/csrf")
async def get_csrf(request: Request) -> Response:
    origin, secure = auth_context(request)
    session_name, preauth_name = auth_cookie_names(request, secure)
    session_cookie = cookie_value(request, session_name)
    session = await load_session(request, session_cookie)
    expires_at = int(time()) + CSRF_SECONDS
    preauth = None
    if session is not None:
        expires_at = min(expires_at, int(session.expires_at.timestamp()))
        token = csrf_token(session_cookie, "session", origin, expires_at)
    else:
        preauth = cookie_value(request, preauth_name) or token_urlsafe(32)
        token = csrf_token(preauth, "preauth", origin, expires_at)
    response = success(request, {"csrf_token": token, "expires_at": datetime.fromtimestamp(expires_at, timezone.utc)})
    if preauth is not None:
        set_cookie(response, preauth_name, preauth, PREAUTH_SECONDS, secure)
    return response


async def login_context(request: Request) -> tuple[bool, str, bytes | None]:
    origin, secure = auth_context(request, require_header=True)
    session_name, preauth_name = auth_cookie_names(request, secure)
    session_cookie = cookie_value(request, session_name)
    session = await load_session(request, session_cookie)
    browser = session_cookie if session else cookie_value(request, preauth_name)
    require_csrf(request, browser, "session" if session else "preauth", origin)
    return secure, browser, cookie_digest(browser) if session else None


@router.post("/question")
async def question(request: Request, body: QuestionRequest) -> Response:
    _, browser, _ = await login_context(request)
    source = request.client.host if request.client else "unknown"
    async with auth_connection(request) as connection:
        data = await issue_question(connection, browser, body.purpose, source)
    return success(request, data)


@password_router.post("/login")
async def login(request: Request, body: LoginBody) -> Response:
    secure, browser, previous = await login_context(request)

    source = request.client.host if request.client else "unknown"
    async with auth_connection(request) as connection:
        private = await consume_question(connection, browser, "password", body)
        account = await find_account(connection, body.username)
        identity = account.username if account else body.username
        await reserve_credential_attempt(
            connection, datetime.now(timezone.utc),
            f"ip:{cookie_digest(source).hex()}", f"account:{cookie_digest(identity).hex()}",
            account_limit=(await load_policy(connection)).attempts,
        )

    request.state.login_attempt = LoginAttempt(body.username, "password")
    usable = account is not None and account.role in STAFF_ROLES and account.status == "active"
    async with password_slots(request):
        password = decrypt_password(private, body.question, body.encrypted_password)
        verified = await to_thread(verify_password, password, account.password_hash if usable else None)
    if not usable or not verified:
        request.state.audit_login_account = account
        raise ApiError(401, "INVALID_CREDENTIALS", "用户名或密码不正确。")

    async with auth_connection(request) as connection, connection.transaction():
        return await complete_login(request, connection, account, secure, previous)


async def complete_login(request: Request, connection, account, secure: bool, previous: bytes | None) -> Response:
    session_name, preauth_name = auth_cookie_names(request, secure)
    token = token_urlsafe(32)
    rules = await load_policy(connection)
    duration = rules.session_days * 86400
    created = await create_session(
        connection, account, cookie_digest(token), duration, previous, UUID(request.state.request_id), rules.concurrent,
    )
    if created is None:
        raise ApiError(401, "INVALID_CREDENTIALS", "用户名或密码不正确。")
    if attempt := getattr(request.state, "login_attempt", None):
        await attempt.record(connection, request, "success")
    current, expires_at = created
    response = success(request, {"step": "authenticated", "user": current.summary(), "expires_at": expires_at})
    set_cookie(response, session_name, token, duration, secure)
    clear_cookie(response, preauth_name, secure)
    return response


@router.get("/session")
async def get_current_session(request: Request) -> Response:
    session = await require_staff(request)
    data = session.view()
    async with auth_connection(request) as connection:
        result = await connection.execute("SELECT avatar FROM public.app_users WHERE id = %s", (session.user_id,))
        row = await result.fetchone()
        if row and row[0]:
            data["user"]["avatar"] = row[0]
    return success(request, data)


@router.post("/logout", status_code=204)
async def logout(request: Request) -> Response:
    origin, secure = auth_context(request, require_header=True)
    session_name, preauth_name = auth_cookie_names(request, secure)
    cookie = cookie_value(request, session_name)
    session = await load_session(request, cookie)
    if session is not None:
        require_csrf(request, cookie, "session", origin)
        async with auth_connection(request) as connection:
            await revoke_session(connection, session, UUID(request.state.request_id))
    response = Response(status_code=204, headers={"Cache-Control": "no-store"})
    clear_cookie(response, session_name, secure)
    clear_cookie(response, preauth_name, secure)
    return response
