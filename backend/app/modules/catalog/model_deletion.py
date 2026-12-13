from uuid import UUID

from psycopg.rows import dict_row

from app.errors import ApiError
from app.modules.auth.repository import StaffSession
from app.modules.catalog.brand_support import lock_brand_admin, match_version, write_brand_audit
from app.modules.catalog.entry_repository import MODEL, read_brand_status, resource_not_found


async def delete_model(
    connection, brand_id: UUID, model_id: UUID, expected: int, session: StaffSession, request_id: str,
) -> ApiError | None:
    await lock_brand_admin(connection, session)
    await read_brand_status(connection, brand_id, exclusive=True)
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute("""
            SELECT brand_model, factory_model, model_key, status, deleted_at, lock_version AS version
            FROM public.product_models WHERE brand_id = %s AND id = %s FOR UPDATE
        """, (brand_id, model_id))
        model = await cursor.fetchone()
        if model is None:
            raise resource_not_found()
        if model["deleted_at"] is not None:
            match_version(expected, model["version"] - 1)
            return None
        match_version(expected, model["version"])

        await cursor.execute("""
            SELECT count(*) AS batch_count, count(*) FILTER (WHERE b.usage_class = 'production') AS production_count
            FROM public.production_batches b
            WHERE b.brand_id = %s AND b.model_id = %s AND b.status <> 'deleted_test'
        """, (brand_id, model_id))
        counts = await cursor.fetchone()
        if counts["batch_count"]:
            blocker = "production_batch" if counts["production_count"] else "linked_batch"
            message = (
                "该型号仍关联量产批次，必须保留型号及其批次资料。"
                if counts["production_count"] else
                "该型号仍关联测试批次。请在批次列表查看并删除可删除的测试批次，再重试。"
            )
            details = {**counts, "blocker": blocker}
            await write_brand_audit(
                connection, request_id, session, brand_id, action="model_delete", object_kind=MODEL.table,
                object_id=model_id, changes=details, outcome="blocked",
            )
            return ApiError(409, "MODEL_DELETE_PROTECTED", message, details=details)

        await cursor.execute("""
            SELECT count(*) AS qr_count FROM public.model_qr_codes
            WHERE brand_id = %s AND model_id = %s AND deleted_at IS NULL
        """, (brand_id, model_id))
        qr_count = (await cursor.fetchone())["qr_count"]
        if qr_count:
            details = {"blocker": "model_qr", "qr_count": qr_count}
            await write_brand_audit(
                connection, request_id, session, brand_id, action="model_delete", object_kind=MODEL.table,
                object_id=model_id, changes=details, outcome="blocked",
            )
            return ApiError(409, "MODEL_DELETE_PROTECTED", "该型号仍有二维码，请先在二维码管理中删除或完成撤下。", details=details)

        await cursor.execute("""
            UPDATE public.model_variants
            SET status = 'archived', updated_by = %s, updated_at = clock_timestamp(), lock_version = lock_version + 1
            WHERE brand_id = %s AND model_id = %s AND status <> 'archived'
        """, (session.user_id, brand_id, model_id))
        archived_colors = cursor.rowcount
        await cursor.execute("""
            UPDATE public.product_models
            SET status = 'archived', deleted_at = clock_timestamp(), updated_at = clock_timestamp(),
                lock_version = lock_version + 1, updated_by = %s
            WHERE brand_id = %s AND id = %s RETURNING status, deleted_at
        """, (session.user_id, brand_id, model_id))
        deleted = await cursor.fetchone()

    await write_brand_audit(
        connection, request_id, session, brand_id, action="model_delete", object_kind=MODEL.table,
        object_id=model_id, changes={"before": model, "after": deleted, "archived_colors": archived_colors},
    )
    return None
