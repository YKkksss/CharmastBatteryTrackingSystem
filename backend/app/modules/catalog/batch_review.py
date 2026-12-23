from typing import Annotated, Literal
from uuid import UUID

from fastapi.encoders import jsonable_encoder
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import StringConstraints, field_validator, model_validator

from app.config import Settings
from app.errors import ApiError
from app.modules.auth.permissions import is_admin, lock_permissions
from app.modules.auth.repository import StaffSession
from app.modules.catalog.batch_attachments import draft_for_attachments
from app.modules.catalog.batch_links import route_target
from app.modules.catalog.batch_publication import (
    collect_preview, confirmation_row, digest, persist_publication_confirmation,
)
from app.modules.catalog.batch_review_lock import ensure_batch_review_editable, lock_batch_review_state
from app.modules.catalog.brand_support import match_version, validate_display_text, write_brand_audit
from app.modules.catalog.entry_repository import resource_not_found
from app.modules.catalog.entry_schemas import EntryInput, PageQuery
from app.modules.catalog.review_audit import review_audit_data


ReviewStatus = Literal["pending", "approved", "returned"]
PendingDecision = Literal["approve", "return"]
REVIEW_FIELDS = (
    "id", "brand_id", "batch_id", "draft_version", "status", "submitted_by", "submitted_name", "submitted_at",
    "decided_by", "decided_name", "decided_at", "decision_reason", "identity", "participants", "confirmation_id",
)
REVIEW_SELECT = """
    r.id, r.brand_id, r.batch_id, r.draft_version, r.status, r.submitted_by, r.submitted_name, r.submitted_at,
    r.decided_by, r.decided_name, r.decided_at, r.decision_reason, r.review_data->'identity' AS identity,
    r.participants, r.confirmation_id,
    CASE WHEN j.id IS NOT NULL THEN jsonb_build_object(
        'confirmation_id', r.confirmation_id, 'job_id', j.id,
        'state', CASE WHEN j.state = 'succeeded' THEN COALESCE(j.result->>'status', j.state) ELSE j.state END,
        'last_error', j.last_error, 'verification', j.result->'verification'
    ) END AS job,
    CASE WHEN h.confirmation_id IS NOT NULL THEN jsonb_build_object(
        'confirmation_id', h.confirmation_id, 'generation', h.generation, 'activated_at', h.activated_at,
        'verified_at', h.verified_at, 'draft_version', previous.draft_version
    ) END AS active
"""
REVIEW_RELATIONS = """
    FROM public.batch_reviews r
    LEFT JOIN public.emergency_publication_confirmations candidate ON candidate.id = r.confirmation_id
    LEFT JOIN public.background_jobs j ON j.id = candidate.publication_job_id
    LEFT JOIN public.batch_publication_heads h ON h.brand_id = r.brand_id AND h.batch_id = r.batch_id
    LEFT JOIN public.emergency_publication_confirmations previous ON previous.id = h.confirmation_id
"""


class BatchReviewQuery(PageQuery):
    brand_id: UUID | None = None
    status: ReviewStatus | None = None
    mine: bool = False


class SubmitBatchReview(EntryInput):
    preview_digest: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$", min_length=64, max_length=64)]


class DecideBatchReview(EntryInput):
    decision: PendingDecision
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)] | None = None
    current_confirmation_id: UUID | None = None

    @field_validator("reason")
    @classmethod
    def clean_reason(cls, value: str | None) -> str | None:
        return validate_display_text(value, allowed_whitespace="\n\r\t") if value is not None else None

    @model_validator(mode="after")
    def require_return_reason(self):
        if self.decision == "return" and not self.reason:
            raise ValueError("退回审核时必须填写原因。")
        return self


def formal_enabled(settings: Settings) -> None:
    if not settings.publication_review_required:
        raise ApiError(409, "BATCH_REVIEW_DISABLED", "当前环境使用紧急发布流程，未启用正式审核。")


def decision_blocker(row: dict, session: StaffSession, settings: Settings) -> str | None:
    if row["status"] != "pending":
        return "review_closed"
    if not settings.publication_review_required:
        return "workflow_disabled"
    if not is_admin(session.role) or "page.reviews" not in session.pages:
        return "admin_only"
    if any(person["id"] == str(session.user_id) for person in row["participants"]):
        return "self_review"
    return None


