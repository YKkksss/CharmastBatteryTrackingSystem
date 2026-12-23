from asyncio import to_thread
from base64 import b64decode, b64encode
from hashlib import sha256
from io import BytesIO
from typing import Literal
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Request
from PIL import Image, ImageOps
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.errors import ApiError
from app.modules.files.quota import GB, validate_capacity
from app.modules.auth.member_routes import SettingsAdmin, CurrentPassword, check_current_password
from app.modules.auth.permissions import lock_permissions
from app.modules.auth.platform_policy import PlatformPolicy
from app.modules.auth.routes import auth_connection
from app.modules.auth.ses import SYSTEM_NAME, TEMPLATE_ID
from app.modules.auth.ses import EmailAction, EmailDeliveryError, generate_code, mail_settings, send_code
from app.modules.auth.repository import reserve_credential_attempt
from app.modules.translation.aliyun_mt import AliyunMTError, translate
from app.modules.files.storage import remote_blob, remote_metadata, verify_remote_headers
from app.responses import success


router = APIRouter(prefix="/api/v1", tags=["系统设置"])
IMAGES = {"logo": 256, "favicon": 64, "login_logo": 256, "background": 1600}


class Appearance(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(default=SYSTEM_NAME, min_length=1, max_length=32)
    title: str = Field(default="", max_length=48)
    copyright: str = Field(default="", max_length=100)
    logo: str = Field(default="", max_length=4_200_000)
    favicon: str = Field(default="", max_length=4_200_000)
    login_logo: str = Field(default="", max_length=4_200_000)
    background: str = Field(default="", max_length=4_200_000)

    @field_validator("name", "title", "copyright")
    @classmethod
    def plain_text(cls, text):
        if not text.isprintable() or "<" in text or ">" in text:
            raise ValueError("请使用纯文本")
        return text


class UpdateSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=1)
    appearance: Appearance
    policy: PlatformPolicy
    password: CurrentPassword | None = Field(default=None, repr=False)


def image_data(value, size):
    try:
        raw = b64decode(value.split(",", 1)[1], validate=True)
        with Image.open(BytesIO(raw), formats=("PNG", "JPEG", "WEBP")) as source:
            if source.width * source.height > 16_000_000 or getattr(source, "is_animated", False):
                raise ValueError
            image = ImageOps.exif_transpose(source)
            image.thumbnail((size, size), Image.Resampling.LANCZOS)
            buf = BytesIO()
            image.convert("RGBA").save(buf, format="WEBP", quality=88)
            return "data:image/webp;base64," + b64encode(buf.getvalue()).decode("ascii")
    except (ValueError, IndexError, OSError, SyntaxError, Image.DecompressionBombError):
        raise ApiError(400, "INVALID_IMAGE", "请选择 1600 万像素以内的静态 PNG、JPG 或 WebP 图片。") from None


def snapshot(appearance, policy):
    return {**{key: sha256(value.encode()).hexdigest() if key in IMAGES and value else value
               for key, value in appearance.items()}, **policy}


@router.get("/auth/platform")
async def public_settings(request: Request):
    async with auth_connection(request) as conn:
        appearance, policy = await (await conn.execute("SELECT appearance, policy FROM platform_settings")).fetchone()
    rules = PlatformPolicy(**policy)
    return success(request, {"appearance": Appearance(**appearance).model_dump(), "registration": rules.open,
                             "password_length": rules.password_length})


@router.get("/system/settings")
async def settings(request: Request, session: SettingsAdmin):
    cfg = request.app.state.settings
    async with auth_connection(request) as conn:
        row = await (await conn.execute("""
            SELECT version, appearance, policy, updated_at,
                (SELECT count(*) FROM app_users WHERE status = 'active'),
                (SELECT count(*) FROM user_sessions WHERE revoked_at IS NULL AND expires_at > now()),
                (SELECT count(*) FROM background_jobs WHERE state IN ('queued','running')),
                (SELECT count(*) FROM background_jobs WHERE state = 'failed'),
                (SELECT coalesce(sum(byte_size),0) FROM file_blobs),
                (SELECT max(name) FROM pbdmps_migrations),
                (SELECT count(*) FROM staff_invitations i JOIN app_users u ON i.issued_by=u.id
                 WHERE i.used_at IS NULL AND i.revoked_at IS NULL AND i.expires_at>now()
                 AND (u.role='super_admin' OR (u.role='admin' AND i.role='editor'))
                 AND (i.role='editor' OR %s) AND u.status='active')
            FROM platform_settings
        """, (session.role == "super_admin",))).fetchone()
    return success(request, {
        "version": row[0], "appearance": Appearance(**row[1]).model_dump(),
        "policy": PlatformPolicy(**row[2]).model_dump(), "updated_at": row[3],
        "status": {"users": row[4], "sessions": row[5], "jobs": row[6], "failed": row[7],
                   "used": int(row[8]), "migration": row[9], "pending": row[10],
                   "capacity": cfg.file_capacity_bytes if row[2].get("file_capacity_gb") is None else row[2]["file_capacity_gb"] * GB,
                   "file_max": cfg.max_file_bytes, "batch_max": cfg.max_attachment_bytes,
                   "retention": cfg.file_trash_retention_days, "sender": cfg.ses_sender,
                   "template": TEMPLATE_ID, "region": cfg.aliyun_mt.region if cfg.aliyun_mt else None,
                   "bucket": cfg.cos.bucket if cfg.cos else None, "cos_region": cfg.cos.region if cfg.cos else None,
                   "email_login": cfg.email_login},
    })


