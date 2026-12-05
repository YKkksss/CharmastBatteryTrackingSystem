from asyncio import TimeoutError, timeout, to_thread
from io import BytesIO
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from PIL import Image, ImageOps
from PIL.Image import DecompressionBombError
from starlette.requests import ClientDisconnect

from app.errors import ApiError
from app.modules.auth.repository import StaffSession
from app.modules.auth.routes import require_staff
from app.modules.catalog.brand_profiles import lock_profile, save_profile_revision
from app.modules.catalog.brand_support import (
    brand_connection, lock_brand_admin, require_brand_admin, require_version, version_response,
)


router = APIRouter(prefix="/api/v1/brands", tags=["品牌标识"])
MAX_UPLOAD_BYTES = 2 * 1024 * 1024
MAX_INPUT_EDGE = 2048
MAX_OUTPUT_EDGE = 512
IMAGE_FORMATS = {"image/png": "PNG", "image/jpeg": "JPEG", "image/webp": "WEBP"}


async def read_upload(request: Request, limit: int, too_large: str, timed_out: str) -> bytes:
    body = bytearray()
    try:
        async with timeout(15):
            async for chunk in request.stream():
                if len(body) + len(chunk) > limit:
                    raise ApiError(413, "PAYLOAD_TOO_LARGE", too_large)
                body.extend(chunk)
    except (TimeoutError, ClientDisconnect):
        raise ApiError(408, "REQUEST_TIMEOUT", timed_out) from None
    return bytes(body)


def normalized_logo(payload: bytes, image_format: str) -> bytes:
    try:
        with Image.open(BytesIO(payload), formats=[image_format]) as image:
            if max(image.size) > MAX_INPUT_EDGE or getattr(image, "is_animated", False):
                raise ApiError(422, "VALIDATION_FAILED", "Logo 必须是边长不超过 2048 像素的静态图片。")
            with ImageOps.exif_transpose(image).convert("RGBA") as cleaned:
                cleaned.thumbnail((MAX_OUTPUT_EDGE, MAX_OUTPUT_EDGE), Image.Resampling.LANCZOS)
                cleaned.info.clear()
                output = BytesIO()
                cleaned.save(output, format="PNG")
                return output.getvalue()
    except (OSError, SyntaxError, ValueError, DecompressionBombError):
        raise ApiError(422, "VALIDATION_FAILED", "无法读取 Logo，请上传真实且完整的图片。") from None


async def prepare_logo(request: Request, content_type: str, payload: bytes | None = None) -> bytes:
    image_format = IMAGE_FORMATS.get(content_type)
    if image_format is None:
        raise ApiError(415, "UNSUPPORTED_MEDIA_TYPE", "Logo 仅支持 PNG、JPEG 或 WebP 图片。")
    try:
        async with timeout(20), request.app.state.logo_workers:
            if payload is None:
                payload = await read_upload(request, MAX_UPLOAD_BYTES, "Logo 图片最大支持 2 MiB。", "Logo 上传未完成，请重试。")
            elif len(payload) > MAX_UPLOAD_BYTES:
                raise ApiError(413, "PAYLOAD_TOO_LARGE", "Logo 图片最大支持 2 MiB。")
            return await to_thread(normalized_logo, payload, image_format)
    except TimeoutError:
        raise ApiError(503, "SERVICE_UNAVAILABLE", "Logo 处理繁忙，请稍后重试。") from None


async def store_brand_logo(connection, brand_id: UUID, data: bytes, actor_id: UUID) -> UUID:
    result = await connection.execute("""
        INSERT INTO public.brand_logo_files (brand_id, sha256, data, created_by)
        VALUES (%s, sha256(%s), %s, %s)
        ON CONFLICT (brand_id, sha256) DO NOTHING
        RETURNING id
    """, (brand_id, data, data, actor_id))
    image = await result.fetchone()
    if image is None:
        result = await connection.execute(
            "SELECT id FROM public.brand_logo_files WHERE brand_id = %s AND sha256 = sha256(%s)",
            (brand_id, data),
        )
        image = await result.fetchone()
    return image[0]


@router.put("/{brand_id}/profile-draft/logo")
async def upload_draft_logo(
    brand_id: UUID,
    request: Request,
    session: StaffSession = Depends(require_brand_admin),
):
    expected_version = require_version(request)
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    data = await prepare_logo(request, content_type)
    async with brand_connection(request) as connection, connection.transaction():
        await lock_brand_admin(connection, session)
        profile = await lock_profile(connection, brand_id, expected_version)
        logo_id = await store_brand_logo(connection, brand_id, data, session.user_id)
        updated = await save_profile_revision(
            connection, profile, {"logo_file_id": logo_id}, session, request.state.request_id,
        )
    return version_response(request, updated)


@router.get("/{brand_id}/profile-draft/logo-files/{file_id}")
async def read_draft_logo(
    brand_id: UUID,
    file_id: UUID,
    request: Request,
    _session: StaffSession = Depends(require_staff),
):
    async with brand_connection(request) as connection:
        result = await connection.execute(
            "SELECT data FROM public.brand_logo_files WHERE brand_id = %s AND id = %s",
            (brand_id, file_id),
        )
        image = await result.fetchone()
    if image is None:
        raise ApiError(404, "RESOURCE_NOT_FOUND", "找不到该品牌的 Logo。")
    return Response(image[0], media_type="image/png", headers={
        "Cache-Control": "private, no-store",
        "Content-Disposition": 'inline; filename="logo.png"',
    })
