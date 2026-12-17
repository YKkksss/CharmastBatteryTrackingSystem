from asyncio import to_thread
from base64 import b64encode
from hmac import compare_digest
from io import BytesIO
from secrets import token_urlsafe
from uuid import UUID

from fastapi import APIRouter, Request, Response
from PIL import Image, ImageOps
from psycopg.errors import UniqueViolation
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.errors import ApiError
from app.modules.auth.email_login import ConfirmLogin, code_digest
from app.modules.auth.member_routes import CurrentPassword, Staff, check_current_password
from app.modules.auth.repository import AUDIT_SQL
from app.modules.auth.routes import auth_connection
from app.modules.auth.security import cookie_digest
from app.modules.auth.ses import EXPIRE_MINUTES, EmailAction, EmailDeliveryError, generate_code, mailbox, send_code
from app.responses import success
from app.modules.auth.ses import mail_settings


router = APIRouter(prefix="/api/v1/me", tags=["个人信息"])
MAX_AVATAR_BYTES = 5 * 1024 * 1024


def avatar_image(raw: bytes) -> str:
    try:
        with Image.open(BytesIO(raw), formats=("PNG", "JPEG", "WEBP")) as source:
            if source.width * source.height > 16_000_000 or getattr(source, "is_animated", False):
                raise ValueError
            square = ImageOps.fit(ImageOps.exif_transpose(source), (192, 192), Image.Resampling.LANCZOS)
            output = BytesIO()
            square.convert("RGBA").save(output, format="WEBP", quality=85)
            return "data:image/webp;base64," + b64encode(output.getvalue()).decode("ascii")
    except (Image.DecompressionBombError, OSError, SyntaxError, ValueError):
        raise ApiError(400, "INVALID_AVATAR", "请选择不超过 1600 万像素的 JPG、PNG 或 WebP 静态图片。") from None


async def audit(connection, session, request, action):
    await connection.execute(AUDIT_SQL, (
        session.user_id, "employee", session.display_name, "app_user", str(session.user_id),
        action, "success", UUID(request.state.request_id),
    ))


@router.put("/avatar")
@router.delete("/avatar")
async def update_avatar(request: Request, session: Staff) -> Response:
    avatar = None
    if request.method == "PUT":
        raw = bytearray()
        async for chunk in request.stream():
            if len(raw) + len(chunk) > MAX_AVATAR_BYTES:
                raise ApiError(413, "AVATAR_TOO_LARGE", "头像图片不能超过 5 MB。")
            raw.extend(chunk)
        avatar = await to_thread(avatar_image, bytes(raw))
    async with auth_connection(request) as connection, connection.transaction():
        result = await connection.execute("""
            UPDATE public.app_users SET avatar = %s, updated_at = now()
            WHERE id = %s AND status = 'active' AND auth_version = %s
        """, (avatar, session.user_id, session.auth_version))
        if not result.rowcount:
            raise ApiError(401, "SESSION_EXPIRED", "请重新登录。")
        await audit(connection, session, request, "update_avatar")
    return success(request, {"avatar": avatar})


