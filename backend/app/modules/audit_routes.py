from datetime import datetime, timezone
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from psycopg.rows import dict_row
from pydantic import AwareDatetime, BeforeValidator, Field, StringConstraints, model_validator

from app.errors import ApiError
from app.modules.audit_changes import audit_detail
from app.modules.auth.permissions import check_pages
from app.modules.auth.member_routes import require_audit_admin
from app.modules.auth.repository import StaffSession
from app.modules.auth.routes import require_staff
from app.modules.catalog.brand_support import brand_connection, validate_display_text
from app.modules.catalog.entry_repository import add_search
from app.modules.catalog.entry_schemas import PaginationQuery
from app.responses import success


router = APIRouter(prefix="/api/v1/audit-events", tags=["操作审计"])
Staff = Annotated[StaffSession, Depends(require_staff)]
AuditScope = Literal["business", "security"]

BUSINESS_ACTIONS = [
    "brand_create", "brand_update", "brand_profile_update", "brand_delete",
    "brand_domain_create", "brand_domain_update", "brand_domain_verify_request", "brand_domain_verify",
    "brand_seo_settings_update",
    "management_request_submit", "management_request_approve", "management_request_reject",
    "management_request_conflict", "management_request_apply", "management_request_withdraw",
    "model_create", "model_update", "model_copy", "model_delete", "model_default_basics_update",
    "model_content_update", "variant_create", "variant_update", "variant_content_update", "variant_delete",
    "batch_create", "batch_update",
    "batch_delete_test", "batch_attachment_update",
    "batch_review_submit", "batch_review_approve", "batch_review_return", "batch_publication_rollback_request",
    "bulk_import_confirm", "bulk_exchange_import", "bulk_exchange_export",
    "batch_route_reserve", "batch_legacy_route_register", "file_create", "file_reuse",
    "file_update", "file_version_create", "file_trash", "file_restore", "file_purge",
    "file_version_trash", "file_version_restore", "file_version_purge", "file_grant_create", "file_grant_revoke",
    "file_category_create", "file_category_update",
    "file_public_availability", "file_capacity_alert",
    "batch_publication_confirm", "batch_publication_activate", "batch_publication_retry", "batch_publication_verify",
    "batch_qr_export_request", "batch_qr_export", "batch_qr_download",
    "batch_content_update", "product_template_create", "product_template_update", "model_template_bind",
    "brand_scan_template_update", "brand_scan_template_submit", "brand_scan_template_approved", "brand_scan_template_returned",
    "brand_scan_template_restore", "brand_scan_template_create",
    "brand_scan_template_translation_queue", "brand_scan_template_translation_edit",
    "model_qr_create", "model_qr_rename", "model_qr_content_update", "model_qr_submit", "model_qr_approved", "model_qr_returned",
    "model_qr_cancelled",
    "model_qr_publish", "model_qr_publication_retry", "model_qr_rollback", "model_qr_delete", "model_qr_withdraw",
    "model_qr_translation_queue", "model_qr_translation_edit",
    "model_qr_export_request", "model_qr_export", "model_qr_download",
    "model_qr_withdraw_submit", "model_qr_withdraw_approved", "model_qr_withdraw_returned",
]
SECURITY_ACTIONS = [
    "platform_update", "member_invite", "member_invite_revoke", "member_register",
    "update_avatar", "bind_email",
    "login", "logout", "login_failed", "password_change", "member_create", "member_permissions_update",
    "member_access_update", "member_password_reset", "transfer_super_admin", "permission_denied",
]
SUMMARY_COLUMNS = "id, occurred_at, actor_id, actor_kind, actor_snapshot, brand_id, object_kind, object_id, action, outcome"
BUSINESS_SCOPE = (
    "(brand_id IS NOT NULL OR object_kind IN ('library_files','bulk_exchange_runs','management_request') "
    "OR action IN ('file_category_create','file_category_update','file_capacity_alert')) AND action = ANY(%s)"
)
SECURITY_SCOPE = "brand_id IS NULL AND action = ANY(%s)"
FILTER_FIELDS = ("brand_id", "actor_id", "object_kind", "object_id", "action", "outcome")
REVIEW_STAGES = {
    "batch_review_submit": "submitted",
    "batch_review_approve": "approved",
    "batch_review_return": "returned",
    "brand_scan_template_submit": "submitted",
    "brand_scan_template_approved": "approved",
    "brand_scan_template_returned": "returned",
    "model_qr_submit": "submitted",
    "model_qr_approved": "approved",
    "model_qr_returned": "returned",
    "model_qr_cancelled": "cancelled",
    "model_qr_withdraw_submit": "submitted",
    "model_qr_withdraw_approved": "approved",
    "model_qr_withdraw_returned": "returned",
}
REVIEW_SUMMARY_FIELDS = (
    "submitted_name", "model_name", "batch_code", "qr_token", "revision_number",
    "template_name", "operation", "activate_on_approval",
)


def clean_filter(value: object) -> object:
    return validate_display_text(value) if isinstance(value, str) else value


