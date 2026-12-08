from hashlib import sha256
from typing import Annotated
from uuid import UUID, uuid4

from psycopg.rows import dict_row
from pydantic import AfterValidator, Field, StringConstraints

from app.errors import ApiError
from app.modules.auth.repository import StaffSession
from app.modules.catalog.batch_links import route_target
from app.modules.catalog.batch_review_lock import lock_batch_review_state
from app.modules.catalog.brand_support import lock_brand_admin, validate_display_text, write_brand_audit
from app.modules.catalog.entry_schemas import EntryInput
from app.modules.catalog.publication_queue import enqueue_publication, publication_progress


HISTORY_COLUMNS = """
    p.confirmation_id AS id, p.generation, c.draft_version, p.activated_at, p.verified_at,
    c.confirmed_at, c.confirmed_by,
    COALESCE(
        (SELECT a.actor_snapshot FROM public.audit_events a
         WHERE a.brand_id = c.brand_id AND a.object_kind = 'production_batches'
           AND a.object_id = c.batch_id::text AND a.actor_id = c.confirmed_by
           AND a.changes->>'confirmation_id' = c.id::text
           AND a.action IN ('batch_publication_confirm', 'batch_publication_rollback_request')
         ORDER BY a.occurred_at, a.id LIMIT 1),
        u.display_name, u.username
    ) AS actor_name,
    CASE WHEN c.rollback_source_id IS NULL THEN 'publish' ELSE 'rollback' END AS kind,
    c.rollback_source_id, c.reason, COALESCE(c.id = %s, false) AS active
"""
HISTORY_RELATIONS = """
    JOIN public.emergency_publication_confirmations c
        ON c.brand_id = p.brand_id AND c.batch_id = p.batch_id AND c.id = p.confirmation_id
    JOIN public.app_users u ON u.id = c.confirmed_by
"""


class RollbackPublication(EntryInput):
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500),
                      AfterValidator(validate_display_text)]
    expected_generation: int = Field(strict=True, ge=1, le=9_223_372_036_854_775_807)


async def read_publication_history(connection, brand_id: UUID, batch_id: UUID, page: int, page_size: int) -> dict:
    target = await route_target(connection, brand_id, batch_id)
    progress = await publication_progress(connection, brand_id, batch_id)
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(f"""
            WITH scoped AS (
                SELECT * FROM public.batch_publication_versions WHERE brand_id = %s AND batch_id = %s
            ), selected AS (
                SELECT * FROM scoped ORDER BY generation DESC LIMIT %s OFFSET %s
            ), items AS (
                SELECT {HISTORY_COLUMNS} FROM selected p {HISTORY_RELATIONS}
            )
            SELECT COALESCE(jsonb_agg(to_jsonb(items) ORDER BY generation DESC), '[]') AS items,
                   (SELECT count(*) FROM scoped) AS total FROM items
        """, (brand_id, batch_id, page_size, (page - 1) * page_size, target["publication_id"]))
        result = await cursor.fetchone()
    route = target["current_route"]
    return {
        **result, "page": page, "page_size": page_size,
        "active_generation": progress["active"]["generation"] if progress["active"] else None,
        "public_url": f'https://{route["host"]}{route["exact_path"]}' if route else None,
        "job": progress["job"],
    }


def version_not_found() -> ApiError:
    return ApiError(404, "PUBLICATION_VERSION_NOT_FOUND", "该批次没有这条已核验的历史版本。")


async def read_publication_version(connection, brand_id: UUID, batch_id: UUID, release_id: UUID) -> dict:
    target = await route_target(connection, brand_id, batch_id)
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(f"""
            SELECT {HISTORY_COLUMNS}, c.review_data AS snapshot
            FROM public.batch_publication_versions p {HISTORY_RELATIONS}
            WHERE p.brand_id = %s AND p.batch_id = %s AND p.confirmation_id = %s
        """, (target["publication_id"], brand_id, batch_id, release_id))
        release = await cursor.fetchone()
    if release is None:
        raise version_not_found()
    snapshot = release.pop("snapshot")
    return {"release": release, "snapshot": snapshot}


