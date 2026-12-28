from functools import partial
from hashlib import sha256
from urllib.parse import quote
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.encoders import jsonable_encoder
from psycopg.types.json import Jsonb
from pydantic import AfterValidator, Field, ValidationError
from starlette.datastructures import UploadFile

from app.errors import ApiError
from app.modules.audit_changes import qr_content_audit, translation_audit
from app.modules.auth.permissions import is_admin, lock_permissions, require_page, require_permission
from app.modules.auth.repository import StaffSession
from app.modules.catalog.batch_attachments import attachment_fields, resolve_refs
from app.modules.catalog.batch_publication import publication_files
from app.modules.catalog.batch_publication import visible_basic_info
from app.modules.catalog.brand_profiles import load_profile, profile_view
from app.modules.catalog.brand_support import (
    brand_connection, lock_brand_admin, match_version, require_brand_admin, require_idempotency_key,
    require_version, validate_display_text, version_response, write_brand_audit,
)
from app.modules.catalog.content_routes import ContentPreview, Staff, render_scan_preview
from app.modules.catalog.entry_repository import MODEL, fetch_entry, read_brand_status
from app.modules.catalog.entry_schemas import EntryInput, PageQuery
from app.modules.catalog.model_qr_copy import NamedQr, QrBasicFields, RenameQr, copy_options, copy_translations, read_source
from app.modules.catalog.model_qr_batch import BATCH_MAX_BYTES, create_rows, parse_rows, template_bytes
from app.modules.catalog.model_qr_repository import (
    allocate_name, can_cancel_review,
    check_withdrawal_idle, create_qr, existing_qr, model_document, one_qr, page_files, page_identity, page_view, qr_list,
    qr_model_options, qr_protection_reasons, qr_title_values, qr_view, queue_model_qr_job, resolve_qr_titles, update_page,
)
from app.modules.catalog.model_qr_history import snapshot_html, snapshot_locales
from app.modules.catalog.product_content import apply_form, content_image_slots, missing_required_fields, visible_files
from app.modules.catalog.product_templates import ContentEdit
from app.modules.catalog.publication_page import project_for_page
from app.modules.catalog.qr_images import (
    DEFAULT_QR_OUTPUT_SIZE, QrOutputSize, encode_qr, encode_qr_preview, encode_qr_thumbnail, qr_filename,
    read_qr_variant, verify_qr,
)
from app.modules.catalog.review_audit import review_audit_data, review_submitter_name
from app.modules.catalog.scan_content_exchange import SCAN_CONTENT_EXCHANGE_MAX_BYTES, export_scan_content, import_scan_content
from app.modules.catalog.scan_layout import ScanPageLayout, ScanTitleLayout
from app.modules.catalog.scan_templates import scan_template_revision
from app.modules.catalog.scan_translation import (
    ScanTranslationLocale, TranslationEdit, TranslationRequest, available_qr_translations, localized_projection, qr_preview_translations,
    save_translation_edit, seed_template_translations, source_units, translation_response, unit_options,
)
from app.modules.translation.engine import queue_translation, register_translation_source
from app.responses import success


router = APIRouter(prefix="/api/v1", tags=["型号二维码"])
qr_pages = APIRouter(dependencies=[Depends(require_page("page.models", "page.links"))])
Admin = Annotated[StaffSession, Depends(require_brand_admin)]
BASE = "/brands/{brand_id}/models/{model_id}/qr-codes"
ITEM = f"{BASE}/{{qr_id}}"
CreateQr = Annotated[StaffSession, Depends(require_permission("model.qr.create"))]
EditQr = Annotated[StaffSession, Depends(require_permission("model.qr.edit"))]
SubmitQr = Annotated[StaffSession, Depends(require_permission("model.qr.submit"))]


class ModelQrQuery(PageQuery):
    q: Annotated[str, Field(max_length=2048), AfterValidator(validate_display_text)] = ""
    brand_id: UUID | None = None
    model_id: UUID | None = None


class ModelQrModelOptionQuery(PageQuery):
    q: Annotated[str, Field(max_length=2048), AfterValidator(validate_display_text)] = ""
    brand_id: UUID | None = None


@qr_pages.get("/model-qr-codes", dependencies=[Depends(require_page("page.links"))])
async def list_all_model_qrs(request: Request, query: Annotated[ModelQrQuery, Query()], session: Staff):
    async with brand_connection(request) as connection:
        data = await qr_list(connection, query, session, request.app.state.settings.publication_review_required,
                             query.brand_id, query.model_id)
    return success(request, data)


@qr_pages.get("/model-qr-model-options", dependencies=[Depends(require_page("page.links"))])
async def list_model_qr_model_options(
    request: Request, query: Annotated[ModelQrModelOptionQuery, Query()], session: Staff,
):
    async with brand_connection(request) as connection:
        data = await qr_model_options(connection, query, query.brand_id)
    return success(request, data)


class ModelQrDecision(EntryInput):
    decision: Literal["approve", "return"]
    reason: Annotated[str, Field(max_length=500)] = ""
    expected_review_id: UUID | None = None


class ModelQrCancellation(EntryInput):
    expected_review_id: UUID


class ModelQrWithdrawalRequest(EntryInput):
    reason: Annotated[str, Field(min_length=1, max_length=500), AfterValidator(validate_display_text)]


class ModelQrWithdrawalDecision(ModelQrDecision):
    reason: Annotated[str, Field(max_length=500), AfterValidator(validate_display_text)] = ""
    expected_review_id: UUID


class ModelQrContentEdit(ContentEdit):
    locale: ScanTranslationLocale
    layout: ScanPageLayout | None = None
    title_overrides: ScanTitleLayout | None = None


class ModelQrContentPreview(ContentPreview):
    locale: ScanTranslationLocale
    layout: ScanPageLayout | None = None
    title_overrides: ScanTitleLayout | None = None


def view(request: Request, row: dict, session: StaffSession) -> dict:
    return qr_view(row, session, request.app.state.settings.publication_review_required)


def check_not_pending(row: dict) -> None:
    if row["review_status"] == "pending":
        raise ApiError(409, "MODEL_QR_REVIEW_PENDING", "当前二维码正在审核，送审资料已冻结。")


