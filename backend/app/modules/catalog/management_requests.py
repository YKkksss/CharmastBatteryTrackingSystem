from hashlib import sha256
from uuid import UUID

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.errors import ApiError
from app.modules.auth.permissions import is_admin
from app.modules.catalog.management_targets import apply_target, prepare_target, snapshot
from app.modules.catalog.brand_domain_routes import lock_active_brand
from app.modules.catalog.brand_support import write_brand_audit
from app.modules.catalog.brands import BrandCreate, BrandPatch, create_brand, delete_brand, find_brand, update_brand


BRAND_ACTIONS = frozenset({"brand_create", "brand_update", "brand_delete"})
REQUEST_FIELDS = """
    r.id, r.target_kind, r.target_id, r.latest_values, r.withdrawn_at, r.request_type, r.applicant_id, r.applicant_name, r.brand_id,
    COALESCE(b.internal_name, r.current_values->>'internal_name') AS brand_name,
    r.target_label, r.target_version, r.current_values, r.proposed_values, r.reason,
    r.state, r.version, r.submitted_at, r.reviewer_id, r.reviewer_name, r.reviewed_at,
    r.decision_note, r.implementer_id, r.implementer_name, r.implemented_at, r.implementation_note, r.result_brand_id
"""
REQUEST_SOURCE = """
    FROM public.management_change_requests r
    LEFT JOIN public.brand_workspaces b ON b.id = COALESCE(r.brand_id, r.result_brand_id)
"""
TARGET_CONFLICT_MESSAGES = {
    "BRAND_CODE_CONFLICT": "该品牌代码已使用，请重新提交申请。",
    "VERSION_MISMATCH": "目标工作区已更新，请按当前资料重新提交。",
    "RESOURCE_NOT_FOUND": "目标工作区已不可用。",
    "STATE_CONFLICT": "目标工作区状态已变化。",
    "BRAND_DELETE_PROTECTED": "目标品牌存在受保护的已发布资料、二维码、固定地址或域名。",
}


def request_missing():
    return ApiError(404, "RESOURCE_NOT_FOUND", "管理变更申请不存在。")


async def list_requests(connection, session, *, page, page_size, brand_id, request_type, state, mine=False):
    with_query = f"""
        WITH visible AS (
            SELECT {REQUEST_FIELDS} {REQUEST_SOURCE}
            WHERE (%s::boolean OR r.applicant_id = %s)
                AND (%s::uuid IS NULL OR COALESCE(r.brand_id, r.result_brand_id) = %s)
                AND (%s::text IS NULL OR r.request_type = %s)
                AND (%s::text IS NULL OR r.state = %s)
        ), selected AS (
            SELECT * FROM visible ORDER BY submitted_at DESC, id LIMIT %s OFFSET %s
        )
        SELECT (SELECT count(*) FROM visible) AS total,
            COALESCE(jsonb_agg(to_jsonb(selected) ORDER BY submitted_at DESC, id), '[]') AS items
        FROM selected
    """
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(with_query, (
            is_admin(session.role) and not mine, session.user_id,
            brand_id, brand_id, request_type, request_type, state, state, page_size, (page - 1) * page_size,
        ))
        result = await cursor.fetchone()
    return {**result, "page": page, "page_size": page_size}


async def read_request(connection, request_id: UUID, session, *, locked: bool = False) -> dict:
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(f"""
            SELECT {REQUEST_FIELDS} {REQUEST_SOURCE}
            WHERE r.id = %s AND (%s::boolean OR r.applicant_id = %s)
        """ + (" FOR UPDATE OF r" if locked else ""), (request_id, is_admin(session.role), session.user_id))
        row = await cursor.fetchone()
    if row is None:
        raise request_missing()
    return row


async def write_request_audit(connection, correlation_id, session, record, action, old_state=None):
    await write_brand_audit(
        connection, correlation_id, session, record["result_brand_id"] or record["brand_id"],
        action=action, object_kind="management_request", object_id=record["id"],
        changes={
            "before": {"status": old_state} if old_state else {},
            "after": {"status": record["state"]},
            "request_id": record["id"],
            "request_type": record["request_type"],
            "applicant_id": record["applicant_id"],
            "target_kind": "brand_workspace" if record["brand_id"] or record["result_brand_id"] else None,
            "target_id": record["brand_id"] or record["result_brand_id"],
        },
        outcome="blocked" if record["state"] == "conflict" else "success",
    )


