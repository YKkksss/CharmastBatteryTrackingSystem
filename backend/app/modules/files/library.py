from pathlib import Path
from uuid import UUID

from psycopg.rows import dict_row
from starlette.concurrency import run_in_threadpool

from app.config import Settings
from app.errors import ApiError
from app.modules.auth.repository import StaffSession
from app.modules.auth.permissions import lock_permissions
from app.modules.catalog.brand_support import write_brand_audit
from app.modules.catalog.entry_repository import read_brand_status
from app.modules.catalog.entry_schemas import PaginationQuery
from app.modules.files.schemas import CategoryQuery, CreateFile, FileQuery, VersionQuery
from app.modules.files.storage import FILE_LIBRARY_LOCK, FORMATS, record_blob, storage_key
from app.modules.files.uploads import (
    check_expiry, find_upload, library_size, request_digest, storage_unavailable, upload_conflict,
)


MEDIA_BY_FORMAT = {value: key for key, value in FORMATS.items()}
VER_COLUMNS = """
    v.id, v.file_id, v.version_no, v.version_label, v.original_filename, v.uploaded_by, v.uploaded_at,
    v.trashed_at, b.byte_size, b.media_type, encode(b.sha256, 'hex') AS sha256, uploader.display_name AS uploaded_by_name
"""
VER_ROWS = """
    FROM public.file_versions v
    JOIN public.file_blobs b ON b.id = v.blob_id AND b.state = 'ready'
    JOIN public.app_users uploader ON uploader.id = v.uploaded_by
"""
SUMMARY_FIELDS = """
    f.id, f.owner_brand_id, f.category_id, f.display_name, f.created_by, f.created_at, f.lock_version AS version,
    f.trashed_at, category.display_name AS category_name, w.internal_name AS owner_brand_name,
    selected.grant_id, to_jsonb(selected) - 'grant_id' AS current_version
"""
SUMMARY_ROWS = f"""
    FROM public.library_files f
    JOIN public.file_categories category ON category.id = f.category_id
    JOIN public.brand_workspaces w ON w.id = f.owner_brand_id
    JOIN LATERAL (
        SELECT {VER_COLUMNS}, g.id AS grant_id
        {VER_ROWS}
        JOIN public.file_brand_grants g ON g.file_version_id = v.id
          AND g.brand_id = COALESCE(%s::uuid, f.owner_brand_id)
          AND g.revoked_at IS NULL AND g.revocation_requested_at IS NULL
        WHERE v.file_id = f.id AND v.trashed_at IS NULL
        ORDER BY v.version_no DESC LIMIT 1
    ) selected ON true
"""


def file_not_found() -> ApiError:
    return ApiError(404, "RESOURCE_NOT_FOUND", "找不到该文件或可用的版本。")


async def paginate(connection, fields: str, rows: str, order: str, params: tuple, query: PaginationQuery) -> dict:
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(f"""
            WITH matching AS NOT MATERIALIZED (SELECT {fields} {rows}),
            page AS (SELECT * FROM matching ORDER BY {order} LIMIT %s OFFSET %s)
            SELECT (SELECT count(*) FROM matching) AS total,
                   COALESCE((SELECT jsonb_agg(page ORDER BY {order}) FROM page), '[]') AS items
        """, (*params, query.page_size, (query.page - 1) * query.page_size))
        result = await cursor.fetchone()
    return {**result, "page": query.page, "page_size": query.page_size}


async def list_files(connection, query: FileQuery) -> dict:
    predicates = ["f.trashed_at IS NULL"]
    params: list[object] = [query.use_brand_id]
    for column, value in (
        ("f.owner_brand_id", query.owner_brand_id), ("f.category_id", query.category_id),
        ("selected.media_type", MEDIA_BY_FORMAT.get(query.format)),
    ):
        if value is not None:
            predicates.append(f"{column} = %s")
            params.append(value)
    if query.q:
        predicates.append("""(position(lower(%s) IN lower(f.display_name)) > 0
            OR position(lower(%s) IN lower(selected.original_filename)) > 0
            OR position(lower(%s) IN f.id::text) > 0)""")
        params.extend((query.q, query.q, query.q))
    rows = SUMMARY_ROWS + " WHERE " + " AND ".join(predicates)
    return await paginate(connection, SUMMARY_FIELDS, rows, "created_at DESC, id", tuple(params), query)


async def read_file(connection, file_id: UUID) -> dict:
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(f"""
            SELECT {SUMMARY_FIELDS} {SUMMARY_ROWS} WHERE f.id = %s AND f.trashed_at IS NULL
        """, (None, file_id))
        item = await cursor.fetchone()
    if item is None:
        raise file_not_found()
    return item