async def rollback_publication(
    connection, brand_id: UUID, batch_id: UUID, release_id: UUID, body: RollbackPublication,
    session: StaffSession, request_id: str, request_key: str,
) -> dict:
    await lock_batch_review_state(connection, brand_id, batch_id)
    await lock_brand_admin(connection, session)
    target = await route_target(connection, brand_id, batch_id, locked=True)
    route = target["current_route"]
    request_hash = sha256(release_id.bytes + body.model_dump_json().encode()).digest()
    result = await connection.execute("""
        SELECT id, publication_job_id, request_hash, rollback_source_id, review_data->>'public_url'
        FROM public.emergency_publication_confirmations
        WHERE brand_id = %s AND batch_id = %s AND confirmed_by = %s AND request_key = %s
    """, (brand_id, batch_id, session.user_id, request_key))
    if existing := await result.fetchone():
        confirmation_id, job_id, recorded_hash, source_confirmation_id, url = existing
        if recorded_hash != request_hash or source_confirmation_id != release_id:
            raise ApiError(409, "IDEMPOTENCY_CONFLICT", "该回滚请求标识已用于其他操作。")
        return {
            "confirmation_id": confirmation_id, "job_id": job_id, "source_confirmation_id": release_id,
            "public_url": url, "publication": await publication_progress(connection, brand_id, batch_id),
        }

    progress = await publication_progress(connection, brand_id, batch_id)
    active = progress["active"]
    if not active or active["generation"] != body.expected_generation or active["verified_at"] is None:
        raise ApiError(409, "PUBLICATION_GENERATION_CONFLICT", "当前线上版本已变更，请重新核对后再回滚。")
    if active["confirmation_id"] == release_id:
        raise ApiError(409, "PUBLICATION_ROLLBACK_CURRENT", "所选版本已在线上生效。")
    if progress["job"] and progress["job"]["state"] in {"queued", "running", "waiting", "activated"}:
        raise ApiError(409, "PUBLICATION_IN_PROGRESS", "该批次正在处理发布，请等本次发布结束后再回滚。")
    if (route is None or route["state"] not in {"reserved", "serving"} or target["usage_class"] != "production"
            or any(target[key] != "active" for key in ("brand_status", "model_status", "variant_status", "batch_status"))):
        raise ApiError(409, "PUBLICATION_ROUTE_INVALID", "该批次的固定地址或业务状态当前不可发布。")
    valid_domain = await connection.execute("""
        SELECT r.id FROM public.batch_routes r JOIN public.brand_domains d
            ON d.brand_id = r.brand_id AND d.id = r.domain_id AND d.host = r.host
        WHERE r.brand_id = %s AND r.batch_id = %s AND r.id = %s AND d.state = 'verified'
            AND d.tls_expires_at > CURRENT_TIMESTAMP FOR SHARE OF r, d
    """, (brand_id, batch_id, route["id"]))
    if await valid_domain.fetchone() is None:
        raise ApiError(409, "PUBLICATION_ROUTE_INVALID", "固定地址的域名未验证或 HTTPS 证书已过期。")
    prior = await connection.execute("""
        SELECT c.route_id, c.review_data->>'public_url'
        FROM public.batch_publication_versions v JOIN public.emergency_publication_confirmations c
            ON c.brand_id = v.brand_id AND c.batch_id = v.batch_id AND c.id = v.confirmation_id
        WHERE v.brand_id = %s AND v.batch_id = %s AND v.confirmation_id = %s
    """, (brand_id, batch_id, release_id))
    source = await prior.fetchone()
    if source is None:
        raise version_not_found()
    public_url = f'https://{route["host"]}{route["exact_path"]}'
    if str(source[0]) != str(route["id"]) or source[1] != public_url:
        raise ApiError(409, "PUBLICATION_ROUTE_INVALID", "所选版本与当前固定地址不一致。")

    confirmation_id = uuid4()
    await connection.execute("""
        INSERT INTO public.emergency_publication_confirmations
            (id, brand_id, batch_id, subject_id, draft_revision_id, brand_revision_id, route_id,
             draft_version, preview_digest, review_data, reason, confirmed_by, confirmed_at, request_key,
             request_hash, rollback_source_id, rollback_expected_generation)
        SELECT %s, brand_id, batch_id, subject_id, draft_revision_id, brand_revision_id, route_id,
               draft_version, %s, review_data, %s, %s, clock_timestamp(), %s, %s, id, %s
        FROM public.emergency_publication_confirmations WHERE brand_id = %s AND batch_id = %s AND id = %s
    """, (confirmation_id, sha256(b"rollback:" + confirmation_id.bytes).hexdigest(), body.reason, session.user_id,
          request_key, request_hash, body.expected_generation, brand_id, batch_id, release_id))
    job_id = await enqueue_publication(connection, confirmation_id)
    await write_brand_audit(
        connection, request_id, session, brand_id, action="batch_publication_rollback_request",
        object_kind="production_batches", object_id=batch_id, reason=body.reason,
        changes={
            "confirmation_id": confirmation_id, "job_id": job_id, "rollback_source_id": release_id,
            "before": {"confirmation_id": active["confirmation_id"], "generation": active["generation"]},
            "after": {"confirmation_id": confirmation_id, "generation": active["generation"] + 1},
        },
    )
    return {
        "confirmation_id": confirmation_id, "job_id": job_id, "source_confirmation_id": release_id,
        "public_url": public_url, "publication": await publication_progress(connection, brand_id, batch_id),
    }
