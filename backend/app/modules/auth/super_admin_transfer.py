from asyncio import to_thread
from datetime import datetime, timezone
from hmac import compare_digest
from secrets import token_urlsafe
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Request
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from app.errors import ApiError
from app.modules.auth.email_login import ConfirmLogin, code_digest, email_digest
from app.modules.auth.login_questions import decrypt_password, password_key_pair
from app.modules.auth.member_routes import Admin
from app.modules.auth.repository import lock_managed_member, reserve_credential_attempt, revoke_member_sessions
from app.modules.auth.routes import auth_connection, auth_context, auth_cookie_names, clear_cookie, password_slots
from app.modules.auth.security import cookie_digest, verify_password
from app.modules.auth.ses import EmailAction, EmailDeliveryError, generate_code, mail_settings, send_code
from app.responses import success


router = APIRouter(prefix="/api/v1/team/users/{member_id}/transfer", tags=["成员管理"])
ACTION = EmailAction.TRANSFER_SUPER_ADMIN


class TransferRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=1, strict=True)
    method: Literal["password", "email"]


class PasswordProof(TransferRequest):
    method: Literal["password"]
    challenge: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$", repr=False)
    encrypted_password: str = Field(min_length=124, max_length=5600, repr=False)


class EmailProof(ConfirmLogin):
    method: Literal["email"]
    version: int = Field(ge=1, strict=True)


async def lock_transfer(conn, session, member_id, version):
    if session.role != "super_admin":
        raise ApiError(403, "ACCESS_DENIED", "只有总管理员可以转让权限。")
    member = await lock_managed_member(conn, session, member_id)
    if member["role"] != "admin" or member["status"] != "active":
        raise ApiError(409, "INVALID_SUCCESSOR", "只能转让给已启用的普通管理员。")
    if member["permissions_version"] != version:
        raise ApiError(409, "VERSION_MISMATCH", "接任人的信息已变更，请刷新后重新核对。")
    return member


@router.post("/request")
async def request_transfer(request: Request, member_id: UUID, body: TransferRequest, session: Admin):
    token = token_urlsafe(32)
    challenge = cookie_digest(token)
    private = email_hash = code_hash = None
    async with auth_connection(request) as conn, conn.transaction():
        await lock_transfer(conn, session, member_id, body.version)
        if body.method == "email":
            account = await conn.execute("SELECT email FROM public.app_users WHERE id=%s", (session.user_id,))
            email, = await account.fetchone()
            if not email:
                raise ApiError(400, "EMAIL_REQUIRED", "当前账号未绑定邮箱，请使用密码认证。")
            code = generate_code()
            email_hash, code_hash = email_digest(email), code_digest(token, code)
            settings = await mail_settings(conn, request.app.state.settings)
        else:
            source = request.client.host if request.client else "unknown"
            await reserve_credential_attempt(
                conn, datetime.now(timezone.utc), "transfer:ip:" + cookie_digest(source).hex(),
                f"transfer:account:{session.user_id}", account_limit=5,
            )
            private, public = password_key_pair()
        result = await conn.execute("""
            INSERT INTO public.super_admin_transfer_challenges AS current
                (user_id, method, session_id, target_id, target_version, target_auth_version,
                 challenge_digest, email_digest, code_digest, private_key, expires_at)
            SELECT %s, %s, %s, id, permissions_version, auth_version, %s, %s, %s, %s,
                   clock_timestamp() + make_interval(mins => %s)
            FROM public.app_users WHERE id=%s
            ON CONFLICT (user_id, method) DO UPDATE SET
                session_id=excluded.session_id, target_id=excluded.target_id, target_version=excluded.target_version,
                target_auth_version=excluded.target_auth_version, challenge_digest=excluded.challenge_digest,
                email_digest=excluded.email_digest, code_digest=excluded.code_digest, private_key=excluded.private_key,
                requested_at=excluded.requested_at, expires_at=excluded.expires_at, failures=0, delivered=false
            WHERE current.method='password' OR current.requested_at <= clock_timestamp() - interval '60 seconds'
        """, (session.user_id, body.method, session.id, challenge, email_hash, code_hash, private,
              ACTION.expire_minutes, member_id))
        if not result.rowcount:
            raise ApiError(429, "RATE_LIMITED", "请在上次发送验证码 60 秒后重试。")
    if body.method == "password":
        return success(request, {"challenge": token, "public_key": public})
    try:
        await to_thread(send_code, settings, email, ACTION, code)
    except EmailDeliveryError:
        raise ApiError(503, "EMAIL_UNAVAILABLE", "验证码发送失败，请稍后重试或使用密码认证。") from None
    async with auth_connection(request) as conn:
        sent = await conn.execute("""
            UPDATE public.super_admin_transfer_challenges SET delivered=true
            WHERE challenge_digest=%s AND expires_at>clock_timestamp()
        """, (challenge,))
        if not sent.rowcount:
            raise ApiError(409, "EMAIL_SUPERSEDED", "验证请求已失效，请重新发送。")
    return success(request, {"challenge": token, "resend_after": 60})


