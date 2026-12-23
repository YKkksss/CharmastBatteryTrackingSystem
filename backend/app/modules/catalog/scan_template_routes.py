from functools import partial
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from fastapi.encoders import jsonable_encoder
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import AfterValidator, StrictBool, StringConstraints

from app.errors import ApiError
from app.modules.audit_changes import translation_audit
from app.modules.auth.permissions import check_pages, lock_permissions, require_page, require_permission
from app.modules.auth.repository import StaffSession
from app.modules.auth.routes import require_staff
from app.modules.catalog.batch_review import BatchReviewQuery
from app.modules.catalog.bulk_validation import calculate_digest
from app.modules.catalog.brand_support import (
    brand_connection, require_brand_admin, require_version, validate_display_text, version_response,
)
from app.modules.catalog.brand_profiles import load_profile, profile_view
from app.modules.catalog.content_routes import render_scan_preview
from app.modules.catalog.entry_content import with_basic_info
from app.modules.catalog.entry_repository import read_brand_status, resource_not_found
from app.modules.catalog.entry_schemas import EntryInput
from app.modules.catalog.model_qr_repository import inherit_template_files, model_document, page_files, page_identity
from app.modules.catalog.model_qr_routes import qr_translation_page
from app.modules.catalog.named_scan_templates import (
    audit_template, create_template, decide_template_review, ensure_review_not_pending, legacy_template_id,
    legacy_template_view, list_template_reviews, list_templates, lock_brand_templates, lock_template,
    named_template, restore_template, save_template, submit_template_review, template_review_impact, template_view,
)
from app.modules.catalog.product_content import NUMBERED_SECTIONS, ProductContent
from app.modules.catalog.publication_page import localized_approved
from app.modules.catalog.scan_content_defaults import initial_content_defaults
from app.modules.catalog.scan_layout import BrandTemplateLayout, brand_template_layout, initial_scan_document, page_layout
from app.modules.catalog.scan_template_preview import PreviewTranslations, merge_sample_preview
from app.modules.catalog.scan_template_comparison import compare_template_review
from app.modules.catalog.scan_templates import list_scan_template_revisions, scan_template_revision
from app.modules.catalog.scan_title import scan_title_has_fields
from app.modules.catalog.scan_translation import (
    ScanTranslationLocale, TranslationEdit, TranslationRequest, localized_projection, save_translation_edit, source_units,
    template_translation_page, translation_response, unit_options,
)
from app.modules.translation.engine import matching_units, queue_translation, register_translation_source, store_units
from app.responses import success


router = APIRouter(prefix="/brands/{brand_id}/scan-template", tags=["品牌扫码页模板"], dependencies=[Depends(require_page("page.brands"))])
review_router = APIRouter(prefix="/api/v1", tags=["品牌扫码页模板审核"])
Staff = Annotated[StaffSession, Depends(require_staff)]
Editor = Annotated[StaffSession, Depends(require_permission("brand.draft.edit"))]
Admin = Annotated[StaffSession, Depends(require_brand_admin)]
ReviewReader = Annotated[StaffSession, Depends(require_page("page.reviews"))]


class TemplateWrite(EntryInput):
    layout: BrandTemplateLayout


class TemplateCreate(TemplateWrite):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80), AfterValidator(validate_display_text)]


class TemplateReview(EntryInput):
    operation: Literal["content", "activate", "delete"]
    activate_on_approval: StrictBool = False
    impact_digest: Annotated[str, StringConstraints(pattern="^[0-9a-f]{64}$")] | None = None


class TemplatePreview(TemplateWrite):
    sample_qr_id: UUID | None = None
    template_id: UUID | None = None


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


@review_router.post("/brands/{brand_id}/scan-template/reviews/decision", dependencies=[Depends(require_page("page.reviews"))])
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
    return success(request, {"items": [template_view(item, session) for item in items],
                             "content_defaults": initial_content_defaults()})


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


async def checked_layout(connection, request, brand_id, layout):
    if not layout or not layout.get("default_attachments"):
        return layout
    refs = await inherit_template_files(connection, brand_id, layout, [], request.app.state.settings.max_attachment_bytes)
    files = await page_files(connection, brand_id, {"attachments": refs})
    metadata = ("file_id", "original_filename", "version_label", "version_no", "media_type", "available", "category_name")
    return {**layout, "default_attachments": [
        {**item, **jsonable_encoder({key: file[key] for key in metadata})}
        for item, file in zip(layout["default_attachments"], files, strict=True)
    ]}


