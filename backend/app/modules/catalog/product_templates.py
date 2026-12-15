from uuid import UUID

from fastapi.encoders import jsonable_encoder

from app.modules.auth.permissions import lock_permissions
from app.modules.auth.repository import StaffSession
from app.modules.catalog.batch_attachments import (
    BatchAttachmentsWrite, attachment_fields, insert_revision_refs, list_revision_refs, resolve_refs,
)
from app.modules.catalog.entry_content import adopted_source, append_entry_revision, entry_draft
from app.modules.catalog.entry_repository import MODEL, resource_not_found
from app.modules.catalog.product_content import ContentForm, apply_form, file_section, form_from_document
from app.modules.catalog.scan_templates import active_scan_template
from app.modules.catalog.scan_title_inheritance import model_scan_layout, with_scan_layout


class ContentEdit(ContentForm, BatchAttachmentsWrite):
    pass


async def draft_content(connection, brand_id: UUID, row: dict) -> dict:
    return {
        "revision_id": row["id"], "version": row["draft_version"],
        **form_from_document(row["source_data"], row["source_locale"]),
        "attachments": await list_revision_refs(connection, brand_id, row["id"]),
    }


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
