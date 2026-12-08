from hashlib import sha256
from typing import Annotated
from uuid import UUID

from psycopg.rows import dict_row
from pydantic import Field, StringConstraints, field_validator

from app.errors import ApiError
from app.modules.auth.repository import StaffSession
from app.modules.catalog.brand_support import lock_brand_admin, match_version, validate_display_text, write_brand_audit
from app.modules.catalog.batch_review_lock import ensure_batch_review_editable
from app.modules.catalog.entry_repository import read_brand_status, resource_not_found
from app.modules.catalog.entry_schemas import EntryInput


class DeleteTestBatch(EntryInput):
    confirm_delete: Annotated[bool, Field(strict=True)]
    reason: Annotated[str, StringConstraints(strict=True, min_length=1, max_length=500)]

    @field_validator("confirm_delete")
    @classmethod
    def validate_confirmation(cls, value: bool) -> bool:
        if not value:
            raise ValueError("请明确确认删除测试批次。")
        return value

    @field_validator("reason", mode="before")
    @classmethod
    def clean_reason(cls, value: object) -> object:
        return validate_display_text(value, allowed_whitespace="\n\r\t") if isinstance(value, str) else value


BLOCKED_MESSAGES = {
    "production_batch": "量产批次不能通过测试批次删除入口删除。",
    "published_batch": "该批次曾经公开，必须保留已公开资料及地址。",
    "issued_qr": "该批次已签发二维码，必须保留二维码和公开地址归属。",
    "legacy_address": "该批次有已登记的历史二维码，必须保留原地址和批次归属。",
}
BATCH_VERSION = "b.lock_version + w.lock_version + COALESCE(v.lock_version, 0) + m.lock_version"
BATCH_CONTEXT = """
    FROM public.production_batches b
    JOIN public.brand_workspaces w ON w.id = b.brand_id
    JOIN public.product_models m ON m.brand_id = b.brand_id AND m.id = b.model_id
    LEFT JOIN LATERAL (
        SELECT color_name, lock_version FROM public.model_variants
        WHERE brand_id = b.brand_id AND id = b.variant_id {color_lock}
    ) v ON true
"""


async def preview_test_batch_deletion(connection, brand_id: UUID, batch_id: UUID) -> dict:
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(f"""
            SELECT d.blocker IS NULL AS eligible, d.blocker, d.has_reserved_address,
                   {BATCH_VERSION} AS version, w.status AS brand_status,
                   jsonb_build_object(
                       'brand_name', w.internal_name, 'brand_model', m.brand_model, 'color_name', v.color_name,
                       'manufacture_month', to_char(b.manufacture_month, 'YYYY-MM'),
                       'batch_code', b.batch_code, 'usage_class', b.usage_class,
                       'canonical_url', 'https://' || r.host || r.exact_path
                   ) AS batch
            {BATCH_CONTEXT.format(color_lock="")}
            LEFT JOIN public.batch_routes r ON r.brand_id = b.brand_id AND r.batch_id = b.id AND r.kind = 'primary'
            CROSS JOIN LATERAL public.test_batch_delete_eligibility(b.brand_id, b.id, b.usage_class) d
            WHERE b.brand_id = %s AND b.id = %s AND b.status <> 'deleted_test' AND w.deleted_at IS NULL
        """, (brand_id, batch_id))
        result = await cursor.fetchone()
    if result is None:
        raise resource_not_found()
    if result.pop("brand_status") != "active":
        raise ApiError(409, "STATE_CONFLICT", "已归档的品牌资料只读。")
    return result


async def delete_test_batch(
    connection, brand_id: UUID, batch_id: UUID, body: DeleteTestBatch, expected: int,
    key: str, session: StaffSession, request_id: str,
) -> ApiError | None:
    await ensure_batch_review_editable(connection, brand_id, batch_id)
    await lock_brand_admin(connection, session)
    await read_brand_status(connection, brand_id, write=True)
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(f"""
            SELECT b.status, b.usage_class, {BATCH_VERSION} AS version
            {BATCH_CONTEXT.format(color_lock="FOR SHARE")}
            WHERE b.brand_id = %s AND b.id = %s FOR UPDATE OF b FOR SHARE OF m
        """, (brand_id, batch_id))
        batch = await cursor.fetchone()
        if batch is None:
            raise resource_not_found()

        digest = sha256(body.reason.encode("utf-8")).digest()
        if batch["status"] == "deleted_test":
            await cursor.execute("""
                SELECT request_hash FROM public.test_batch_deletions
                WHERE brand_id = %s AND batch_id = %s AND actor_id = %s AND request_key = %s
            """, (brand_id, batch_id, session.user_id, key))
            replay = await cursor.fetchone()
            if replay is None:
                raise resource_not_found()
            if replay["request_hash"] != digest:
                raise ApiError(409, "IDEMPOTENCY_CONFLICT", "该操作标识已用于不同的删除请求。")
            return None

        match_version(expected, batch["version"])
        await cursor.execute(
            "SELECT * FROM public.test_batch_delete_eligibility(%s, %s, %s)",
            (brand_id, batch_id, batch["usage_class"]),
        )
        eligibility = await cursor.fetchone()
        blocker = eligibility["blocker"]
        if blocker is not None:
            await write_brand_audit(
                connection, request_id, session, brand_id, action="batch_delete_test", object_kind="production_batches",
                object_id=batch_id, changes={"blocker": blocker}, outcome="blocked", reason=body.reason,
            )
            return ApiError(409, "BATCH_DELETE_PROTECTED", BLOCKED_MESSAGES[blocker], details={"blocker": blocker})

        await cursor.execute("""
            INSERT INTO public.test_batch_deletions (brand_id, batch_id, actor_id, request_key, request_hash)
            VALUES (%s, %s, %s, %s, %s)
        """, (brand_id, batch_id, session.user_id, key, digest))
        await cursor.execute("""
            UPDATE public.production_batches
            SET status = 'deleted_test', lock_version = lock_version + 1, updated_by = %s, updated_at = CURRENT_TIMESTAMP
            WHERE brand_id = %s AND id = %s
        """, (session.user_id, brand_id, batch_id))

    await write_brand_audit(
        connection, request_id, session, brand_id, action="batch_delete_test", object_kind="production_batches",
        object_id=batch_id, changes={
            "before": {"status": batch["status"]}, "after": {"status": "deleted_test"},
            "address_retained": eligibility["has_reserved_address"],
        }, reason=body.reason,
    )
    return None
