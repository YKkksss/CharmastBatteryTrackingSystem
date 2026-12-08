from uuid import UUID

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.errors import ApiError
from app.modules.auth.repository import StaffSession
from app.modules.catalog.batch_links import route_target
from app.modules.catalog.brand_support import lock_brand_admin, write_brand_audit
from app.modules.catalog.publication_worker import PUBLICATION_JOB


async def enqueue_publication(connection, confirmation_id: UUID) -> UUID:
    key = f"publication:{confirmation_id}"
    job = await connection.execute("""
        INSERT INTO public.background_jobs (kind, payload, idempotency_key)
        VALUES (%s, %s, %s) ON CONFLICT (idempotency_key) DO NOTHING RETURNING id
    """, (PUBLICATION_JOB, Jsonb({"confirmation_id": str(confirmation_id)}), key))
    row = await job.fetchone()
    if row is None:
        existing = await connection.execute(
            "SELECT id FROM public.background_jobs WHERE idempotency_key = %s AND kind = %s",
            (key, PUBLICATION_JOB),
        )
        row = await existing.fetchone()
    if row is None:
        raise ApiError(409, "IDEMPOTENCY_CONFLICT", "发布任务标识已被占用。")
    await connection.execute("""
        UPDATE public.emergency_publication_confirmations SET publication_job_id = %s
        WHERE id = %s AND publication_job_id IS NULL
    """, (row[0], confirmation_id))
    await connection.execute("NOTIFY pbdmps_jobs")
    return row[0]


async def publication_progress(connection, brand_id: UUID, batch_id: UUID) -> dict:
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute("""
            SELECT c.id AS confirmation_id, j.id AS job_id, j.state, j.last_error,
                   CASE WHEN c.rollback_source_id IS NOT NULL THEN 'rollback'
                        WHEN EXISTS (SELECT 1 FROM public.batch_reviews br WHERE br.confirmation_id = c.id) THEN 'review'
                        ELSE 'emergency' END AS kind,
                   j.result->>'status' AS result_status, j.result->'verification' AS verification
            FROM public.emergency_publication_confirmations c
            LEFT JOIN public.background_jobs j ON j.id = c.publication_job_id
            WHERE c.brand_id = %s AND c.batch_id = %s
            ORDER BY c.confirmed_at DESC, c.id DESC LIMIT 1
        """, (brand_id, batch_id))
        job = await cursor.fetchone()
        await cursor.execute("""
            SELECT h.confirmation_id, h.generation, h.activated_at, h.verified_at, c.draft_version
            FROM public.batch_publication_heads h
            JOIN public.emergency_publication_confirmations c
                ON c.brand_id = h.brand_id AND c.batch_id = h.batch_id AND c.id = h.confirmation_id
            WHERE h.brand_id = %s AND h.batch_id = %s
        """, (brand_id, batch_id))
        active = await cursor.fetchone()
    if job:
        result_status = job.pop("result_status")
        job["state"] = (result_status if job["state"] == "succeeded" else job["state"]) or "waiting"
    return {"job": job, "active": active}


async def retry_publication(
    connection, brand_id: UUID, batch_id: UUID, confirmation_id: UUID, session: StaffSession, request_id: str,
) -> dict:
    await lock_brand_admin(connection, session)
    await route_target(connection, brand_id, batch_id, locked=True)
    progress = await publication_progress(connection, brand_id, batch_id)
    job = progress["job"]
    if job is None or job["confirmation_id"] != confirmation_id:
        raise ApiError(409, "PUBLICATION_SUPERSEDED", "请操作当前批次最新的发布确认。")
    if job["state"] not in {"waiting", "failed", "activated"}:
        return progress
    if job["state"] == "waiting":
        job_id = await enqueue_publication(connection, confirmation_id)
    else:
        job_id = job["job_id"]
        await connection.execute("""
            UPDATE public.background_jobs SET state = 'queued', attempts = 0, available_at = CURRENT_TIMESTAMP,
                last_error = NULL, finished_at = NULL, result = NULL
            WHERE id = %s AND kind = %s
                AND (state = 'failed' OR (state = 'succeeded' AND result->>'status' = 'activated'))
        """, (job_id, PUBLICATION_JOB))
        await connection.execute("NOTIFY pbdmps_jobs")
    await write_brand_audit(
        connection, request_id, session, brand_id, action="batch_publication_retry", object_kind="production_batches",
        object_id=batch_id, changes={"confirmation_id": confirmation_id, "job_id": job_id},
    )
    return await publication_progress(connection, brand_id, batch_id)