class RequestBinding(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(max_length=254)
    current_password: CurrentPassword | None = Field(default=None, repr=False)

    normalize = field_validator("email")(mailbox)


class ConfirmBinding(ConfirmLogin):
    email: str = Field(max_length=254)

    normalize = field_validator("email")(mailbox)


def email_conflict() -> ApiError:
    return ApiError(409, "EMAIL_TAKEN", "该邮箱已绑定，请使用其他邮箱。")


@router.post("/email/request")
async def request_binding(request: Request, body: RequestBinding, session: Staff) -> Response:
    if body.current_password is not None:
        await check_current_password(request, session, body.current_password)
    token = token_urlsafe(32)
    code = generate_code()
    async with auth_connection(request) as connection, connection.transaction():
        owner = await connection.execute("""
            SELECT email FROM public.app_users
            WHERE id = %s AND auth_version = %s AND status = 'active' FOR UPDATE
        """, (session.user_id, session.auth_version))
        account = await owner.fetchone()
        if not account:
            raise ApiError(401, "SESSION_EXPIRED", "请重新登录。")
        if account[0] and body.current_password is None:
            raise ApiError(403, "PASSWORD_REQUIRED", "已有绑定邮箱，更换邮箱需要验证当前密码。")
        existing = await connection.execute("""
            SELECT 1 FROM public.app_users WHERE lower(btrim(email)) = %s
        """, (body.email,))
        if await existing.fetchone():
            raise email_conflict()
        result = await connection.execute("""
            INSERT INTO public.email_binding_challenges AS current
                (user_id, session_id, previous_email, target_email, challenge_digest, code_digest, expires_at)
            VALUES (%s, %s, %s, %s, %s, %s, now() + make_interval(mins => %s))
            ON CONFLICT (user_id) DO UPDATE SET
                session_id = excluded.session_id, previous_email = excluded.previous_email,
                target_email = excluded.target_email, challenge_digest = excluded.challenge_digest,
                code_digest = excluded.code_digest, requested_at = now(), failures = 0,
                expires_at = excluded.expires_at, delivered = false
            WHERE current.requested_at <= now() - interval '60 seconds'
            RETURNING previous_email
        """, (session.user_id, session.id, account[0], body.email, cookie_digest(token),
              code_digest(token, code), EXPIRE_MINUTES))
        row = await result.fetchone()
        if not row:
            raise ApiError(429, "RATE_LIMITED", "请在上次请求 60 秒后重试。")
        settings = await mail_settings(connection, request.app.state.settings)
    action = EmailAction.CHANGE_EMAIL if row[0] else EmailAction.BIND_EMAIL
    try:
        await to_thread(send_code, settings, body.email, action, code)
    except EmailDeliveryError:
        raise ApiError(503, "EMAIL_UNAVAILABLE", "验证码发送失败，请联系管理员检查邮件服务。") from None
    async with auth_connection(request) as connection:
        sent = await connection.execute("""
            UPDATE public.email_binding_challenges SET delivered = true WHERE challenge_digest = %s
        """, (cookie_digest(token),))
        if not sent.rowcount:
            raise ApiError(409, "EMAIL_SUPERSEDED", "验证码已更新，请使用最新邮件。")
    return success(request, {"challenge": token, "resend_after": 60})


@router.post("/email/verify")
async def verify_binding(request: Request, body: ConfirmBinding, session: Staff) -> Response:
    async with auth_connection(request) as connection, connection.transaction():
        result = await connection.execute("""
            SELECT c.target_email, c.code_digest FROM public.app_users u
            JOIN public.email_binding_challenges c ON c.user_id = u.id
            WHERE c.user_id = %s AND c.session_id = %s AND c.challenge_digest = %s AND c.delivered
              AND c.target_email = %s
              AND c.expires_at > clock_timestamp() AND c.failures < 5
              AND u.email IS NOT DISTINCT FROM c.previous_email AND u.auth_version = %s AND u.status = 'active'
            FOR UPDATE OF u, c
        """, (session.user_id, session.id, cookie_digest(body.challenge), body.email, session.auth_version))
        row = await result.fetchone()
        if row and compare_digest(row[1], code_digest(body.challenge, body.code)):
            try:
                await connection.execute("""
                    UPDATE public.app_users SET email = %s, updated_at = now() WHERE id = %s
                """, (row[0], session.user_id))
            except UniqueViolation:
                raise email_conflict() from None
            await connection.execute("""
                UPDATE public.email_binding_challenges SET delivered = false WHERE user_id = %s
            """, (session.user_id,))
            await connection.execute("DELETE FROM public.email_login_challenges WHERE user_id = %s", (session.user_id,))
            await connection.execute("UPDATE public.password_reset_challenges SET private_key=NULL WHERE user_id=%s", (session.user_id,))
            await audit(connection, session, request, "bind_email")
            return success(request, {"email": row[0]})
        if row:
            await connection.execute("""
                UPDATE public.email_binding_challenges SET failures = failures + 1 WHERE user_id = %s
            """, (session.user_id,))
    raise ApiError(400, "INVALID_CODE", "验证码错误或已失效，请核对后重试。")
