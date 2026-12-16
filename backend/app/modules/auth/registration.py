from asyncio import to_thread
from datetime import datetime, timezone
from hmac import compare_digest
from secrets import token_urlsafe
from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.errors import ApiError
from app.modules.auth.email_login import ConfirmLogin, code_digest
from app.modules.auth.login_questions import Answer, consume_question, decrypt_password, password_key_pair
from app.modules.auth.invitations import check_access, router as invitation_router
from app.modules.auth.platform_policy import load_policy
from app.modules.auth.repository import AUDIT_SQL, StaffAccount, reserve_credential_attempt
from app.modules.auth.routes import UsernameBody, auth_connection, complete_login, login_context, password_slots
from app.modules.auth.security import cookie_digest, hash_password
from app.modules.auth.ses import EXPIRE_MINUTES, EmailAction, EmailDeliveryError, generate_code, mailbox, send_code
from app.responses import success
from app.modules.auth.ses import mail_settings


router = APIRouter(prefix="/api/v1", tags=["员工注册"])
router.include_router(invitation_router)


class Recipient(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(max_length=254)
    normalize = field_validator("email")(mailbox)


class Start(Recipient, Answer):
    invitation: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{43}$", repr=False)


class Register(UsernameBody, ConfirmLogin, Recipient):
    encrypted_password: str = Field(min_length=124, max_length=5600, repr=False)


def validate_registration_password(password: str, minimum: int) -> None:
    if not (
        minimum <= len(password) <= 30
        and any("A" <= char <= "Z" for char in password)
        and any("a" <= char <= "z" for char in password)
        and any("0" <= char <= "9" for char in password)
    ):
        raise ApiError(400, "PASSWORD_POLICY", f"密码须为 {minimum} 至 30 个字符，同时包含大写英文字母、小写英文字母和数字。")


@router.post("/auth/register/request")
async def request_code(request: Request, body: Start):
    _, browser, _ = await login_context(request)
    invitation = cookie_digest(body.invitation) if body.invitation else None
    code, token = generate_code(), token_urlsafe(32)
    source = request.client.host if request.client else "unknown"
    async with auth_connection(request) as conn:
        await consume_question(conn, browser, "register", body)
        await reserve_credential_attempt(conn, datetime.now(timezone.utc),
            "registration:ip:" + cookie_digest(source).hex(), "registration:" + cookie_digest(body.email).hex())
        async with conn.transaction():
            rules = await load_policy(conn, lock=True)
            await check_access(conn, rules, body.email, invitation)
            if await (await conn.execute("SELECT 1 FROM app_users WHERE lower(btrim(email))=%s", (body.email,))).fetchone():
                raise ApiError(409, "EMAIL_EXISTS", "此邮箱已关联成员，请直接登录。")
            private, public = password_key_pair()
            await conn.execute("DELETE FROM registration_challenges WHERE expires_at < now()")
            result = await conn.execute("""
                INSERT INTO registration_challenges AS c
                    (email, browser_digest, invitation, challenge_digest, code_digest, private_key, expires_at)
                VALUES (%s,%s,%s,%s,%s,%s,now()+make_interval(mins => %s))
                ON CONFLICT (email) DO UPDATE SET browser_digest=excluded.browser_digest,
                    invitation=excluded.invitation, challenge_digest=excluded.challenge_digest,
                    code_digest=excluded.code_digest, requested_at=now(), expires_at=excluded.expires_at,
                    private_key=excluded.private_key, failures=0, delivered=false
                WHERE c.requested_at <= now()-interval '60 seconds'
                RETURNING expires_at
            """, (body.email, cookie_digest(browser), invitation, cookie_digest(token), code_digest(token, code), private, EXPIRE_MINUTES))
            if not result.rowcount:
                raise ApiError(429, "RATE_LIMITED", "请在上次发送 60 秒后重试。")
            expires = (await result.fetchone())[0]
        settings = await mail_settings(conn, request.app.state.settings)
    try:
        await to_thread(send_code, settings, body.email, EmailAction.REGISTER, code)
    except EmailDeliveryError:
        raise ApiError(503, "EMAIL_UNAVAILABLE", "验证码发送失败，请联系管理员。") from None
    async with auth_connection(request) as conn:
        sent = await conn.execute("UPDATE registration_challenges SET delivered=true WHERE challenge_digest=%s", (cookie_digest(token),))
        if not sent.rowcount:
            raise ApiError(409, "EMAIL_SUPERSEDED", "验证码已更新，请使用最新邮件。")
    return success(request, {"challenge": token, "public_key": public, "expires_at": expires, "resend_after": 60})


@router.post("/auth/register")
async def register(request: Request, body: Register):
    secure, browser, previous = await login_context(request)
    async with auth_connection(request) as conn, conn.transaction():
        rules = await load_policy(conn, lock=True)
        result = await conn.execute("""
            SELECT invitation, code_digest, private_key FROM registration_challenges
            WHERE email=%s AND browser_digest=%s AND challenge_digest=%s AND delivered
              AND private_key IS NOT NULL AND expires_at>clock_timestamp() AND failures<5 FOR UPDATE
        """, (body.email, cookie_digest(browser), cookie_digest(body.challenge)))
        row = await result.fetchone()
        if row and compare_digest(row[1], code_digest(body.challenge, body.code)):
            role = await check_access(conn, rules, body.email, row[0])
            password = decrypt_password(row[2], body.challenge, body.encrypted_password)
            validate_registration_password(password, rules.password_length)
            async with password_slots(request):
                hashed = await to_thread(hash_password, password)
            created = await conn.execute("""
                INSERT INTO app_users (username, display_name, email, role, status, password_hash)
                VALUES (%s,%s,%s,%s,'active',%s) ON CONFLICT DO NOTHING
                RETURNING id, username, display_name, role, status, password_hash, auth_version
            """, (body.username, body.username, body.email, role, hashed))
            member = await created.fetchone()
            if not member:
                raise ApiError(409, "ACCOUNT_EXISTS", "邮箱或用户名已被使用。")
            if row[0]:
                used = await conn.execute("""
                    UPDATE staff_invitations SET used_at=clock_timestamp(), used_by=%s
                    WHERE token_digest=%s AND used_at IS NULL AND revoked_at IS NULL
                    AND expires_at>clock_timestamp()
                """, (member[0], row[0]))
                if not used.rowcount:
                    raise ApiError(403, "INVITE_INVALID", "邀请已失效。")
            await conn.execute("""
                UPDATE staff_invitations SET revoked_at=clock_timestamp()
                WHERE email=%s AND used_at IS NULL AND revoked_at IS NULL AND expires_at>now()
            """, (body.email,))
            await conn.execute("DELETE FROM registration_challenges WHERE email=%s", (body.email,))
            await conn.execute(AUDIT_SQL, (member[0], "employee", body.username, "app_user", str(member[0]),
                "member_register", "success", UUID(request.state.request_id)))
            return await complete_login(request, conn, StaffAccount(*member), secure, previous)
        if row:
            await conn.execute("UPDATE registration_challenges SET failures=failures+1 WHERE email=%s", (body.email,))
    raise ApiError(400, "INVALID_CODE", "验证码错误或已过期，请重新获取。")
