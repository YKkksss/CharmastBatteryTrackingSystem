import psycopg
from fastapi.encoders import jsonable_encoder

from app.modules.catalog.entry_content import entry_draft
from app.modules.catalog.product_templates import ContentEdit, append_content, draft_content


async def legacy_template(dsn, brand_id, actor_id, payload, *, template_id=None):
    body = ContentEdit.model_validate({key: payload[key] for key in ("locale", "content", "attachments", "basic_info")})
    async with await psycopg.AsyncConnection.connect(dsn) as connection:
        if template_id is None:
            result = await connection.execute("""
                INSERT INTO public.product_content_templates (brand_id, name, description, updated_by)
                VALUES (%s, %s, %s, %s) RETURNING id
            """, (brand_id, payload.get("name", "历史资料"), payload.get("description", ""), actor_id))
            template_id, = await result.fetchone()
            result = await connection.execute("""
                INSERT INTO public.content_subjects (brand_id, subject_kind, product_template_id)
                VALUES (%s, 'product_template', %s) RETURNING id
            """, (brand_id, template_id))
            subject_id, = await result.fetchone()
            row = {
                "id": None, "subject_id": subject_id, "draft_version": 0, "source_data": {}, "source_locale": body.locale,
                "template_revision_id": None, "model_source_revision_id": None, "variant_source_revision_id": None,
                "schema_version": 1, "logo_file_id": None,
            }
        else:
            row = await entry_draft(connection, brand_id, "product_template", template_id, locked=True)
        await append_content(connection, brand_id, row, body, actor_id, adopted=True)
    return await read_legacy_template(dsn, brand_id, template_id)


async def read_legacy_template(dsn, brand_id, template_id):
    async with await psycopg.AsyncConnection.connect(dsn) as connection:
        row = await entry_draft(connection, brand_id, "product_template", template_id)
        return jsonable_encoder({"id": template_id, **await draft_content(connection, brand_id, row)})


async def link_legacy_template(dsn, brand_id, model_id, template_id):
    async with await psycopg.AsyncConnection.connect(dsn) as connection:
        result = await connection.execute("""
            UPDATE public.product_models SET product_template_id = %s, lock_version = lock_version + 1
            WHERE brand_id = %s AND id = %s RETURNING lock_version
        """, (template_id, brand_id, model_id))
        version, = await result.fetchone()
        return {"product_template_id": template_id, "version": version}
