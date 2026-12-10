from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from pydantic import Field, StringConstraints, model_validator

from app.errors import ApiError
from app.modules.auth.permissions import lock_permissions, require_page
from app.modules.catalog.batch_review_lock import ensure_batch_review_editable
from app.modules.auth.repository import StaffSession
from app.modules.auth.routes import require_staff
from app.modules.catalog.batch_attachments import (
    BatchAttachment, BatchAttachmentsWrite, attachment_fields, draft_for_attachments, list_revision_refs, resolve_refs,
    save_batch_attachments,
)
from app.modules.catalog.batch_publication import visible_basic_info
from app.modules.catalog.brand_profiles import load_profile, profile_view
from app.modules.catalog.brand_support import brand_connection, match_version, require_idempotency_key, require_version, version_response, write_brand_audit
from app.modules.catalog.entry_repository import BATCH, MODEL, fetch_entry, read_brand_status, update_catalog_entry
from app.modules.catalog.entry_schemas import EntryInput, EntryText, FactoryModel, ModelPatch, PageQuery
from app.modules.catalog.product_content import IDENTITY, LAYOUT, PreviewProductContent, apply_form, visible_files
from app.modules.catalog.product_templates import (
    ContentEdit, ProductTemplateWrite, TemplateBinding, append_content, bind_product_template,
    create_product_template, draft_content, list_product_templates, model_content_row, model_content_source, model_content_view,
    product_template_view, update_product_template,
)
from app.modules.catalog.publication_page import IDENTITY_KEYS, project_for_page, render_page
from app.responses import success


router = APIRouter(prefix="/api/v1", tags=["产品资料模板、型号与批次草稿"], dependencies=[Depends(require_staff)])
Staff = Annotated[StaffSession, Depends(require_staff)]
BRAND = "/brands/{brand_id}"
TEMPLATES = f"{BRAND}/product-templates"
MODEL_PATH = f"{BRAND}/models/{{model_id}}"
BATCH_PATH = f"{BRAND}/batches/{{batch_id}}"


class PreviewAttachment(BatchAttachment):
    display_name: Annotated[str, StringConstraints(strip_whitespace=True, max_length=160)] = ""


class ContentPreview(ContentEdit):
    attachments: Annotated[list[PreviewAttachment], Field(max_length=100)]
    content: PreviewProductContent


class BulkBatchAttachments(BatchAttachmentsWrite):
    batch_ids: Annotated[list[UUID], Field(min_length=1, max_length=100)]


class ModelIdentityValues(EntryInput):
    factory_model: FactoryModel = ""
    brand_model: EntryText


class ModelIdentityEdit(ModelIdentityValues):
    version: Annotated[int, Field(ge=1)]


class ModelContentEdit(ContentEdit):
    model_identity: ModelIdentityEdit | None = None
    save_content: bool = True

    @model_validator(mode="after")
    def require_changes(self):
        if not self.save_content and self.model_identity is None:
            raise ValueError("请提供要保存的型号身份。")
        return self


class ModelContentPreview(ContentPreview):
    model_identity: ModelIdentityValues | None = None


@router.get("/catalog/content-layout", dependencies=[
    Depends(require_page("page.models", "page.batches", "page.templates", "page.links")),
])
async def get_content_layout(request: Request):
    return success(request, {"sections": LAYOUT, "identity": IDENTITY})


@router.get(TEMPLATES, dependencies=[Depends(require_page("page.templates"))])
async def get_templates(request: Request, brand_id: UUID, query: Annotated[PageQuery, Query()]):
    async with brand_connection(request) as connection:
        data = await list_product_templates(connection, query, brand_id)
    return success(request, data)


@router.get(f"{BRAND}/product-template-options", dependencies=[Depends(require_page("page.models", "page.templates"))])
async def get_template_options(request: Request, brand_id: UUID, query: Annotated[PageQuery, Query()]):
    async with brand_connection(request) as connection:
        data = await list_product_templates(connection, query, brand_id)
    items = [{"id": row["id"], "name": row["name"]} for row in data["items"]]
    return success(request, {**data, "items": items})


@router.get("/catalog/product-templates", dependencies=[Depends(require_page("page.templates"))])
async def get_catalog_templates(request: Request, query: Annotated[PageQuery, Query()]):
    async with brand_connection(request) as connection:
        data = await list_product_templates(connection, query)
    return success(request, data)