@router.post("/templates", status_code=201)
async def post_named_scan_template(request: Request, brand_id: UUID, body: TemplateCreate, session: Editor):
    async with brand_connection(request) as connection, connection.transaction():
        await lock_permissions(connection, session, "brand.draft.edit")
        layout = await checked_layout(connection, request, brand_id, body.layout.model_dump(mode="json", exclude_none=True))
        row = await create_template(connection, brand_id, body.name, layout, session, request.state.request_id)
    return version_response(request, template_view(row, session), status_code=201)


@router.put("/templates/{template_id}")
async def put_named_scan_template(request: Request, brand_id: UUID, template_id: UUID, body: TemplateWrite, session: Editor):
    return await save_template_reply(request, brand_id, template_id, body, session)


def template_source(row: dict) -> tuple[str, dict[str, str]]:
    locale = row["translation_source_locale"]
    layout = row["draft"] if row["draft"] is not None else row["approved"] or {}
    return locale, source_units(template_translation_page(layout, locale))


@router.get("/templates/{template_id}/translations")
async def get_template_translations(request: Request, brand_id: UUID, template_id: UUID, session: Staff):
    async with brand_connection(request) as connection, connection.transaction():
        row = await named_template(connection, brand_id, template_id)
        if row["review_status"] == "pending" and row["operation"] == "content":
            revision_id = row["revision_id"]
        else:
            revision_id = row["approved_revision_id"] if row["draft"] is None else None
        locale, units = template_source(row)
        data = await translation_response(connection, "template", template_id, locale, units)
        if revision_id:
            revision = await scan_template_revision(connection, brand_id, revision_id)
            frozen = revision["translations"]
            if frozen:
                locale, translations = frozen["source_locale"], frozen["units"]
                units = frozen.get("source_units") or source_units(template_translation_page(revision["layout"], locale))
                languages = frozen.get("languages") or [
                    frozen_language(item["locale"], locale, units, translations) for item in data["languages"]
                ]
                data = {"source_locale": locale, "source_units": units, "units": translations,
                        "languages": languages, "origins": frozen.get("origins", {})}
    return success(request, data)


def frozen_language(target: str, source: str, units: dict, translations: dict) -> dict:
    done = len(units.keys() & translations.get(target, {}).keys())
    status = "partial" if done else "missing"
    if done == len(units):
        status = "source" if target == source else "ready"
    return {"locale": target, "status": status, "done": done, "total": len(units), "error": None}


@router.post("/templates/{template_id}/translations")
@router.patch("/templates/{template_id}/translations")
async def write_template_translations(request: Request, brand_id: UUID, template_id: UUID,
                                      body: TranslationRequest | TranslationEdit, session: Editor):
    async with brand_connection(request) as connection, connection.transaction():
        await lock_permissions(connection, session, "brand.draft.edit")
        await lock_brand_templates(connection, brand_id)
        row = await named_template(connection, brand_id, template_id)
        ensure_review_not_pending(row)
        if row["is_archived"] or row["draft"] is None:
            raise ApiError(409, "SCAN_TEMPLATE_TRANSLATION_READ_ONLY", "请在扫码页模板草稿中编辑译文。")
        locale, units = template_source(row)
        profile = await load_profile(connection, brand_id)
        protected = (profile_view(profile)["public_name"] or profile["code"],)
        if isinstance(body, TranslationRequest) and request.method == "POST":
            if body.source_locale is not None and body.source_locale != locale:
                if body.replace:
                    raise ApiError(409, "SCAN_TRANSLATION_SOURCE_CHANGED", "请先确认原文语言。")
                locale = body.source_locale
                await connection.execute("""
                    UPDATE public.named_brand_scan_templates SET translation_source_locale = %s WHERE id = %s
                """, (locale, template_id))
                units = source_units(template_translation_page(row["draft"], locale))
            job_id = await queue_translation(connection, "template", template_id, locale, units, body.locales,
                                             actor_id=session.user_id, retry=body.retry, protected_values=protected, replace=body.replace,
                                             **unit_options(locale, units))
            action = "translation_queue"
            changes = {"job_id": job_id, "locales": body.locales, "retry": body.retry, "replace": body.replace}
        elif isinstance(body, TranslationEdit) and request.method == "PATCH":
            before, after = await save_translation_edit(
                connection, "template", template_id, locale, units, body, protected_values=protected,
            )
            if before == after:
                return success(request, await translation_response(connection, "template", template_id, locale, units))
            action = "translation_edit"
            changes = translation_audit(body.locale, before, after)
        else:
            raise ApiError(422, "SCAN_TRANSLATION_REQUEST", "翻译操作参数无效。")
        await connection.execute("""
            UPDATE public.named_brand_scan_templates SET draft_editors = %s WHERE id = %s
        """, (sorted({*row["draft_editors"], session.user_id}), template_id))
        await audit_template(connection, row, session, request.state.request_id, action, changes)
        data = await translation_response(connection, "template", template_id, locale, units)
    return success(request, data)


