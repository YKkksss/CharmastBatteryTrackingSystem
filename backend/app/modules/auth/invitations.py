import hmac
import os
from asyncio import to_thread
from base64 import urlsafe_b64encode
from datetime import datetime, timedelta, timezone
from secrets import token_bytes
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Query, Request
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator

from app.errors import ApiError
from app.modules.auth.member_routes import Admin
from app.modules.auth.permissions import check_managed_role, lock_permissions
from app.modules.auth.platform_policy import load_policy
from app.modules.auth.repository import AUDIT_SQL
from app.modules.auth.routes import auth_connection, auth_context
from app.modules.auth.security import cookie_digest
from app.modules.auth.ses import EmailDeliveryError, mail_settings, mailbox, send_invitation
from app.responses import success


router = APIRouter(prefix="/team/invitations")


class Invitation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str | None = Field(default=None, max_length=254)
    role: Literal["admin", "editor"] = "editor"
    expires_at: AwareDatetime | None = None
    hash_router: bool = True

    @field_validator("email")
    @classmethod
    def normalize(cls, email):
        return mailbox(email) if email and email.strip() else None


def invitation_key(root, create=False):
    path = root / ".invitation-key"
    if create and not path.exists():
        root.mkdir(parents=True, exist_ok=True)
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as stream:
            stream.write(token_bytes(32))
    key = path.read_bytes()
    if len(key) != 32:
        raise OSError("邀请密钥不可用")
    return key


def signed_token(key, invitation_id):
    return urlsafe_b64encode(hmac.digest(key, invitation_id.bytes, "sha256")).decode().rstrip("=")


async def check_access(conn, rules, email, invitation):
    if invitation:
        row = await (await conn.execute("""
            SELECT i.role FROM staff_invitations i JOIN app_users u ON u.id=i.issued_by
            WHERE (i.email IS NULL OR i.email=%s) AND i.token_digest=%s
              AND i.used_at IS NULL AND i.revoked_at IS NULL AND i.expires_at>clock_timestamp()
              AND (u.role='super_admin' OR (u.role='admin' AND i.role='editor'))
              AND u.status='active' FOR UPDATE OF i FOR SHARE OF u
        """, (email, invitation))).fetchone()
        if not rules.invitations or not row:
            raise ApiError(403, "INVITE_INVALID", "邀请已失效或邮箱与邀请不符。")
        return row[0]
    if not rules.open or (rules.domains and email.split("@")[1] not in rules.domains):
        raise ApiError(403, "REGISTRATION_CLOSED", "当前未向此邮箱开放注册，请联系管理员。")
    return rules.registration_role


async def audit(conn, request, session, invitation_id, action):
    await conn.execute(AUDIT_SQL, (session.user_id, "employee", session.display_name, "staff_invitation",
                                   str(invitation_id), action, "success", UUID(request.state.request_id)))


@router.post("")
async def invite(request: Request, body: Invitation, session: Admin):
    check_managed_role(session.role, body.role)
    origin, _ = auth_context(request, require_header=True)
    prefix = origin + ("/#" if body.hash_router else "") + "/auth/login#invite="
    invitation_id = uuid4()
    async with auth_connection(request) as conn, conn.transaction():
        await lock_permissions(conn, session)
        policy = await load_policy(conn, lock=True)
        if not policy.invitations:
            raise ApiError(403, "INVITES_DISABLED", "邀请注册已关闭。")
        now = datetime.now(timezone.utc)
        expires = body.expires_at or now + timedelta(hours=policy.invite_hours)
        if expires <= now:
            raise ApiError(400, "INVITE_EXPIRED", "过期时间必须晚于当前时间。")
        await conn.execute("SELECT pg_advisory_xact_lock(hashtext('staff_invitations'))")
        if body.email:
            if await (await conn.execute("SELECT 1 FROM app_users WHERE lower(btrim(email))=%s", (body.email,))).fetchone():
                raise ApiError(409, "EMAIL_EXISTS", "此邮箱已关联成员。")
            await conn.execute("""
                UPDATE staff_invitations SET revoked_at=clock_timestamp()
                WHERE email=%s AND revoked_at IS NULL AND used_at IS NULL AND expires_at>now()
                  AND (role='editor' OR %s)
            """, (body.email, session.role == "super_admin"))
        try:
            key = await to_thread(invitation_key, request.app.state.settings.file_root, True)
        except OSError:
            raise ApiError(503, "INVITE_UNAVAILABLE", "请检查邀请密钥存储目录的读写权限。") from None
        token = signed_token(key, invitation_id)
        delivery = "sending" if body.email else "none"
        await conn.execute("""
            INSERT INTO staff_invitations (id, email, token_digest, issued_by, expires_at, role, link_prefix, delivery)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
        """, (invitation_id, body.email, cookie_digest(token), session.user_id, expires, body.role, prefix, delivery))
        await audit(conn, request, session, invitation_id, "member_invite")
        settings = await mail_settings(conn, request.app.state.settings)
    url = prefix + token
    if body.email:
        try:
            await to_thread(send_invitation, settings, body.email, url, expires)
            delivery = "sent"
        except (EmailDeliveryError, ValueError):
            delivery = "failed"
        async with auth_connection(request) as conn:
            await conn.execute("UPDATE staff_invitations SET delivery=%s WHERE id=%s", (delivery, invitation_id))
    return success(request, {"id": invitation_id, "token": token, "url": url, "delivery": delivery, "expires_at": expires})


