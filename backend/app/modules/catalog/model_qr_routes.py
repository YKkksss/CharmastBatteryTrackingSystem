from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.encoders import jsonable_encoder
from psycopg.types.json import Jsonb
from pydantic import Field

from app.errors import ApiError
from app.modules.auth.permissions import lock_permissions, require_page, require_permission
from app.modules.auth.repository import StaffSession
from app.modules.catalog.batch_attachments import resolve_refs
from app.modules.catalog.batch_publication import publication_files
from app.modules.catalog.batch_publication import visible_basic_info
from app.modules.catalog.brand_profiles import load_profile, profile_view
from app.modules.catalog.brand_support import (
    brand_connection, lock_brand_admin, match_version, require_brand_admin, require_idempotency_key,
    require_version, version_response, write_brand_audit,
)
from app.modules.catalog.content_routes import ContentPreview, Staff, brand_preview_assets, preview_attachment_url, render_scan_preview
from app.modules.catalog.entry_repository import MODEL, fetch_entry, read_brand_status
from app.modules.catalog.entry_schemas import EntryInput, PageQuery
from app.modules.catalog.model_qr_repository import (
    create_qr, model_document, one_qr, page_files, page_identity, page_view, qr_list, qr_view,
    queue_model_qr_job, update_page,
)
from app.modules.catalog.product_content import apply_form, visible_files
from app.modules.catalog.product_templates import ContentEdit
from app.modules.catalog.publication_page import project_for_page, render_page
from app.modules.catalog.qr_images import encode_qr, encode_qr_preview, encode_qr_thumbnail, verify_qr
from app.responses import success


router = APIRouter(prefix="/api/v1", tags=["型号二维码"], dependencies=[Depends(require_page("page.models", "page.links"))])
Admin = Annotated[StaffSession, Depends(require_brand_admin)]
BASE = "/brands/{brand_id}/models/{model_id}/qr-codes"
ITEM = f"{BASE}/{{qr_id}}"
CreateQr = Annotated[StaffSession, Depends(require_permission("model.qr.create"))]
EditQr = Annotated[StaffSession, Depends(require_permission("model.qr.edit"))]
SubmitQr = Annotated[StaffSession, Depends(require_permission("model.qr.submit"))]


class ModelQrQuery(PageQuery):
    brand_id: UUID | None = None
    model_id: UUID | None = None


@router.get("/model-qr-codes", dependencies=[Depends(require_page("page.links"))])
async def list_all_model_qrs(request: Request, query: Annotated[ModelQrQuery, Query()], session: Staff):
    async with brand_connection(request) as connection:
        data = await qr_list(connection, query, session, request.app.state.settings.publication_review_required,
                             query.brand_id, query.model_id)
    return success(request, data)


class ModelQrDecision(EntryInput):
    decision: Literal["approve", "return"]
    reason: Annotated[str, Field(max_length=500)] = ""


def view(request: Request, row: dict, session: StaffSession) -> dict:
    return qr_view(row, session, request.app.state.settings.publication_review_required)


def check_not_pending(row: dict) -> None:
    if row["review_status"] == "pending":
        raise ApiError(409, "MODEL_QR_REVIEW_PENDING", "当前二维码正在审核，送审资料已冻结。")


async def writable_model(connection, brand_id: UUID, model_id: UUID) -> dict:
    await read_brand_status(connection, brand_id, write=True)
    model = await fetch_entry(connection, MODEL, brand_id, model_id, locked=True)
    if model["status"] != "active":
        raise ApiError(409, "STATE_CONFLICT", "当前型号已归档。")
    return model


@router.get(BASE)
async def list_model_qrs(request: Request, brand_id: UUID, model_id: UUID, query: Annotated[PageQuery, Query()], session: Staff):
    async with brand_connection(request) as connection:
        await fetch_entry(connection, MODEL, brand_id, model_id)
        data = await qr_list(connection, query, session, request.app.state.settings.publication_review_required,
                             brand_id, model_id)
    return success(request, data)


