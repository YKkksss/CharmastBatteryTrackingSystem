from hashlib import sha256
from uuid import UUID, uuid4

from psycopg.rows import dict_row

from app.errors import ApiError
from app.modules.auth.permissions import lock_permissions
from app.modules.auth.repository import StaffSession
from app.modules.catalog.brand_support import write_brand_audit
from app.modules.catalog.entry_content import adopted_source, append_entry_revision, insert_entry_subject
from app.modules.catalog.entry_repository import (
    MODEL, VARIANT, fetch_entry, insert_catalog_row, lock_catalog_create_request, read_brand_status,
    store_catalog_create_request,
)


async def copy_subject(
    connection, brand_id: UUID, kind: str, source_subject_id: UUID, owner_id: UUID, actor: UUID,
    initial_template: dict | None = None,
) -> None:
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute("""
            SELECT r.id, r.source_data, r.source_locale, r.schema_version, r.logo_file_id,
                   r.template_revision_id, r.model_source_revision_id, r.variant_source_revision_id,
                   r.product_template_source_revision_id, r.id IS NOT DISTINCT FROM s.effective_revision_id AS adopted
            FROM public.content_subjects s
            JOIN public.content_revisions r ON r.brand_id = s.brand_id AND r.subject_id = s.id
                 AND r.id IN (s.effective_revision_id, s.draft_revision_id)
            WHERE s.brand_id = %s AND s.id = %s
            ORDER BY r.id = s.draft_revision_id
            FOR SHARE OF s
        """, (brand_id, source_subject_id))
        snapshots = await cursor.fetchall()
    if not snapshots:
        raise ApiError(409, "STATE_CONFLICT", "原记录的资料尚未初始化，无法复制。")
    if initial_template and "product_content" not in snapshots[-1]["source_data"]:
        snapshots.append({
            **initial_template, "adopted": True, "variant_source_revision_id": None,
            "product_template_source_revision_id": initial_template["id"],
        })

    subject_id = await insert_entry_subject(connection, brand_id, kind, owner_id)
    previous_id = None
    for version, revision in enumerate(snapshots, start=1):
        previous_id = await append_entry_revision(
            connection, brand_id, subject_id, actor, revision["source_data"], revision["source_locale"],
            version=version, previous_id=previous_id, template_id=revision["template_revision_id"],
            model_source_id=revision["model_source_revision_id"], variant_source_id=revision["variant_source_revision_id"],
            schema_version=revision["schema_version"], logo_file_id=revision["logo_file_id"], adopt=revision["adopted"],
            inherited_refs_from=revision["id"], product_source_id=revision["product_template_source_revision_id"],
        )


async def duplicate_model(
    connection, brand_id: UUID, model_id: UUID, session: StaffSession, request_id: str, request_key: str,
) -> dict:
    await lock_permissions(connection, session, "model.copy", "model.create", "model.content.edit")
    request_hash = sha256(f"model_copy:{model_id}".encode()).digest()
    existing = await lock_catalog_create_request(connection, session.user_id, brand_id, request_key)
    if existing is not None:
        stored_hash, stored_response = existing
        if stored_hash == request_hash:
            return stored_response
        raise ApiError(409, "IDEMPOTENCY_CONFLICT", "此幂等键已用于另一笔建档请求。")

    await read_brand_status(connection, brand_id, write=True)
    source = await fetch_entry(connection, MODEL, brand_id, model_id, locked=True)
    initial_template = await adopted_source(connection, brand_id, model_id, None) if source["product_template_id"] else None
    if initial_template and initial_template["subject_kind"] != "product_template":
        initial_template = None

    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute("""
            SELECT v.color_name, v.color_key, v.status, s.id AS subject_id
            FROM public.model_variants v
            JOIN public.content_subjects s ON s.brand_id = v.brand_id AND s.variant_id = v.id
            WHERE v.brand_id = %s AND v.model_id = %s
            ORDER BY v.id
            FOR SHARE OF v
        """, (brand_id, model_id))
        colors = await cursor.fetchall()
    if source["product_template_id"] is not None:
        await lock_permissions(connection, session, "template.bind")
    if colors:
        await lock_permissions(connection, session, "variant.create")

    suffix = "（副本）"
    new_id = await insert_catalog_row(connection, MODEL, {
        "brand_id": brand_id, "updated_by": session.user_id, "factory_model": source["factory_model"],
        "brand_model": f"{source['brand_model'][:120 - len(suffix)].rstrip()}{suffix}", "model_key": f"m-{uuid4().hex}",
        "product_template_id": source["product_template_id"],
    })
    await copy_subject(
        connection, brand_id, MODEL.subject_kind, source["default_subject_id"], new_id, session.user_id, initial_template,
    )
    for color in colors:
        color_id = await insert_catalog_row(connection, VARIANT, {
            "brand_id": brand_id, "updated_by": session.user_id, "model_id": new_id,
            "color_name": color["color_name"], "color_key": color["color_key"], "status": color["status"],
        })
        await copy_subject(connection, brand_id, VARIANT.subject_kind, color["subject_id"], color_id, session.user_id)

    created = await fetch_entry(connection, MODEL, brand_id, new_id)
    await store_catalog_create_request(connection, session.user_id, brand_id, request_key, request_hash, created)
    await write_brand_audit(
        connection, request_id, session, brand_id, action="model_copy", object_kind=MODEL.table, object_id=new_id,
        changes={"source_model_id": model_id, "brand_model": created["brand_model"], "variant_count": len(colors)},
    )
    return created