@router.get("/defaults")
async def defaults(request: Request, session: Admin):
    async with auth_connection(request) as conn:
        policy = await load_policy(conn)
    return success(request, {"enabled": policy.invitations, "invite_hours": policy.invite_hours})


@router.get("")
async def invitations(request: Request, session: Admin, page: int = Query(1, ge=1, le=10000000)):
    all_roles = session.role == "super_admin"
    async with auth_connection(request) as conn:
        policy = await load_policy(conn)
        total = (await (await conn.execute(
            "SELECT count(*) FROM staff_invitations WHERE role='editor' OR %s", (all_roles,),
        )).fetchone())[0]
        rows = await (await conn.execute("""
            SELECT i.id, i.email, i.role, u.display_name, i.created_at, i.expires_at,
                CASE WHEN i.used_at IS NOT NULL THEN 'used'
                     WHEN i.revoked_at IS NOT NULL THEN 'revoked'
                     WHEN i.expires_at<=now() THEN 'expired'
                     WHEN u.status!='active' OR NOT (u.role='super_admin' OR (u.role='admin' AND i.role='editor'))
                         THEN 'inactive'
                     ELSE 'pending' END, i.delivery, i.link_prefix, i.token_digest, joined.username
            FROM staff_invitations i JOIN app_users u ON i.issued_by=u.id
            LEFT JOIN app_users joined ON joined.id=i.used_by
            WHERE i.role='editor' OR %s
            ORDER BY i.created_at DESC NULLS LAST, i.id DESC LIMIT 10 OFFSET %s
        """, (all_roles, (page-1)*10))).fetchall()
    try:
        key = await to_thread(invitation_key, request.app.state.settings.file_root)
    except OSError:
        key = None
    items = []
    for uid, email, role, issuer, created, expires, status, delivery, prefix, digest, joined in rows:
        url = None
        if prefix and key and status == "pending" and policy.invitations:
            token = signed_token(key, uid)
            if hmac.compare_digest(cookie_digest(token), digest):
                url = prefix + token
        items.append({"id": uid, "email": email, "role": role, "issuer": issuer, "created_at": created,
                      "expires_at": expires, "status": status, "delivery": delivery, "url": url,
                      "registered_user": joined})
    return success(request, {"items": items, "total": total, "page": page})


@router.post("/{invitation_id}/revoke")
async def revoke(request: Request, invitation_id: UUID, session: Admin):
    async with auth_connection(request) as conn, conn.transaction():
        await lock_permissions(conn, session)
        result = await conn.execute("""
            UPDATE staff_invitations SET revoked_at=clock_timestamp()
            WHERE id=%s AND used_at IS NULL AND revoked_at IS NULL AND expires_at>clock_timestamp()
              AND (role='editor' OR %s)
        """, (invitation_id, session.role == "super_admin"))
        if not result.rowcount:
            raise ApiError(409, "INVITE_INVALID", "该邀请已使用或失效，请刷新记录。")
        await audit(conn, request, session, invitation_id, "member_invite_revoke")
    return success(request, {"id": invitation_id})
