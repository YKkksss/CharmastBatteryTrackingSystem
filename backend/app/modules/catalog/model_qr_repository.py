from uuid import UUID, uuid4

from fastapi.encoders import jsonable_encoder
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.errors import ApiError
from app.modules.catalog.batch_attachments import list_revision_refs, resolve_refs
from app.modules.catalog.brand_profiles import load_profile
from app.modules.catalog.entry_repository import resource_not_found
from app.modules.catalog.identity import production_host
from app.modules.catalog.product_content import apply_form, file_section, form_from_document, visible_files
from app.modules.catalog.product_templates import model_content_row, model_content_source


QR_FIELDS = """
    q.id, q.brand_id, q.model_id, q.domain_id, q.host, q.path, q.token, q.url,
    q.deleted_at, q.created_at, q.job_id, q.published_at, q.published_version, q.published_release_id,
    p.source_data, p.source_locale, p.version, p.updated_by, j.state AS job_state, j.last_error,
    r.id AS review_id, r.status AS review_status, r.participants, r.reason AS review_reason
"""
QR_ROWS = f"""
    SELECT {QR_FIELDS} FROM public.model_qr_codes q
    JOIN public.model_qr_pages p ON p.qr_id = q.id
    LEFT JOIN public.background_jobs j ON j.id = q.job_id
    LEFT JOIN LATERAL (
        SELECT id, status, participants, reason FROM public.model_qr_reviews
        WHERE qr_id = q.id ORDER BY submitted_at DESC, id DESC LIMIT 1
    ) r ON true
    WHERE q.brand_id = %s AND q.model_id = %s AND q.deleted_at IS NULL
"""


def qr_view(row: dict, session, review_required: bool) -> dict:
    pending = row["job_state"] in {"queued", "running"}
    return {
        **{key: row[key] for key in ("id", "url", "token", "version", "created_at", "published_at")},
        "status": "publishing" if pending else (
            "failed" if row["job_state"] == "failed" else "published" if row["published_at"] else "draft"
        ),
        "unpublished_changes": row["version"] != row["published_version"],
        "error": row["last_error"] if row["job_state"] == "failed" else None,
        "review_required": review_required, "review_status": row["review_status"],
        "review_reason": row["review_reason"],
        "can_decide": (review_required and session.role == "admin" and row["review_status"] == "pending"
                       and session.user_id not in row["participants"]),
    }


async def one_qr(connection, brand_id: UUID, model_id: UUID, qr_id: UUID, *, locked: bool = False) -> dict:
    lock = " FOR UPDATE OF q, p" if locked else ""
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(f"{QR_ROWS} AND q.id = %s{lock}", (brand_id, model_id, qr_id))
        row = await cursor.fetchone()
    if row is None:
        raise resource_not_found()
    return row


async def qr_list(connection, brand_id: UUID, model_id: UUID, page: int, size: int, session, review_required: bool) -> dict:
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(
            f"{QR_ROWS} ORDER BY q.created_at DESC, q.id LIMIT %s OFFSET %s", (brand_id, model_id, size, (page - 1) * size),
        )
        rows = await cursor.fetchall()
    result = await connection.execute("""
        SELECT count(*) FROM public.model_qr_codes WHERE brand_id = %s AND model_id = %s AND deleted_at IS NULL
    """, (brand_id, model_id))
    return {"items": [qr_view(row, session, review_required) for row in rows], "total": (await result.fetchone())[0], "page": page, "page_size": size}


