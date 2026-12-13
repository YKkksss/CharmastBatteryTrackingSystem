from datetime import datetime, timedelta
from uuid import UUID, uuid4

from psycopg.rows import dict_row

from app.errors import ApiError
from app.modules.auth.repository import StaffSession
from app.modules.catalog.brand_support import lock_brand_admin, match_version, write_brand_audit
from app.modules.catalog.entry_repository import read_brand_status
from app.modules.files.library import file_not_found, read_file, set_file_models, validate_category, validate_models
from app.modules.files.references import find_references, require_no_references
from app.modules.files.schemas import CreateCategory, GrantBrand, ReferenceQuery, UpdateCategory, UpdateFile
from app.modules.files.storage import FILE_LIBRARY_LOCK


async def lock_file(connection, file_id: UUID, expected: int | None = None) -> dict:
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute("""
            SELECT id, owner_brand_id, lock_version AS version, trashed_at
            FROM public.library_files WHERE id = %s AND purged_at IS NULL FOR UPDATE
        """, (file_id,))
        item = await cursor.fetchone()
    if item is None:
        raise file_not_found()
    if expected is not None:
        match_version(expected, item["version"])
    return item


async def update_file(connection, file_id: UUID, body: UpdateFile, expected: int, session: StaffSession, request_id: str) -> dict:
    await lock_brand_admin(connection, session)
    file = await lock_file(connection, file_id, expected)
    if file["trashed_at"] is not None:
        raise file_not_found()
    before = await read_file(connection, file_id)
    category_id = await validate_category(connection, body.category_id) if "category_id" in body.model_fields_set else before["category_id"]
    owner_brand_id = body.owner_brand_id if "owner_brand_id" in body.model_fields_set else file["owner_brand_id"]
    if body.owner_brand_id is not None:
        await read_brand_status(connection, body.owner_brand_id)
    if body.model_ids is not None:
        ids = await validate_models(connection, body.model_ids)
        await set_file_models(connection, file_id, ids)
    await connection.execute("""
        UPDATE public.library_files SET display_name = COALESCE(%s, display_name),
            category_id = %s, owner_brand_id = %s, lock_version = lock_version + 1 WHERE id = %s
    """, (body.display_name, category_id, owner_brand_id, file_id))
    after = await read_file(connection, file_id)
    keys = ("display_name", "category_id", "owner_brand_id", "models")
    await write_brand_audit(
        connection, request_id, session, file["owner_brand_id"], action="file_update", object_kind="library_files",
        object_id=file_id, changes={"before": {key: before[key] for key in keys}, "after": {key: after[key] for key in keys}},
    )
    return after


async def lock_version(connection, file_id: UUID, version_id: UUID) -> dict:
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute("""
            SELECT id, trashed_at, blob_id FROM public.file_versions
            WHERE file_id = %s AND id = %s AND purged_at IS NULL FOR UPDATE
        """, (file_id, version_id))
        version = await cursor.fetchone()
    if version is None:
        raise file_not_found()
    return version


def add_purge_date(record: dict, retention_days: int) -> dict:
    trashed_at = record.get("trashed_at")
    if trashed_at is not None:
        if isinstance(trashed_at, str):
            trashed_at = datetime.fromisoformat(trashed_at)
        record["purge_after"] = trashed_at + timedelta(days=retention_days)
    return record


async def change_trash_state(
    connection, file_id: UUID, expected: int, session: StaffSession, request_id: str, *, restore: bool,
    version_id: UUID | None = None,
) -> dict:
    await lock_brand_admin(connection, session)
    item = await lock_version(connection, file_id, version_id) if version_id is not None else None
    file = await lock_file(connection, file_id, expected)
    if version_id is not None and file["trashed_at"] is not None:
        raise ApiError(409, "FILE_TRASHED", "请先恢复文件，再操作单独版本。")
    item = item if item is not None else file
    if restore != (item["trashed_at"] is not None):
        return await read_file(connection, file_id, include_trash=True)
    if not restore:
        await require_no_references(connection, file_id, version_id)
        if version_id is not None:
            cursor = await connection.execute("""
                SELECT 1 FROM public.file_versions WHERE file_id = %s AND id <> %s AND trashed_at IS NULL LIMIT 1
            """, (file_id, version_id))
            if await cursor.fetchone() is None:
                raise ApiError(409, "LAST_FILE_VERSION", "当前是最后一个可用版本，请回收整个文件。")
    table = "file_versions" if version_id is not None else "library_files"
    timestamp = "NULL" if restore else "CURRENT_TIMESTAMP"
    actor = None if restore else session.user_id
    cursor = await connection.execute(f"""
        UPDATE public.{table} SET trashed_at = {timestamp}, trashed_by = %s WHERE id = %s RETURNING trashed_at
    """, (actor, item["id"]))
    trashed_at = (await cursor.fetchone())[0]
    await connection.execute("UPDATE public.library_files SET lock_version = lock_version + 1 WHERE id = %s", (file_id,))
    prefix = "file_version" if version_id is not None else "file"
    await write_brand_audit(
        connection, request_id, session, file["owner_brand_id"], action=f"{prefix}_{'restore' if restore else 'trash'}",
        object_kind="library_files", object_id=file_id, changes={
            "file_version_id": version_id, "before": {"trashed_at": item["trashed_at"]}, "after": {"trashed_at": trashed_at},
        },
    )
    return await read_file(connection, file_id, include_trash=True)