@router.post("/templates/{template_id}/reviews", status_code=201)
async def post_named_scan_template_review(request: Request, brand_id: UUID, template_id: UUID, body: TemplateReview, session: Editor):
    return await submit_template_reply(request, brand_id, template_id, body, session)


@review_router.post(
    "/brands/{brand_id}/scan-template/templates/{template_id}/reviews/{review_id}/decision",
    dependencies=[Depends(require_page("page.reviews"))],
)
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


@review_router.get("/scan-template-reviews/{review_id}/comparison")
async def get_frozen_template_review_comparison(
    request: Request, review_id: UUID, session: ReviewReader, locale: ScanTranslationLocale | None = None,
):
    async with brand_connection(request) as connection, connection.transaction():
        await connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        data = await compare_template_review(connection, review_id, locale)
    return success(request, data)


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
        layout = await checked_layout(connection, request, brand_id, body.layout.model_dump(mode="json", exclude_none=True))
        await save_template(connection, row, layout, session, request.state.request_id)
        updated = await named_template(connection, brand_id, row["id"])
        if updated["version"] != row["version"]:
            locale, units = template_source(updated)
            await register_translation_source(connection, "template", row["id"], locale, units, **unit_options(locale, units))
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
        translations = None
        if body.operation in {"content", "delete"} and row["draft"] is not None and row["review_status"] != "pending":
            locale, units = template_source(row)
            progress = await translation_response(connection, "template", row["id"], locale, units)
            if body.operation == "content" and any(
                language["status"] in {"queued", "running"} for language in progress["languages"]
            ):
                raise ApiError(409, "SCAN_TRANSLATION_RUNNING", "请等当前翻译任务完成后再提交。")
            translations = {key: progress[key] for key in ("source_locale", "source_units", "units", "origins", "languages")}
        if body.operation != "delete":
            await checked_layout(connection, request, brand_id, row["draft" if body.operation == "content" else "approved"])
        submitted = await submit_template_review(connection, row, body.operation, body.activate_on_approval,
                                                 session, request.state.request_id, body.impact_digest, translations)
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
        if approved and row["operation"] != "delete" and row["revision_id"]:
            frozen = await scan_template_revision(connection, brand_id, row["revision_id"])
            await checked_layout(connection, request, brand_id, frozen["layout"])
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
        if updated["version"] != row["version"]:
            revision = await scan_template_revision(connection, brand_id, revision_id)
            translations = revision["translations"]
            locale = translations.get("source_locale", updated["translation_source_locale"])
            if locale != updated["translation_source_locale"]:
                await connection.execute("""
                    UPDATE public.named_brand_scan_templates SET translation_source_locale = %s WHERE id = %s
                """, (locale, row["id"]))
                updated["translation_source_locale"] = locale
            _, units = template_source(updated)
            options = unit_options(locale, units)
            await register_translation_source(connection, "template", row["id"], locale, units, **options)
            native = options.get("field_source_locales", {})
            for target, entries in translations.get("units", {}).items():
                values = {key: value for key, value in entries.items() if native.get(key, locale) != target}
                if values:
                    await store_units(connection, "template", row["id"], locale, units, target, values, "manual", **options)
    return write_reply(request, template_id, updated, session)


async def apply_template_preview_locale(target: str, values: dict, original: dict, approved: dict) -> dict:
    return localized_approved({**approved, "translations": {target: localized_projection(approved, values, original)}}, target)


