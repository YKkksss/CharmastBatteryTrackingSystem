from hashlib import sha256
from typing import Annotated
from uuid import UUID

from fastapi.encoders import jsonable_encoder
from psycopg.errors import UniqueViolation
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import StringConstraints, field_validator

from app.errors import ApiError
from app.modules.auth.permissions import lock_permissions
from app.modules.auth.repository import StaffSession
from app.modules.catalog.batch_attachments import (
    BatchAttachmentsWrite, attachment_fields, insert_revision_refs, list_revision_refs, resolve_refs,
)
from app.modules.catalog.brand_support import match_version, validate_display_text, write_brand_audit
from app.modules.catalog.entry_content import adopted_source, append_entry_revision, entry_draft
from app.modules.catalog.entry_repository import MODEL, add_search, fetch_entry, page_result, read_brand_status, resource_not_found
from app.modules.catalog.entry_schemas import EntryInput, PageQuery
from app.modules.catalog.product_content import ContentForm, apply_form, file_section, form_from_document
from app.modules.catalog.scan_templates import active_scan_template
from app.modules.catalog.scan_title_inheritance import model_scan_layout, with_scan_layout


TEMPLATES = """
    SELECT t.id, t.brand_id, t.name, t.description, t.updated_at, s.draft_version AS version
    FROM public.product_content_templates t
    JOIN public.brand_workspaces b ON b.id = t.brand_id AND b.deleted_at IS NULL
    JOIN public.content_subjects s ON s.brand_id = t.brand_id AND s.product_template_id = t.id
"""


class ContentEdit(ContentForm, BatchAttachmentsWrite):
    pass


class ProductTemplateWrite(ContentEdit):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    description: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ""

    @field_validator("name", "description")
    @classmethod
    def clean_text(cls, value: str):
        return validate_display_text(value)


class TemplateBinding(EntryInput):
    template_id: UUID | None


async def list_product_templates(connection, query: PageQuery, brand_id: UUID | None = None) -> dict:
    clauses: list[str] = []
    params: list = []
    if brand_id is not None:
        await read_brand_status(connection, brand_id)
        clauses.append("t.brand_id = %s")
        params.append(brand_id)
    add_search(clauses, params, ("t.name", "t.description"), query.q)
    where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    return await page_result(connection, TEMPLATES + where, "updated_at DESC, id", params, query)


async def template_record(connection, brand_id: UUID, template_id: UUID, *, locked: bool = False) -> dict:
    lock = "FOR UPDATE OF t" if locked else ""
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(f"{TEMPLATES} WHERE t.brand_id = %s AND t.id = %s {lock}", (brand_id, template_id))
        row = await cursor.fetchone()
    if row is None:
        raise resource_not_found()
    return row


async def draft_content(connection, brand_id: UUID, row: dict) -> dict:
    return {
        "revision_id": row["id"], "version": row["draft_version"],
        **form_from_document(row["source_data"], row["source_locale"]),
        "attachments": await list_revision_refs(connection, brand_id, row["id"]),
    }


async def product_template_view(connection, brand_id: UUID, template_id: UUID) -> dict:
    record = await template_record(connection, brand_id, template_id)
    row = await entry_draft(connection, brand_id, "product_template", template_id)
    return {**record, **await draft_content(connection, brand_id, row)}


async def model_content_row(connection, brand_id: UUID, model_id: UUID, *, locked: bool = False) -> dict:
    row = await entry_draft(connection, brand_id, MODEL.subject_kind, model_id, locked=locked)
    if row is None:
        raise resource_not_found()
    return row


async def model_content_source(connection, brand_id: UUID, model: dict, row: dict) -> tuple[dict, str]:
    if model["product_template_id"] and "product_content" not in row["source_data"]:
        inherited = await adopted_source(connection, brand_id, model["id"], None)
        if inherited and inherited["subject_kind"] == "product_template":
            return {**inherited, "draft_version": row["draft_version"]}, "product_template"
    return row, "model"


