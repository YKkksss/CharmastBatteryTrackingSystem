from asyncio import to_thread
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from hmac import compare_digest, digest
from secrets import token_urlsafe

from fastapi import APIRouter, Request, Response
from psycopg.rows import dict_row
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.errors import ApiError
from app.modules.auth.login_events import LoginAttempt
from app.modules.auth.permissions import STAFF_ROLES
from app.modules.auth.repository import StaffAccount, find_account, reserve_credential_attempt
from app.modules.auth.login_questions import Answer, consume_question
from app.modules.auth.platform_policy import load_policy
from app.modules.auth.routes import auth_connection, complete_login, login_context
from app.modules.auth.security import cookie_digest
from app.modules.auth.ses import EXPIRE_MINUTES, EmailAction, EmailDeliveryError, generate_code, mailbox, send_code
from app.responses import success
from app.modules.auth.ses import mail_settings


router = APIRouter(prefix="/api/v1/auth/email-login", tags=["邮箱登录"])


class StartLogin(Answer):
    email: str = Field(max_length=254)

    normalize = field_validator("email")(mailbox)


class ConfirmLogin(BaseModel):
    model_config = ConfigDict(extra="forbid")
    challenge: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$", repr=False)
    code: str = Field(pattern=r"^[0-9]{6}$", repr=False)


class VerifyLogin(ConfirmLogin):
    email: str = Field(max_length=254)
    normalize = field_validator("email")(mailbox)


def email_digest(email: str) -> bytes:
    return sha256(email.encode()).digest()


def code_digest(token: str, code: str) -> bytes:
    return digest(token.encode(), code.encode(), "sha256")


@router.post("/request")
async def request_code(request: Request, body: StartLogin) -> Response:
    _, browser, _ = await login_context(request)
    source = request.client.host if request.client else "unknown"
    address = email_digest(body.email)
    token = token_urlsafe(32)
    response = success(request, {"challenge": token, "resend_after": 60,
                                 "expires_at": datetime.now(timezone.utc) + timedelta(minutes=EXPIRE_MINUTES)})
    async with auth_connection(request) as connection:
        await consume_question(connection, browser, "email", body)
        await reserve_credential_attempt(
            connection, datetime.now(timezone.utc), f"ip:{cookie_digest(source).hex()}", f"email:{address.hex()}",
            account_limit=(await load_policy(connection)).attempts,
        )
        cooldown = await connection.execute("""
            INSERT INTO public.login_email_cooldowns AS c (address, requested_at) VALUES (%s, now())
            ON CONFLICT (address) DO UPDATE SET requested_at = now()
            WHERE c.requested_at <= now() - interval '60 seconds' RETURNING requested_at
        """, (address,))
        if not await cooldown.fetchone():
            raise ApiError(429, "RATE_LIMITED", "请在上次请求 60 秒后再发送验证码。")
        await connection.execute("DELETE FROM public.login_email_cooldowns WHERE requested_at < now() - interval '1 hour'")
        account = await find_account(connection, body.email)
        if not account or account.status != "active" or account.role not in STAFF_ROLES:
            return response
        code = generate_code()
        result = await connection.execute("""
            INSERT INTO public.email_login_challenges AS current
                (user_id, auth_version, email_digest, browser_digest, challenge_digest, code_digest, expires_at)
            VALUES (%s, %s, %s, %s, %s, %s, now() + make_interval(mins => %s))
            ON CONFLICT (user_id) DO UPDATE SET
                auth_version = excluded.auth_version, email_digest = excluded.email_digest,
                browser_digest = excluded.browser_digest, challenge_digest = excluded.challenge_digest,
                code_digest = excluded.code_digest, requested_at = now(), failures = 0,
                expires_at = excluded.expires_at, delivered = false
            WHERE current.requested_at <= now() - interval '60 seconds'
            RETURNING expires_at
        """, (account.id, account.auth_version, address, cookie_digest(browser), cookie_digest(token),
              code_digest(token, code), EXPIRE_MINUTES))
        row = await result.fetchone()
        if not row:
            raise ApiError(429, "RATE_LIMITED", "验证码发送过于频繁，请在上次请求 60 秒后重试。")

        settings = await mail_settings(connection, request.app.state.settings)
    try:
        await to_thread(send_code, settings, body.email, EmailAction.LOGIN, code)
    except EmailDeliveryError:
        raise ApiError(503, "EMAIL_UNAVAILABLE", "验证码发送失败，请稍后再试。") from None

    async with auth_connection(request) as connection:
        sent = await connection.execute("""
            UPDATE public.email_login_challenges SET delivered = true WHERE challenge_digest = %s
        """, (cookie_digest(token),))
        if not sent.rowcount:
            raise ApiError(409, "EMAIL_SUPERSEDED", "验证码已更新，请使用最新邮件。")
    return response


@router.post("/verify")
async def verify_code(request: Request, body: VerifyLogin) -> Response:
    secure, browser, previous = await login_context(request)
    request.state.login_attempt = LoginAttempt(body.email, "email_code")
    async with auth_connection(request) as connection, connection.transaction():
        async with connection.cursor(row_factory=dict_row) as cursor:
            await cursor.execute("""
                SELECT c.code_digest, c.email_digest, u.email, u.id, u.username, u.display_name,
                       u.role, u.status, u.password_hash, u.auth_version
                FROM public.email_login_challenges c JOIN public.app_users u ON u.id = c.user_id
                WHERE c.challenge_digest = %s AND c.browser_digest = %s AND c.delivered
                  AND c.expires_at > clock_timestamp() AND c.failures < 5
                  AND u.auth_version = c.auth_version AND u.status = 'active'
                  AND u.role IN ('super_admin','admin','editor') AND u.email IS NOT NULL
                FOR UPDATE OF c, u
            """, (cookie_digest(body.challenge), cookie_digest(browser)))
            row = await cursor.fetchone()
        if row and email_digest(row.pop("email").strip().lower()) == row.pop("email_digest") == email_digest(body.email):
            valid = compare_digest(row.pop("code_digest"), code_digest(body.challenge, body.code))
            account = StaffAccount(**row)
            if valid:
                await connection.execute(
                    "UPDATE public.email_login_challenges SET delivered = false WHERE user_id = %s", (account.id,),
                )
                return await complete_login(request, connection, account, secure, previous)
            await connection.execute(
                "UPDATE public.email_login_challenges SET failures = failures + 1 WHERE user_id = %s", (account.id,),
            )
            request.state.audit_login_account = account
    raise ApiError(401, "INVALID_CREDENTIALS", "验证码无效或已过期，请重新验证。")