async def purge_file(
    connection, file_id: UUID, expected: int, retention_days: int, session: StaffSession, request_id: str,
    *, version_id: UUID | None = None,
) -> None:
    await lock_brand_admin(connection, session)
    await connection.execute("SELECT pg_advisory_xact_lock(%s)", (FILE_LIBRARY_LOCK,))
    affected = await connection.execute("""
        SELECT id, blob_id, trashed_at FROM public.file_versions WHERE file_id = %s AND purged_at IS NULL
            AND (%s::uuid IS NULL OR id = %s) ORDER BY id FOR UPDATE
    """, (file_id, version_id, version_id))
    versions = await affected.fetchall()
    file = await lock_file(connection, file_id, expected)
    if version_id is not None and file["trashed_at"] is not None:
        raise ApiError(409, "FILE_TRASHED", "文件已在回收站，请处理整个文件。")
    if not versions:
        raise file_not_found()
    trashed_at = versions[0][2] if version_id is not None else file["trashed_at"]
    if trashed_at is None:
        raise ApiError(409, "FILE_NOT_TRASHED", "文件或版本进入回收站后才可清理。")
    purge_after = trashed_at + timedelta(days=retention_days)
    clock = await connection.execute("SELECT CURRENT_TIMESTAMP")
    if (await clock.fetchone())[0] < purge_after:
        raise ApiError(409, "FILE_TRASH_RETENTION", "文件仍在回收站保留期内。", details={"purge_after": purge_after.isoformat()})
    await require_no_references(connection, file_id, version_id)
    await connection.execute("""
        UPDATE public.file_versions SET purged_at = CURRENT_TIMESTAMP, blob_id = NULL,
            trashed_at = COALESCE(trashed_at, CURRENT_TIMESTAMP), trashed_by = COALESCE(trashed_by, %s)
        WHERE id = ANY(%s::uuid[])
    """, (session.user_id, [row[0] for row in versions]))
    blobs = await connection.execute("""
        UPDATE public.file_blobs b SET state = 'deleting'
        WHERE id = ANY(%s::uuid[]) AND NOT EXISTS (SELECT 1 FROM public.file_versions v WHERE v.blob_id = b.id)
        RETURNING id
    """, (list({row[1] for row in versions}),))
    await connection.execute("""
        UPDATE public.library_files SET lock_version = lock_version + 1,
            purged_at = CASE WHEN %s::uuid IS NULL THEN CURRENT_TIMESTAMP ELSE purged_at END WHERE id = %s
    """, (version_id, file_id))
    await write_brand_audit(
        connection, request_id, session, file["owner_brand_id"],
        action="file_version_purge" if version_id is not None else "file_purge", object_kind="library_files",
        object_id=file_id, changes={"version_ids": [row[0] for row in versions], "scheduled_blobs": len(await blobs.fetchall())},
    )


async def get_grants(connection, file_id: UUID, version_id: UUID) -> dict:
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute("""
            SELECT g.id, g.brand_id, w.internal_name AS brand_name, g.basis, g.reason, g.granted_at
            FROM public.file_versions v
            JOIN public.library_files f ON f.id = v.file_id
            LEFT JOIN public.file_brand_grants g ON g.file_version_id = v.id AND g.revoked_at IS NULL
            LEFT JOIN public.brand_workspaces w ON w.id = g.brand_id
            WHERE v.file_id = %s AND v.id = %s AND f.trashed_at IS NULL AND v.trashed_at IS NULL
            ORDER BY g.basis DESC, w.internal_name, g.id
        """, (file_id, version_id))
        items = await cursor.fetchall()
    if not items:
        raise file_not_found()
    return {"items": [item for item in items if item["id"] is not None]}