async def model_content_view(connection, brand_id: UUID, model: dict, row: dict) -> dict:
    values, source = await model_content_source(connection, brand_id, model, row)
    _, inherited = await active_scan_template(connection, brand_id)
    return {
        **await draft_content(connection, brand_id, values),
        "model": model, "revision_id": row["id"], "source": source,
        "has_saved_content": "product_content" in row["source_data"],
        "layout": model_scan_layout(row["source_data"]), "inherited_layout": inherited,
    }


async def append_content(
    connection, brand_id: UUID, row: dict, body: ContentEdit, actor_id: UUID, *, adopted: bool, force: bool = False,
    batch_session: StaffSession | None = None, max_bytes: int | None = None, layout: dict | None = None,
    base_document: dict | None = None,
) -> tuple[UUID, bool]:
    old_document = row["source_data"]
    current = await list_revision_refs(connection, brand_id, row["id"]) if row["id"] else []
    attachments = body.attachments
    if removed := set(body.content.removed_sections):
        roles = {str(item["slot_key"]): item["role"] for item in current}
        attachments = []
        for item in body.attachments:
            role = item.role if "role" in item.model_fields_set else roles.get(str(item.slot_key), item.role)
            if file_section({"role": role}) not in removed:
                attachments.append(item)
    resolved = await resolve_refs(connection, brand_id, attachments, current, max_bytes=max_bytes)
    if batch_session is not None and [attachment_fields(item) for item in current] != [attachment_fields(item) for item in resolved]:
        await lock_permissions(connection, batch_session, "batch.attachments.edit")
    manifest = jsonable_encoder(resolved)
    document = with_scan_layout(
        {**apply_form(old_document if base_document is None else base_document, body), "attachments": manifest},
        layout,
    )
    if not force and document == old_document and body.locale == row["source_locale"]:
        return row["id"], False
    revision_id = await append_entry_revision(
        connection, brand_id, row["subject_id"], actor_id, document, body.locale,
        version=row["draft_version"] + 1, previous_id=row["id"], template_id=row["template_revision_id"],
        model_source_id=row["model_source_revision_id"], variant_source_id=row["variant_source_revision_id"],
        schema_version=row["schema_version"], logo_file_id=row["logo_file_id"], adopt=adopted, copy_refs=False,
    )
    await insert_revision_refs(connection, brand_id, revision_id, manifest)
    return revision_id, True


def template_name_conflict() -> ApiError:
    return ApiError(409, "PRODUCT_TEMPLATE_NAME_CONFLICT", "当前品牌已有同名的产品资料模板。")


async def create_product_template(
    connection, brand_id: UUID, body: ProductTemplateWrite, session, request_id: str, key: str,
    *, max_bytes: int | None = None,
) -> dict:
    await lock_permissions(connection, session, "template.create")
    await read_brand_status(connection, brand_id, write=True)
    request_hash = sha256(b"product-template\0" + body.model_dump_json().encode()).digest()
    await connection.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (
        f"catalog-create:{session.user_id}:{brand_id}:{key}",
    ))
    record = await connection.execute("""
        SELECT request_hash, response_data FROM public.catalog_create_requests
        WHERE actor_id = %s AND brand_id = %s AND request_key = %s
    """, (session.user_id, brand_id, key))
    if existing := await record.fetchone():
        if existing[0] != request_hash:
            raise ApiError(409, "IDEMPOTENCY_CONFLICT", "此请求标识已用于另一笔操作。")
        return existing[1]
    inserted = await connection.execute("""
        INSERT INTO public.product_content_templates (brand_id, name, description, updated_by)
        VALUES (%s, %s, %s, %s) ON CONFLICT DO NOTHING RETURNING id
    """, (brand_id, body.name, body.description, session.user_id))
    created = await inserted.fetchone()
    if created is None:
        raise template_name_conflict()
    template_id = created[0]
    subjects = await connection.execute("""
        INSERT INTO public.content_subjects (brand_id, subject_kind, product_template_id)
        VALUES (%s, 'product_template', %s) RETURNING id
    """, (brand_id, template_id))
    subject_id = (await subjects.fetchone())[0]
    await append_content(connection, brand_id, {
        "id": None, "subject_id": subject_id, "draft_version": 0, "source_data": {}, "source_locale": body.locale,
        "template_revision_id": None, "model_source_revision_id": None, "variant_source_revision_id": None,
        "schema_version": 1, "logo_file_id": None,
    }, body, session.user_id, adopted=True, max_bytes=max_bytes)
    view = await product_template_view(connection, brand_id, template_id)
    await write_brand_audit(connection, request_id, session, brand_id, action="product_template_create",
                            object_kind="product_content_templates", object_id=template_id,
                            changes={"after": {"name": body.name, "description": body.description}, "revision_id": view["revision_id"]})
    await connection.execute("""
        INSERT INTO public.catalog_create_requests (actor_id, brand_id, request_key, request_hash, response_data)
        VALUES (%s, %s, %s, %s, %s)
    """, (session.user_id, brand_id, key, request_hash, Jsonb(jsonable_encoder(view))))
    return view