def review_view(row: dict, session: StaffSession, settings: Settings) -> dict:
    blocker = decision_blocker(row, session, settings)
    return {
        **{key: row[key] for key in REVIEW_FIELDS},
        "publication": {"job": row["job"], "active": row["active"]},
        "can_decide": blocker is None,
        "decision_blocker": blocker,
    }


async def read_batch_reviews(connection, query: BatchReviewQuery, session: StaffSession, settings: Settings) -> dict:
    where = """
        WHERE (%s::uuid IS NULL OR r.brand_id = %s) AND (%s::text IS NULL OR r.status = %s)
          AND (%s::uuid IS NULL OR r.submitted_by = %s)
          AND strpos(lower(concat_ws(' ', r.review_data #>> '{identity,brand_name}', r.review_data #>> '{identity,model}',
              r.review_data #>> '{identity,batch_code}', r.review_data #>> '{identity,color}', r.submitted_name)), lower(%s)) > 0
    """
    employee_id = session.user_id if query.mine else None
    params = (query.brand_id, query.brand_id, query.status, query.status, employee_id, employee_id, query.q)
    total = await connection.execute(f"SELECT count(*) FROM public.batch_reviews r {where}", params)
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(f"""
            SELECT {REVIEW_SELECT} {REVIEW_RELATIONS} {where}
            ORDER BY r.submitted_at DESC, r.id DESC LIMIT %s OFFSET %s
        """, (*params, query.page_size, (query.page - 1) * query.page_size))
        items = [review_view(row, session, settings) for row in await cursor.fetchall()]
    return {"items": items, "total": (await total.fetchone())[0], "page": query.page, "page_size": query.page_size}


async def read_batch_review(connection, review_id: UUID, session: StaffSession, settings: Settings) -> dict:
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(f"""
            SELECT {REVIEW_SELECT}, r.review_data, r.source_data,
                   previous.review_data AS current_data, published.source_data AS current_source_data
            {REVIEW_RELATIONS}
            LEFT JOIN public.content_revisions published ON published.brand_id = previous.brand_id
                AND published.subject_id = previous.subject_id AND published.id = previous.draft_revision_id
            WHERE r.id = %s
        """, (review_id,))
        row = await cursor.fetchone()
    if row is None:
        raise resource_not_found()
    return {
        **review_view(row, session, settings),
        "submitted": {**row["review_data"], "source_data": row["source_data"]},
        "current": {**row["current_data"], "source_data": row["current_source_data"]} if row["current_data"] else None,
    }


async def read_latest_batch_review(
    connection, brand_id: UUID, batch_id: UUID, session: StaffSession, settings: Settings,
) -> dict | None:
    await route_target(connection, brand_id, batch_id)
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(f"""
            SELECT {REVIEW_SELECT} {REVIEW_RELATIONS}
            WHERE r.brand_id = %s AND r.batch_id = %s
            ORDER BY r.submitted_at DESC, r.id DESC LIMIT 1
        """, (brand_id, batch_id))
        row = await cursor.fetchone()
    return review_view(row, session, settings) if row else None