@router.post(TEMPLATES, status_code=201, dependencies=[Depends(require_page("page.templates"))])
async def post_template(request: Request, brand_id: UUID, body: ProductTemplateWrite, session: Staff):
    key = require_idempotency_key(request, "创建产品资料模板")
    async with brand_connection(request) as connection, connection.transaction():
        data = await create_product_template(
            connection, brand_id, body, session, request.state.request_id, key,
            max_bytes=request.app.state.settings.max_attachment_bytes,
        )
    return version_response(request, data, status_code=201)


@router.get(f"{TEMPLATES}/{{template_id}}", dependencies=[Depends(require_page("page.templates"))])
async def get_template(request: Request, brand_id: UUID, template_id: UUID):
    async with brand_connection(request) as connection, connection.transaction():
        await connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        data = await product_template_view(connection, brand_id, template_id)
    return version_response(request, data)


@router.put(f"{TEMPLATES}/{{template_id}}", dependencies=[Depends(require_page("page.templates"))])
async def put_template(request: Request, brand_id: UUID, template_id: UUID, body: ProductTemplateWrite, session: Staff):
    expected = require_version(request)
    async with brand_connection(request) as connection, connection.transaction():
        data = await update_product_template(
            connection, brand_id, template_id, body, expected, session, request.state.request_id,
            max_bytes=request.app.state.settings.max_attachment_bytes,
        )
    return version_response(request, data)


@router.put(f"{MODEL_PATH}/product-template", dependencies=[Depends(require_page("page.models"))])
async def put_model_template(request: Request, brand_id: UUID, model_id: UUID, body: TemplateBinding, session: Staff):
    expected = require_version(request)
    async with brand_connection(request) as connection, connection.transaction():
        data = await bind_product_template(connection, brand_id, model_id, body.template_id, expected, session, request.state.request_id)
    return version_response(request, data)


@router.get(f"{MODEL_PATH}/draft/content", dependencies=[Depends(require_page("page.models"))])
async def get_model_content(request: Request, brand_id: UUID, model_id: UUID):
    async with brand_connection(request) as connection, connection.transaction():
        await connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        model = await fetch_entry(connection, MODEL, brand_id, model_id)
        row = await model_content_row(connection, brand_id, model_id)
        data = await model_content_view(connection, brand_id, model, row)
    return version_response(request, data)


@router.put(f"{MODEL_PATH}/draft/content", dependencies=[Depends(require_page("page.models"))])
async def put_model_content(request: Request, brand_id: UUID, model_id: UUID, body: ModelContentEdit, session: Staff):
    expected = require_version(request)
    identity = body.model_identity
    async with brand_connection(request) as connection, connection.transaction():
        if body.save_content:
            await lock_permissions(connection, session, "model.content.edit")
        if identity is None:
            await read_brand_status(connection, brand_id, write=True)
            model = await fetch_entry(connection, MODEL, brand_id, model_id, locked=True)
        else:
            model = await update_catalog_entry(
                connection, MODEL, brand_id, model_id,
                ModelPatch(**identity.model_dump(exclude_unset=True, exclude={"version"})),
                identity.version, session, request.state.request_id,
            )
        if model["status"] != "active":
            raise ApiError(409, "STATE_CONFLICT", "当前型号资料只读。")
        row = await model_content_row(connection, brand_id, model_id, locked=True)
        match_version(expected, row["draft_version"])
        if body.save_content:
            revision_id, changed = await append_content(
                connection, brand_id, row, body, session.user_id,
                adopted=True, force=row["adopted_revision_id"] != row["id"],
                max_bytes=request.app.state.settings.max_attachment_bytes,
            )
            if changed:
                if identity is None or model["version"] == identity.version:
                    await connection.execute("""
                        UPDATE public.product_models SET lock_version = lock_version + 1,
                            updated_by = %s, updated_at = CURRENT_TIMESTAMP WHERE brand_id = %s AND id = %s
                    """, (session.user_id, brand_id, model_id))
                    model = await fetch_entry(connection, MODEL, brand_id, model_id)
                await write_brand_audit(connection, request.state.request_id, session, brand_id, action="model_content_update",
                                        object_kind="product_models", object_id=model_id,
                                        changes={"before_revision_id": row["id"], "revision_id": revision_id})
                row = await model_content_row(connection, brand_id, model_id)
        data = await model_content_view(connection, brand_id, model, row)
    return version_response(request, data)


