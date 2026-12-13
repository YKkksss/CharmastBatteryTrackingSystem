from hashlib import sha256
from json import dumps
from uuid import UUID

from fastapi.encoders import jsonable_encoder
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.errors import ApiError
from app.modules.catalog.brand_profiles import load_profile, save_profile_revision
from app.modules.catalog.brand_support import brand_not_found, match_version, validate_display_text, write_brand_audit
from app.modules.catalog.identity import validate_brand_code
from app.modules.catalog.logos import store_brand_logo


BRAND_COLUMNS = """
    b.id, b.code, b.internal_name, b.description, b.status, b.lock_version AS version,
    b.updated_at, r.source_data #>> '{theme,public_brand_name}' AS public_name,
    draft.logo_file_id AS draft_logo_file_id,
    CASE WHEN d.state = 'verified' AND d.active_for_new_routes AND d.tls_expires_at > CURRENT_TIMESTAMP
         THEN d.host END AS primary_domain,
    d.host AS planned_domain, d.state AS domain_state, s.id AS default_template_subject_id
"""

BRAND_RELATIONS = """
    FROM public.brand_workspaces AS b
    LEFT JOIN public.content_subjects AS s ON s.brand_id = b.id AND s.subject_kind = 'brand_template'
    LEFT JOIN public.content_revisions AS r
      ON r.brand_id = b.id AND r.subject_id = s.id AND r.id = s.effective_revision_id
    LEFT JOIN public.content_revisions AS draft
      ON draft.brand_id = b.id AND draft.subject_id = s.id AND draft.id = s.draft_revision_id
    LEFT JOIN LATERAL (
        SELECT host, state, active_for_new_routes, tls_expires_at
        FROM public.brand_domains WHERE brand_id = b.id AND state <> 'retired'
        ORDER BY (state = 'verified' AND active_for_new_routes) DESC, created_at, id
        LIMIT 1
    ) AS d ON true
"""

BRAND_DELETE_BLOCKERS = {
    "published_brand": "该品牌曾经公开，必须保留原品牌和公开资料。",
    "issued_qr": "该品牌已签发二维码，必须保留原链接和批次归属。",
    "legacy_address": "该品牌已登记历史地址，必须保留原地址和批次归属。",
    "reserved_address": "该品牌已有固定批次地址，必须保留原地址和批次归属。",
    "verified_domain": "该品牌已有通过验证的域名，必须保留原网站绑定。",
    "model_qr": "该品牌仍有型号二维码，请先在二维码管理中删除或完成撤下。",
}


class WorkspaceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    description: str | None = Field(default=None, max_length=2000)

    @field_validator("description", mode="before")
    @classmethod
    def clean_description(cls, value: object) -> object:
        return (validate_display_text(value, "\r\n\t") or None) if isinstance(value, str) else value

    @field_validator("internal_name", mode="before", check_fields=False)
    @classmethod
    def clean_name(cls, value: object) -> object:
        if value is None:
            raise ValueError("工作区名称不能为空。")
        return validate_display_text(value) if isinstance(value, str) else value


class BrandCreate(WorkspaceInput):
    code: str = Field(min_length=1, max_length=64)
    internal_name: str = Field(min_length=1, max_length=120)

    @field_validator("code")
    @classmethod
    def check_code(cls, value: str) -> str:
        return validate_brand_code(value)


class BrandPatch(WorkspaceInput):
    internal_name: str | None = Field(default=None, min_length=1, max_length=120)

    @model_validator(mode="after")
    def require_change(self):
        if not self.model_fields_set:
            raise ValueError("请提供至少一个要修改的工作区字段。")
        return self


async def find_brand(connection, brand_id: UUID) -> dict:
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(f"""
            SELECT {BRAND_COLUMNS} {BRAND_RELATIONS} WHERE b.id = %s AND b.deleted_at IS NULL
        """, (brand_id,))
        result = await cursor.fetchone()
    if result is None:
        raise brand_not_found()
    return result