async def collect_participants(connection, brand_id: UUID, batch_id: UUID, preview: dict, session: StaffSession) -> list[dict]:
    result = await connection.execute("""
        WITH latest_approval AS (
            SELECT submitted_at AS cutoff, draft_revision_id FROM public.batch_reviews
            WHERE brand_id = %(brand)s AND batch_id = %(batch)s AND status = 'approved'
            ORDER BY submitted_at DESC, id DESC LIMIT 1
        ), legacy_baseline AS (
            SELECT c.confirmed_at AS cutoff, c.draft_revision_id
            FROM public.batch_publication_heads h
            JOIN public.emergency_publication_confirmations c ON c.id = h.confirmation_id
            WHERE h.brand_id = %(brand)s AND h.batch_id = %(batch)s AND NOT EXISTS (SELECT 1 FROM latest_approval)
        ), baseline AS (
            SELECT * FROM latest_approval UNION ALL SELECT * FROM legacy_baseline
        ), bounds AS (
            SELECT COALESCE((SELECT cutoff FROM baseline), b.created_at) AS cutoff,
                   COALESCE(prior.revision_no, 0) AS previous_revision_no,
                   present.revision_no AS current_revision_no, theme.subject_id AS theme_subject_id
            FROM public.production_batches b
            JOIN public.content_revisions present ON present.brand_id = b.brand_id AND present.id = %(draft)s
            JOIN public.content_revisions theme ON theme.brand_id = b.brand_id AND theme.id = %(theme)s
            LEFT JOIN public.content_revisions prior ON prior.brand_id = b.brand_id
                AND prior.id = (SELECT draft_revision_id FROM baseline)
            WHERE b.brand_id = %(brand)s AND b.id = %(batch)s
        ), actor_ids AS (
            SELECT %(actor)s::uuid AS id
            UNION
            SELECT r.created_by FROM public.content_revisions r, bounds
            WHERE r.brand_id = %(brand)s AND r.subject_id = %(subject)s
                AND r.revision_no > bounds.previous_revision_no AND r.revision_no <= bounds.current_revision_no
            UNION
            SELECT e.actor_id FROM public.audit_events e, bounds
            WHERE e.brand_id = %(brand)s AND e.outcome = 'success' AND e.occurred_at >= bounds.cutoff
              AND ( (e.object_kind = 'production_batches' AND e.object_id = %(batch)s::text
                        AND e.action IN ('batch_create', 'batch_update', 'batch_content_update', 'batch_attachment_update'))
                 OR (e.object_kind = 'product_models' AND e.object_id = %(model)s::text AND e.action = 'model_update'
                        AND e.changes->'after' ?| ARRAY['brand_model', 'factory_model'])
                 OR (e.object_kind = 'model_variants' AND e.object_id = %(variant)s::text AND e.action = 'variant_update'
                        AND e.changes->'after' ? 'color_name')
                 OR (e.object_kind = 'brand_template' AND e.object_id = bounds.theme_subject_id::text
                        AND e.action = 'brand_profile_update') )
            UNION
            SELECT (person->>'id')::uuid FROM public.batch_reviews old
            CROSS JOIN LATERAL jsonb_array_elements(old.participants) person, bounds
            WHERE old.brand_id = %(brand)s AND old.batch_id = %(batch)s AND old.status = 'returned'
                AND old.submitted_at >= bounds.cutoff
        )
        SELECT jsonb_build_object('id', u.id, 'display_name', u.display_name)
        FROM actor_ids ids JOIN public.app_users u ON u.id = ids.id ORDER BY u.display_name, u.id
    """, {
        "actor": session.user_id, "brand": brand_id, "batch": batch_id, "draft": preview["draft_revision_id"],
        "subject": preview["subject_id"], "theme": preview["brand_revision_id"],
        "model": preview["identity"]["model_id"], "variant": preview["identity"]["variant_id"],
    })
    return [row[0] for row in await result.fetchall()]


async def submit_batch_review(
    connection, brand_id: UUID, batch_id: UUID, body: SubmitBatchReview, version: int, key: str,
    session: StaffSession, request_id: str, settings: Settings,
) -> tuple[UUID, bool]:
    formal_enabled(settings)
    await lock_batch_review_state(connection, brand_id, batch_id)
    await lock_permissions(connection, session, "batch.review.submit")
    request_hash = digest({"version": version, "preview_digest": body.preview_digest})
    replay = await connection.execute("""
        SELECT id, request_hash FROM public.batch_reviews
        WHERE brand_id = %s AND batch_id = %s AND submitted_by = %s AND request_key = %s
    """, (brand_id, batch_id, session.user_id, key))
    if (previous := await replay.fetchone()) is not None:
        if previous[1] != request_hash:
            raise ApiError(409, "IDEMPOTENCY_CONFLICT", "该请求标识已用于另一笔审核提交。")
        return previous[0], False
    await ensure_batch_review_editable(connection, brand_id, batch_id, locked=True)
    preview = await collect_preview(connection, brand_id, batch_id, settings, locked=True)
    match_version(version, preview["draft_version"])
    if preview["preview_digest"] != body.preview_digest:
        raise ApiError(412, "PUBLICATION_PREVIEW_CHANGED", "预览资料已更新，请重新核对。")
    if preview["blockers"]:
        raise ApiError(409, "PUBLICATION_PRECONDITION_FAILED", "当前资料未满足提交审核条件。", details={
            "blockers": preview["blockers"],
        })
    if await confirmation_row(connection, brand_id, batch_id, digest_key=body.preview_digest):
        raise ApiError(409, "PUBLICATION_ALREADY_CONFIRMED", "当前版本已经批准发布。")

    participants = await collect_participants(connection, brand_id, batch_id, preview, session)
    draft = await draft_for_attachments(connection, brand_id, batch_id)
    review_data = {name: value for name, value in preview.items() if name not in {"confirmation", "blockers", "publication"}}
    saved = await connection.execute("""
        INSERT INTO public.batch_reviews (
            brand_id, batch_id, subject_id, draft_revision_id, brand_revision_id, route_id, draft_version,
            preview_digest, review_data, source_data, participants, submitted_by, submitted_name, request_key, request_hash
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id
    """, (
        brand_id, batch_id, preview["subject_id"], preview["draft_revision_id"], preview["brand_revision_id"],
        preview["route_id"], version, body.preview_digest, Jsonb(jsonable_encoder(review_data)), Jsonb(draft["source_data"]),
        Jsonb(participants), session.user_id, session.display_name, key, request_hash,
    ))
    review_id = (await saved.fetchone())[0]
    identity = preview["identity"]
    await write_brand_audit(
        connection, request_id, session, brand_id, action="batch_review_submit", object_kind="production_batches",
        object_id=batch_id, changes={
            **review_audit_data(review_id, "pending", session.user_id, session.display_name),
            "model_id": identity["model_id"], "model_name": identity["model"], "batch_code": identity["batch_code"],
            "draft_revision_id": preview["draft_revision_id"],
        },
    )
    return review_id, True


