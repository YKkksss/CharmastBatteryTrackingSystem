import logging
from asyncio import to_thread
from datetime import datetime, timezone
from hmac import compare_digest
from secrets import token_urlsafe
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Request
from pydantic import Field

from app.errors import ApiError
from app.modules.auth.email_login import StartLogin, VerifyLogin, code_digest, email_digest
from app.modules.auth.login_questions import consume_question, decrypt_password, password_key_pair
from app.modules.auth.platform_policy import load_policy
from app.modules.auth.member_routes import Staff
from app.modules.auth.registration import Recipient, validate_registration_password
from app.modules.auth.repository import AUDIT_SQL, reserve_credential_attempt, revoke_member_sessions
from app.modules.auth.routes import auth_connection, auth_context, auth_cookie_names, clear_cookie, login_context, password_slots
from app.modules.auth.security import cookie_digest, hash_password
from app.modules.auth.ses import EXPIRE_MINUTES, EmailAction, EmailDeliveryError, generate_code, mail_settings, send_code
from app.responses import success


router = APIRouter(prefix="/api/v1", tags=["找回密码"])


class ResetPassword(VerifyLogin):
    encrypted_password: str = Field(min_length=124, max_length=5600, repr=False)


async def deliver(request, settings, recipient, code, challenge):
    try:
        await to_thread(send_code, settings, recipient, EmailAction.RESET_PASSWORD, code)
    except EmailDeliveryError:
        logging.getLogger(__name__).warning("密码找回邮件发送失败 request_id=%s", request.state.request_id)
        return False
    async with auth_connection(request) as conn:
        await conn.execute("""
            UPDATE password_reset_challenges SET delivered=true
            WHERE challenge_digest=%s AND private_key IS NOT NULL AND expires_at>clock_timestamp()
        """, (challenge,))
    return True


@router.post("/auth/password-reset/request")
async def request_reset(request: Request, body: StartLogin, tasks: BackgroundTasks):
    _, browser, _ = await login_context(request)
    async with auth_connection(request) as conn:
        await consume_question(conn, browser, "reset", body)
    return await issue_reset(request, body, browser, tasks)


@router.post("/me/password-reset/request")
async def request_personal_reset(request: Request, body: Recipient, session: Staff):
    return await issue_reset(request, body, f"profile:{session.id}", None, session)


async def issue_reset(request, body, browser, tasks, session=None):
    address = email_digest(body.email)
    source = request.client.host if request.client else "unknown"
    async with auth_connection(request) as conn:
        if session:
            owner = await conn.execute("""
                SELECT 1 FROM app_users WHERE id=%s AND auth_version=%s
                  AND status='active' AND lower(btrim(email))=%s
            """, (session.user_id, session.auth_version, body.email))
            if not await owner.fetchone():
                raise ApiError(400, "EMAIL_MISMATCH", "请输入当前账号已绑定的邮箱。")
        await reserve_credential_attempt(conn, datetime.now(timezone.utc),
            "reset:ip:" + cookie_digest(source).hex(), "reset:email:" + address.hex())
        async with conn.transaction():
            await conn.execute("SELECT pg_advisory_xact_lock(%s)", (int.from_bytes(address[:8], signed=True),))
            await conn.execute("DELETE FROM password_reset_challenges WHERE requested_at < now()-interval '1 hour'")
            recent = await conn.execute("""
                SELECT count(*), max(requested_at)>clock_timestamp()-interval '60 seconds'
                FROM password_reset_challenges WHERE email_digest=%s
            """, (address,))
            count, cooling = await recent.fetchone()
            if count >= 5 or cooling:
                raise ApiError(429, "RATE_LIMITED", "同一邮箱每 60 秒可发一次，每小时最多 5 次。")
            token, code = token_urlsafe(32), generate_code()
            private, public = password_key_pair()
            challenge = cookie_digest(token)
            result = await conn.execute("""
                INSERT INTO password_reset_challenges
                    (challenge_digest, email_digest, browser_digest, user_id, auth_version,
                     code_digest, private_key, expires_at)
                SELECT %s, %s, %s, u.id, u.auth_version, %s, %s, clock_timestamp()+make_interval(mins => %s)
                FROM (VALUES (%s::text)) AS target(email)
                LEFT JOIN app_users u ON lower(btrim(u.email))=target.email
                    AND u.status='active' AND u.role IN ('super_admin','admin','editor')
                RETURNING user_id, expires_at
            """, (challenge, address, cookie_digest(browser), code_digest(token, code), private, EXPIRE_MINUTES, body.email))
            user_id, expires = await result.fetchone()
            if session and user_id != session.user_id:
                raise ApiError(409, "EMAIL_CHANGED", "绑定邮箱已变更，请刷新后重试。")
            settings = await mail_settings(conn, request.app.state.settings)
    if session:
        if not await deliver(request, settings, body.email, code, challenge):
            raise ApiError(503, "EMAIL_UNAVAILABLE", "验证码发送失败，请稍后再试。")
    elif user_id:
        tasks.add_task(deliver, request, settings, body.email, code, challenge)
    return success(request, {"challenge": token, "public_key": public, "expires_at": expires, "resend_after": 60})