async def preview_template(connection, brand_id: UUID, layout: dict, sample_qr_id: UUID | None, session: StaffSession,
                           *, target: str | None = None, translation: PreviewTranslations | None = None) -> dict:
    document = {"product_content": {"order": list(NUMBERED_SECTIONS)}}
    locale, overrides, files = "en", {}, []
    sample_translation = None
    title_demo = sample_qr_id is None and any(scan_title_has_fields(layout.get(key) or "") for key in ("h1", "title"))
    if sample_qr_id is not None:
        check_pages(session, "page.models", "page.links")
        async with connection.cursor(row_factory=dict_row) as cursor:
            await cursor.execute("""
                SELECT p.source_data, p.source_locale, p.layout, m.brand_model, m.factory_model
                FROM public.model_qr_codes q JOIN public.model_qr_pages p ON p.qr_id = q.id
                JOIN public.product_models m ON m.brand_id = q.brand_id AND m.id = q.model_id
                WHERE q.brand_id = %s AND q.id = %s AND q.deleted_at IS NULL AND m.deleted_at IS NULL
            """, (brand_id, sample_qr_id))
            sample = await cursor.fetchone()
        if sample is None:
            raise resource_not_found()
        document, locale, overrides = sample["source_data"], sample["source_locale"], page_identity(sample)
        files = [item for item in await page_files(connection, brand_id, document) if item["available"]]
        sample_page = await qr_translation_page(connection, brand_id, sample, sample)
        sample_source = source_units(sample_page)
        sample_units, _, _, _ = await matching_units(
            connection, "qr", sample_qr_id, locale, sample_source, **unit_options(locale, sample_source),
        )
        sample_translation = PreviewTranslations(locale, sample_source, sample_units)
    elif title_demo:
        overrides = {
            "model": "DEMO-PB-001", "batch_code": "DEMO-202611-01",
            "color": "Blue", "manufacture_month": "2026-11",
        }
        document = with_basic_info(document, {"product_name": "Demo battery"})
    if layout.get("default_attachments"):
        merged = await inherit_template_files(connection, brand_id, layout, files)
        files = await page_files(connection, brand_id, {"attachments": merged})
    layout_sample = {
        "content": {**ProductContent().model_dump(), **(document.get("product_content") or {})},
        "attachments": [{"slot_key": item["slot_key"], "role": item.get("role") or "attachment",
                         "display_name": item["display_name"]} for item in files],
    }
    template_locale = translation.locale if translation is not None else locale
    if sample_translation is None:
        locale = template_locale
    preview_document = initial_scan_document(document, layout, template_locale)
    if not title_demo:
        preview_document = model_document(preview_document)
    localize = None
    language = {"locales": [locale]}
    if sample_translation is not None:
        current_template = PreviewTranslations(template_locale, source_units(template_translation_page(layout, template_locale)), {})

        async def localize(approved: dict) -> dict:
            translated, status = merge_sample_preview(approved, sample_translation, translation, current_template, target)
            language.update(status)
            return translated
    elif translation is not None:
        original = source_units(template_translation_page(layout, locale))
        valid = {key for key, value in original.items() if translation.original.get(key) == value}
        translations = {
            language: entries for language, entries in translation.units.items()
            if original.keys() <= (entries.keys() & valid)
        }
        language["locales"] = [locale, *sorted(translations.keys() - {locale})]
        if target and (target != locale or locale not in {"en", "zh-CN"}):
            if target not in translations:
                raise ApiError(409, "SCAN_TRANSLATION_NOT_READY", "此模板尚无完整的目标语言译文。")
            localize = partial(apply_template_preview_locale, target, translations[target], original)
    html = await render_scan_preview(connection, brand_id, preview_document, locale, files, overrides,
                                     model_preview=True, layout=page_layout(brand_template_layout(layout)), localize=localize)
    return {"html": html, "layout_sample": layout_sample, **language}


@router.post("/preview")
async def post_scan_template_preview(request: Request, brand_id: UUID, body: TemplatePreview, session: Staff,
                                     locale: str | None = None):
    layout = body.layout.model_dump(mode="json", exclude_none=True)
    async with brand_connection(request) as connection, connection.transaction():
        await connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        await read_brand_status(connection, brand_id)
        translation = None
        if body.template_id is not None:
            row = await named_template(connection, brand_id, body.template_id)
            source, units = template_source(row)
            translated, _, _, _ = await matching_units(
                connection, "template", body.template_id, source, units, **unit_options(source, units),
            )
            translation = PreviewTranslations(source, units, translated)
        result = await preview_template(connection, brand_id, layout, body.sample_qr_id, session,
                                        target=locale, translation=translation)
    return success(request, result)


@router.post("/revisions/{revision_id}/preview")
async def post_scan_template_revision_preview(
    request: Request, brand_id: UUID, revision_id: UUID, body: TemplateRevisionPreview, session: Staff,
    locale: str | None = None,
):
    async with brand_connection(request) as connection, connection.transaction():
        await connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        await read_brand_status(connection, brand_id)
        revision = await scan_template_revision(connection, brand_id, revision_id)
        translation = None
        if frozen := revision["translations"]:
            source = frozen["source_locale"]
            translation = PreviewTranslations(
                source, source_units(template_translation_page(revision["layout"], source)), frozen["units"],
            )
        result = await preview_template(connection, brand_id, revision["layout"], body.sample_qr_id, session,
                                        target=locale, translation=translation)
    return success(request, result)