def check_withdrawal_available(row: dict) -> None:
    check_not_pending(row)
    check_withdrawal_idle(row)
    if row["job_state"] in {"queued", "running"} or row["export_status"] in {"queued", "running"}:
        raise ApiError(409, "MODEL_QR_JOB_IN_PROGRESS", "请等待当前二维码发布或导出完成。")


async def writable_model(connection, brand_id: UUID, model_id: UUID) -> dict:
    await read_brand_status(connection, brand_id, write=True)
    model = await fetch_entry(connection, MODEL, brand_id, model_id, locked=True)
    if model["status"] != "active":
        raise ApiError(409, "STATE_CONFLICT", "当前型号已归档。")
    return model


@qr_pages.get(BASE)
async def list_model_qrs(request: Request, brand_id: UUID, model_id: UUID, query: Annotated[PageQuery, Query()], session: Staff):
    async with brand_connection(request) as connection:
        await fetch_entry(connection, MODEL, brand_id, model_id)
        data = await qr_list(connection, query, session, request.app.state.settings.publication_review_required,
                             brand_id, model_id)
    return success(request, data)


@qr_pages.get(f"{BASE}/copy-options")
async def list_copy_options(request: Request, brand_id: UUID, model_id: UUID, session: CreateQr):
    async with brand_connection(request) as connection:
        await fetch_entry(connection, MODEL, brand_id, model_id)
        return success(request, await copy_options(connection, brand_id, model_id))


@qr_pages.patch(f"{ITEM}/name")
async def rename_qr(request: Request, brand_id: UUID, model_id: UUID, qr_id: UUID, body: RenameQr, session: EditQr):
    async with brand_connection(request) as connection, connection.transaction():
        await lock_permissions(connection, session, "model.qr.edit")
        await writable_model(connection, brand_id, model_id)
        row = await one_qr(connection, brand_id, model_id, qr_id, locked=True)
        if row["qr_name"] != body.previous_name:
            raise ApiError(409, "QR_NAME_CHANGED", "标识已被修改，请刷新后重试。")
        version = row["basic_version"]
        if body.basic_version is not None and version != body.basic_version:
            raise ApiError(409, "QR_BASIC_INFO_CHANGED", "二维码基础信息已被修改，请刷新后重试。")
        before = {key: row[key] for key in ("qr_name", *QrBasicFields.model_fields)}
        after = {**before, **body.model_dump(include=set(before), exclude_unset=True)}
        if before != after:
            if before["qr_name"] != after["qr_name"]:
                await allocate_name(connection, model_id, after["qr_name"], qr_id)
            await connection.execute("""
                UPDATE public.model_qr_codes SET qr_name = %s, requested_quantity = %s, po_number = %s, sn_code = %s,
                    basic_version = basic_version + 1 WHERE id = %s
            """, (after["qr_name"], after["requested_quantity"], after["po_number"], after["sn_code"], qr_id))
            version += 1
            await write_brand_audit(connection, request.state.request_id, session, brand_id, action="model_qr_rename",
                                    object_kind="model_qr_codes", object_id=qr_id,
                                    changes={"before": before, "after": after})
        return success(request, {**after, "basic_version": version, "created_at": row["created_at"]})