async def update_product_template(connection, brand_id: UUID, template_id: UUID, body: ProductTemplateWrite,
                                  expected: int, session, request_id: str, *, max_bytes: int | None = None) -> dict:
    await lock_permissions(connection, session, "template.edit")
    await read_brand_status(connection, brand_id, write=True)
    current = await template_record(connection, brand_id, template_id, locked=True)
    row = await entry_draft(connection, brand_id, "product_template", template_id, locked=True)
    match_version(expected, row["draft_version"])
    meta_changed = (body.name, body.description) != (current["name"], current["description"])
    revision_id, changed = await append_content(connection, brand_id, row, body, session.user_id,
                                                adopted=True, force=meta_changed, max_bytes=max_bytes)
    if meta_changed or changed:
        try:
            await connection.execute("""
                UPDATE public.product_content_templates SET name = %s, description = %s, updated_by = %s,
                    updated_at = CURRENT_TIMESTAMP WHERE brand_id = %s AND id = %s
            """, (body.name, body.description, session.user_id, brand_id, template_id))
        except UniqueViolation as error:
            raise template_name_conflict() from error
        await write_brand_audit(connection, request_id, session, brand_id, action="product_template_update",
                                object_kind="product_content_templates", object_id=template_id,
                                changes={
                                    "before": {"name": current["name"], "description": current["description"]},
                                    "after": {"name": body.name, "description": body.description},
                                    "before_revision_id": row["id"], "revision_id": revision_id,
                                })
    return await product_template_view(connection, brand_id, template_id)


async def bind_product_template(connection, brand_id: UUID, model_id: UUID, template_id: UUID | None,
                                expected: int, session, request_id: str) -> dict:
    await lock_permissions(connection, session, "template.bind")
    await read_brand_status(connection, brand_id, write=True)
    model = await fetch_entry(connection, MODEL, brand_id, model_id, locked=True)
    match_version(expected, model["version"])
    if model["status"] != "active":
        raise ApiError(409, "STATE_CONFLICT", "已归档的型号不能修改默认模板。")
    if model["product_template_id"] == template_id:
        return model
    if template_id is not None:
        await template_record(connection, brand_id, template_id)
    await connection.execute("""
        UPDATE public.product_models SET product_template_id = %s, updated_by = %s,
            updated_at = CURRENT_TIMESTAMP, lock_version = lock_version + 1
        WHERE brand_id = %s AND id = %s
    """, (template_id, session.user_id, brand_id, model_id))
    await write_brand_audit(connection, request_id, session, brand_id, action="model_template_bind",
                            object_kind="product_models", object_id=model_id,
                            changes={"before": {"product_template_id": model["product_template_id"]},
                                     "after": {"product_template_id": template_id}})
    return await fetch_entry(connection, MODEL, brand_id, model_id)
