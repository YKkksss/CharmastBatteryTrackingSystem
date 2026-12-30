import json
from hashlib import sha256
from pathlib import PurePath
from uuid import UUID

from psycopg.rows import dict_row
from starlette.concurrency import run_in_threadpool

from app.config import Settings
from app.errors import ApiError
from app.modules.auth.repository import StaffSession
from app.modules.auth.permissions import lock_permissions
from app.modules.catalog.brand_support import lock_brand_admin, write_brand_audit
from app.modules.catalog.entry_repository import read_brand_status
from app.modules.catalog.entry_schemas import PaginationQuery
from app.modules.files.schemas import FILE_DISPLAY_NAME_LIMIT, CategoryQuery, CreateFile, CreateVersion, FileQuery, VersionQuery
from app.modules.files.storage import FILE_LIBRARY_LOCK, FORMATS, record_blob, storage_key
from app.modules.files.quota import capacity, notify_growth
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
    COALESCE((SELECT jsonb_agg(jsonb_build_object('id', m.id, 'brand_model', m.brand_model,
                                                'factory_model', m.factory_model) ORDER BY m.brand_model, m.id)
        FROM public.library_file_models fm JOIN public.product_models m ON m.id = fm.model_id
        WHERE fm.file_id = f.id AND m.deleted_at IS NULL), '[]') AS models,
    selected.grant_id, to_jsonb(selected) - 'grant_id' AS current_version