@qr_pages.get(f"{BASE}/bulk-template.xlsx")
async def download_model_qr_bulk_template(request: Request, brand_id: UUID, model_id: UUID, session: CreateQr):
    async with brand_connection(request) as connection:
        await fetch_entry(connection, MODEL, brand_id, model_id)
    return Response(
        template_bytes(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename*=UTF-8''%E4%BA%8C%E7%BB%B4%E7%A0%81%E6%89%B9%E9%87%8F%E5%88%9B%E5%BB%BA%E6%A8%A1%E6%9D%BF.xlsx"},
    )


@qr_pages.post(f"{BASE}/bulk", status_code=201)
async def post_model_qr_bulk(request: Request, brand_id: UUID, model_id: UUID, session: CreateQr):
    key = require_idempotency_key(request, "批量新建二维码")
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "multipart/form-data":
        raise ApiError(415, "UNSUPPORTED_MEDIA_TYPE", "请上传 .xlsx 文件。")
    form = await request.form(max_files=1, max_fields=1)
    file = form.get("file")
    if not isinstance(file, UploadFile):
        raise ApiError(422, "INVALID_MODEL_QR_BATCH_FILE", "请在 file 字段上传 .xlsx 文件。")
    filename = (file.filename or "").strip()
    if not filename.lower().endswith(".xlsx"):
        raise ApiError(422, "INVALID_MODEL_QR_BATCH_FILE", "请选择 .xlsx 格式的 Excel 文件。")
    data = await file.read(BATCH_MAX_BYTES + 1)
    await form.close()
    if len(data) > BATCH_MAX_BYTES:
        raise ApiError(413, "FILE_TOO_LARGE", "批量二维码 Excel 文件不能超过 10 MiB。")
    rows = parse_rows(data)
    async with brand_connection(request) as connection, connection.transaction():
        await lock_permissions(connection, session, "model.qr.create")
        model = await writable_model(connection, brand_id, model_id)

        async def audit(row, source_name):
            await write_brand_audit(
                connection, request.state.request_id, session, brand_id, action="model_qr_bulk_create",
                object_kind="model_qr_codes", object_id=row["id"], changes={
                    "qr_name": row["qr_name"], "source": source_name,
                    **{field: row[field] for field in QrBasicFields.model_fields},
                    "url": row["url"], "template_revision_id": row["template_revision_id"],
                },
            )

        created = await create_rows(
            connection, brand_id=brand_id, model=model, user_id=session.user_id,
            request_key=key, rows=rows, max_bytes=request.app.state.settings.max_attachment_bytes,
            audit=audit, page_builder=qr_translation_page,
        )
    return success(request, {"total": len(created), "items": [view(request, row, session) for row in created]}, status_code=201)


@qr_pages.post(BASE, status_code=201)
async def post_model_qr(request: Request, brand_id: UUID, model_id: UUID, session: CreateQr, body: NamedQr | None = None):
    key = require_idempotency_key(request, "新建二维码")
    async with brand_connection(request) as connection, connection.transaction():
        await lock_permissions(connection, session, "model.qr.create")
        model = await writable_model(connection, brand_id, model_id)
        limit = request.app.state.settings.max_attachment_bytes
        body = body or NamedQr()
        request_hash = sha256(body.model_dump_json().encode()).digest()
        selection = body.source
        if selection and not body.qr_name:
            raise ApiError(422, "MODEL_QR_NAME_REQUIRED", "请填写二维码标识。")
        copied, translations = None, None
        if selection and not await existing_qr(connection, brand_id, model_id, session.user_id, key, request_hash):
            copied, translations = await read_source(connection, brand_id, model_id, selection, limit)
        row, created = await create_qr(
            connection, brand_id, model, session.user_id, key, max_bytes=limit, name=body.qr_name,
            copied_page=copied, request_hash=request_hash, requested_quantity=body.requested_quantity,
            po_number=body.po_number, sn_code=body.sn_code,
        )
        if created:
            if selection:
                page = await qr_translation_page(connection, brand_id, model, row)
                await copy_translations(connection, selection.qr_id, row["id"], page, translations)
            await write_brand_audit(connection, request.state.request_id, session, brand_id, action="model_qr_create",
                                    object_kind="model_qr_codes", object_id=row["id"], changes={
                                        "qr_name": row["qr_name"], "source": jsonable_encoder(selection),
                                        **{key: row[key] for key in QrBasicFields.model_fields},
                                        "url": row["url"], "template_revision_id": row["template_revision_id"],
                                    })
    image_url = await run_in_threadpool(encode_qr_preview, row["url"])
    return version_response(request, {**view(request, row, session), "image_url": image_url}, status_code=201 if created else 200)


@qr_pages.get(f"{ITEM}/image")
async def get_model_qr_image(request: Request, brand_id: UUID, model_id: UUID, qr_id: UUID):
    async with brand_connection(request) as connection:
        row = await one_qr(connection, brand_id, model_id, qr_id)
    return success(request, {
        "image_url": await run_in_threadpool(encode_qr_preview, row["url"]),
        "generation_verification": row["generation_verification"],
    })


@qr_pages.get(f"{ITEM}/thumbnail")
async def get_model_qr_thumbnail(request: Request, brand_id: UUID, model_id: UUID, qr_id: UUID):
    async with brand_connection(request) as connection:
        row = await one_qr(connection, brand_id, model_id, qr_id)
    return Response(
        await run_in_threadpool(encode_qr_thumbnail, row["url"]),
        media_type="image/png", headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
    )


@qr_pages.get(f"{ITEM}/download/{{file_format}}")
async def download_model_qr(request: Request, brand_id: UUID, model_id: UUID, qr_id: UUID,
                            file_format: Literal["png", "svg", "pdf"],
                            session: Annotated[StaffSession, Depends(require_permission("qr.export.single"))],
                            size: QrOutputSize = DEFAULT_QR_OUTPUT_SIZE):
    async with brand_connection(request) as connection:
        row = await one_qr(connection, brand_id, model_id, qr_id)
    image = await run_in_threadpool(
        read_qr_variant, request.app.state.settings.file_root, qr_id, row.get("generation_verification"), size, file_format,
    )
    if image is None:
        image = (await run_in_threadpool(encode_qr, row["url"], size))[file_format]
    data = image
    await run_in_threadpool(verify_qr, file_format, data, row["url"])
    async with brand_connection(request) as connection, connection.transaction():
        await lock_permissions(connection, session, "qr.export.single")
        row = await one_qr(connection, brand_id, model_id, qr_id, locked=True)
        check_withdrawal_idle(row)
        await connection.execute("""
            UPDATE public.model_qr_codes SET first_downloaded_at = clock_timestamp()
            WHERE id = %s AND first_downloaded_at IS NULL
        """, (qr_id,))
    media_type = {"png": "image/png", "svg": "image/svg+xml", "pdf": "application/pdf"}[file_format]
    return Response(data, media_type=media_type, headers={
        "Content-Disposition": f"attachment; filename=qr-{qr_id.hex}.{file_format}; "
                               f"filename*=UTF-8''{quote(qr_filename(row['qr_name'], qr_id))}.{file_format}",
        "Cache-Control": "no-store",
    })


@qr_pages.get(f"{ITEM}/content")
async def get_model_qr_content(request: Request, brand_id: UUID, model_id: UUID, qr_id: UUID):
    async with brand_connection(request) as connection, connection.transaction():
        model = await fetch_entry(connection, MODEL, brand_id, model_id)
        data = await page_view(connection, brand_id, model, await one_qr(connection, brand_id, model_id, qr_id))
    return version_response(request, data)


@qr_pages.put(f"{ITEM}/content")
async def put_model_qr_content(request: Request, brand_id: UUID, model_id: UUID, qr_id: UUID, body: ModelQrContentEdit, session: EditQr):
    version = require_version(request)
    async with brand_connection(request) as connection, connection.transaction():
        await lock_permissions(connection, session, "model.qr.edit")
        model = await writable_model(connection, brand_id, model_id)
        row = await one_qr(connection, brand_id, model_id, qr_id, locked=True)
        match_version(version, row["version"])
        check_not_pending(row)
        check_withdrawal_idle(row)
        before = row
        layout = None if body.layout is None else body.layout.model_dump(exclude_none=True)
        titles = None if body.title_overrides is None else body.title_overrides.model_dump(exclude_none=True)
        if await update_page(connection, brand_id, row, body, session.user_id,
                             max_bytes=request.app.state.settings.max_attachment_bytes, layout=layout,
                             title_overrides=titles):
            row = await one_qr(connection, brand_id, model_id, qr_id)
            await sync_qr_translation_source(connection, brand_id, model, row)
            await write_brand_audit(connection, request.state.request_id, session, brand_id, action="model_qr_content_update",
                                    object_kind="model_qr_codes", object_id=qr_id, changes={
                                        "version": row["version"],
                                        **qr_content_audit(before, row),
                                    })
        data = await page_view(connection, brand_id, model, row)
    return version_response(request, data)


async def qr_translation_page(connection, brand_id: UUID, model: dict, row: dict) -> dict:
    profile = await load_profile(connection, brand_id)
    theme = profile_view(profile)
    document = model_document(row["source_data"])
    locale = row["source_locale"]
    identity = {"brand_name": theme["public_name"] or profile["code"], **page_identity(model)}
    basics = visible_basic_info(document)
    files = await page_files(connection, brand_id, document)
    files = [file for file in visible_files(document, files, row["layout"]) if file["visible"] and file["available"]]
    return {"locale": locale, "layout": row["layout"], "identity": identity, "basic_info": basics, "attachments": files,
            "page_content": project_for_page(document, basics, identity, locale, layout=row["layout"])}


async def sync_qr_translation_source(connection, brand_id: UUID, model: dict, row: dict) -> None:
    registered = await connection.execute(
        "SELECT 1 FROM public.scan_translation_sources WHERE scope = 'qr' AND subject_id = %s", (row["id"],),
    )
    if await registered.fetchone():
        page = await qr_translation_page(connection, brand_id, model, row)
        locale, units = page["locale"], source_units(page)
        await register_translation_source(connection, "qr", row["id"], locale, units, **unit_options(locale, units))


@qr_pages.get(f"{ITEM}/translations")
async def get_qr_translations(request: Request, brand_id: UUID, model_id: UUID, qr_id: UUID, session: Staff):
    async with brand_connection(request) as connection, connection.transaction():
        await connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        model = await fetch_entry(connection, MODEL, brand_id, model_id)
        row = await one_qr(connection, brand_id, model_id, qr_id)
        page = await qr_translation_page(connection, brand_id, model, row)
        data = await translation_response(connection, "qr", qr_id, page["locale"], source_units(page))
    return success(request, data)


@qr_pages.post(f"{ITEM}/translations")
@qr_pages.patch(f"{ITEM}/translations")
async def write_qr_translations(request: Request, brand_id: UUID, model_id: UUID, qr_id: UUID,
                                body: TranslationRequest | TranslationEdit, session: EditQr):
    async with brand_connection(request) as connection, connection.transaction():
        await lock_permissions(connection, session, "model.qr.edit")
        model = await writable_model(connection, brand_id, model_id)
        row = await one_qr(connection, brand_id, model_id, qr_id, locked=True)
        check_not_pending(row)
        check_withdrawal_idle(row)
        page = await qr_translation_page(connection, brand_id, model, row)
        units, locale = source_units(page), page["locale"]
        protected = tuple(value for value in page["identity"].values() if value)
        if isinstance(body, TranslationRequest) and request.method == "POST":
            if body.source_locale is not None and body.source_locale != locale:
                raise ApiError(409, "SCAN_TRANSLATION_SOURCE_CHANGED", "请先保存扫码页的原文语言。")
            inherited = 0
            if row["template_revision_id"] and not body.replace:
                revision = await scan_template_revision(connection, brand_id, row["template_revision_id"])
                if revision["translations"]:
                    inherited = await seed_template_translations(connection, row, revision, locale, units,
                                                                 body.locales, protected)
            job_id = await queue_translation(connection, "qr", qr_id, locale, units, body.locales, retry=body.retry,
                                             actor_id=session.user_id, protected_values=protected, replace=body.replace,
                                             **unit_options(locale, units))
            action = "model_qr_translation_queue"
            changes = {"job_id": job_id, "locales": body.locales, "retry": body.retry,
                       "replace": body.replace, "inherited": inherited} if (
                job_id or inherited
            ) else None
        elif isinstance(body, TranslationEdit) and request.method == "PATCH":
            before, after = await save_translation_edit(connection, "qr", qr_id, locale, units, body, protected_values=protected)
            action = "model_qr_translation_edit"
            changes = translation_audit(body.locale, before, after) if before != after else None
        else:
            raise ApiError(422, "SCAN_TRANSLATION_REQUEST", "翻译操作参数无效。")
        if changes is not None:
            await connection.execute("""
                UPDATE public.model_qr_pages SET version = version + 1, updated_at = now(), updated_by = %s
                WHERE qr_id = %s
            """, (session.user_id, qr_id))
            await write_brand_audit(connection, request.state.request_id, session, brand_id, action=action,
                                    object_kind="model_qr_codes", object_id=qr_id, changes=changes)
        data = await translation_response(connection, "qr", qr_id, locale, units)
    return success(request, data)


@qr_pages.get(f"{ITEM}/content/exchange/{{file_format}}")
async def export_model_qr_draft(request: Request, brand_id: UUID, model_id: UUID, qr_id: UUID,
                                file_format: Literal["csv", "xlsx"]):
    async with brand_connection(request) as connection, connection.transaction():
        model = await fetch_entry(connection, MODEL, brand_id, model_id)
        page = await page_view(connection, brand_id, model, await one_qr(connection, brand_id, model_id, qr_id))
    payload = {key: page[key] for key in ("locale", "basic_info", "content", "layout")}
    payload["attachments"] = [attachment_fields(item) for item in page["attachments"]]
    data = await run_in_threadpool(export_scan_content, jsonable_encoder(payload), file_format)
    media_type = "text/csv" if file_format == "csv" else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    return Response(data, media_type=media_type, headers={
        "Content-Disposition": f'attachment; filename="scan-page-{qr_id.hex}.{file_format}"',
        "Cache-Control": "private, no-store",
    })


@qr_pages.post(f"{ITEM}/content/exchange/{{file_format}}/preview")
async def import_model_qr_draft(request: Request, brand_id: UUID, model_id: UUID, qr_id: UUID,
                                file_format: Literal["csv", "xlsx"], session: EditQr):
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > SCAN_CONTENT_EXCHANGE_MAX_BYTES:
            raise ApiError(413, "SCAN_CONTENT_EXCHANGE_TOO_LARGE", "扫码页资料文件超出大小限制。")
        data.extend(chunk)
    payload = await run_in_threadpool(import_scan_content, bytes(data), file_format)
    try:
        body = ModelQrContentEdit.model_validate(payload)
    except ValidationError:
        raise ApiError(422, "SCAN_CONTENT_EXCHANGE_INVALID", "资料的字段类型或排版设置无效。") from None
    async with brand_connection(request) as connection, connection.transaction():
        await fetch_entry(connection, MODEL, brand_id, model_id)
        row = await one_qr(connection, brand_id, model_id, qr_id)
        check_not_pending(row)
        files = await resolve_refs(
            connection, brand_id, body.attachments, [], max_bytes=request.app.state.settings.max_attachment_bytes,
        )
        document = apply_form({}, body)
        if content_image_slots(document) - {file["slot_key"] for file in files if file["role"] in {"product_image", "symbol"}}:
            raise ApiError(422, "SCAN_IMAGE_REFERENCE_INVALID", "导入资料中的图片缺少对应的文件库版本。")
        hydrated = await page_files(connection, brand_id, {"attachments": files})
    return success(request, {
        **body.model_dump(mode="json", exclude={"attachments"}, exclude_none=True),
        "title_overrides": (
            body.title_overrides.model_dump(exclude_none=True) if body.title_overrides is not None
            else qr_title_values(payload.get("layout") or {})
        ),
        "attachments": [{key: value for key, value in item.items() if key not in {"storage_key", "sha256", "byte_size"}}
                        for item in hydrated],
    })


@qr_pages.get(f"{ITEM}/preview")
async def get_model_qr_preview(request: Request, brand_id: UUID, model_id: UUID, qr_id: UUID, locale: str | None = None):
    async with brand_connection(request) as connection, connection.transaction():
        model = await fetch_entry(connection, MODEL, brand_id, model_id)
        row = await one_qr(connection, brand_id, model_id, qr_id)
        if row["review_status"] == "pending":
            result = await connection.execute(
                "SELECT snapshot FROM public.model_qr_reviews WHERE id = %s", (row["review_id"],),
            )
            snapshot = (await result.fetchone())[0]
            html = snapshot_html(snapshot, brand_id, locale)
            locales = snapshot_locales(snapshot)
        else:
            document = model_document(row["source_data"])
            files = await page_files(connection, brand_id, document)
            html = await render_scan_preview(connection, brand_id, document, row["source_locale"],
                                             [item for item in files if item["available"]], page_identity(model),
                                             model_preview=True, layout=row["layout"], localize=partial(
                                                 apply_qr_preview_locale, connection, qr_id, locale,
                                             ) if locale else None)
            page = await qr_translation_page(connection, brand_id, model, row)
            locales = list(await available_qr_translations(connection, qr_id, page)) or [row["source_locale"]]
    return success(request, {"html": html, "locales": locales})


@qr_pages.post(f"{ITEM}/content/preview")
async def post_model_qr_preview(request: Request, brand_id: UUID, model_id: UUID, qr_id: UUID,
                                body: ModelQrContentPreview, locale: str | None = None):
    async with brand_connection(request) as connection, connection.transaction():
        model = await fetch_entry(connection, MODEL, brand_id, model_id)
        row = await one_qr(connection, brand_id, model_id, qr_id)
        files = await resolve_refs(connection, brand_id, body.attachments, [], preview=True)
        layout, _ = await resolve_qr_titles(
            connection, brand_id, row,
            None if body.layout is None else body.layout.model_dump(exclude_none=True),
            None if body.title_overrides is None else body.title_overrides.model_dump(exclude_none=True),
        )
        html = await render_scan_preview(connection, brand_id, model_document(apply_form({}, body)),
                                         body.locale, files, page_identity(model), model_preview=True, layout=layout,
                                         localize=partial(apply_qr_preview_locale, connection, qr_id, locale) if locale else None)
    return success(request, {"html": html})


async def apply_qr_preview_locale(connection, qr_id: UUID, locale: str, page: dict) -> dict:
    return await qr_preview_translations(connection, qr_id, page, locale)


async def approved_page(connection, brand_id: UUID, model: dict, row: dict, file_root, *,
                        require_english: bool) -> tuple[dict, UUID]:
    profile = await load_profile(connection, brand_id)
    theme = profile_view(profile)
    document = model_document(row["source_data"])
    locale = row["source_locale"]
    identity = {"brand_name": theme["public_name"] or profile["code"], **page_identity(model)}
    basics = visible_basic_info(document)
    files = await page_files(connection, brand_id, document)
    files = [file for file in visible_files(document, files, row["layout"]) if file["visible"]]
    missing = missing_required_fields(document, basics, identity, locale, row["layout"], files)
    if missing:
        raise ApiError(422, "SCAN_REQUIRED_FIELDS", "请填写公开时必填的资料。", details={"fields": missing})
    approved = {
        "identity": identity, "brand_code": profile["code"], "brand_theme": theme,
        "public_url": row["url"], "locale": locale, "required_languages": [locale], "attachments": files,
        "basic_info": basics, "page_content": project_for_page(document, basics, identity, locale, layout=row["layout"]),
        "qr_token": row["token"], "layout": row["layout"], "template_revision_id": row["template_revision_id"],
        "title_format": 1,
    }
    selected = await connection.execute("""
        SELECT 1 FROM public.scan_translation_sources WHERE scope = 'qr' AND subject_id = %s
        FOR UPDATE
    """, (row["id"],))
    multilingual = await selected.fetchone() or require_english or locale not in {"en", "zh-CN"}
    if multilingual:
        progress = await translation_response(connection, "qr", row["id"], locale, source_units(approved))
        ready = {language["locale"] for language in progress["languages"] if language["status"] in {"source", "ready"}}
        details = {"languages": [
            {key: language[key] for key in ("locale", "status", "done", "total")}
            for language in progress["languages"] if language["locale"] not in ready
        ]}
        if any(language["status"] in {"queued", "running"} for language in progress["languages"]):
            raise ApiError(409, "SCAN_TRANSLATION_RUNNING", "请等当前翻译任务完成后再提交。", details=details)
        if locale not in ready:
            raise ApiError(409, "SCAN_TRANSLATION_SOURCE_REQUIRED", "请完成原文语言下的预设标题和公共文案翻译。",
                           details=details)
        if "en" not in ready:
            raise ApiError(409, "SCAN_TRANSLATION_ENGLISH_REQUIRED", "发布多语言页面需要准备完整的英语译文。",
                           details=details)
        translations = {target: localized_projection(approved, progress["units"][target]) for target in ready}
        approved["translations"] = translations
        approved["required_languages"] = [locale, *sorted(translations.keys() - {locale})]
        approved["translation_progress"] = progress["languages"]
    files += await publication_files(connection, brand_id, profile["revision_id"], file_root, locked=True)
    if any(not file["available"] for file in files):
        raise ApiError(409, "FILE_GRANT_REQUIRED", "公开附件中存在已不可用的文件，请先更新扫码页。")
    return approved, profile["revision_id"]


@qr_pages.post(f"{ITEM}/publish", status_code=202)
async def publish_model_qr(request: Request, brand_id: UUID, model_id: UUID, qr_id: UUID, session: Admin):
    if request.app.state.settings.publication_review_required:
        raise ApiError(409, "MODEL_QR_REVIEW_REQUIRED", "请先提交二维码审核。")
    version = require_version(request)
    async with brand_connection(request) as connection, connection.transaction():
        await lock_brand_admin(connection, session)
        model = await writable_model(connection, brand_id, model_id)
        row = await one_qr(connection, brand_id, model_id, qr_id, locked=True)
        match_version(version, row["version"])
        check_withdrawal_idle(row)
        if row["job_state"] not in {"queued", "running"}:
            approved, brand_revision_id = await approved_page(
                connection, brand_id, model, row, request.app.state.settings.file_root, require_english=False,
            )
            job_id = await queue_model_qr_job(connection, "model_qr.publish", {
                "qr_id": qr_id, "approved": approved, "brand_revision_id": brand_revision_id,
                "confirmed_by": session.user_id, "version": version, "copy_document": row["source_data"],
            })
            await connection.execute("UPDATE public.model_qr_codes SET job_id = %s WHERE id = %s", (job_id, qr_id))
            await write_brand_audit(connection, request.state.request_id, session, brand_id, action="model_qr_publish",
                                    object_kind="model_qr_codes", object_id=qr_id, changes={"job_id": job_id, "version": version})
            row = await one_qr(connection, brand_id, model_id, qr_id)
    return version_response(request, view(request, row, session), status_code=202)


@qr_pages.post(f"{ITEM}/publication-jobs/{{job_id}}/retry", status_code=202)
async def retry_model_qr_publication(
    request: Request, brand_id: UUID, model_id: UUID, qr_id: UUID, job_id: UUID, session: Admin,
):
    key = f"model_qr.publish.retry:{job_id}"
    async with brand_connection(request) as connection, connection.transaction():
        await lock_brand_admin(connection, session)
        await writable_model(connection, brand_id, model_id)
        row = await one_qr(connection, brand_id, model_id, qr_id, locked=True)
        result = await connection.execute("""
            SELECT id FROM public.background_jobs
            WHERE idempotency_key = %s AND kind = 'model_qr.publish' AND payload->>'qr_id' = %s
        """, (key, str(qr_id)))
        if existing := await result.fetchone():
            retry_id = existing[0]
        else:
            check_withdrawal_idle(row)
            if row["retryable_publication_job_id"] != job_id:
                raise ApiError(409, "MODEL_QR_PUBLICATION_NOT_RETRYABLE", "请重试当前已通过审核且发布失败的任务。")
            result = await connection.execute("""
                SELECT payload, last_error FROM public.background_jobs
                WHERE id = %s AND state = 'failed' FOR UPDATE
            """, (job_id,))
            source = await result.fetchone()
            if source is None:
                raise ApiError(409, "MODEL_QR_PUBLICATION_NOT_RETRYABLE", "请重试当前已通过审核且发布失败的任务。")
            payload, last_error = source
            retry_id = await queue_model_qr_job(
                connection, "model_qr.publish", payload, idempotency_key=key,
            )
            await connection.execute("UPDATE public.model_qr_codes SET job_id = %s WHERE id = %s", (retry_id, qr_id))
            await write_brand_audit(
                connection, request.state.request_id, session, brand_id, action="model_qr_publication_retry",
                object_kind="model_qr_codes", object_id=qr_id,
                changes={
                    "failed_job_id": job_id, "job_id": retry_id, "review_id": row["review_id"],
                    "version": payload["version"], "last_error": last_error,
                },
            )
    return success(request, {"job_id": retry_id, "failed_job_id": job_id}, status_code=202)


@qr_pages.delete(ITEM)
async def delete_model_qr(request: Request, brand_id: UUID, model_id: UUID, qr_id: UUID, session: Admin):
    version = require_version(request)
    async with brand_connection(request) as connection, connection.transaction():
        await lock_brand_admin(connection, session)
        await writable_model(connection, brand_id, model_id)
        row = await one_qr(connection, brand_id, model_id, qr_id, locked=True)
        match_version(version, row["version"])
        check_withdrawal_available(row)
        if qr_protection_reasons(row):
            raise ApiError(409, "MODEL_QR_WITHDRAWAL_REVIEW_REQUIRED", "该二维码已公开、导出或下载，请申请撤下审核。")
        job_id = await queue_model_qr_job(connection, "model_qr.withdraw", {"qr_id": qr_id})
        await connection.execute("""
            UPDATE public.model_qr_codes SET deleted_at = now(), job_id = %s WHERE id = %s
        """, (job_id, qr_id))
        await write_brand_audit(connection, request.state.request_id, session, brand_id, action="model_qr_delete",
                                object_kind="model_qr_codes", object_id=qr_id, changes={"url": row["url"]})
    return success(request, {"id": qr_id})


@qr_pages.post(f"{ITEM}/withdrawal-reviews", status_code=201)
async def submit_model_qr_withdrawal(request: Request, brand_id: UUID, model_id: UUID, qr_id: UUID,
                                   body: ModelQrWithdrawalRequest, session: SubmitQr):
    version = require_version(request)
    reason = body.reason.strip()
    if not reason:
        raise ApiError(422, "MODEL_QR_WITHDRAWAL_REASON_REQUIRED", "请填写撤下原因。")
    async with brand_connection(request) as connection, connection.transaction():
        await lock_permissions(connection, session, "model.qr.submit")
        await writable_model(connection, brand_id, model_id)
        row = await one_qr(connection, brand_id, model_id, qr_id, locked=True)
        match_version(version, row["version"])
        check_withdrawal_available(row)
        protection_reasons = qr_protection_reasons(row)
        if not protection_reasons and is_admin(session.role):
            raise ApiError(409, "MODEL_QR_WITHDRAWAL_REVIEW_NOT_REQUIRED", "未公开、未导出也未下载的二维码可以直接删除。")
        snapshot = {
            "base_release_id": row["published_release_id"], "brand_name": row["brand_name"],
            "model_name": row["model_name"], "url": row["url"], "qr_token": row["token"],
            "protection_reasons": protection_reasons,
        }
        result = await connection.execute("""
            INSERT INTO public.model_qr_withdrawal_reviews (qr_id, page_version, snapshot, request_reason, submitted_by)
            VALUES (%s, %s, %s, %s, %s) RETURNING id
        """, (qr_id, version, Jsonb(jsonable_encoder(snapshot)), reason, session.user_id))
        review_id = (await result.fetchone())[0]
        await write_brand_audit(
            connection, request.state.request_id, session, brand_id, action="model_qr_withdraw_submit",
            object_kind="model_qr_codes", object_id=qr_id, reason=reason, changes={
                **snapshot, **review_audit_data(review_id, "pending", session.user_id, session.display_name),
                "model_id": model_id, "operation": "withdrawal",
            },
        )
        row = await one_qr(connection, brand_id, model_id, qr_id)
    return version_response(request, view(request, row, session), status_code=201)


@router.post(f"{ITEM}/withdrawal-reviews/decision", dependencies=[Depends(require_page("page.reviews"))])
async def decide_model_qr_withdrawal(request: Request, brand_id: UUID, model_id: UUID, qr_id: UUID,
                                    body: ModelQrWithdrawalDecision, session: Admin):
    version = require_version(request)
    reason = body.reason
    if body.decision == "return" and not reason:
        raise ApiError(422, "MODEL_QR_WITHDRAWAL_REASON_REQUIRED", "退回时请填写原因。")
    async with brand_connection(request) as connection, connection.transaction():
        await lock_brand_admin(connection, session)
        await writable_model(connection, brand_id, model_id)
        row = await one_qr(connection, brand_id, model_id, qr_id, locked=True)
        match_version(version, row["version"])
        review_id = body.expected_review_id
        if row["withdrawal_review_status"] != "pending" or row["withdrawal_review_id"] != review_id:
            raise ApiError(409, "MODEL_QR_WITHDRAWAL_REVIEW_CONFLICT", "当前撤下审核已变更，请重新核对后处理。")
        if row["withdrawal_submitted_by"] == session.user_id:
            raise ApiError(403, "MODEL_QR_WITHDRAWAL_SELF_REVIEW", "提交撤下申请的人员不能审批。")
        status = "approved" if body.decision == "approve" else "returned"
        result = await connection.execute("""
            UPDATE public.model_qr_withdrawal_reviews SET status = %s, decided_by = %s, decided_at = now(), reason = %s
            WHERE id = %s AND page_version = %s RETURNING snapshot, submitted_by
        """, (status, session.user_id, reason or None, review_id, version))
        review = await result.fetchone()
        if review is None:
            raise ApiError(409, "MODEL_QR_WITHDRAWAL_REVIEW_CONFLICT", "送审时的扫码页版本已变更。")
        snapshot, submitted_by = review
        job_id = None
        if status == "approved":
            if snapshot["base_release_id"] != jsonable_encoder(row["published_release_id"]):
                raise ApiError(409, "MODEL_QR_RELEASE_CONFLICT", "当前公开版本已变更，请重新核对。")
            job_id = await queue_model_qr_job(connection, "model_qr.withdraw", {
                "qr_id": qr_id, "withdrawal_review_id": review_id,
            })
            await connection.execute("UPDATE public.model_qr_codes SET job_id = %s WHERE id = %s", (job_id, qr_id))
        submitted_name = await review_submitter_name(
            connection, "model_qr_codes", qr_id, "model_qr_withdraw_submit", review_id, submitted_by,
        )
        await write_brand_audit(
            connection, request.state.request_id, session, brand_id, action=f"model_qr_withdraw_{status}",
            object_kind="model_qr_codes", object_id=qr_id, reason=reason or None, changes={
                **snapshot, **review_audit_data(review_id, status, submitted_by, submitted_name, reviewer=session),
                "model_id": model_id, "operation": "withdrawal", "job_id": job_id,
            },
        )
        row = await one_qr(connection, brand_id, model_id, qr_id)
    return version_response(request, view(request, row, session))


@qr_pages.post(f"{ITEM}/reviews", status_code=201)
async def submit_model_qr(request: Request, brand_id: UUID, model_id: UUID, qr_id: UUID, session: SubmitQr):
    if not request.app.state.settings.publication_review_required:
        raise ApiError(409, "MODEL_QR_REVIEW_DISABLED", "当前环境由管理员直接确认发布。")
    version = require_version(request)
    async with brand_connection(request) as connection, connection.transaction():
        await lock_permissions(connection, session, "model.qr.submit")
        model = await writable_model(connection, brand_id, model_id)
        row = await one_qr(connection, brand_id, model_id, qr_id, locked=True)
        match_version(version, row["version"])
        check_withdrawal_idle(row)
        if row["review_status"] == "pending":
            return version_response(request, view(request, row, session))
        if row["job_state"] in {"queued", "running"}:
            raise ApiError(409, "MODEL_QR_PUBLISHING", "当前二维码正在发布，请稍后重试。")
        approved, brand_revision_id = await approved_page(
            connection, brand_id, model, row, request.app.state.settings.file_root, require_english=True,
        )
        result = await connection.execute("""
            SELECT ARRAY(
                SELECT DISTINCT a.actor_id FROM public.audit_events a
                WHERE a.object_kind = 'model_qr_codes' AND a.object_id = %s
                    AND a.actor_id IS NOT NULL AND a.action IN (
                        'model_qr_create', 'model_qr_content_update', 'model_qr_translation_queue', 'model_qr_translation_edit'
                    )
                    AND a.occurred_at > COALESCE((
                        SELECT max(decided_at) FROM public.model_qr_reviews WHERE qr_id = %s AND status = 'approved'
                    ), '-infinity'::timestamptz)
            )
        """, (str(qr_id), qr_id))
        participants = set((await result.fetchone())[0]) | {session.user_id}
        snapshot = {"qr_id": qr_id, "approved": approved, "brand_revision_id": brand_revision_id,
                    "copy_document": row["source_data"],
                    "version": version, "formal_review": True, "base_release_id": row["published_release_id"]}
        result = await connection.execute("""
            INSERT INTO public.model_qr_reviews (qr_id, page_version, snapshot, participants, submitted_by)
            VALUES (%s, %s, %s, %s, %s) RETURNING id
        """, (qr_id, version, Jsonb(jsonable_encoder(snapshot)), sorted(participants), session.user_id))
        review_id = (await result.fetchone())[0]
        await write_brand_audit(
            connection, request.state.request_id, session, brand_id, action="model_qr_submit",
            object_kind="model_qr_codes", object_id=qr_id, changes={
                **review_audit_data(review_id, "pending", session.user_id, session.display_name),
                "model_id": model_id, "model_name": approved["identity"]["model"], "qr_token": row["token"],
                "page_version": version, "before_release_id": row["published_release_id"],
            },
        )
        return version_response(request, view(request, await one_qr(connection, brand_id, model_id, qr_id), session),
                                status_code=201)


@qr_pages.post(f"{ITEM}/reviews/cancel")
async def cancel_model_qr_review(request: Request, brand_id: UUID, model_id: UUID, qr_id: UUID,
                                 body: ModelQrCancellation, session: SubmitQr):
    return await finish_model_qr_review(request, brand_id, model_id, qr_id, session,
                                        body.expected_review_id, "cancelled")


@router.post(f"{ITEM}/reviews/decision", dependencies=[Depends(require_page("page.reviews"))])
async def decide_model_qr(request: Request, brand_id: UUID, model_id: UUID, qr_id: UUID,
                          body: ModelQrDecision, session: Admin):
    if not request.app.state.settings.publication_review_required:
        raise ApiError(409, "MODEL_QR_REVIEW_DISABLED", "当前环境由管理员直接确认发布。")
    reason = body.reason.strip()
    if body.decision == "return" and not reason:
        raise ApiError(422, "MODEL_QR_REVIEW_REASON_REQUIRED", "退回时请填写原因。")
    status = "approved" if body.decision == "approve" else "returned"
    return await finish_model_qr_review(request, brand_id, model_id, qr_id, session,
                                        body.expected_review_id, status, reason)


async def finish_model_qr_review(request: Request, brand_id: UUID, model_id: UUID, qr_id: UUID,
                                 session: StaffSession, expected_review_id: UUID | None,
                                 status: Literal["approved", "returned", "cancelled"], reason: str = ""):
    version = require_version(request)
    async with brand_connection(request) as connection, connection.transaction():
        if status == "cancelled":
            await lock_permissions(connection, session, "model.qr.submit")
        else:
            await lock_permissions(connection, session)
        await writable_model(connection, brand_id, model_id)
        row = await one_qr(connection, brand_id, model_id, qr_id, locked=True)
        match_version(version, row["version"])
        if row["review_status"] != "pending":
            raise ApiError(409, "MODEL_QR_REVIEW_NOT_PENDING", "当前二维码没有等待处理的审核。")
        if expected_review_id is not None and expected_review_id != row["review_id"]:
            raise ApiError(409, "MODEL_QR_REVIEW_CONFLICT", "当前审核轮次已变更，请重新核对后再处理。")
        if status == "cancelled":
            if not can_cancel_review(row, session):
                raise ApiError(403, "MODEL_QR_CANCEL_FORBIDDEN", "只有本次提交人或管理员可以撤销审核。")
        elif session.user_id in row["participants"]:
            raise ApiError(403, "MODEL_QR_SELF_REVIEW", "提交或编辑本轮扫码页的员工不能审批。")
        if expected_review_id is None:
            prior = await connection.execute("""
                SELECT 1 FROM public.model_qr_reviews
                WHERE qr_id = %s AND page_version = %s AND status = 'cancelled' LIMIT 1
            """, (qr_id, version))
            if await prior.fetchone():
                raise ApiError(409, "MODEL_QR_REVIEW_CONFLICT", "本版资料曾撤销送审，请刷新并核对最新申请。")
        review_id = row["review_id"]
        result = await connection.execute("""
            UPDATE public.model_qr_reviews SET status = %s, decided_by = %s, decided_at = now(), reason = %s
            WHERE id = %s AND qr_id = %s AND page_version = %s AND status = 'pending'
            RETURNING snapshot, submitted_by
        """, (status, session.user_id, reason or None, review_id, qr_id, version))
        review = await result.fetchone()
        if review is None:
            raise ApiError(409, "MODEL_QR_REVIEW_CONFLICT", "当前审核轮次已变更，请刷新后重试。")
        snapshot, submitted_by = review
        submitted_name = await review_submitter_name(
            connection, "model_qr_codes", qr_id, "model_qr_submit", review_id, submitted_by,
        )
        job_id = None
        if status == "approved":
            job_id = await queue_model_qr_job(connection, "model_qr.publish", {
                **snapshot, "confirmed_by": session.user_id, "review_id": review_id, "submitted_by": submitted_by,
            })
            await connection.execute("UPDATE public.model_qr_codes SET job_id = %s WHERE id = %s", (job_id, qr_id))
        await write_brand_audit(
            connection, request.state.request_id, session, brand_id, action=f"model_qr_{status}",
            object_kind="model_qr_codes", object_id=qr_id, reason=reason or None, changes={
                **review_audit_data(review_id, status, submitted_by, submitted_name, reviewer=session),
                "model_id": model_id, "model_name": snapshot["approved"]["identity"]["model"], "qr_token": row["token"],
                "page_version": version, "before_release_id": row["published_release_id"], "job_id": job_id,
            },
        )
        return version_response(request, view(request, await one_qr(connection, brand_id, model_id, qr_id), session))


router.include_router(qr_pages)