@router.post(BASE, status_code=201)
async def post_model_qr(request: Request, brand_id: UUID, model_id: UUID, session: CreateQr):
    key = require_idempotency_key(request, "新建二维码")
    async with brand_connection(request) as connection, connection.transaction():
        await lock_permissions(connection, session, "model.qr.create")
        model = await writable_model(connection, brand_id, model_id)
        row, created = await create_qr(connection, brand_id, model, session.user_id, key)
        if created:
            await write_brand_audit(connection, request.state.request_id, session, brand_id, action="model_qr_create",
                                    object_kind="model_qr_codes", object_id=row["id"], changes={"url": row["url"]})
    image_url = await run_in_threadpool(encode_qr_preview, row["url"])
    return version_response(request, {**view(request, row, session), "image_url": image_url}, status_code=201 if created else 200)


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
async def put_model_qr_content(request: Request, brand_id: UUID, model_id: UUID, qr_id: UUID, body: ContentEdit, session: EditQr):
    version = require_version(request)
    async with brand_connection(request) as connection, connection.transaction():
        await lock_permissions(connection, session, "model.qr.edit")
        model = await writable_model(connection, brand_id, model_id)
        row = await one_qr(connection, brand_id, model_id, qr_id, locked=True)
        match_version(version, row["version"])
        check_not_pending(row)
        before = row["source_data"].get("attachments", [])
        if await update_page(connection, brand_id, row, body, session.user_id,
                             max_bytes=request.app.state.settings.max_attachment_bytes):
            row = await one_qr(connection, brand_id, model_id, qr_id)
            await write_brand_audit(connection, request.state.request_id, session, brand_id, action="model_qr_content_update",
                                    object_kind="model_qr_codes", object_id=qr_id, changes={
                                        "version": row["version"],
                                        "attachments": {"before": before, "after": row["source_data"].get("attachments", [])},
                                    })
        data = await page_view(connection, brand_id, model, row)
    return version_response(request, data)


@router.get(f"{ITEM}/preview")
async def get_model_qr_preview(request: Request, brand_id: UUID, model_id: UUID, qr_id: UUID):
    async with brand_connection(request) as connection, connection.transaction():
        model = await fetch_entry(connection, MODEL, brand_id, model_id)
        row = await one_qr(connection, brand_id, model_id, qr_id)
        if row["review_status"] == "pending":
            result = await connection.execute(
                "SELECT snapshot FROM public.model_qr_reviews WHERE id = %s", (row["review_id"],),
            )
            approved = (await result.fetchone())[0]["approved"]
            assets = {
                item["slot_key"]: preview_attachment_url(item)
                for item in approved["attachments"]
            }
            if logo := approved["brand_theme"]["logo_file_id"]:
                assets["logo"] = f"/api/v1/brands/{brand_id}/profile-draft/logo-files/{logo}"
            assets.update(brand_preview_assets(approved["attachments"]))
            html = render_page({**approved, "draft_preview": True}, assets, model_preview=True).decode()
        else:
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


async def approved_page(connection, brand_id: UUID, model: dict, row: dict, file_root) -> tuple[dict, UUID]:
    profile = await load_profile(connection, brand_id)
    theme = profile_view(profile)
    document = model_document(row["source_data"])
    locale = row["source_locale"]
    identity = {"brand_name": theme["public_name"] or profile["code"], **page_identity(model)}
    basics = visible_basic_info(document)
    files = await page_files(connection, brand_id, document)
    files = [file for file in visible_files(document, files) if file["visible"]]
    files += await publication_files(connection, brand_id, profile["revision_id"], file_root, locked=True)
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
    if request.app.state.settings.publication_review_required:
        raise ApiError(409, "MODEL_QR_REVIEW_REQUIRED", "请先提交二维码审核。")
    version = require_version(request)
    async with brand_connection(request) as connection, connection.transaction():
        await lock_brand_admin(connection, session)
        model = await writable_model(connection, brand_id, model_id)
        row = await one_qr(connection, brand_id, model_id, qr_id, locked=True)
        match_version(version, row["version"])
        if row["job_state"] not in {"queued", "running"}:
            approved, brand_revision_id = await approved_page(
                connection, brand_id, model, row, request.app.state.settings.file_root,
            )
            job_id = await queue_model_qr_job(connection, "model_qr.publish", {
                "qr_id": qr_id, "approved": approved, "brand_revision_id": brand_revision_id,
                "confirmed_by": session.user_id, "version": version,
            })
            await connection.execute("UPDATE public.model_qr_codes SET job_id = %s WHERE id = %s", (job_id, qr_id))
            await write_brand_audit(connection, request.state.request_id, session, brand_id, action="model_qr_publish",
                                    object_kind="model_qr_codes", object_id=qr_id, changes={"job_id": job_id, "version": version})
            row = await one_qr(connection, brand_id, model_id, qr_id)
    return version_response(request, view(request, row, session), status_code=202)


@router.delete(ITEM)
async def delete_model_qr(request: Request, brand_id: UUID, model_id: UUID, qr_id: UUID, session: Admin):
    version = require_version(request)
    async with brand_connection(request) as connection, connection.transaction():
        await lock_brand_admin(connection, session)
        await writable_model(connection, brand_id, model_id)
        row = await one_qr(connection, brand_id, model_id, qr_id, locked=True)
        match_version(version, row["version"])
        check_not_pending(row)
        job_id = await queue_model_qr_job(connection, "model_qr.withdraw", {"qr_id": qr_id})
        await connection.execute("""
            UPDATE public.model_qr_codes SET deleted_at = now(), job_id = %s WHERE id = %s
        """, (job_id, qr_id))
        await write_brand_audit(connection, request.state.request_id, session, brand_id, action="model_qr_delete",
                                object_kind="model_qr_codes", object_id=qr_id, changes={"url": row["url"]})
    return success(request, {"id": qr_id})