async def submit_request(connection, body, session, key, correlation_id, enabled_types):
    digest = sha256(body.model_dump_json(exclude_unset=True).encode("utf-8")).hexdigest()
    await connection.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (
        f"management-request:{session.user_id}:{key}",
    ))
    cursor = await connection.execute("""
        SELECT id, request_digest FROM public.management_change_requests WHERE applicant_id = %s AND request_key = %s
    """, (session.user_id, key))
    existing = await cursor.fetchone()
    if existing:
        if existing[1] != digest:
            raise ApiError(409, "IDEMPOTENCY_CONFLICT", "此请求键已用于其他管理变更申请。")
        return await read_request(connection, existing[0], session)
    if body.request_type not in enabled_types:
        raise ApiError(403, "MANAGEMENT_REQUEST_TYPE_DISABLED", "当前未启用此类管理申请。")

    brand_id = getattr(body, "brand_id", None)
    if brand_id:
        await lock_active_brand(connection, brand_id)
    brand = await find_brand(connection, brand_id) if brand_id else None
    kind = getattr(body, "target_kind", None)
    target_id = getattr(body, "target_id", None)
    resource, target_label, version, current, proposed = await prepare_target(connection, body, brand)
    await connection.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", ("request:" + resource,))
    busy = await connection.execute("""
        SELECT id, applicant_id, applicant_name, submitted_at FROM public.management_change_requests
        WHERE state IN ('pending','approved') AND (
            resource_key = %s OR (brand_id = %s AND (
                request_type = 'brand_delete' OR %s OR
                (%s AND target_kind = 'domain_update' AND proposed_values ? 'active_for_new_routes')
            ))
        ) LIMIT 1
    """, (resource, brand_id, body.request_type == "brand_delete", "active_for_new_routes" in proposed))
    existing = await busy.fetchone()
    if existing:
        owner = "您" if existing[1] == session.user_id else existing[2]
        raise ApiError(409, "MANAGEMENT_REQUEST_PENDING",
                       f"{owner}于 {existing[3]:%Y-%m-%d %H:%M %Z} 提交了相关申请，请等待处理完成。",
                       details={"request_id": str(existing[0])} if existing[1] == session.user_id else {})
    cursor = await connection.execute("""
        INSERT INTO public.management_change_requests
            (request_type, applicant_id, applicant_name, brand_id, target_label, target_version,
             current_values, proposed_values, reason, request_key, request_digest, resource_key, target_kind, target_id)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id
    """, (body.request_type, session.user_id, session.display_name, brand_id, target_label, version,
          Jsonb(current), Jsonb(proposed), body.reason, key, digest, resource, kind, target_id))
    record = await read_request(connection, (await cursor.fetchone())[0], session)
    await write_request_audit(connection, correlation_id, session, record, "management_request_submit")
    return record


async def execute_brand_action(connection, record, session, correlation_id):
    data = record["proposed_values"]
    brand_id = record["brand_id"]
    if record["request_type"] == "brand_create":
        created = await create_brand(
            connection, BrandCreate(**data), session, correlation_id, f"admin-request:{record['id']}",
        )
        return created["id"]
    if record["request_type"] == "brand_update":
        await update_brand(connection, brand_id, BrandPatch(**data), record["target_version"], session, correlation_id)
    else:
        cursor = await connection.execute("""
            SELECT id FROM public.brand_workspaces WHERE id = %s AND deleted_at IS NULL FOR UPDATE
        """, (brand_id,))
        if not await cursor.fetchone():
            raise request_missing()
        blocker = await delete_brand(connection, brand_id, record["target_version"], session, correlation_id)
        if blocker:
            raise blocker
    return brand_id


async def decide_request(connection, record, body, session, correlation_id):
    state = "rejected" if body.decision == "reject" else "approved"
    note = body.note
    result_brand_id = None
    implementation_note = None
    latest = None
    if state == "approved" and (record["request_type"] in BRAND_ACTIONS or record["target_kind"]):
        try:
            async with connection.transaction():
                execute = apply_target if record["target_kind"] else execute_brand_action
                result_brand_id = await execute(connection, record, session, correlation_id)
                state = "applied"
        except ApiError as error:
            if error.status_code not in (404, 409, 412):
                raise
            state = "conflict"
            implementation_note = TARGET_CONFLICT_MESSAGES.get(error.code, error.message)
            if record["brand_id"]:
                try:
                    _, latest = await snapshot(connection, record["brand_id"], record["target_kind"], record["target_id"])
                except ApiError:
                    latest = {"status": "unavailable"}
    await connection.execute("""
        UPDATE public.management_change_requests SET
            state = %s, reviewer_id = %s, reviewer_name = %s, reviewed_at = clock_timestamp(),
            decision_note = %s, version = version + 1, result_brand_id = %s, latest_values = %s,
            implementer_id = %s, implementer_name = %s,
            implemented_at = CASE WHEN %s THEN clock_timestamp() ELSE NULL END,
            implementation_note = %s
        WHERE id = %s
    """, (state, session.user_id, session.display_name, note, result_brand_id, Jsonb(latest) if latest else None,
          session.user_id if state == "applied" else None, session.display_name if state == "applied" else None,
          state == "applied", implementation_note, record["id"]))
    updated = await read_request(connection, record["id"], session)
    action = {
        "rejected": "management_request_reject",
        "conflict": "management_request_conflict",
    }.get(state, "management_request_approve")
    reviewed = {**updated, "state": "approved"} if state == "applied" else updated
    await write_request_audit(connection, correlation_id, session, reviewed, action, "pending")
    if state == "applied":
        await write_request_audit(connection, correlation_id, session, updated, "management_request_apply", "approved")
    return updated


async def mark_applied(connection, record, note, session, correlation_id):
    await connection.execute("""
        UPDATE public.management_change_requests
        SET state = 'applied', version = version + 1,
            implementer_id = %s, implementer_name = %s, implemented_at = clock_timestamp(), implementation_note = %s
        WHERE id = %s
    """, (session.user_id, session.display_name, note, record["id"]))
    updated = await read_request(connection, record["id"], session)
    await write_request_audit(connection, correlation_id, session, updated, "management_request_apply", "approved")
    return updated


async def withdraw_request(connection, record, session, correlation_id):
    await connection.execute("""
        UPDATE public.management_change_requests SET state = 'withdrawn', withdrawn_at = clock_timestamp(),
            version = version + 1 WHERE id = %s
    """, (record["id"],))
    updated = await read_request(connection, record["id"], session)
    await write_request_audit(connection, correlation_id, session, updated, "management_request_withdraw", "pending")
    return updated