async def create_brand(
    connection, body: BrandCreate, session, request_id: str, request_key: str,
    *, initial_profile: dict | None = None, logo_data: bytes | None = None,
) -> dict:
    request_hash = sha256(body.model_dump_json().encode("utf-8")).digest()
    if initial_profile is not None:
        profile_bytes = dumps(initial_profile, sort_keys=True, default=str).encode("utf-8")
        request_hash = sha256(request_hash + sha256(logo_data or b"").digest() + profile_bytes).digest()
    await connection.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (
        f"brand-create:{session.user_id}:{request_key}",
    ))
    replay = await connection.execute("""
        SELECT r.request_hash, r.response_data, b.deleted_at
        FROM public.brand_create_requests r JOIN public.brand_workspaces b ON b.id = r.brand_id
        WHERE r.actor_id = %s AND r.request_key = %s
    """, (session.user_id, request_key))
    existing = await replay.fetchone()
    if existing is not None:
        if existing[0] != request_hash:
            raise ApiError(409, "IDEMPOTENCY_CONFLICT", "此幂等键已用于另一笔品牌新增请求。")
        if existing[2] is not None:
            raise ApiError(409, "STATE_CONFLICT", "此请求创建的品牌已删除。")
        response = existing[1]
        if "draft_logo_file_id" not in response:
            brand = await find_brand(connection, UUID(response["id"]))
            response["draft_logo_file_id"] = brand["draft_logo_file_id"]
        return response

    result = await connection.execute("""
        INSERT INTO public.brand_workspaces (code, internal_name, description, updated_by)
        VALUES (%s, %s, %s, %s)
        ON CONFLICT (code) DO NOTHING
        RETURNING id
    """, (body.code, body.internal_name, body.description, session.user_id))
    row = await result.fetchone()
    if row is None:
        raise ApiError(409, "BRAND_CODE_CONFLICT", "该品牌代码已使用。", details={"code": body.code})
    brand_id = row[0]

    subject = await connection.execute("""
        INSERT INTO public.content_subjects (brand_id, subject_kind)
        VALUES (%s, 'brand_template') RETURNING id
    """, (brand_id,))
    subject_id = (await subject.fetchone())[0]
    document = {
        "summary": {},
        "theme": {
            "public_brand_name": None,
            "official_website_url": None,
            "palette": {"primary": None},
            "logo_slot_key": None,
        },
        "blocks": [],
        "fields": [],
        "attachments": [],
    }
    await connection.execute("""
        WITH initial_revision AS (
            INSERT INTO public.content_revisions
                (brand_id, subject_id, revision_no, revision_kind, schema_version, source_locale,
                 source_data, content_hash, created_by)
            SELECT %s, %s, 1, 'draft', 1, 'en', document, sha256(convert_to(document::text, 'UTF8')), %s
            FROM (VALUES (%s::jsonb)) AS initial(document)
            RETURNING id
        )
        UPDATE public.content_subjects SET draft_revision_id = initial_revision.id, draft_version = 1
        FROM initial_revision WHERE content_subjects.id = %s
    """, (brand_id, subject_id, session.user_id, Jsonb(document), subject_id))
    if initial_profile is not None:
        if logo_data is not None:
            logo_id = await store_brand_logo(connection, brand_id, logo_data, session.user_id)
            initial_profile = {**initial_profile, "logo_file_id": logo_id}
        await save_profile_revision(connection, await load_profile(connection, brand_id), initial_profile, session, request_id)
    created = await find_brand(connection, brand_id)
    await connection.execute("""
        INSERT INTO public.brand_create_requests (actor_id, request_key, request_hash, brand_id, response_data)
        VALUES (%s, %s, %s, %s, %s)
    """, (session.user_id, request_key, request_hash, brand_id, Jsonb(jsonable_encoder(created))))
    await write_brand_audit(
        connection, request_id, session, brand_id,
        action="brand_create", object_kind="brand_workspace", object_id=brand_id,
        changes={"after": body.model_dump()},
    )
    return created