@router.post("/auth/password-reset")
async def reset_password(request: Request, body: ResetPassword):
    _, browser, _ = await login_context(request)
    return await complete_reset(request, body, browser)


@router.post("/me/password-reset")
async def reset_personal_password(request: Request, body: ResetPassword, session: Staff):
    _, secure = auth_context(request, require_header=True)
    response = await complete_reset(request, body, f"profile:{session.id}", session)
    for name in auth_cookie_names(request, secure):
        clear_cookie(response, name, secure)
    return response


async def complete_reset(request, body, browser, session=None):
    challenge = cookie_digest(body.challenge)
    async with auth_connection(request) as conn, conn.transaction():
        rules = await load_policy(conn, lock=True)
        result = await conn.execute("""
            SELECT c.code_digest, c.private_key, c.user_id, c.auth_version
            FROM password_reset_challenges c JOIN app_users u ON u.id=c.user_id
            WHERE c.challenge_digest=%s AND c.browser_digest=%s AND c.email_digest=%s
                AND c.delivered AND c.failures<5 AND c.private_key IS NOT NULL AND c.expires_at>clock_timestamp()
                AND u.status='active' AND u.role IN ('super_admin','admin','editor') AND u.auth_version=c.auth_version
                AND lower(btrim(u.email))=%s
            FOR UPDATE OF u, c
        """, (challenge, cookie_digest(browser), email_digest(body.email), body.email))
        row = await result.fetchone()
        if row and session and (row[2] != session.user_id or row[3] != session.auth_version):
            raise ApiError(401, "SESSION_EXPIRED", "登录会话已失效，请重新登录。")
        if row and compare_digest(row[0], code_digest(body.challenge, body.code)):
            password = decrypt_password(row[1], body.challenge, body.encrypted_password)
            validate_registration_password(password, rules.password_length)
            async with password_slots(request):
                hashed = await to_thread(hash_password, password)
            updated = await conn.execute("""
                UPDATE app_users SET password_hash=%s, auth_version=auth_version+1, updated_at=clock_timestamp()
                WHERE id=%s AND auth_version=%s RETURNING display_name
            """, (hashed, row[2], row[3]))
            name, = await updated.fetchone()
            await revoke_member_sessions(conn, row[2])
            await conn.execute("UPDATE password_reset_challenges SET private_key=NULL WHERE user_id=%s", (row[2],))
            await conn.execute("DELETE FROM email_login_challenges WHERE user_id=%s", (row[2],))
            await conn.execute("DELETE FROM email_binding_challenges WHERE user_id=%s", (row[2],))
            await conn.execute(AUDIT_SQL, (row[2], "employee", name, "app_user", str(row[2]),
                "password_change", "success", UUID(request.state.request_id)))
            return success(request, {"reset": True})
        if row:
            await conn.execute("""
                UPDATE password_reset_challenges SET failures=failures+1 WHERE challenge_digest=%s
            """, (challenge,))
    raise ApiError(400, "INVALID_CODE", "验证码错误或已失效，请检查邮箱或重新获取。")