async def create_qr(connection, brand_id: UUID, model: dict, user_id: UUID, key: str) -> tuple[dict, bool]:
    model_id = UUID(str(model["id"]))
    result = await connection.execute("""
        SELECT id, deleted_at FROM public.model_qr_codes
        WHERE brand_id = %s AND model_id = %s AND created_by = %s AND request_key = %s
    """, (brand_id, model_id, user_id, key))
    if old := await result.fetchone():
        if old[1] is not None:
            raise ApiError(409, "MODEL_QR_DELETED", "该请求对应的二维码已删除，请重新新建。")
        return await one_qr(connection, brand_id, model_id, old[0]), False
    result = await connection.execute("""
        SELECT id, host FROM public.brand_domains
        WHERE brand_id = %s AND state IN ('pending', 'verified')
        ORDER BY active_for_new_routes DESC, created_at, id LIMIT 1 FOR SHARE
    """, (brand_id,))
    domain = await result.fetchone()
    if domain is None or not production_host(domain[1]):
        raise ApiError(409, "PUBLIC_DOMAIN_REQUIRED", "请先为品牌登记正式扫码子域名。")
    domain_id, host = domain
    source = await model_content_row(connection, brand_id, model_id)
    source, kind = await model_content_source(connection, brand_id, model, source)
    if kind == "model" and not any(source["source_data"].get(key) for key in ("blocks", "fields", "attachments", "product_content")):
        brand = await load_profile(connection, brand_id)
        source = {**brand, "id": brand["revision_id"]}
    attachments = await list_revision_refs(connection, brand_id, source["id"])
    document = {**source["source_data"], "attachments": jsonable_encoder(attachments)}
    token = uuid4().hex
    path = f"/battery-info/m-{model_id.hex}"
    url = f"https://{host}{path}?qr={token}"
    result = await connection.execute("""
        INSERT INTO public.model_qr_codes (brand_id, model_id, domain_id, host, path, token, url, created_by, request_key)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id
    """, (brand_id, model_id, domain_id, host, path, token, url, user_id, key))
    qr_id = (await result.fetchone())[0]
    await connection.execute("""
        INSERT INTO public.model_qr_pages (qr_id, source_data, source_locale, updated_by)
        VALUES (%s, %s, %s, %s)
    """, (qr_id, Jsonb(document), source["source_locale"], user_id))
    return await one_qr(connection, brand_id, model_id, qr_id), True


async def page_files(connection, brand_id: UUID, document: dict) -> list[dict]:
    current = document.get("attachments", [])
    if not current:
        return []
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute("""
            SELECT g.id AS grant_id, v.id AS file_version_id, v.file_id, v.version_no, v.original_filename,
                   b.media_type, b.byte_size, b.storage_key, encode(b.sha256, 'hex') AS sha256,
                   c.display_name AS category_name,
                   (g.revoked_at IS NULL AND g.revocation_requested_at IS NULL AND v.trashed_at IS NULL
                    AND f.trashed_at IS NULL AND b.state = 'ready') AS available
            FROM public.file_brand_grants g JOIN public.file_versions v ON v.id = g.file_version_id
            JOIN public.library_files f ON f.id = v.file_id JOIN public.file_blobs b ON b.id = v.blob_id
            LEFT JOIN public.file_categories c ON c.id = f.category_id
            WHERE g.brand_id = %s AND g.id = ANY(%s::uuid[]) FOR SHARE OF g, v, f, b
        """, (brand_id, [item["grant_id"] for item in current]))
        available = {(str(row["grant_id"]), str(row["file_version_id"])): row for row in await cursor.fetchall()}
    return [
        {**item, **available.get((str(item["grant_id"]), str(item["file_version_id"])), {"available": False})}
        for item in current
    ]


async def page_view(connection, brand_id: UUID, model: dict, row: dict) -> dict:
    files = await page_files(connection, brand_id, row["source_data"])
    return {
        **form_from_document(row["source_data"], row["source_locale"]),
        "revision_id": row["id"], "version": row["version"], "model": model,
        "attachments": [{key: value for key, value in item.items() if key not in {"storage_key", "sha256", "byte_size"}}
                        for item in files],
    }


async def update_page(connection, brand_id: UUID, row: dict, body, user_id: UUID) -> bool:
    previous = row["source_data"]
    selected = body.attachments
    if removed := set(body.content.removed_sections):
        selected = [item for item in selected if file_section({"role": item.role}) not in removed]
    files = await resolve_refs(connection, brand_id, selected, [])
    value = {**apply_form(previous, body), "attachments": jsonable_encoder(files)}
    if value == previous and body.locale == row["source_locale"]:
        return False
    await connection.execute("""
        UPDATE public.model_qr_pages SET source_data = %s, source_locale = %s, updated_by = %s,
            version = version + 1, updated_at = now() WHERE qr_id = %s
    """, (Jsonb(value), body.locale, user_id, row["id"]))
    return True


def page_identity(model: dict) -> dict:
    return {"model": model["brand_model"], "factory_model": model["factory_model"]}


def model_document(document: dict) -> dict:
    content = document.get("product_content") or {}
    return {**document, "product_content": {
        **content, "basic_hidden": list(dict.fromkeys([*content.get("basic_hidden", []), "color", "batch_code", "manufacture_month"])),
    }}


async def queue_model_qr_job(connection, kind: str, payload: dict) -> UUID:
    result = await connection.execute("""
        INSERT INTO public.background_jobs (kind, payload) VALUES (%s, %s) RETURNING id
    """, (kind, Jsonb(jsonable_encoder(payload))))
    job_id = (await result.fetchone())[0]
    await connection.execute("NOTIFY pbdmps_jobs")
    return job_id
