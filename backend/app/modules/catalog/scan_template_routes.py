from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from psycopg.rows import dict_row
from pydantic import AfterValidator, StrictBool, StringConstraints

from app.errors import ApiError
from app.modules.auth.permissions import check_pages, lock_permissions, require_page, require_permission
from app.modules.auth.repository import StaffSession
from app.modules.auth.routes import require_staff
from app.modules.catalog.batch_review import BatchReviewQuery
from app.modules.catalog.bulk_validation import calculate_digest
from app.modules.catalog.brand_support import (
    brand_connection, require_brand_admin, require_version, validate_display_text, version_response,
)
from app.modules.catalog.content_routes import render_scan_preview
from app.modules.catalog.entry_content import with_basic_info
from app.modules.catalog.entry_repository import read_brand_status, resource_not_found
from app.modules.catalog.entry_schemas import EntryInput
from app.modules.catalog.model_qr_repository import model_document, page_files, page_identity
from app.modules.catalog.named_scan_templates import (
    create_template, decide_template_review, legacy_template_id, legacy_template_view, list_template_reviews, list_templates,
    lock_template, named_template, restore_template, save_template, submit_template_review, template_review_impact, template_view,
)
from app.modules.catalog.product_content import NUMBERED_SECTIONS, ProductContent
from app.modules.catalog.scan_layout import BrandScanLayout, apply_default_sections, brand_template_layout, page_layout
from app.modules.catalog.scan_templates import list_scan_template_revisions, scan_template_revision
from app.modules.catalog.scan_title import scan_title_has_fields
from app.responses import success


router = APIRouter(prefix="/brands/{brand_id}/scan-template", tags=["品牌扫码页模板"], dependencies=[Depends(require_page("page.brands"))])
review_router = APIRouter(prefix="/api/v1", tags=["品牌扫码页模板审核"])
Staff = Annotated[StaffSession, Depends(require_staff)]
Editor = Annotated[StaffSession, Depends(require_permission("brand.draft.edit"))]
Admin = Annotated[StaffSession, Depends(require_brand_admin)]
ReviewReader = Annotated[StaffSession, Depends(require_page("page.reviews"))]


class TemplateWrite(EntryInput):
    layout: BrandScanLayout


class TemplateCreate(TemplateWrite):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80), AfterValidator(validate_display_text)]


class TemplateReview(EntryInput):
    operation: Literal["content", "activate", "delete"]
    activate_on_approval: StrictBool = False
    impact_digest: Annotated[str, StringConstraints(pattern="^[0-9a-f]{64}$")] | None = None


class TemplatePreview(TemplateWrite):
    sample_qr_id: UUID | None = None


class TemplateRevisionPreview(EntryInput):
    sample_qr_id: UUID | None = None


class TemplateRestore(EntryInput):
    replace_draft: bool = False


class TemplateDecision(EntryInput):
    decision: Literal["approve", "return"]
    reason: Annotated[str, StringConstraints(max_length=500), AfterValidator(validate_display_text)] = ""


@router.get("")
async def get_scan_template(request: Request, brand_id: UUID, session: Staff):
    async with brand_connection(request) as connection:
        await read_brand_status(connection, brand_id)
        row = await named_template(connection, brand_id, await legacy_template_id(connection, brand_id))
    return version_response(request, legacy_template_view(row, session))


@router.put("")
async def put_scan_template(request: Request, brand_id: UUID, body: TemplateWrite, session: Editor):
    return await save_template_reply(request, brand_id, None, body, session)


@router.post("/reviews", status_code=201)
async def post_scan_template_review(request: Request, brand_id: UUID, session: Editor):
    return await submit_template_reply(request, brand_id, None, TemplateReview(operation="content", activate_on_approval=True), session)


@router.post("/reviews/decision")
async def post_scan_template_decision(request: Request, brand_id: UUID, body: TemplateDecision, session: Admin):
    return await decide_template_reply(request, brand_id, None, None, body, session)


@router.get("/revisions")
async def get_scan_template_revisions(request: Request, brand_id: UUID, session: Staff):
    async with brand_connection(request) as connection:
        await read_brand_status(connection, brand_id)
        items = await list_scan_template_revisions(connection, brand_id, await legacy_template_id(connection, brand_id))
    return success(request, {"items": items})


@router.post("/revisions/{revision_id}/restore")
async def post_scan_template_restore(request: Request, brand_id: UUID, revision_id: UUID, body: TemplateRestore, session: Editor):
    return await restore_template_reply(request, brand_id, None, revision_id, body, session)


@router.get("/templates")
async def get_named_scan_templates(request: Request, brand_id: UUID, session: Staff):
    async with brand_connection(request) as connection:
        await read_brand_status(connection, brand_id)
        items = await list_templates(connection, brand_id)
    return success(request, {"items": [template_view(item, session) for item in items]})


