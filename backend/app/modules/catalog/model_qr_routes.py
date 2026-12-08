from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.concurrency import run_in_threadpool

from app.errors import ApiError
from app.modules.auth.repository import StaffSession
from app.modules.auth.routes import require_staff
from app.modules.catalog.batch_attachments import resolve_refs
from app.modules.catalog.batch_publication import visible_basic_info
from app.modules.catalog.brand_profiles import load_profile, profile_view
from app.modules.catalog.brand_support import (
    brand_connection, lock_brand_admin, match_version, require_brand_admin, require_idempotency_key,
    require_version, version_response, write_brand_audit,
)
from app.modules.catalog.content_routes import ContentPreview, Staff, render_scan_preview
from app.modules.catalog.entry_repository import MODEL, fetch_entry, lock_actor, read_brand_status
from app.modules.catalog.entry_schemas import PageQuery
from app.modules.catalog.model_qr_repository import (
    create_qr, model_document, one_qr, page_files, page_identity, page_view, qr_list, qr_view,
    queue_model_qr_job, update_page,
)
from app.modules.catalog.product_content import apply_form, visible_files
from app.modules.catalog.product_templates import ContentEdit
from app.modules.catalog.publication_page import project_for_page
from app.modules.catalog.qr_images import encode_qr, encode_qr_preview, encode_qr_thumbnail, verify_qr
from app.responses import success


router = APIRouter(prefix="/api/v1", tags=["型号二维码"], dependencies=[Depends(require_staff)])
Admin = Annotated[StaffSession, Depends(require_brand_admin)]
BASE = "/brands/{brand_id}/models/{model_id}/qr-codes"
ITEM = f"{BASE}/{{qr_id}}"


class ModelQrQuery(PageQuery):
    brand_id: UUID | None = None
    model_id: UUID | None = None


@router.get("/model-qr-codes")
async def list_all_model_qrs(request: Request, query: Annotated[ModelQrQuery, Query()], session: Admin):
    async with brand_connection(request) as connection:
        data = await qr_list(connection, query, query.brand_id, query.model_id)
    return success(request, data)


async def writable_model(connection, brand_id: UUID, model_id: UUID) -> dict:
    await read_brand_status(connection, brand_id, write=True)
    model = await fetch_entry(connection, MODEL, brand_id, model_id, locked=True)
    if model["status"] != "active":
        raise ApiError(409, "STATE_CONFLICT", "当前型号已归档。")
    return model


@router.get(BASE)
async def list_model_qrs(request: Request, brand_id: UUID, model_id: UUID, query: Annotated[PageQuery, Query()]):
    async with brand_connection(request) as connection:
        await fetch_entry(connection, MODEL, brand_id, model_id)
        data = await qr_list(connection, query, brand_id, model_id)
    return success(request, data)


@router.post(BASE, status_code=201)
async def post_model_qr(request: Request, brand_id: UUID, model_id: UUID, session: Admin):
    key = require_idempotency_key(request, "新建二维码")
    async with brand_connection(request) as connection, connection.transaction():
        await lock_brand_admin(connection, session)
        model = await writable_model(connection, brand_id, model_id)
        row, created = await create_qr(connection, brand_id, model, session.user_id, key)
        if created:
            await write_brand_audit(connection, request.state.request_id, session, brand_id, action="model_qr_create",
                                    object_kind="model_qr_codes", object_id=row["id"], changes={"url": row["url"]})
    image_url = await run_in_threadpool(encode_qr_preview, row["url"])
    return version_response(request, {**qr_view(row), "image_url": image_url}, status_code=201 if created else 200)


@router.get(f"{ITEM}/image")
async def get_model_qr_image(request: Request, brand_id: UUID, model_id: UUID, qr_id: UUID):
    async with brand_connection(request) as connection:
        row = await one_qr(connection, brand_id, model_id, qr_id)
    return success(request, {"image_url": await run_in_threadpool(encode_qr_preview, row["url"])})


@router.get(f"{ITEM}/thumbnail")
async def get_model_qr_thumbnail(request: Request, brand_id: UUID, model_id: UUID, qr_id: UUID):
    async with brand_connection(request) as connection:
        row = await one_qr(connection, brand_id, model_id, qr_id)
    return Response(
        await run_in_threadpool(encode_qr_thumbnail, row["url"]),
        media_type="image/png", headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
    )


@router.get(f"{ITEM}/download/{{file_format}}")
async def download_model_qr(request: Request, brand_id: UUID, model_id: UUID, qr_id: UUID, file_format: Literal["png", "svg"]):
    async with brand_connection(request) as connection:
        row = await one_qr(connection, brand_id, model_id, qr_id)
    image = await run_in_threadpool(encode_qr, row["url"])
    data = image[file_format]
    await run_in_threadpool(verify_qr, file_format, data, row["url"])
    media_type = "image/png" if file_format == "png" else "image/svg+xml"
    return Response(data, media_type=media_type, headers={
        "Content-Disposition": f'attachment; filename="qr-{qr_id.hex}.{file_format}"',
        "Cache-Control": "no-store",
    })


@router.get(f"{ITEM}/content")
async def get_model_qr_content(request: Request, brand_id: UUID, model_id: UUID, qr_id: UUID):
    async with brand_connection(request) as connection, connection.transaction():
        model = await fetch_entry(connection, MODEL, brand_id, model_id)
        data = await page_view(connection, brand_id, model, await one_qr(connection, brand_id, model_id, qr_id))
    return version_response(request, data)