async def authorize_brand(
    connection, file_id: UUID, version_id: UUID, body: GrantBrand, session: StaffSession, request_id: str,
) -> dict:
    await lock_brand_admin(connection, session)
    version = await lock_version(connection, file_id, version_id)
    file = await lock_file(connection, file_id)
    if file["trashed_at"] is not None or version["trashed_at"] is not None:
        raise file_not_found()
    await read_brand_status(connection, body.brand_id, write=True)
    result = await connection.execute("""
        INSERT INTO public.file_brand_grants (brand_id, file_version_id, basis, granted_by, reason)
        VALUES (%s, %s, 'admin_confirmed', %s, %s)
        ON CONFLICT (file_version_id, brand_id) WHERE revoked_at IS NULL DO NOTHING RETURNING id
    """, (body.brand_id, version_id, session.user_id, body.reason))
    grant = await result.fetchone()
    if grant is not None:
        await write_brand_audit(
            connection, request_id, session, file["owner_brand_id"], action="file_grant_create",
            object_kind="library_files", object_id=file_id,
            changes={"grant_id": grant[0], "file_version_id": version_id, "granted_brand_id": body.brand_id}, reason=body.reason,
        )
    return await get_grants(connection, file_id, version_id)


async def revoke_brand(connection, file_id: UUID, version_id: UUID, grant_id: UUID, session: StaffSession, request_id: str) -> dict:
    await lock_brand_admin(connection, session)
    result = await connection.execute("""
        SELECT g.basis, g.brand_id FROM public.file_brand_grants g JOIN public.file_versions v ON v.id = g.file_version_id
        WHERE g.id = %s AND v.id = %s AND v.file_id = %s AND g.revoked_at IS NULL FOR UPDATE OF g
    """, (grant_id, version_id, file_id))
    grant = await result.fetchone()
    if grant is None:
        raise file_not_found()
    if grant[0] == "owner":
        raise ApiError(409, "FILE_OWNER_GRANT", "文件所属品牌的授权由文件状态管理。")
    file = await lock_file(connection, file_id)
    data = await find_references(connection, file_id, ReferenceQuery(version_id=version_id, page_size=20), grant_id=grant_id)
    if data["total"]:
        raise ApiError(409, "FILE_IN_USE", "该品牌仍有资料引用此授权。", details=data)
    await connection.execute("""
        UPDATE public.file_brand_grants SET revoked_at = CURRENT_TIMESTAMP, revoked_by = %s,
            lock_version = lock_version + 1 WHERE id = %s
    """, (session.user_id, grant_id))
    await write_brand_audit(
        connection, request_id, session, file["owner_brand_id"], action="file_grant_revoke", object_kind="library_files",
        object_id=file_id, changes={"grant_id": grant_id, "file_version_id": version_id, "granted_brand_id": grant[1]},
    )
    return await get_grants(connection, file_id, version_id)


CATEGORY_FIELDS = "id, code, display_name, sort_order, active AS is_active"


async def create_category(connection, body: CreateCategory, session: StaffSession, request_id: str) -> dict:
    await lock_brand_admin(connection, session)
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(f"""
            INSERT INTO public.file_categories (code, display_name, sort_order)
            VALUES (%s, %s, %s) RETURNING {CATEGORY_FIELDS}
        """, (f"custom_{uuid4().hex}", body.display_name, body.sort_order))
        item = await cursor.fetchone()
    await write_brand_audit(
        connection, request_id, session, None, action="file_category_create", object_kind="file_categories",
        object_id=item["id"], changes={"after": item},
    )
    return item


async def update_category(connection, category_id: UUID, body: UpdateCategory, session: StaffSession, request_id: str) -> dict:
    await lock_brand_admin(connection, session)
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(f"SELECT {CATEGORY_FIELDS} FROM public.file_categories WHERE id = %s FOR UPDATE", (category_id,))
        before = await cursor.fetchone()
        if before is None:
            raise ApiError(404, "RESOURCE_NOT_FOUND", "找不到该文件分类。")
        await cursor.execute(f"""
            UPDATE public.file_categories SET display_name = COALESCE(%s, display_name),
                sort_order = COALESCE(%s, sort_order), active = COALESCE(%s, active) WHERE id = %s
            RETURNING {CATEGORY_FIELDS}
        """, (body.display_name, body.sort_order, body.is_active, category_id))
        after = await cursor.fetchone()
    await write_brand_audit(
        connection, request_id, session, None, action="file_category_update", object_kind="file_categories",
        object_id=category_id, changes={"before": before, "after": after},
    )
    return after