@router.get("/review-impact")
async def get_template_review_impact(
    request: Request, brand_id: UUID, operation: Literal["content", "activate", "delete"], session: Editor,
    activate_on_approval: bool = False,
):
    if activate_on_approval and operation != "content":
        raise ApiError(422, "SCAN_TEMPLATE_ACTIVATION_OPTION_INVALID", "仅提交模板内容审核时可以申请审核通过后启用。")
    async with brand_connection(request) as connection:
        impact = await template_review_impact(connection, brand_id, operation, activate_on_approval)
    return success(request, {"impact": impact, "digest": calculate_digest(impact)})


@router.get("/templates/{template_id}")
async def get_named_scan_template(request: Request, brand_id: UUID, template_id: UUID, session: Staff):
    async with brand_connection(request) as connection:
        await read_brand_status(connection, brand_id)
        row = await named_template(connection, brand_id, template_id)
    return version_response(request, template_view(row, session))


@router.post("/templates", status_code=201)
async def post_named_scan_template(request: Request, brand_id: UUID, body: TemplateCreate, session: Editor):
    async with brand_connection(request) as connection, connection.transaction():
        await lock_permissions(connection, session, "brand.draft.edit")
        row = await create_template(connection, brand_id, body.name, body.layout.model_dump(exclude_none=True),
                                    session, request.state.request_id)
    return version_response(request, template_view(row, session), status_code=201)


@router.put("/templates/{template_id}")
async def put_named_scan_template(request: Request, brand_id: UUID, template_id: UUID, body: TemplateWrite, session: Editor):
    return await save_template_reply(request, brand_id, template_id, body, session)


@router.post("/templates/{template_id}/reviews", status_code=201)
async def post_named_scan_template_review(request: Request, brand_id: UUID, template_id: UUID, body: TemplateReview, session: Editor):
    return await submit_template_reply(request, brand_id, template_id, body, session)


@router.post("/templates/{template_id}/reviews/{review_id}/decision")
async def post_named_scan_template_decision(
    request: Request, brand_id: UUID, template_id: UUID, review_id: UUID, body: TemplateDecision, session: Admin,
):
    return await decide_template_reply(request, brand_id, template_id, review_id, body, session)


@router.get("/templates/{template_id}/revisions")
async def get_named_scan_template_revisions(request: Request, brand_id: UUID, template_id: UUID, session: Staff):
    async with brand_connection(request) as connection:
        await read_brand_status(connection, brand_id)
        await named_template(connection, brand_id, template_id)
        items = await list_scan_template_revisions(connection, brand_id, template_id)
    return success(request, {"items": items})


@router.post("/templates/{template_id}/revisions/{revision_id}/restore")
async def post_named_scan_template_restore(
    request: Request, brand_id: UUID, template_id: UUID, revision_id: UUID, body: TemplateRestore, session: Editor,
):
    return await restore_template_reply(request, brand_id, template_id, revision_id, body, session)


@review_router.get("/scan-template-reviews")
async def get_scan_template_reviews(request: Request, query: Annotated[BatchReviewQuery, Query()], session: ReviewReader):
    async with brand_connection(request) as connection, connection.transaction():
        await connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        data = await list_template_reviews(connection, query, session)
    return success(request, data)


@review_router.get("/scan-template-reviews/{review_id}/impact")
async def get_frozen_template_review_impact(
    request: Request, review_id: UUID, session: Annotated[StaffSession, Depends(require_page("page.reviews", "page.brands"))],
):
    async with brand_connection(request) as connection:
        result = await connection.execute("""
            SELECT impact_snapshot FROM public.brand_scan_template_reviews WHERE id = %s
        """, (review_id,))
        row = await result.fetchone()
    if row is None:
        raise resource_not_found()
    return success(request, {"impact": row[0]})


def write_reply(request: Request, template_id: UUID | None, updated: dict, session: StaffSession, status_code: int = 200):
    view = template_view if template_id is not None else legacy_template_view
    return version_response(request, view(updated, session), status_code=status_code)


async def save_template_reply(
    request: Request, brand_id: UUID, template_id: UUID | None, body: TemplateWrite, session: StaffSession,
):
    version = require_version(request)
    async with brand_connection(request) as connection, connection.transaction():
        await lock_permissions(connection, session, "brand.draft.edit")
        row = await lock_template(connection, brand_id, template_id, version)
        await save_template(connection, row, body.layout.model_dump(exclude_none=True), session, request.state.request_id)
        updated = await named_template(connection, brand_id, row["id"])
    return write_reply(request, template_id, updated, session)