"""
SUMMARY_ROWS = f"""
    FROM public.library_files f
    JOIN public.file_categories category ON category.id = f.category_id
    LEFT JOIN public.brand_workspaces w ON w.id = f.owner_brand_id
    CROSS JOIN (SELECT %s::uuid AS id) target_brand
    JOIN LATERAL (
        SELECT {VER_COLUMNS}, g.id AS grant_id
        {VER_ROWS}
        LEFT JOIN public.file_brand_grants g ON g.file_version_id = v.id
          AND g.brand_id = COALESCE(target_brand.id, f.owner_brand_id)
          AND g.revoked_at IS NULL AND g.revocation_requested_at IS NULL
        WHERE v.file_id = f.id AND v.trashed_at IS NULL
          AND (target_brand.id IS NULL OR g.id IS NOT NULL)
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
    predicates = ["f.purged_at IS NULL", "f.trashed_at IS NOT NULL" if query.trashed else "f.trashed_at IS NULL"]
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
    if query.model_id is not None:
        predicates.append("EXISTS (SELECT 1 FROM public.library_file_models fm WHERE fm.file_id = f.id AND fm.model_id = %s)")
        params.append(query.model_id)
    rows = SUMMARY_ROWS + " WHERE " + " AND ".join(predicates)
    return await paginate(connection, SUMMARY_FIELDS, rows, "created_at DESC, id", tuple(params), query)


async def read_file(connection, file_id: UUID, *, include_trash: bool = False) -> dict:
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(f"""
            SELECT {SUMMARY_FIELDS} {SUMMARY_ROWS} WHERE f.id = %s AND f.purged_at IS NULL
            AND (%s OR f.trashed_at IS NULL)
        """, (None, file_id, include_trash))
        item = await cursor.fetchone()
    if item is None:
        raise file_not_found()
    return item


async def list_versions(connection, file_id: UUID, query: VersionQuery) -> dict:
    trash_filter = "v.trashed_at IS NOT NULL" if query.trashed else "v.trashed_at IS NULL"
    if query.use_brand_id is None:
        await read_file(connection, file_id, include_trash=True)
        rows = VER_ROWS + " WHERE v.file_id = %s AND " + trash_filter
        return await paginate(connection, VER_COLUMNS, rows, "version_no DESC, id", (file_id,), query)
    exists = await connection.execute(
        "SELECT 1 FROM public.library_files WHERE id = %s AND trashed_at IS NULL", (file_id,),
    )
    if await exists.fetchone() is None:
        raise file_not_found()
    rows = VER_ROWS + f"""
        JOIN public.file_brand_grants g ON g.file_version_id = v.id AND g.brand_id = %s
          AND g.revoked_at IS NULL AND g.revocation_requested_at IS NULL
        JOIN public.library_files f ON f.id = v.file_id AND f.trashed_at IS NULL
        WHERE v.file_id = %s AND {trash_filter}
    """
    return await paginate(
        connection, VER_COLUMNS + ", g.id AS grant_id", rows, "version_no DESC, id",
        (query.use_brand_id, file_id), query,
    )


async def read_version(connection, file_id: UUID, version_id: UUID) -> tuple[dict, str]:
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(f"""
            SELECT {VER_COLUMNS}, b.storage_backend, b.storage_key {VER_ROWS}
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
        SELECT id FROM public.file_brand_grants WHERE file_version_id = %s
        AND revoked_at IS NULL AND revocation_requested_at IS NULL
        ORDER BY (brand_id = %s) DESC NULLS LAST, brand_id LIMIT 1
    """, (version_id, item["owner_brand_id"]))
    grant = await result.fetchone()
    return {"file": item, "version": version, "grant_id": grant[0] if grant else None, "reused_blob": reused}


async def create_library_file(
    connection, body: CreateFile, key: str, session: StaffSession, settings: Settings, request_id: str,
) -> tuple[dict, bool]:
    await lock_permissions(connection, session, "file.upload")
    await connection.execute("SELECT pg_advisory_xact_lock(%s)", (FILE_LIBRARY_LOCK,))
    request_hash = request_digest(body) if body.model_ids else sha256(json.dumps(
        body.model_dump(mode="json", exclude={"model_ids"}), sort_keys=True, separators=(",", ":"),
    ).encode()).digest()
    previous = await replay_registration(connection, session, key, request_hash)
    if previous is not None:
        return previous, False
    upload = await ready_registration_upload(connection, session, body.upload_id)
    if body.owner_brand_id is not None:
        await read_brand_status(connection, body.owner_brand_id)
    category_id = await validate_category(connection, body.category_id)
    model_ids = await validate_models(connection, body.model_ids)
    display_name = body.display_name or default_display_name(upload["original_filename"])

    blob_id, reused = await ensure_file_blob(connection, body.upload_id, upload, settings)
    existing = None
    if body.duplicate_action == "return_existing" and (reused or body.reuse_file_version_id):
        existing = await find_duplicate(connection, body, blob_id, category_id, model_ids)
    file_id, version_id = existing or await insert_file(connection, body, display_name, category_id, upload, session, blob_id)
    created = existing is None
    if created and model_ids:
        await set_file_models(connection, file_id, model_ids)
    result = await consume_registration(connection, body.upload_id, key, request_hash, file_id, version_id, reused)
    changes = {"file_version_id": version_id, "reused_blob": reused}
    if created:
        changes["after"] = {
            "display_name": display_name, "category_id": category_id, "owner_brand_id": body.owner_brand_id,
            "original_filename": upload["original_filename"], "media_type": upload["media_type"],
            "byte_size": upload["declared_byte_size"], "file_version_id": version_id, "model_ids": model_ids,
        }
    await write_brand_audit(
        connection, request_id, session, body.owner_brand_id,
        action="file_create" if created else "file_reuse", object_kind="library_files", object_id=file_id,
        changes=changes,
    )
    return result, created


def default_display_name(filename: str) -> str:
    if len(filename) <= FILE_DISPLAY_NAME_LIMIT:
        return filename
    extension = PurePath(filename).suffix
    if len(extension) < FILE_DISPLAY_NAME_LIMIT:
        return filename[:FILE_DISPLAY_NAME_LIMIT - len(extension)].rstrip() + extension
    return filename[:FILE_DISPLAY_NAME_LIMIT].rstrip()


async def replay_registration(connection, session: StaffSession, key: str, request_hash: bytes) -> dict | None:
    replay = await connection.execute("""
        SELECT consume_hash, consumed_file_id, consumed_version_id, consumed_reused_blob
        FROM public.file_upload_sessions WHERE actor_id = %s AND consume_key = %s
    """, (session.user_id, key))
    previous = await replay.fetchone()
    if previous:
        if previous[0] != request_hash:
            raise upload_conflict()
        return await registered_result(connection, previous[1], previous[2], previous[3])
    return None


async def ready_registration_upload(connection, session: StaffSession, upload_id: UUID) -> dict:
    upload = await find_upload(connection, session.user_id, upload_id, lock=True)
    check_expiry(upload)
    if upload["status"] != "ready":
        raise ApiError(409, "UPLOAD_STATE_CONFLICT", "只有已通过校验且尚未入库的文件可以保存。")
    return upload


async def validate_category(connection, category_id: UUID | None) -> UUID:
    category = await connection.execute("""
        SELECT id FROM public.file_categories
        WHERE (%s::uuid IS NULL AND code = 'other') OR (id = %s AND active) FOR SHARE
    """, (category_id, category_id))
    row = await category.fetchone()
    if row is None:
        raise ApiError(422, "FILE_CATEGORY_UNAVAILABLE", "请选择有效的文件分类。")
    return row[0]


async def validate_models(connection, model_ids: list[UUID]) -> list[UUID]:
    ids = list(dict.fromkeys(model_ids))
    if ids:
        result = await connection.execute("""
            SELECT id FROM public.product_models
            WHERE id = ANY(%s::uuid[]) AND deleted_at IS NULL FOR SHARE
        """, (ids,))
        if len(await result.fetchall()) != len(ids):
            raise ApiError(422, "FILE_MODEL_UNAVAILABLE", "请选择仍存在的型号。")
    return ids


async def set_file_models(connection, file_id: UUID, ids: list[UUID]) -> None:
    await connection.execute("DELETE FROM public.library_file_models WHERE file_id = %s", (file_id,))
    if ids:
        await connection.execute("""
            INSERT INTO public.library_file_models (file_id, model_id)
            SELECT %s, model_id FROM unnest(%s::uuid[]) AS models(model_id)
        """, (file_id, ids))


async def consume_registration(
    connection, upload_id: UUID, key: str, request_hash: bytes, file_id: UUID, version_id: UUID, reused: bool,
) -> dict:
    await connection.execute("""
        UPDATE public.file_upload_sessions SET status = 'consumed', consume_key = %s, consume_hash = %s,
            consumed_file_id = %s, consumed_version_id = %s, consumed_reused_blob = %s WHERE id = %s
    """, (key, request_hash, file_id, version_id, reused, upload_id))
    return await registered_result(connection, file_id, version_id, reused)


async def create_library_version(
    connection, file_id: UUID, body: CreateVersion, key: str, session: StaffSession, settings: Settings, request_id: str,
) -> tuple[dict, bool]:
    await lock_brand_admin(connection, session)
    await lock_permissions(connection, session, "file.upload")
    await connection.execute("SELECT pg_advisory_xact_lock(%s)", (FILE_LIBRARY_LOCK,))
    request_hash = sha256(file_id.bytes + request_digest(body)).digest()
    previous = await replay_registration(connection, session, key, request_hash)
    if previous is not None:
        return previous, False
    upload = await ready_registration_upload(connection, session, body.upload_id)
    row = await connection.execute("""
        SELECT owner_brand_id FROM public.library_files WHERE id = %s AND trashed_at IS NULL FOR UPDATE
    """, (file_id,))
    file = await row.fetchone()
    if file is None:
        raise file_not_found()
    version_row = await connection.execute(
        "SELECT max(version_no) FROM public.file_versions WHERE file_id = %s", (file_id,),
    )
    version_no = (await version_row.fetchone())[0] + 1
    blob_id, reused = await ensure_file_blob(connection, body.upload_id, upload, settings)
    version_id = await insert_version(connection, file_id, version_no, body.version_label, upload, session, blob_id)
    await connection.execute("UPDATE public.library_files SET lock_version = lock_version + 1 WHERE id = %s", (file_id,))
    result = await consume_registration(connection, body.upload_id, key, request_hash, file_id, version_id, reused)
    await write_brand_audit(
        connection, request_id, session, file[0], action="file_version_create", object_kind="library_files",
        object_id=file_id, changes={"after": result["version"], "reused_blob": reused},
    )
    return result, True


async def ensure_file_blob(connection, upload_id: UUID, upload: dict, settings: Settings) -> tuple[UUID, bool]:
    digest = upload["received_sha256"]
    byte_size = upload["declared_byte_size"]
    media_type = upload["media_type"]
    existing = await connection.execute("""
        SELECT id, byte_size, media_type, state, storage_backend FROM public.file_blobs WHERE sha256 = %s FOR SHARE
    """, (digest,))
    blob = await existing.fetchone()
    if blob and blob[1:4] != (byte_size, media_type, "ready"):
        raise storage_unavailable()
    if not blob:
        used = await library_size(connection)
        limit = await capacity(connection, settings)
        if limit and used + byte_size > limit:
            raise ApiError(409, "FILE_QUOTA_EXCEEDED", "文件库可用容量不足。")
    backend = blob[4] if blob else upload["storage_backend"]
    try:
        await run_in_threadpool(record_blob, settings, upload_id, digest, byte_size, blob is not None,
                                backend=backend, media_type=media_type)
    except OSError:
        raise storage_unavailable() from None
    if blob:
        return blob[0], True
    created = await connection.execute("""
        INSERT INTO public.file_blobs (sha256, byte_size, media_type, storage_key, storage_backend)
        VALUES (%s, %s, %s, %s, %s) RETURNING id
    """, (digest, byte_size, media_type, storage_key(digest), backend))
    await notify_growth(connection, used, used + byte_size)
    return (await created.fetchone())[0], False


async def find_duplicate(
    connection, body: CreateFile, blob_id: UUID, category_id: UUID, model_ids: list[UUID],
) -> tuple[UUID, UUID] | None:
    selected = body.reuse_file_version_id
    candidates = await connection.execute("""
        SELECT f.id, v.id, f.display_name, v.original_filename, v.version_no, f.category_id,
            ARRAY(SELECT fm.model_id FROM public.library_file_models fm
                JOIN public.product_models m ON m.id = fm.model_id AND m.deleted_at IS NULL
                WHERE fm.file_id = f.id) AS model_ids
        FROM public.file_versions v
        JOIN public.library_files f ON f.id = v.file_id
        WHERE v.blob_id = %s AND f.trashed_at IS NULL AND v.trashed_at IS NULL
          AND CASE WHEN %s::uuid IS NULL THEN f.owner_brand_id IS NOT DISTINCT FROM %s::uuid ELSE v.id = %s END
        ORDER BY f.id, v.id LIMIT 21
    """, (blob_id, selected, body.owner_brand_id, selected))
    matches = await candidates.fetchall()
    if selected and not matches:
        raise ApiError(409, "FILE_REUSE_CONFLICT", "所选文件版本内容不符或已不可用。")
    mismatched_labels = len(matches) == 1 and (matches[0][5] != category_id or set(matches[0][6]) != set(model_ids))
    if not selected and (len(matches) > 1 or mismatched_labels):
        message = "发现多条同内容文件，请选择复用已有版本或另建记录。"
        if mismatched_labels:
            message = "同内容文件的分类或型号标签与本次填写不同，请选择复用已有版本或另建记录。"
        raise ApiError(409, "FILE_DUPLICATE_AMBIGUOUS", message, details={
            "candidates": [{
                "file_id": item[0], "file_version_id": item[1], "display_name": item[2],
                "original_filename": item[3], "version_no": item[4],
            } for item in matches[:20]],
            "more": len(matches) > 20,
        })
    return (matches[0][0], matches[0][1]) if matches else None


async def insert_file(
    connection, body: CreateFile, display_name: str, category_id: UUID, upload: dict, session: StaffSession, blob_id: UUID,
) -> tuple[UUID, UUID]:
    file_row = await connection.execute("""
        INSERT INTO public.library_files (owner_brand_id, category_id, display_name, created_by)
        VALUES (%s, %s, %s, %s) RETURNING id
    """, (body.owner_brand_id, category_id, display_name, session.user_id))
    file_id = (await file_row.fetchone())[0]
    version_id = await insert_version(connection, file_id, 1, body.version_label, upload, session, blob_id)
    return file_id, version_id


async def insert_version(
    connection, file_id: UUID, number: int, label: str | None,
    upload: dict, session: StaffSession, blob_id: UUID,
) -> UUID:
    created = await connection.execute("""
        INSERT INTO public.file_versions (file_id, version_no, version_label, blob_id, original_filename, uploaded_by)
        VALUES (%s, %s, %s, %s, %s, %s) RETURNING id
    """, (file_id, number, label, blob_id, upload["original_filename"], session.user_id))
    return (await created.fetchone())[0]