@router.get(f"{BATCH_PATH}/draft/content", dependencies=[Depends(require_page("page.batches"))])
async def get_batch_content(request: Request, brand_id: UUID, batch_id: UUID):
    async with brand_connection(request) as connection, connection.transaction():
        await connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        batch = await fetch_entry(connection, BATCH, brand_id, batch_id)
        row = await draft_for_attachments(connection, brand_id, batch_id)
        data = {**await draft_content(connection, brand_id, row), "batch": batch}
    return version_response(request, data)


@router.put(f"{BATCH_PATH}/draft/content", dependencies=[Depends(require_page("page.batches"))])
async def put_batch_content(request: Request, brand_id: UUID, batch_id: UUID, body: ContentEdit, session: Staff):
    expected = require_version(request)
    async with brand_connection(request) as connection, connection.transaction():
        await ensure_batch_review_editable(connection, brand_id, batch_id)
        await lock_permissions(connection, session, "batch.content.edit")
        await read_brand_status(connection, brand_id, write=True)
        batch = await fetch_entry(connection, BATCH, brand_id, batch_id, locked=True)
        if batch["status"] != "active" or batch["draft_state"] not in {"draft", "returned"}:
            raise ApiError(409, "STATE_CONFLICT", "当前批次资料只读。")
        row = await draft_for_attachments(connection, brand_id, batch_id, locked=True)
        match_version(expected, row["draft_version"])
        revision_id, changed = await append_content(
            connection, brand_id, row, body, session.user_id, adopted=False, batch_session=session,
            max_bytes=request.app.state.settings.max_attachment_bytes,
        )
        if changed:
            await connection.execute("""
                UPDATE public.production_batches SET lock_version = lock_version + 1,
                    updated_by = %s, updated_at = CURRENT_TIMESTAMP WHERE brand_id = %s AND id = %s
            """, (session.user_id, brand_id, batch_id))
            await write_brand_audit(connection, request.state.request_id, session, brand_id, action="batch_content_update",
                                    object_kind="production_batches", object_id=batch_id,
                                    changes={"before_revision_id": row["id"], "revision_id": revision_id})
            row = await draft_for_attachments(connection, brand_id, batch_id)
            batch = await fetch_entry(connection, BATCH, brand_id, batch_id)
        data = {**await draft_content(connection, brand_id, row), "batch": batch}
    return version_response(request, data)


async def render_scan_preview(
    connection, brand_id: UUID, document: dict, locale: str, attachments: list[dict],
    overrides: dict | None = None, *, model_preview: bool = False,
) -> str:
    profile_row = await load_profile(connection, brand_id)
    profile = profile_view(profile_row)
    identity = {"brand_name": profile["public_name"] or profile_row["code"]}
    if not model_preview:
        identity.update(dict.fromkeys(IDENTITY_KEYS, "—"))
    if overrides:
        identity.update(overrides)
    basics = visible_basic_info(document)
    default_file_name = "附件" if locale == "zh-CN" else "Attachment"
    files = [{**item, "slot_key": str(item["slot_key"]), "display_name": item["display_name"] or default_file_name}
             for item in visible_files(document, attachments) if item["visible"]]
    assets = {item["slot_key"]: preview_attachment_url(item) for item in files}
    if profile["logo_file_id"]:
        assets["logo"] = f'/api/v1/brands/{brand_id}/profile-draft/logo-files/{profile["logo_file_id"]}'
    assets.update(brand_preview_assets(await list_revision_refs(connection, brand_id, profile_row["revision_id"])))
    approved = {"identity": identity, "brand_code": profile_row["code"], "brand_theme": profile, "locale": locale,
                "draft_preview": True,
                "basic_info": basics, "attachments": files,
                "page_content": project_for_page(document, basics, identity, locale, draft_preview=True)}
    return render_page(approved, assets, model_preview=model_preview).decode()


def preview_attachment_url(item: dict) -> str:
    return item.get("external_url") or f'/api/v1/files/{item["file_id"]}/versions/{item["file_version_id"]}/content'


def brand_preview_assets(items: list[dict]) -> dict[str, str]:
    return {item["role"]: preview_attachment_url(item) for item in items
            if item["role"] in {"logo", "favicon"} and item["available"]}