async def verify_transfer(conn, request, session, member_id, body):
    digest = cookie_digest(body.challenge)
    result = await conn.execute("""
        SELECT c.private_key, c.code_digest, c.email_digest, u.email, u.password_hash
        FROM public.super_admin_transfer_challenges c
        JOIN public.app_users u ON u.id=c.user_id
        JOIN public.app_users target ON target.id=c.target_id AND target.auth_version=c.target_auth_version
        WHERE c.user_id=%s AND c.session_id=%s AND c.target_id=%s AND c.target_version=%s
          AND c.method=%s AND c.challenge_digest=%s AND c.expires_at>clock_timestamp()
          AND c.failures<5 AND (c.method='password' OR c.delivered)
        FOR UPDATE OF c
    """, (session.user_id, session.id, member_id, body.version, body.method, digest))
    row = await result.fetchone()
    if not row:
        raise ApiError(400, "TRANSFER_EXPIRED", "验证请求已失效，请重新验证身份。")
    private, code_hash, email_hash, email, password_hash = row
    if isinstance(body, PasswordProof):
        await conn.execute("DELETE FROM public.super_admin_transfer_challenges WHERE challenge_digest=%s", (digest,))
        password = decrypt_password(private, body.challenge, body.encrypted_password)
        async with password_slots(request):
            return await to_thread(verify_password, password, password_hash)
    if email and email_digest(email) == email_hash and compare_digest(code_hash, code_digest(body.challenge, body.code)):
        return True
    await conn.execute("""
        UPDATE public.super_admin_transfer_challenges SET failures=failures+1 WHERE challenge_digest=%s
    """, (digest,))
    return False


async def change_owner(conn, session, member_id, member, method, request_id):
    for user_id, role in ((session.user_id, "admin"), (member_id, "super_admin")):
        await conn.execute("""
            UPDATE public.app_users SET role=%s, operation_permissions=NULL, page_permissions=NULL,
                auth_version=auth_version+1, permissions_version=permissions_version+1, updated_at=clock_timestamp()
            WHERE id=%s
        """, (role, user_id))
        await revoke_member_sessions(conn, user_id)
        await conn.execute("DELETE FROM public.email_login_challenges WHERE user_id=%s", (user_id,))
        await conn.execute("DELETE FROM public.email_binding_challenges WHERE user_id=%s", (user_id,))
        await conn.execute("DELETE FROM public.password_reset_challenges WHERE user_id=%s", (user_id,))
        await conn.execute("DELETE FROM public.super_admin_transfer_challenges WHERE user_id=%s", (user_id,))
    before = {"username": member["username"], "role": member["role"], "status": member["status"]}
    changes = {"previous_owner": session.username, "method": method,
               "before": before, "after": {**before, "role": "super_admin"}}
    await conn.execute("""
        INSERT INTO public.audit_events
            (actor_id, actor_kind, actor_snapshot, object_kind, object_id, action, outcome, changes, correlation_id)
        VALUES (%s, 'employee', %s, 'app_user', %s, 'transfer_super_admin', 'success', %s, %s)
    """, (session.user_id, session.display_name, str(member_id), Jsonb(changes), request_id))


@router.post("")
async def transfer(request: Request, member_id: UUID, body: PasswordProof | EmailProof, session: Admin):
    _, secure = auth_context(request, require_header=True)
    async with auth_connection(request) as conn, conn.transaction():
        member = await lock_transfer(conn, session, member_id, body.version)
        verified = await verify_transfer(conn, request, session, member_id, body)
        if verified:
            await change_owner(conn, session, member_id, member, body.method, UUID(request.state.request_id))
    if not verified:
        if body.method == "password":
            raise ApiError(400, "INVALID_PASSWORD", "当前登录密码不正确。")
        raise ApiError(400, "INVALID_CODE", "验证码错误或已失效，请重新验证。")
    response = success(request, {"transferred": True})
    for name in auth_cookie_names(request, secure):
        clear_cookie(response, name, secure)
    return response
