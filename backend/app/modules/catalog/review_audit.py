from uuid import UUID

from app.modules.auth.repository import StaffSession


def review_audit_data(
    review_id: UUID, status: str, submitted_by: UUID, submitted_name: str, *, reviewer: StaffSession | None = None,
) -> dict:
    changes = {
        "review_id": review_id, "submitted_by": submitted_by, "submitted_name": submitted_name,
        "review_status": status, "after": {"review_status": status},
    }
    if reviewer is not None:
        changes.update(
            decided_by=reviewer.user_id, decided_name=reviewer.display_name, before={"review_status": "pending"},
        )
    return changes


async def review_submitter_name(
    connection, object_kind: str, object_id: UUID, submit_action: str, review_id: UUID, submitted_by: UUID,
) -> str:
    result = await connection.execute("""
        SELECT COALESCE((
            SELECT a.actor_snapshot FROM public.audit_events a
            WHERE a.object_kind = %s AND a.object_id = %s AND a.action = %s
                AND a.actor_id = u.id AND COALESCE(a.changes->>'review_id', a.changes->>'revision_id') = %s
            ORDER BY a.occurred_at, a.id LIMIT 1
        ), u.display_name)
        FROM public.app_users u WHERE u.id = %s
    """, (object_kind, str(object_id), submit_action, str(review_id), submitted_by))
    return (await result.fetchone())[0]