@router.post(f"{BRAND}/batches/attachments/bulk", dependencies=[Depends(require_page("page.batches", "page.files"))])
async def post_bulk_batch_attachments(request: Request, brand_id: UUID, body: BulkBatchAttachments, session: Staff):
    if not body.attachments:
        raise ApiError(422, "EMPTY_SELECTION", "请至少选择一个附件。")
    items = []
    async with brand_connection(request) as connection, connection.transaction():
        for batch_id in sorted(set(body.batch_ids)):
            draft = await draft_for_attachments(connection, brand_id, batch_id)
            current = await list_revision_refs(connection, brand_id, draft["id"])
            slots = {str(item["slot_key"]): item for item in current}
            incoming = []
            for item in body.attachments:
                existing = slots.get(str(item.slot_key))
                if existing is None:
                    incoming.append(item)
                elif BatchAttachment.model_validate(attachment_fields(existing)) != item:
                    raise ApiError(409, "ATTACHMENT_SLOT_CONFLICT", "选中的附件位置已被修改，请重新选择。")
            if len(current) + len(incoming) > 100:
                raise ApiError(422, "ATTACHMENT_COUNT_EXCEEDED", "每个批次最多可维护 100 个附件。")
            combined = BatchAttachmentsWrite(attachments=[
                *(BatchAttachment.model_validate(attachment_fields(item)) for item in current), *incoming,
            ])
            result = await save_batch_attachments(
                connection, brand_id, batch_id, combined, draft["draft_version"], session, request.state.request_id,
                max_bytes=request.app.state.settings.max_attachment_bytes,
            )
            items.append({"batch_id": batch_id, "version": result["version"]})
    return success(request, {"items": items})


async def preview_page(connection, brand_id: UUID, body: ContentPreview, overrides: dict | None = None) -> str:
    files = await resolve_refs(connection, brand_id, body.attachments, [], preview=True)
    return await render_scan_preview(connection, brand_id, apply_form({}, body), body.locale, files, overrides)


@router.get(f"{MODEL_PATH}/scan-page-preview", dependencies=[Depends(require_page("page.models"))])
async def get_model_scan_page_preview(request: Request, brand_id: UUID, model_id: UUID):
    async with brand_connection(request) as connection, connection.transaction():
        await connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        model = await fetch_entry(connection, MODEL, brand_id, model_id)
        row = await model_content_row(connection, brand_id, model_id)
        source, _ = await model_content_source(connection, brand_id, model, row)
        content = source["source_data"].get("product_content") or {}
        document = {**source["source_data"], "product_content": {
            **content,
            "basic_hidden": [*content.get("basic_hidden", []), "color", "batch_code", "manufacture_month"],
        }}
        files = await list_revision_refs(connection, brand_id, source["id"])
        html = await render_scan_preview(
            connection, brand_id, document, source["source_locale"],
            [item for item in files if item["available"]],
            {"model": model["brand_model"], "factory_model": model["factory_model"]}, model_preview=True,
        )
    return success(request, {"html": html})


@router.post(f"{BATCH_PATH}/draft/content-preview", dependencies=[Depends(require_page("page.batches"))])
async def post_batch_live_preview(request: Request, brand_id: UUID, batch_id: UUID, body: ContentPreview):
    async with brand_connection(request) as connection, connection.transaction():
        batch = await fetch_entry(connection, BATCH, brand_id, batch_id)
        html = await preview_page(connection, brand_id, body, {
            "model": batch["brand_model"], "factory_model": batch["factory_model"], "color": batch["color_name"],
            "batch_code": batch["batch_code"], "manufacture_month": batch["manufacture_month"],
        })
    return success(request, {"html": html})


@router.post(f"{MODEL_PATH}/draft/content-preview", dependencies=[Depends(require_page("page.models"))])
async def post_model_live_preview(request: Request, brand_id: UUID, model_id: UUID, body: ModelContentPreview):
    async with brand_connection(request) as connection, connection.transaction():
        model = await fetch_entry(connection, MODEL, brand_id, model_id)
        identity = {**model, **body.model_identity.model_dump(exclude_unset=True)} if body.model_identity else model
        html = await preview_page(connection, brand_id, body, {
            "model": identity["brand_model"], "factory_model": identity["factory_model"],
        })
    return success(request, {"html": html})


@router.post(f"{BRAND}/product-template-preview", dependencies=[Depends(require_page("page.templates"))])
async def post_template_live_preview(request: Request, brand_id: UUID, body: ContentPreview):
    async with brand_connection(request) as connection, connection.transaction():
        html = await preview_page(connection, brand_id, body)
    return success(request, {"html": html})