async def list_versions(connection, file_id: UUID, query: VersionQuery) -> dict:
    if query.use_brand_id is None:
        await read_file(connection, file_id)
        rows = VER_ROWS + " WHERE v.file_id = %s AND v.trashed_at IS NULL"
        return await paginate(connection, VER_COLUMNS, rows, "version_no DESC, id", (file_id,), query)
    exists = await connection.execute(
        "SELECT 1 FROM public.library_files WHERE id = %s AND trashed_at IS NULL", (file_id,),
    )
    if await exists.fetchone() is None:
        raise file_not_found()
    rows = VER_ROWS + """
        JOIN public.file_brand_grants g ON g.file_version_id = v.id AND g.brand_id = %s
          AND g.revoked_at IS NULL AND g.revocation_requested_at IS NULL
        JOIN public.library_files f ON f.id = v.file_id AND f.trashed_at IS NULL
        WHERE v.file_id = %s AND v.trashed_at IS NULL
    """
    return await paginate(
        connection, VER_COLUMNS + ", g.id AS grant_id", rows, "version_no DESC, id",
        (query.use_brand_id, file_id), query,
    )


async def read_version(connection, file_id: UUID, version_id: UUID) -> tuple[dict, str]:
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(f"""
            SELECT {VER_COLUMNS}, b.storage_key {VER_ROWS}
            JOIN public.library_files f ON f.id = v.file_id AND f.trashed_at IS NULL
            WHERE v.file_id = %s AND v.id = %s AND v.trashed_at IS NULL
        """, (file_id, version_id))
        version = await cursor.fetchone()
    if version is None:
        raise file_not_found()
    return version, version.pop("storage_key")


async def list_categories(connection, query: CategoryQuery) -> dict:
    return await paginate(
        connection, "id, code, display_name, sort_order, active AS is_active",
        "FROM public.file_categories WHERE (%s::boolean IS NULL OR active = %s)",
        "sort_order, id", (query.is_active, query.is_active), query,
    )


async def registered_result(connection, file_id: UUID, version_id: UUID, reused: bool) -> dict:
    item = await read_file(connection, file_id)
    version, _ = await read_version(connection, file_id, version_id)
    result = await connection.execute("""
        SELECT id FROM public.file_brand_grants WHERE brand_id = %s AND file_version_id = %s
        AND revoked_at IS NULL AND revocation_requested_at IS NULL
    """, (item["owner_brand_id"], version_id))
    grant = await result.fetchone()
    if grant is None:
        raise ApiError(409, "FILE_GRANT_REQUIRED", "该文件版本没有有效的品牌授权。")
    return {"file": item, "version": version, "grant_id": grant[0], "reused_blob": reused}


async def create_library_file(
    connection, body: CreateFile, key: str, session: StaffSession, settings: Settings, request_id: str,
) -> tuple[dict, bool]:
    await lock_permissions(connection, session, "file.upload")
    await connection.execute("SELECT pg_advisory_xact_lock(%s)", (FILE_LIBRARY_LOCK,))
    request_hash = request_digest(body)
    replay = await connection.execute("""
        SELECT consume_hash, consumed_file_id, consumed_version_id, consumed_reused_blob
        FROM public.file_upload_sessions WHERE actor_id = %s AND consume_key = %s
    """, (session.user_id, key))
    previous = await replay.fetchone()
    if previous:
        if previous[0] != request_hash:
            raise upload_conflict()
        return await registered_result(connection, previous[1], previous[2], previous[3]), False
    upload = await find_upload(connection, session.user_id, body.upload_id, lock=True)
    check_expiry(upload)
    if upload["status"] != "ready":
        raise ApiError(409, "UPLOAD_STATE_CONFLICT", "只有已通过校验且尚未入库的文件可以保存。")
    await read_brand_status(connection, body.owner_brand_id, write=True)
    category = await connection.execute("""
        SELECT id FROM public.file_categories WHERE id = %s AND active FOR SHARE
    """, (body.category_id,))
    if await category.fetchone() is None:
        raise ApiError(422, "FILE_CATEGORY_UNAVAILABLE", "请选择有效的文件分类。")

    blob_id, reused = await ensure_file_blob(connection, body.upload_id, upload, settings)
    existing = None
    if body.duplicate_action == "return_existing" and (reused or body.reuse_file_version_id):
        existing = await find_duplicate(connection, body.owner_brand_id, blob_id, body.reuse_file_version_id)
    file_id, version_id = existing or await insert_file(connection, body, upload, session, blob_id)
    created = existing is None
    await connection.execute("""
        UPDATE public.file_upload_sessions SET status = 'consumed', consume_key = %s, consume_hash = %s,
            consumed_file_id = %s, consumed_version_id = %s, consumed_reused_blob = %s WHERE id = %s
    """, (key, request_hash, file_id, version_id, reused, body.upload_id))
    result = await registered_result(connection, file_id, version_id, reused)
    changes = {"file_version_id": version_id, "reused_blob": reused}
    if created:
        changes["after"] = {
            "display_name": body.display_name, "category_id": body.category_id,
            "original_filename": upload["original_filename"], "media_type": upload["media_type"],
            "byte_size": upload["declared_byte_size"], "file_version_id": version_id,
        }
    await write_brand_audit(
        connection, request_id, session, body.owner_brand_id,
        action="file_create" if created else "file_reuse", object_kind="library_files", object_id=file_id,
        changes=changes,
    )
    return result, created