@router.put("/system/settings")
async def update_settings(request: Request, body: UpdateSettings, session: SettingsAdmin):
    async with auth_connection(request) as conn:
        version, old, policy = await (await conn.execute("SELECT version, appearance, policy FROM platform_settings")).fetchone()
    if version != body.version:
        raise ApiError(409, "VERSION_MISMATCH", "设置已被修改，请刷新后再保存。")
    before = Appearance(**old).model_dump()
    previous = PlatformPolicy(**policy)
    if session.role != "super_admin" and (
        previous.registration_role != body.policy.registration_role
        or (previous.registration_role == "admin" and body.policy.registration and (
            not previous.registration or previous.until != body.policy.until or previous.domains != body.policy.domains
        ))
    ):
        raise ApiError(403, "ACCESS_DENIED", "只有总管理员可以调整新用户角色或开放管理员注册。")
    if "file_capacity_gb" not in body.policy.model_fields_set:
        body.policy.file_capacity_gb = previous.file_capacity_gb
    if previous != body.policy:
        if not body.password:
            raise ApiError(403, "PASSWORD_REQUIRED", "更改注册和安全策略需要验证管理员密码。")
        await check_current_password(request, session, body.password)
    appearance = body.appearance.model_dump()
    for key, size in IMAGES.items():
        if appearance[key] and appearance[key] != before[key]:
            appearance[key] = await to_thread(image_data, appearance[key], size)
    rules = body.policy.model_dump(mode="json")
    async with auth_connection(request) as conn, conn.transaction():
        await lock_permissions(conn, session)
        if previous.file_capacity_gb != body.policy.file_capacity_gb:
            gb = body.policy.file_capacity_gb
            await validate_capacity(conn, request.app.state.settings.file_capacity_bytes if gb is None else gb * GB)
        updated = await conn.execute("""
            UPDATE platform_settings SET version = version + 1, appearance = %s, policy = %s, updated_at = now()
            WHERE version = %s
        """, (Jsonb(appearance), Jsonb(rules), version))
        if not updated.rowcount:
            raise ApiError(409, "VERSION_MISMATCH", "设置已被修改，请刷新后再保存。")
        if not body.policy.invitations:
            await conn.execute("""
                UPDATE staff_invitations SET revoked_at=clock_timestamp()
                WHERE used_at IS NULL AND revoked_at IS NULL AND expires_at>now()
            """)
        if body.policy.model_dump(exclude={"file_capacity_gb"}) != previous.model_dump(exclude={"file_capacity_gb"}):
            await conn.execute("DELETE FROM registration_challenges")
        changes = {"before": snapshot(before, previous.model_dump(mode="json")), "after": snapshot(appearance, rules)}
        await conn.execute("""
            INSERT INTO audit_events
            (actor_id, actor_kind, actor_snapshot, object_kind, object_id, action, outcome, changes, correlation_id)
            VALUES (%s, 'employee', %s, 'platform_settings', 'platform', 'platform_update', 'success', %s, %s)
        """, (session.user_id, session.display_name, Jsonb(changes), UUID(request.state.request_id)))
    return await settings(request, session)


def check_storage(cos, key, size):
    metadata = remote_metadata(*remote_blob(cos, key))
    if not metadata:
        raise OSError
    verify_remote_headers(metadata, key, size)


@router.post("/system/check/{service}")
async def test_service(request: Request, service: Literal["mail", "cos", "translation"], session: SettingsAdmin):
    cfg = request.app.state.settings
    async with auth_connection(request) as conn:
        await reserve_credential_attempt(conn, datetime.now(timezone.utc), "check:" + service,
                                         f"check:{session.user_id}:{service}", account_limit=2)
        if service == "mail":
            cfg = await mail_settings(conn, cfg)
            email = (await (await conn.execute("SELECT email FROM app_users WHERE id=%s", (session.user_id,))).fetchone())[0]
            if not email:
                raise ApiError(400, "EMAIL_REQUIRED", "请先在个人信息页绑定邮箱。")
        if service == "cos":
            blob = await (await conn.execute("SELECT storage_key,byte_size FROM file_blobs WHERE state='ready' LIMIT 1")).fetchone()
            if not cfg.cos or not blob:
                raise ApiError(400, "NO_SAMPLE", "尚无可核验的 COS 文件。")
    try:
        if service == "mail":
            await to_thread(send_code, cfg, email, EmailAction.TEST, generate_code())
            result = "腾讯云已接受测试邮件，请检查自己的绑定邮箱。"
        elif service == "cos":
            await to_thread(check_storage, cfg.cos, *blob)
            result = "已核对一个 COS 文件的大小与摘要。"
        else:
            if not cfg.aliyun_mt:
                raise ApiError(400, "NOT_CONFIGURED", "未配置翻译服务。")
            translation = await to_thread(translate, "电池", "zh", "en", cfg.aliyun_mt)
            result = "电池 → " + translation.text
    except (AliyunMTError, EmailDeliveryError, OSError):
        raise ApiError(503, "CHECK_FAILED", "测试失败，请检查服务配置、权限与网络。") from None
    return success(request, {"result": result})