FilterValue = Annotated[str, StringConstraints(min_length=1, max_length=128), BeforeValidator(clean_filter)]


class AuditQuery(PaginationQuery):
    scope: AuditScope = "business"
    brand_id: UUID | None = None
    actor_id: UUID | None = None
    actor_id_contains: FilterValue | None = None
    actor_name_contains: FilterValue | None = None
    object_kind: FilterValue | None = None
    object_id: FilterValue | None = None
    object_id_contains: FilterValue | None = None
    action: FilterValue | None = None
    outcome: FilterValue | None = None
    from_: AwareDatetime | None = Field(default=None, alias="from")
    to: AwareDatetime | None = None

    @model_validator(mode="after")
    def check_range(self):
        if self.from_ is not None and self.to is not None and self.from_ >= self.to:
            raise ValueError("结束时间必须晚于开始时间。")
        return self


def audit_summary(row: dict) -> dict:
    occurred_at = row["occurred_at"]
    if isinstance(occurred_at, str):
        occurred_at = datetime.fromisoformat(occurred_at)
    summary = {
        "id": row["id"], "occurred_at": occurred_at.astimezone(timezone.utc), "brand_id": row["brand_id"],
        "actor": {"id": row["actor_id"], "name": row["actor_snapshot"], "kind": row["actor_kind"]},
        "object": {"kind": row["object_kind"], "id": row["object_id"]},
        "action": row["action"], "outcome": row["outcome"],
    }
    context = row.get("review_context") or {}
    if stage := REVIEW_STAGES.get(row["action"]):
        if context.get("submitted_name"):
            summary["review"] = {"stage": stage, **{key: context[key] for key in REVIEW_SUMMARY_FIELDS if key in context}}
    return summary


async def audit_scope(scope: AuditScope, session: StaffSession) -> tuple[str, list[str]]:
    if scope == "security":
        await require_audit_admin(session)
        return SECURITY_SCOPE, SECURITY_ACTIONS
    check_pages(session, "page.audit")
    return BUSINESS_SCOPE, BUSINESS_ACTIONS


@router.get("")
async def list_audit_events(request: Request, query: Annotated[AuditQuery, Query()], session: Staff):
    scope, actions = await audit_scope(query.scope, session)
    conditions = [scope]
    parameters: list[object] = [actions]
    for field in FILTER_FIELDS:
        value = getattr(query, field)
        if value is not None:
            conditions.append(f"{field} = %s")
            parameters.append(value)
    add_search(conditions, parameters, ("actor_id::text",), query.actor_id_contains or "")
    add_search(conditions, parameters, ("actor_snapshot",), query.actor_name_contains or "")
    add_search(conditions, parameters, ("object_id",), query.object_id_contains or "")
    if query.from_ is not None:
        conditions.append("occurred_at >= %s")
        parameters.append(query.from_)
    if query.to is not None:
        conditions.append("occurred_at < %s")
        parameters.append(query.to)
    where = " AND ".join(conditions)

    async with brand_connection(request) as connection, connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(f"""
            WITH matches AS NOT MATERIALIZED (
                SELECT {SUMMARY_COLUMNS} FROM public.audit_events WHERE {where}
            ), page AS (
                SELECT * FROM matches ORDER BY occurred_at DESC, id LIMIT %s OFFSET %s
            ), enriched AS (
                SELECT p.*, CASE WHEN p.action = ANY(%s) THEN (
                    SELECT jsonb_object_agg(key, a.changes -> key)
                    FROM unnest(%s::text[]) AS fields(key) WHERE a.changes ? key
                ) END AS review_context
                FROM page p JOIN public.audit_events a ON a.id = p.id
            )
            SELECT (SELECT count(*) FROM matches) AS total,
                   COALESCE((SELECT jsonb_agg(p ORDER BY p.occurred_at DESC, p.id) FROM enriched p), '[]') AS items
        """, (*parameters, query.page_size, (query.page - 1) * query.page_size,
              list(REVIEW_STAGES), list(REVIEW_SUMMARY_FIELDS)))
        result = await cursor.fetchone()
    return success(request, {
        "items": [audit_summary(row) for row in result["items"]], "total": result["total"],
        "page": query.page, "page_size": query.page_size, "available_actions": actions,
    })


@router.get("/{event_id}")
async def get_audit_event(request: Request, event_id: UUID, session: Staff, scope: AuditScope = "business"):
    condition, actions = await audit_scope(scope, session)
    async with brand_connection(request) as connection, connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(f"""
            SELECT {SUMMARY_COLUMNS}, reason, correlation_id, changes
            FROM public.audit_events WHERE {condition} AND id = %s
        """, (actions, event_id))
        event = await cursor.fetchone()
        if event is None:
            raise ApiError(404, "RESOURCE_NOT_FOUND", "没有找到该操作记录。")
        detail = await audit_detail(cursor, event, security=scope == "security")
    return success(request, {
        **audit_summary({**event, "review_context": event["changes"]}),
        **detail, "correlation_id": event["correlation_id"],
    })
