import re
from asyncio import TimeoutError, timeout, to_thread
from io import BytesIO
from uuid import UUID
from xml.etree.ElementTree import ParseError, tostring

import resvg_py
from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException
from fastapi import APIRouter, Depends, Request, Response
from PIL import Image, ImageOps, UnidentifiedImageError
from PIL.Image import DecompressionBombError
from starlette.requests import ClientDisconnect

from app.errors import ApiError
from app.modules.auth.repository import StaffSession
from app.modules.auth.permissions import lock_permissions, require_page, require_permission
from app.modules.auth.routes import require_staff
from app.modules.catalog.brand_profiles import lock_profile, save_profile_revision
from app.modules.catalog.brand_support import (
    brand_connection, require_version, version_response,
)


router = APIRouter(prefix="/api/v1/brands", tags=["品牌标识"])
MAX_UPLOAD_BYTES = 2 * 1024 * 1024
MAX_INPUT_EDGE = 2048
MAX_OUTPUT_EDGE = 512
LOGO_MEDIA_TYPES = frozenset({
    "image/png", "image/jpeg", "image/jpg", "image/pjpeg", "image/webp", "image/gif",
    "image/bmp", "image/x-ms-bmp", "image/tiff", "image/avif", "image/x-icon",
    "image/vnd.microsoft.icon", "image/svg+xml",
})
RASTER_FORMATS = ("PNG", "JPEG", "WEBP", "GIF", "BMP", "TIFF", "AVIF", "ICO")
SVG_TAG = "{http://www.w3.org/2000/svg}svg"
SVG_UNIT_SCALE = {"": 1, "px": 1, "in": 96, "cm": 96 / 2.54, "mm": 96 / 25.4,
                  "pt": 96 / 72, "pc": 16, "em": 16, "ex": 8}
SVG_LENGTH = re.compile(r"([+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)([a-z]*)", re.IGNORECASE)
SVG_FRAGMENT_URL = re.compile(r"""\burl\s*\(\s*(?:"#[^"\s)]+"|'#[^'\s)]+'|#[^\s'")]+)\s*\)""", re.IGNORECASE)
SVG_UNSAFE_STYLE = re.compile(r"@|\\|/\*|\burl\s*\(", re.IGNORECASE)
MAX_SVG_NODES = 10_000
MAX_SVG_DEPTH = 64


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


def svg_edge(length: str, fallback: float) -> float:
    match = SVG_LENGTH.fullmatch(length.strip())
    if match and match[2].lower() in SVG_UNIT_SCALE:
        return float(match[1]) * SVG_UNIT_SCALE[match[2].lower()]
    return fallback


def svg_style_safe(value: str) -> bool:
    if not SVG_UNSAFE_STYLE.search(value):
        return True
    return SVG_UNSAFE_STYLE.search(SVG_FRAGMENT_URL.sub("", value)) is None


def normalized_svg_logo(payload: bytes) -> bytes:
    root = ElementTree.fromstring(payload, forbid_dtd=True)
    if root.tag not in {"svg", SVG_TAG}:
        raise ValueError
    if root.tag == "svg":
        root.set("xmlns", "http://www.w3.org/2000/svg")
    view_box = root.get("viewBox", "0 0 0 0").replace(",", " ").split()
    if len(view_box) != 4:
        raise ValueError
    width, height = (svg_edge(root.get(edge, ""), float(view_box[index]))
                     for edge, index in (("width", 2), ("height", 3)))
    if max(width, height) > MAX_INPUT_EDGE:
        raise ApiError(422, "VALIDATION_FAILED", "Logo 图片边长不得超过 2048 像素。")

    nodes = 0
    stack = [(root, 1)]
    while stack:
        node, depth = stack.pop()
        nodes += 1
        if nodes > MAX_SVG_NODES or depth > MAX_SVG_DEPTH:
            raise ApiError(422, "VALIDATION_FAILED", "SVG 图形过于复杂，请导出为 PNG 或简化后上传。")
        tag = node.tag.rsplit("}", 1)[-1].lower()
        unsafe_node = tag in {"script", "foreignobject", "image", "feimage"}
        for attribute, value in node.attrib.items():
            name = attribute.rsplit("}", 1)[-1].lower()
            if (name.startswith("on") or name == "base"
                    or (name in {"href", "src"} and not value.strip().startswith("#"))
                    or not svg_style_safe(value)):
                unsafe_node = True
                break
        if unsafe_node or (tag == "style" and not svg_style_safe(node.text or "")):
            raise ApiError(422, "VALIDATION_FAILED", "SVG Logo 须为独立矢量图，请移除脚本、外部引用或嵌入图片。")
        stack.extend((child, depth + 1) for child in node)
    return resvg_py.svg_to_bytes(
        svg_string=tostring(root, encoding="unicode"), width=MAX_OUTPUT_EDGE, height=MAX_OUTPUT_EDGE, dpi=96,
    )


