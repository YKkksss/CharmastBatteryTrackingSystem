from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from psycopg.rows import dict_row

from app.errors import ApiError
from app.modules.auth.permissions import require_page
from app.modules.auth.repository import StaffSession
from app.modules.catalog.brand_support import brand_connection
from app.modules.catalog.entry_repository import add_search, page_result
from app.modules.catalog.entry_schemas import PageQuery
from app.modules.catalog.model_qr_history import read_release, snapshot_comparison, snapshot_html, snapshot_locales
from app.responses import success


router = APIRouter(prefix="/api/v1", tags=["型号二维码审核中心"])
ReviewReader = Annotated[StaffSession, Depends(require_page("page.reviews"))]
REVIEWS = "/model-qr-reviews"
REVIEW_ROWS = """
    SELECT review.id, review.qr_id, q.brand_id, q.model_id, q.token, q.url,
           COALESCE(review.snapshot #>> '{approved,identity,brand_name}',
                    review.snapshot->>'brand_name', brand.internal_name) AS brand_name,
           COALESCE(review.snapshot #>> '{approved,identity,model}',
                    review.snapshot->>'model_name', model.brand_model) AS model_name,
           review.review_kind, review.page_version, review.status, review.reason, review.participants,
           review.submitted_by, COALESCE(submit_audit.actor_snapshot, submitter.display_name) AS submitted_name,
           review.submitted_at, COALESCE(decide_audit.actor_snapshot, reviewer.display_name) AS decided_name,
           review.decided_at, review.snapshot, review.request_reason,
           (q.deleted_at IS NULL AND brand.deleted_at IS NULL AND brand.status = 'active'
                AND model.deleted_at IS NULL AND model.status = 'active') AS active,
           CASE
               WHEN job.state = 'succeeded' AND job.result->>'status' = 'withdrawn' THEN 'withdrawn'
               WHEN job.state = 'succeeded' AND job.result->>'status' = 'verified'
                   THEN CASE WHEN job.id = q.published_release_id AND q.deleted_at IS NULL
                        THEN 'published' ELSE 'previouslyPublished' END
               WHEN job.state = 'succeeded' THEN 'superseded'
               WHEN job.state IN ('queued', 'running')
                   THEN CASE WHEN review.review_kind = 'withdrawal' THEN 'withdrawing' ELSE 'publishing' END
               WHEN job.state = 'failed'
                   THEN CASE WHEN review.review_kind = 'withdrawal' THEN 'withdrawalFailed' ELSE 'publicationFailed' END
           END AS publication_status,
           job.last_error AS publication_error
    FROM (
        SELECT id, qr_id, page_version, status, snapshot, participants, submitted_by, submitted_at,
               decided_by, decided_at, reason, 'content' AS review_kind, NULL::text AS request_reason
        FROM public.model_qr_reviews
        UNION ALL
        SELECT id, qr_id, page_version, status, snapshot, ARRAY[submitted_by], submitted_by, submitted_at,
               decided_by, decided_at, reason, 'withdrawal' AS review_kind, request_reason
        FROM public.model_qr_withdrawal_reviews
    ) review
    JOIN public.model_qr_codes q ON q.id = review.qr_id
    JOIN public.product_models model ON model.id = q.model_id AND model.brand_id = q.brand_id
    JOIN public.brand_workspaces brand ON brand.id = q.brand_id
    JOIN public.app_users submitter ON submitter.id = review.submitted_by
    LEFT JOIN public.app_users reviewer ON reviewer.id = review.decided_by
    LEFT JOIN LATERAL (
        SELECT audit.actor_snapshot FROM public.audit_events audit
        WHERE audit.object_kind = 'model_qr_codes' AND audit.object_id = q.id::text
            AND audit.actor_id = review.submitted_by AND audit.changes->>'review_id' = review.id::text
            AND audit.action IN ('model_qr_submit', 'model_qr_withdraw_submit')
        ORDER BY audit.occurred_at, audit.id LIMIT 1
    ) submit_audit ON true
    LEFT JOIN LATERAL (
        SELECT audit.actor_snapshot FROM public.audit_events audit
        WHERE audit.object_kind = 'model_qr_codes' AND audit.object_id = q.id::text
            AND audit.actor_id = review.decided_by AND audit.changes->>'review_id' = review.id::text
            AND audit.action IN ('model_qr_approved', 'model_qr_returned',
                                 'model_qr_withdraw_approved', 'model_qr_withdraw_returned')
        ORDER BY audit.occurred_at, audit.id LIMIT 1
    ) decide_audit ON review.decided_by IS NOT NULL
    LEFT JOIN LATERAL (
        SELECT job.id, job.state, job.result, job.last_error FROM public.background_jobs job
        WHERE review.status = 'approved' AND job.payload->>'qr_id' = q.id::text
            AND job.kind IN ('model_qr.publish', 'model_qr.withdraw')
            AND (
                (review.review_kind = 'withdrawal' AND job.kind = 'model_qr.withdraw'
                    AND job.payload->>'withdrawal_review_id' = review.id::text)
                OR
                (review.review_kind = 'content' AND job.kind = 'model_qr.publish' AND NOT (job.payload ? 'rollback')
                    AND (job.payload->>'review_id' = review.id::text OR (
                        NOT (job.payload ? 'review_id') AND job.created_at = review.decided_at
                        AND job.payload->>'confirmed_by' = review.decided_by::text
                    )))
            )
        ORDER BY job.created_at DESC, job.id DESC LIMIT 1
    ) job ON true
"""
LIST_FIELDS = """
    id, qr_id, brand_id, model_id, token, url, brand_name, model_name, review_kind, page_version,
    status, reason, participants, submitted_by, submitted_name, submitted_at, decided_name, decided_at,
    request_reason, active, publication_status, publication_error
"""