@router.post(f"{ITEM}/reviews", status_code=201)
async def submit_model_qr(request: Request, brand_id: UUID, model_id: UUID, qr_id: UUID, session: SubmitQr):
    if not request.app.state.settings.publication_review_required:
        raise ApiError(409, "MODEL_QR_REVIEW_DISABLED", "当前环境由管理员直接确认发布。")
    version = require_version(request)
    async with brand_connection(request) as connection, connection.transaction():
        await lock_permissions(connection, session, "model.qr.submit")
        model = await writable_model(connection, brand_id, model_id)
        row = await one_qr(connection, brand_id, model_id, qr_id, locked=True)
        match_version(version, row["version"])
        if row["review_status"] == "pending":
            return version_response(request, view(request, row, session))
        if row["job_state"] in {"queued", "running"}:
            raise ApiError(409, "MODEL_QR_PUBLISHING", "当前二维码正在发布，请稍后重试。")
        approved, brand_revision_id = await approved_page(
            connection, brand_id, model, row, request.app.state.settings.file_root,
        )
        result = await connection.execute("""
            SELECT ARRAY(
                SELECT DISTINCT a.actor_id FROM public.audit_events a
                WHERE a.object_kind = 'model_qr_codes' AND a.object_id = %s
                    AND a.actor_id IS NOT NULL AND a.action IN ('model_qr_create', 'model_qr_content_update')
                    AND a.occurred_at > COALESCE((
                        SELECT max(decided_at) FROM public.model_qr_reviews WHERE qr_id = %s AND status = 'approved'
                    ), '-infinity'::timestamptz)
            )
        """, (str(qr_id), qr_id))
        participants = set((await result.fetchone())[0]) | {session.user_id}
        snapshot = {"qr_id": qr_id, "approved": approved, "brand_revision_id": brand_revision_id,
                    "version": version, "formal_review": True}
        result = await connection.execute("""
            INSERT INTO public.model_qr_reviews (qr_id, page_version, snapshot, participants, submitted_by)
            VALUES (%s, %s, %s, %s, %s) RETURNING id
        """, (qr_id, version, Jsonb(jsonable_encoder(snapshot)), sorted(participants), session.user_id))
        review_id = (await result.fetchone())[0]
        await write_brand_audit(connection, request.state.request_id, session, brand_id, action="model_qr_submit",
                                object_kind="model_qr_codes", object_id=qr_id, changes={"review_id": review_id})
        return version_response(request, view(request, await one_qr(connection, brand_id, model_id, qr_id), session),
                                status_code=201)


@router.post(f"{ITEM}/reviews/decision")
async def decide_model_qr(request: Request, brand_id: UUID, model_id: UUID, qr_id: UUID,
                          body: ModelQrDecision, session: Admin):
    if not request.app.state.settings.publication_review_required:
        raise ApiError(409, "MODEL_QR_REVIEW_DISABLED", "当前环境由管理员直接确认发布。")
    version = require_version(request)
    reason = body.reason.strip()
    if body.decision == "return" and not reason:
        raise ApiError(422, "MODEL_QR_REVIEW_REASON_REQUIRED", "退回时请填写原因。")
    async with brand_connection(request) as connection, connection.transaction():
        await lock_permissions(connection, session)
        await writable_model(connection, brand_id, model_id)
        row = await one_qr(connection, brand_id, model_id, qr_id, locked=True)
        match_version(version, row["version"])
        if row["review_status"] != "pending":
            raise ApiError(409, "MODEL_QR_REVIEW_NOT_PENDING", "当前二维码没有等待处理的审核。")
        if session.user_id in row["participants"]:
            raise ApiError(403, "MODEL_QR_SELF_REVIEW", "提交或编辑本轮扫码页的员工不能审批。")
        status = "approved" if body.decision == "approve" else "returned"
        result = await connection.execute("""
            UPDATE public.model_qr_reviews SET status = %s, decided_by = %s, decided_at = now(), reason = %s
            WHERE id = %s RETURNING snapshot
        """, (status, session.user_id, reason or None, row["review_id"]))
        snapshot = (await result.fetchone())[0]
        if status == "approved":
            job_id = await queue_model_qr_job(connection, "model_qr.publish", {**snapshot, "confirmed_by": session.user_id})
            await connection.execute("UPDATE public.model_qr_codes SET job_id = %s WHERE id = %s", (job_id, qr_id))
        await write_brand_audit(connection, request.state.request_id, session, brand_id, action=f"model_qr_{status}",
                                object_kind="model_qr_codes", object_id=qr_id,
                                changes={"review_id": row["review_id"]}, reason=reason or None)
        return version_response(request, view(request, await one_qr(connection, brand_id, model_id, qr_id), session))
