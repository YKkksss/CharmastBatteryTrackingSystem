from uuid import UUID, uuid4

from fastapi.encoders import jsonable_encoder
from psycopg.types.json import Jsonb

from app.errors import ApiError


async def insert_exchange_models(connection, rows, session, request_id: str, run_id: UUID) -> list[UUID]:
    items = [{
        "id": uuid4(),
        "subject_id": uuid4(),
        "revision_id": uuid4(),
        "brand_id": row.brand_id,
        "model_key": row.body.model_key or f"m-{uuid4().hex}",
        "brand_model": row.body.brand_model,
        "factory_model": row.body.factory_model,
        "source_row": row.raw["source_row"],
        "body": row.body.model_dump(),
    } for row in rows]
    result = await connection.execute("""
        WITH input AS (
            SELECT * FROM jsonb_to_recordset(%(items)s) AS data(
                id uuid, subject_id uuid, revision_id uuid, brand_id uuid, model_key text,
                brand_model text, factory_model text, source_row integer, body jsonb
            )
        ), inserted AS (
            INSERT INTO public.product_models (id, brand_id, model_key, brand_model, factory_model, updated_by)
            SELECT id, brand_id, model_key, brand_model, factory_model, %(actor)s FROM input
            ORDER BY brand_id, model_key COLLATE "C" ON CONFLICT DO NOTHING RETURNING id
        ), prepared AS (
            SELECT i.*, r.id AS source_id, COALESCE(r.schema_version, 1) AS schema_version,
                   COALESCE(r.source_locale, 'en') AS source_locale, r.logo_file_id,
                   r.model_source_revision_id, r.product_template_source_revision_id,
                   COALESCE(r.source_data, '{"summary": {}, "theme": {}, "blocks": [], "fields": [], "attachments": []}') AS document
            FROM input i JOIN inserted m ON m.id = i.id
            LEFT JOIN public.content_subjects s ON s.brand_id = i.brand_id AND s.subject_kind = 'brand_template'
            LEFT JOIN public.content_revisions r
                ON r.brand_id = s.brand_id AND r.subject_id = s.id AND r.id = s.effective_revision_id
        ), subjects AS (
            INSERT INTO public.content_subjects (id, brand_id, subject_kind, model_id, draft_revision_id, draft_version)
            SELECT subject_id, brand_id, 'model_default', id, revision_id, 1 FROM prepared RETURNING id
        ), revisions AS (
            INSERT INTO public.content_revisions (
                id, brand_id, subject_id, revision_no, revision_kind, schema_version, source_locale, source_data,
                content_hash, logo_file_id, created_by, template_revision_id, model_source_revision_id,
                product_template_source_revision_id
            )
            SELECT p.revision_id, p.brand_id, p.subject_id, 1, 'draft', p.schema_version, p.source_locale, p.document,
                   sha256(convert_to(p.document::text || COALESCE(p.logo_file_id::text, ''), 'UTF8')), p.logo_file_id,
                   %(actor)s, p.source_id, p.model_source_revision_id, p.product_template_source_revision_id
            FROM prepared p JOIN subjects s ON s.id = p.subject_id RETURNING id
        ), files AS (
            INSERT INTO public.revision_file_refs (
                brand_id, revision_id, slot_key, role, file_version_id, grant_id, category_id, display_name,
                description, version_label, visible, sort_order, external_url
            )
            SELECT p.brand_id, v.id, f.slot_key, f.role, f.file_version_id, f.grant_id, f.category_id, f.display_name,
                   f.description, f.version_label, f.visible, f.sort_order, f.external_url
            FROM prepared p JOIN revisions v ON v.id = p.revision_id
            JOIN public.revision_file_refs f ON f.brand_id = p.brand_id AND f.revision_id = p.source_id
        ), audits AS (
            INSERT INTO public.audit_events (
                occurred_at, actor_id, actor_kind, actor_snapshot, brand_id, object_kind, object_id,
                action, outcome, changes, correlation_id
            )
            SELECT clock_timestamp(), %(actor)s, 'employee', %(actor_snapshot)s,
                   i.brand_id, 'product_models', i.id::text, 'model_create', 'success',
                   jsonb_build_object('bulk_run_id', %(run)s::uuid, 'source_sheet', 'models',
                                      'source_row', i.source_row, 'after', i.body), %(request)s
            FROM input i JOIN inserted m ON m.id = i.id
        )
        SELECT id FROM inserted
    """, {
        "items": Jsonb(jsonable_encoder(items)), "actor": session.user_id, "actor_snapshot": session.display_name,
        "run": run_id, "request": UUID(request_id),
    })
    inserted = {identifier for (identifier,) in await result.fetchall()}
    for item in items:
        if item["id"] not in inserted:
            raise ApiError(409, "MODEL_KEY_CONFLICT", "这个品牌已使用该型号标识。", details={
                "sheet_name": "models", "source_row": item["source_row"],
            })
    return [item["id"] for item in items]