async def ensure_file_blob(connection, upload_id: UUID, upload: dict, settings: Settings) -> tuple[UUID, bool]:
    digest = upload["received_sha256"]
    byte_size = upload["declared_byte_size"]
    media_type = upload["media_type"]
    existing = await connection.execute("""
        SELECT id, byte_size, media_type, state FROM public.file_blobs WHERE sha256 = %s FOR SHARE
    """, (digest,))
    blob = await existing.fetchone()
    if blob and (blob[1], blob[2], blob[3]) != (byte_size, media_type, "ready"):
        raise storage_unavailable()
    if not blob and await library_size(connection) + byte_size > settings.file_capacity_bytes:
        raise ApiError(409, "FILE_QUOTA_EXCEEDED", "文件库可用容量不足。")
    try:
        await run_in_threadpool(record_blob, settings.file_root, upload_id, digest, byte_size, blob is not None)
    except OSError:
        raise storage_unavailable() from None
    if blob:
        return blob[0], True
    created = await connection.execute("""
        INSERT INTO public.file_blobs (sha256, byte_size, media_type, storage_key) VALUES (%s, %s, %s, %s) RETURNING id
    """, (digest, byte_size, media_type, storage_key(digest)))
    return (await created.fetchone())[0], False


async def find_duplicate(
    connection, brand_id: UUID, blob_id: UUID, selected: UUID | None,
) -> tuple[UUID, UUID] | None:
    candidates = await connection.execute("""
        SELECT f.id, v.id, f.display_name, v.original_filename, v.version_no FROM public.file_versions v
        JOIN public.library_files f ON f.id = v.file_id
        JOIN public.file_brand_grants g ON g.file_version_id = v.id AND g.brand_id = f.owner_brand_id
        WHERE f.owner_brand_id = %s AND v.blob_id = %s AND f.trashed_at IS NULL AND v.trashed_at IS NULL
          AND g.revoked_at IS NULL AND g.revocation_requested_at IS NULL
          AND (%s::uuid IS NULL OR v.id = %s)
        ORDER BY f.id, v.id LIMIT 21
    """, (brand_id, blob_id, selected, selected))
    matches = await candidates.fetchall()
    if selected and not matches:
        raise ApiError(409, "FILE_REUSE_CONFLICT", "所选文件版本内容不符或已不适用于该品牌。")
    if len(matches) > 1:
        raise ApiError(409, "FILE_DUPLICATE_AMBIGUOUS", "同品牌有多条相同内容，请从文件库选择已有版本，或明确另建记录。", details={
            "candidates": [{
                "file_id": item[0], "file_version_id": item[1], "display_name": item[2],
                "original_filename": item[3], "version_no": item[4],
            } for item in matches[:20]],
            "more": len(matches) > 20,
        })
    return (matches[0][0], matches[0][1]) if matches else None


async def insert_file(connection, body: CreateFile, upload: dict, session: StaffSession, blob_id: UUID) -> tuple[UUID, UUID]:
    file_row = await connection.execute("""
        INSERT INTO public.library_files (owner_brand_id, category_id, display_name, created_by)
        VALUES (%s, %s, %s, %s) RETURNING id
    """, (body.owner_brand_id, body.category_id, body.display_name, session.user_id))
    file_id = (await file_row.fetchone())[0]
    created = await connection.execute("""
        INSERT INTO public.file_versions (file_id, version_no, version_label, blob_id, original_filename, uploaded_by)
        VALUES (%s, 1, %s, %s, %s, %s) RETURNING id
    """, (file_id, body.version_label, blob_id, upload["original_filename"], session.user_id))
    version_id = (await created.fetchone())[0]
    await connection.execute("""
        INSERT INTO public.file_brand_grants (brand_id, file_version_id, granted_by)
        VALUES (%s, %s, %s)
    """, (body.owner_brand_id, version_id, session.user_id))
    return file_id, version_id


def content_path(root: Path, key: str, size: int) -> Path:
    path = root / key
    try:
        if path.is_file() and path.stat().st_size == size:
            return path
    except OSError:
        pass
    raise storage_unavailable()