@router.put(f"{ITEM}/content")
async def put_model_qr_content(request: Request, brand_id: UUID, model_id: UUID, qr_id: UUID, body: ContentEdit, session: Staff):
    version = require_version(request)
    async with brand_connection(request) as connection, connection.transaction():
        await lock_actor(connection, session)
        model = await writable_model(connection, brand_id, model_id)
        row = await one_qr(connection, brand_id, model_id, qr_id, locked=True)
        match_version(version, row["version"])
        if await update_page(connection, brand_id, row, body, session.user_id):
            await write_brand_audit(connection, request.state.request_id, session, brand_id, action="model_qr_content_update",
                                    object_kind="model_qr_codes", object_id=qr_id, changes={"version": version + 1})
            row = await one_qr(connection, brand_id, model_id, qr_id)
        data = await page_view(connection, brand_id, model, row)
    return version_response(request, data)


@router.get(f"{ITEM}/preview")
async def get_model_qr_preview(request: Request, brand_id: UUID, model_id: UUID, qr_id: UUID):
    async with brand_connection(request) as connection, connection.transaction():
        model = await fetch_entry(connection, MODEL, brand_id, model_id)
        row = await one_qr(connection, brand_id, model_id, qr_id)
        document = model_document(row["source_data"])
        files = await page_files(connection, brand_id, document)
        html = await render_scan_preview(connection, brand_id, document, row["source_locale"],
                                         [item for item in files if item["available"]], page_identity(model), model_preview=True)
    return success(request, {"html": html})


@router.post(f"{ITEM}/content/preview")
async def post_model_qr_preview(request: Request, brand_id: UUID, model_id: UUID, qr_id: UUID, body: ContentPreview):
    async with brand_connection(request) as connection, connection.transaction():
        model = await fetch_entry(connection, MODEL, brand_id, model_id)
        await one_qr(connection, brand_id, model_id, qr_id)
        files = await resolve_refs(connection, brand_id, body.attachments, [], preview=True)
        html = await render_scan_preview(connection, brand_id, model_document(apply_form({}, body)),
                                         body.locale, files, page_identity(model), model_preview=True)
    return success(request, {"html": html})


async def approved_page(connection, brand_id: UUID, model: dict, row: dict) -> tuple[dict, UUID]:
    profile = await load_profile(connection, brand_id)
    theme = profile_view(profile)
    document = model_document(row["source_data"])
    locale = row["source_locale"]
    identity = {"brand_name": theme["public_name"] or profile["code"], **page_identity(model)}
    basics = visible_basic_info(document)
    files = await page_files(connection, brand_id, document)
    files = [file for file in visible_files(document, files) if file["visible"]]
    if any(not file["available"] for file in files):
        raise ApiError(409, "FILE_GRANT_REQUIRED", "公开附件中存在已不可用的文件，请先更新扫码页。")
    return {
        "identity": identity, "brand_code": profile["code"], "brand_theme": theme,
        "public_url": row["url"], "locale": locale, "required_languages": [locale], "attachments": files,
        "basic_info": basics, "page_content": project_for_page(document, basics, identity, locale),
        "qr_token": row["token"],
    }, profile["revision_id"]


@router.post(f"{ITEM}/publish", status_code=202)
async def publish_model_qr(request: Request, brand_id: UUID, model_id: UUID, qr_id: UUID, session: Admin):
    version = require_version(request)
    async with brand_connection(request) as connection, connection.transaction():
        await lock_brand_admin(connection, session)
        model = await writable_model(connection, brand_id, model_id)
        row = await one_qr(connection, brand_id, model_id, qr_id, locked=True)
        match_version(version, row["version"])
        if row["job_state"] not in {"queued", "running"}:
            approved, brand_revision_id = await approved_page(connection, brand_id, model, row)
            job_id = await queue_model_qr_job(connection, "model_qr.publish", {
                "qr_id": qr_id, "approved": approved, "brand_revision_id": brand_revision_id,
                "confirmed_by": session.user_id, "version": version,
            })
            await connection.execute("UPDATE public.model_qr_codes SET job_id = %s WHERE id = %s", (job_id, qr_id))
            await write_brand_audit(connection, request.state.request_id, session, brand_id, action="model_qr_publish",
                                    object_kind="model_qr_codes", object_id=qr_id, changes={"job_id": job_id, "version": version})
            row = await one_qr(connection, brand_id, model_id, qr_id)
    return version_response(request, qr_view(row), status_code=202)


@router.delete(ITEM)
async def delete_model_qr(request: Request, brand_id: UUID, model_id: UUID, qr_id: UUID, session: Admin):
    version = require_version(request)
    async with brand_connection(request) as connection, connection.transaction():
        await lock_brand_admin(connection, session)
        await writable_model(connection, brand_id, model_id)
        row = await one_qr(connection, brand_id, model_id, qr_id, locked=True)
        match_version(version, row["version"])
        job_id = await queue_model_qr_job(connection, "model_qr.withdraw", {"qr_id": qr_id})
        await connection.execute("""
            UPDATE public.model_qr_codes SET deleted_at = now(), job_id = %s WHERE id = %s
        """, (job_id, qr_id))
        await write_brand_audit(connection, request.state.request_id, session, brand_id, action="model_qr_delete",
                                object_kind="model_qr_codes", object_id=qr_id, changes={"url": row["url"]})
    return success(request, {"id": qr_id})
