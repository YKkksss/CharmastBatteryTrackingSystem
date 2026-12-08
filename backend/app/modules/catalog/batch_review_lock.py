from uuid import UUID

from app.errors import ApiError


def batch_review_lock_key(brand_id: UUID, batch_id: UUID) -> str:
    return f"batch-review:{brand_id}:{batch_id}"


async def lock_batch_review_state(connection, brand_id: UUID, batch_id: UUID) -> None:
    await connection.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (
        batch_review_lock_key(brand_id, batch_id),
    ))


async def ensure_batch_review_editable(connection, brand_id: UUID, batch_id: UUID, *, locked: bool = False) -> None:
    if not locked:
        await lock_batch_review_state(connection, brand_id, batch_id)
    result = await connection.execute("""
        SELECT id FROM public.batch_reviews WHERE brand_id = %s AND batch_id = %s AND status = 'pending'
    """, (brand_id, batch_id))
    if (row := await result.fetchone()) is not None:
        raise ApiError(409, "BATCH_REVIEW_PENDING", "当前批次已提交审核，待审资料已锁定。", details={
            "review_id": str(row[0]),
        })