async def submit_template_reply(
    request: Request, brand_id: UUID, template_id: UUID | None, body: TemplateReview, session: StaffSession,
):
    version = require_version(request)
    if body.activate_on_approval and body.operation != "content":
        raise ApiError(422, "SCAN_TEMPLATE_ACTIVATION_OPTION_INVALID", "仅提交模板内容审核时可以申请审核通过后启用。")
    async with brand_connection(request) as connection, connection.transaction():
        await lock_permissions(connection, session, "brand.draft.edit")
        row = await lock_template(connection, brand_id, template_id, version)
        submitted = await submit_template_review(connection, row, body.operation, body.activate_on_approval,
                                                 session, request.state.request_id, body.impact_digest)
        updated = await named_template(connection, brand_id, row["id"])
    return write_reply(request, template_id, updated, session, 201 if submitted else 200)


async def decide_template_reply(
    request: Request, brand_id: UUID, template_id: UUID | None, review_id: UUID | None, body: TemplateDecision, session: StaffSession,
):
    version = require_version(request)
    approved = body.decision == "approve"
    if not approved and not body.reason:
        raise ApiError(422, "SCAN_TEMPLATE_REASON_REQUIRED", "退回模板时请填写原因。")
    async with brand_connection(request) as connection, connection.transaction():
        await lock_permissions(connection, session)
        row = await lock_template(connection, brand_id, template_id, version)
        await decide_template_review(connection, row, review_id, approved, body.reason, session, request.state.request_id)
        updated = await named_template(connection, brand_id, row["id"])
    return write_reply(request, template_id, updated, session)


async def restore_template_reply(
    request: Request, brand_id: UUID, template_id: UUID | None, revision_id: UUID, body: TemplateRestore, session: StaffSession,
):
    version = require_version(request)
    async with brand_connection(request) as connection, connection.transaction():
        await lock_permissions(connection, session, "brand.draft.edit")
        row = await lock_template(connection, brand_id, template_id, version)
        await restore_template(connection, row, revision_id, body.replace_draft, session, request.state.request_id)
        updated = await named_template(connection, brand_id, row["id"])
    return write_reply(request, template_id, updated, session)


async def preview_template(connection, brand_id: UUID, layout: dict, sample_qr_id: UUID | None, session: StaffSession) -> dict:
    document = {"product_content": {"order": list(NUMBERED_SECTIONS)}}
    locale, overrides, files = "en", {}, []
    title_demo = sample_qr_id is None and any(scan_title_has_fields(layout.get(key) or "") for key in ("h1", "title"))
    if sample_qr_id is not None:
        check_pages(session, "page.models", "page.links")
        async with connection.cursor(row_factory=dict_row) as cursor:
            await cursor.execute("""
                SELECT p.source_data, p.source_locale, m.brand_model, m.factory_model
                FROM public.model_qr_codes q JOIN public.model_qr_pages p ON p.qr_id = q.id
                JOIN public.product_models m ON m.brand_id = q.brand_id AND m.id = q.model_id
                WHERE q.brand_id = %s AND q.id = %s AND q.deleted_at IS NULL AND m.deleted_at IS NULL
            """, (brand_id, sample_qr_id))
            sample = await cursor.fetchone()
        if sample is None:
            raise resource_not_found()
        document, locale, overrides = sample["source_data"], sample["source_locale"], page_identity(sample)
        files = [item for item in await page_files(connection, brand_id, document) if item["available"]]
    elif title_demo:
        overrides = {
            "model": "DEMO-PB-001", "batch_code": "DEMO-202611-01", "factory_model": "DEMO-FACTORY-001",
            "color": "Blue", "manufacture_month": "2026-11",
        }
        document = with_basic_info(document, {"product_name": "Demo battery"})
    layout_sample = {
        "content": {**ProductContent().model_dump(), **(document.get("product_content") or {})},
        "attachments": [{"slot_key": item["slot_key"], "role": item.get("role") or "attachment",
                         "display_name": item["display_name"]} for item in files],
    }
    preview_document = apply_default_sections(document, layout)
    if not title_demo:
        preview_document = model_document(preview_document)
    html = await render_scan_preview(connection, brand_id, preview_document, locale, files, overrides,
                                     model_preview=True, layout=page_layout(brand_template_layout(layout)))
    return {"html": html, "layout_sample": layout_sample}


@router.post("/preview")
async def post_scan_template_preview(request: Request, brand_id: UUID, body: TemplatePreview, session: Staff):
    layout = body.layout.model_dump(exclude_none=True)
    async with brand_connection(request) as connection, connection.transaction():
        await read_brand_status(connection, brand_id)
        result = await preview_template(connection, brand_id, layout, body.sample_qr_id, session)
    return success(request, result)


@router.post("/revisions/{revision_id}/preview")
async def post_scan_template_revision_preview(
    request: Request, brand_id: UUID, revision_id: UUID, body: TemplateRevisionPreview, session: Staff,
):
    async with brand_connection(request) as connection, connection.transaction():
        await read_brand_status(connection, brand_id)
        revision = await scan_template_revision(connection, brand_id, revision_id)
        result = await preview_template(connection, brand_id, revision["layout"], body.sample_qr_id, session)
    return success(request, result)