async def update_brand(connection, brand_id: UUID, body: BrandPatch, expected: int, session, request_id: str) -> dict:
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute("""
            SELECT internal_name, description, status, lock_version AS version
            FROM public.brand_workspaces WHERE id = %s AND deleted_at IS NULL FOR UPDATE
        """, (brand_id,))
        current = await cursor.fetchone()
    if current is None:
        raise brand_not_found()
    match_version(expected, current["version"])
    if current["status"] != "active":
        raise ApiError(409, "STATE_CONFLICT", "已归档品牌的工作区资料不能修改。")

    before = {name: current[name] for name in ("internal_name", "description")}
    after = {**before, **body.model_dump(exclude_unset=True)}
    if before != after:
        await connection.execute("""
            UPDATE public.brand_workspaces
            SET internal_name = %s, description = %s, lock_version = lock_version + 1,
                updated_at = CURRENT_TIMESTAMP, updated_by = %s
            WHERE id = %s
        """, (after["internal_name"], after["description"], session.user_id, brand_id))
        await write_brand_audit(
            connection, request_id, session, brand_id,
            action="brand_update", object_kind="brand_workspace", object_id=brand_id,
            changes={"before": before, "after": after},
        )
    return await find_brand(connection, brand_id)


async def delete_brand(connection, brand_id: UUID, expected: int, session, request_id: str) -> ApiError | None:
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute("""
            SELECT code, internal_name, status, lock_version AS version, deleted_at
            FROM public.brand_workspaces WHERE id = %s FOR UPDATE
        """, (brand_id,))
        current = await cursor.fetchone()
        if current is None:
            raise brand_not_found()
        if current["deleted_at"] is not None:
            match_version(expected, current["version"] - 1)
            return None
        match_version(expected, current["version"])

        await cursor.execute("""
            WITH target(brand_id) AS (VALUES (%s::uuid))
            SELECT CASE
                WHEN EXISTS (
                    SELECT 1 FROM public.model_qr_codes q WHERE q.brand_id = target.brand_id AND q.deleted_at IS NULL
                ) THEN 'model_qr'
                WHEN EXISTS (
                    SELECT 1 FROM public.content_subjects s
                    WHERE s.brand_id = target.brand_id AND s.subject_kind = 'brand_template'
                      AND s.effective_revision_id IS NOT NULL
                ) OR EXISTS (
                    SELECT 1 FROM public.batch_routes r WHERE r.brand_id = target.brand_id AND r.ever_served
                ) OR EXISTS (
                    SELECT 1 FROM public.batch_publication_heads h WHERE h.brand_id = target.brand_id
                ) THEN 'published_brand'
                WHEN EXISTS (
                    SELECT 1 FROM public.batch_routes r WHERE r.brand_id = target.brand_id
                    AND (r.issued_at IS NOT NULL OR r.preprinted_at IS NOT NULL)
                ) THEN 'issued_qr'
                WHEN EXISTS (
                    SELECT 1 FROM public.legacy_qr_routes l WHERE l.brand_id = target.brand_id
                ) THEN 'legacy_address'
                WHEN EXISTS (
                    SELECT 1 FROM public.batch_routes r WHERE r.brand_id = target.brand_id
                ) THEN 'reserved_address'
                WHEN EXISTS (
                    SELECT 1 FROM public.brand_domains d
                    WHERE d.brand_id = target.brand_id AND (
                        d.state = 'verified' OR (d.dns_verified_at IS NOT NULL AND d.tls_verified_at IS NOT NULL)
                    )
                ) THEN 'verified_domain'
            END AS blocker
            FROM target
        """, (brand_id,))
        blocker = (await cursor.fetchone())["blocker"]
        if blocker is not None:
            await write_brand_audit(
                connection, request_id, session, brand_id,
                action="brand_delete", object_kind="brand_workspace", object_id=brand_id,
                changes={"blocker": blocker}, outcome="blocked",
            )
            return ApiError(409, "BRAND_DELETE_PROTECTED", BRAND_DELETE_BLOCKERS[blocker], details={"blocker": blocker})

        await cursor.execute("""
            UPDATE public.brand_workspaces
            SET status = 'archived', deleted_at = clock_timestamp(), updated_at = clock_timestamp(),
                lock_version = lock_version + 1, updated_by = %s
            WHERE id = %s RETURNING status, deleted_at
        """, (session.user_id, brand_id))
        deleted = await cursor.fetchone()

    await write_brand_audit(
        connection, request_id, session, brand_id,
        action="brand_delete", object_kind="brand_workspace", object_id=brand_id,
        changes={"before": current, "after": deleted},
    )
    return None