class ModelQrReviewQuery(PageQuery):
    brand_id: UUID | None = None
    status: Literal["pending", "approved", "returned"] | None = None
    mine: bool = False


def review_view(row: dict, session: StaffSession, formal_review: bool) -> dict:
    participants = row.pop("participants")
    active = row.pop("active")
    return {
        **row,
        "can_decide": (
            (formal_review or row["review_kind"] == "withdrawal") and session.role == "admin"
            and row["status"] == "pending" and active
            and str(session.user_id) not in {str(person) for person in participants}
        ),
    }


async def base_release(connection, row: dict, snapshot: dict) -> dict | None:
    if "base_release_id" in snapshot:
        release_id = snapshot["base_release_id"]
        return await read_release(connection, row["qr_id"], UUID(release_id)) if release_id else None
    result = await connection.execute("""
        SELECT payload FROM public.background_jobs
        WHERE kind = 'model_qr.publish' AND payload->>'qr_id' = %s
            AND state = 'succeeded' AND result->>'status' = 'verified' AND finished_at <= %s
        ORDER BY finished_at DESC, id DESC LIMIT 1
    """, (str(row["qr_id"]), row["submitted_at"]))
    return release[0] if (release := await result.fetchone()) else None


@router.get(REVIEWS)
async def get_model_qr_reviews(request: Request, query: Annotated[ModelQrReviewQuery, Query()], session: ReviewReader):
    filters, params = [], []
    for key, value in (("brand_id", query.brand_id), ("status", query.status),
                       ("submitted_by", session.user_id if query.mine else None)):
        if value is not None:
            filters.append(f"{key} = %s")
            params.append(value)
    add_search(filters, params, ("brand_name", "model_name", "token", "url", "submitted_name"), query.q)
    where = f"WHERE {' AND '.join(filters)}" if filters else ""
    async with brand_connection(request) as connection, connection.transaction():
        await connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        data = await page_result(connection, f"SELECT {LIST_FIELDS} FROM ({REVIEW_ROWS}) r {where}",
                                 "submitted_at DESC, id DESC", params, query)
    formal_review = request.app.state.settings.publication_review_required
    return success(request, {**data, "items": [review_view(row, session, formal_review) for row in data["items"]]})


@router.get(f"{REVIEWS}/{{review_id}}")
async def get_model_qr_review(request: Request, review_id: UUID, session: ReviewReader, locale: str | None = None):
    async with brand_connection(request) as connection, connection.transaction():
        await connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        async with connection.cursor(row_factory=dict_row) as cursor:
            await cursor.execute(f"SELECT * FROM ({REVIEW_ROWS}) r WHERE id = %s", (review_id,))
            row = await cursor.fetchone()
        if row is None:
            raise ApiError(404, "MODEL_QR_REVIEW_NOT_FOUND", "未找到这条型号二维码审核记录。")
        proposed = row.pop("snapshot")
        current = await base_release(connection, row, proposed)
    brand_id = row["brand_id"]
    detail = review_view(row, session, request.app.state.settings.publication_review_required)
    current_html = snapshot_html(current, brand_id, locale) if current else None
    if detail["review_kind"] == "withdrawal":
        detail.update(current_html=current_html, protection_reasons=proposed["protection_reasons"],
                      locales=snapshot_locales(current) if current else [])
    else:
        detail["comparison"] = {
            "current_html": current_html,
            "proposed_html": snapshot_html(proposed, brand_id, locale),
            "current_version": current["version"] if current else None,
            "proposed_version": proposed["version"],
            "changes": snapshot_comparison(current, proposed, locale),
            "locales": snapshot_locales(proposed),
            "translation_progress": proposed["approved"].get("translation_progress", []),
        }
        detail["locales"] = snapshot_locales(proposed)
    return success(request, detail)