def normalized_logo(payload: bytes) -> bytes:
    try:
        try:
            bitmap = Image.open(BytesIO(payload), formats=RASTER_FORMATS)
        except UnidentifiedImageError:
            return normalized_svg_logo(payload)
        with bitmap as image:
            if max(image.size) > MAX_INPUT_EDGE:
                raise ApiError(422, "VALIDATION_FAILED", "Logo 图片边长不得超过 2048 像素。")
            if image.format in {"PNG", "WEBP"} and getattr(image, "is_animated", False):
                raise ApiError(422, "VALIDATION_FAILED", "请选用静态 PNG 或 WebP 图片。")
            with ImageOps.exif_transpose(image).convert("RGBA") as cleaned:
                cleaned.thumbnail((MAX_OUTPUT_EDGE, MAX_OUTPUT_EDGE), Image.Resampling.LANCZOS)
                cleaned.info.clear()
                output = BytesIO()
                cleaned.save(output, format="PNG")
                return output.getvalue()
    except (OSError, SyntaxError, ValueError, DecompressionBombError, ParseError, DefusedXmlException, RuntimeError):
        raise ApiError(422, "VALIDATION_FAILED", "无法读取 Logo，请上传真实且完整的图片。") from None


async def prepare_logo(request: Request, content_type: str, payload: bytes | None = None) -> bytes:
    if content_type.strip().lower() not in LOGO_MEDIA_TYPES:
        raise ApiError(415, "UNSUPPORTED_MEDIA_TYPE", "Logo 支持 JPG、JPEG、PNG、WebP、GIF、BMP、TIFF、AVIF、ICO 和 SVG。")
    try:
        async with timeout(20), request.app.state.logo_workers:
            if payload is None:
                payload = await read_upload(request, MAX_UPLOAD_BYTES, "Logo 图片最大支持 2 MiB。", "Logo 上传未完成，请重试。")
            elif len(payload) > MAX_UPLOAD_BYTES:
                raise ApiError(413, "PAYLOAD_TOO_LARGE", "Logo 图片最大支持 2 MiB。")
            return await to_thread(normalized_logo, payload)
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


@router.put("/{brand_id}/profile-draft/logo", dependencies=[Depends(require_page("page.brands"))])
async def upload_draft_logo(
    brand_id: UUID,
    request: Request,
    session: StaffSession = Depends(require_permission("brand.draft.edit")),
):
    expected_version = require_version(request)
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    data = await prepare_logo(request, content_type)
    async with brand_connection(request) as connection, connection.transaction():
        await lock_permissions(connection, session, "brand.draft.edit")
        profile = await lock_profile(connection, brand_id, expected_version)
        logo_id = await store_brand_logo(connection, brand_id, data, session.user_id)
        updated = await save_profile_revision(
            connection, profile, {"logo_file_id": logo_id}, session, request.state.request_id,
        )
    return version_response(request, updated)


@router.get("/{brand_id}/profile-draft/logo-files/{file_id}", dependencies=[
    Depends(require_page("page.brands", "page.models", "page.batches", "page.templates", "page.links", "page.reviews")),
])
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