async def decide_batch_review(
    connection, review_id: UUID, body: DecideBatchReview, session: StaffSession, request_id: str, settings: Settings,
) -> None:
    formal_enabled(settings)
    scope = await connection.execute("SELECT brand_id, batch_id FROM public.batch_reviews WHERE id = %s", (review_id,))
    if (target := await scope.fetchone()) is None:
        raise resource_not_found()
    brand_id, batch_id = target
    await lock_batch_review_state(connection, brand_id, batch_id)
    await lock_permissions(connection, session)
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute("SELECT * FROM public.batch_reviews WHERE id = %s FOR UPDATE", (review_id,))
        row = await cursor.fetchone()
    status = "approved" if body.decision == "approve" else "returned"
    if row["status"] != "pending":
        if row["status"] == status and row["decided_by"] == session.user_id and row["decision_reason"] == body.reason:
            return
        raise ApiError(409, "BATCH_REVIEW_ALREADY_DECIDED", "本轮审核已处理，请刷新后查看最新状态。")
    if decision_blocker(row, session, settings) is not None:
        raise ApiError(403, "ACCESS_DENIED", "本轮资料的修改人和提交人不能审核，须由未参与的管理员处理。")

    context = await route_target(connection, brand_id, batch_id, locked=True)
    if "current_confirmation_id" in body.model_fields_set:
        current = await connection.execute("""
            SELECT confirmation_id FROM public.batch_publication_heads WHERE brand_id = %s AND batch_id = %s
        """, (brand_id, batch_id))
        head = await current.fetchone()
        if (head[0] if head else None) != body.current_confirmation_id:
            raise ApiError(409, "BATCH_REVIEW_CURRENT_CHANGED", "当前公开版已更新，请刷新并重新核对送审差异。")

    confirmation_id = None
    if status == "approved":
        if not context["current_route"] or str(context["current_route"]["id"]) != str(row["route_id"]):
            raise ApiError(409, "PUBLICATION_ROUTE_CHANGED", "固定地址状态已变更，请退回后重新核对。")
        confirmation = await persist_publication_confirmation(
            connection, brand_id, batch_id, row["review_data"], row["preview_digest"], body.reason or "审核通过",
            session, request_id, f"review:{review_id}", digest({"review_id": review_id, "decision": body.model_dump()}),
        )
        confirmation_id = confirmation["id"]
    await connection.execute("""
        UPDATE public.batch_reviews SET status = %s, decided_by = %s, decided_name = %s,
            decided_at = clock_timestamp(), decision_reason = %s, confirmation_id = %s
        WHERE id = %s AND status = 'pending'
    """, (status, session.user_id, session.display_name, body.reason, confirmation_id, review_id))
    identity = row["review_data"]["identity"]
    await write_brand_audit(
        connection, request_id, session, brand_id, action=f"batch_review_{body.decision}", object_kind="production_batches",
        object_id=batch_id, reason=body.reason, changes={
            **review_audit_data(review_id, status, row["submitted_by"], row["submitted_name"], reviewer=session),
            "model_id": identity["model_id"], "model_name": identity["model"], "batch_code": identity["batch_code"],
            "confirmation_id": confirmation_id,
        },
    )
