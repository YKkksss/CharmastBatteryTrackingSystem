from uuid import UUID

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.errors import ApiError
from app.modules.auth.permissions import is_admin
from app.modules.catalog.brand_support import match_version, write_brand_audit
from app.modules.catalog.bulk_validation import calculate_digest
from app.modules.catalog.entry_repository import read_brand_status, resource_not_found
from app.modules.catalog.review_audit import review_audit_data, review_submitter_name
from app.modules.catalog.scan_layout import brand_template_layout
from app.modules.catalog.scan_template_comparison import freeze_comparison
from app.modules.catalog.scan_templates import scan_template_revision


TEMPLATE_SELECT = """
    SELECT t.id, t.brand_id, workspace.status AS brand_status, t.name, t.version, t.is_default,
        t.archived_at IS NOT NULL AS is_archived,
        t.draft, t.draft_editors, t.draft_restored_from_revision_id, t.draft_restored_by, t.draft_restored_at,
        t.translation_source_locale,
        source.revision_number AS draft_restored_from_revision_number,
        b.active_revision_id AS brand_active_revision_id, COALESCE(active.layout, '{}'::jsonb) AS brand_active,
        active.revision_number AS brand_active_revision_number,
        COALESCE(active.template_id, t.brand_id) = t.id AS is_active,
        CASE WHEN active.template_id = t.id THEN active.id END AS active_revision_id,
        CASE WHEN active.template_id = t.id THEN active.layout
            WHEN active.id IS NULL AND t.is_default THEN '{}'::jsonb END AS active,
        approved.id AS approved_revision_id, COALESCE(approved.layout, CASE WHEN t.is_default THEN '{}'::jsonb END) AS approved,
        r.id AS review_id, r.operation, r.status AS review_status, r.reason AS review_reason,
        r.activate_on_approval, r.participants, r.submitted_by, r.revision_id,
        revision.revision_number AS review_revision_number
    FROM public.named_brand_scan_templates t
    JOIN public.brand_workspaces workspace ON workspace.id = t.brand_id
    LEFT JOIN public.brand_scan_templates b ON b.brand_id = t.brand_id
    LEFT JOIN public.brand_scan_template_revisions active ON active.brand_id = t.brand_id AND active.id = b.active_revision_id
    LEFT JOIN public.brand_scan_template_revisions source ON source.brand_id = t.brand_id AND source.id = t.draft_restored_from_revision_id
    LEFT JOIN LATERAL (
        SELECT id, layout FROM public.brand_scan_template_revisions
        WHERE brand_id = t.brand_id AND template_id = t.id AND status = 'approved'
        ORDER BY revision_number DESC LIMIT 1
    ) approved ON true
    LEFT JOIN LATERAL (
        SELECT id, operation, status, reason, activate_on_approval, participants, submitted_by, revision_id
        FROM public.brand_scan_template_reviews
        WHERE brand_id = t.brand_id AND template_id = t.id ORDER BY submitted_at DESC, id DESC LIMIT 1
    ) r ON true
    LEFT JOIN public.brand_scan_template_revisions revision ON revision.brand_id = t.brand_id AND revision.id = r.revision_id
"""
TEMPLATE_FIELDS = (
    "id", "name", "version", "is_default", "is_active", "is_archived", "draft", "approved", "active",
    "approved_revision_id", "active_revision_id", "draft_restored_from_revision_number", "translation_source_locale",
)


def can_decide(row: dict, session) -> bool:
    return (
        is_admin(session.role) and "page.reviews" in session.pages
        and row["brand_status"] == "active" and row["review_status"] == "pending"
        and session.user_id not in row["participants"]
    )


def template_view(row: dict, session) -> dict:
    review = None
    if row["review_status"] in {"pending", "returned"}:
        review = {
            "id": row["review_id"], "operation": row["operation"], "status": row["review_status"],
            "reason": row["review_reason"], "activate_on_approval": row["activate_on_approval"], "can_decide": can_decide(row, session),
        }
    return {**{key: row[key] for key in TEMPLATE_FIELDS}, "review": review}


def legacy_template_view(row: dict, session) -> dict:
    layout = row["draft"] if row["draft"] is not None else row["approved"]
    return {
        "version": row["version"], "draft": layout if layout is not None else row["brand_active"],
        "active": row["brand_active"], "active_revision_id": row["brand_active_revision_id"],
        "active_revision_number": row["brand_active_revision_number"],
        "draft_restored_from_revision_id": row["draft_restored_from_revision_id"],
        "draft_restored_from_revision_number": row["draft_restored_from_revision_number"],
        "draft_restored_by": row["draft_restored_by"], "draft_restored_at": row["draft_restored_at"],
        "review_id": row["review_id"], "review_revision_number": row["review_revision_number"],
        "review_status": row["review_status"], "review_reason": row["review_reason"],
        "has_changes": row["draft"] is not None, "can_decide": can_decide(row, session),
    }


async def list_templates(connection, brand_id: UUID) -> list[dict]:
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(f"""
            {TEMPLATE_SELECT} WHERE t.brand_id = %s AND t.archived_at IS NULL
            ORDER BY t.is_default DESC, lower(t.name), t.id
        """, (brand_id,))
        return await cursor.fetchall()


async def named_template(connection, brand_id: UUID, template_id: UUID) -> dict:
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(f"{TEMPLATE_SELECT} WHERE t.brand_id = %s AND t.id = %s", (brand_id, template_id))
        row = await cursor.fetchone()
    if row is None:
        raise resource_not_found()
    return row


async def legacy_template_id(connection, brand_id: UUID) -> UUID:
    result = await connection.execute("""
        SELECT legacy_template_id FROM public.brand_scan_templates WHERE brand_id = %s
    """, (brand_id,))
    row = await result.fetchone()
    return (row[0] if row else None) or brand_id


async def lock_brand_templates(connection, brand_id: UUID) -> None:
    await read_brand_status(connection, brand_id, write=True)
    await connection.execute("""
        INSERT INTO public.brand_scan_templates (brand_id) VALUES (%s) ON CONFLICT (brand_id) DO NOTHING
    """, (brand_id,))
    await connection.execute("SELECT brand_id FROM public.brand_scan_templates WHERE brand_id = %s FOR UPDATE", (brand_id,))


async def lock_template(connection, brand_id: UUID, template_id: UUID | None, version: int) -> dict:
    await lock_brand_templates(connection, brand_id)
    row = await named_template(connection, brand_id, template_id or await legacy_template_id(connection, brand_id))
    match_version(version, row["version"])
    if row["is_archived"]:
        raise ApiError(409, "SCAN_TEMPLATE_ARCHIVED", "已归档的扫码页模板只读。")
    return row


async def audit_template(connection, row: dict, session, request_id: str, action: str, changes: dict, reason: str | None = None) -> None:
    await write_brand_audit(
        connection, request_id, session, row["brand_id"], action=f"brand_scan_template_{action}",
        object_kind="brand_scan_template", object_id=row["brand_id"], reason=reason,
        changes={"template_id": row["id"], "template_name": row["name"], **changes},
    )


async def create_template(connection, brand_id: UUID, name: str, layout: dict, session, request_id: str) -> dict:
    await lock_brand_templates(connection, brand_id)
    layout = brand_template_layout(layout)
    result = await connection.execute("""
        INSERT INTO public.named_brand_scan_templates (brand_id, name, draft, draft_editors)
        VALUES (%s, %s, %s, %s)
        ON CONFLICT (brand_id, lower(name)) WHERE archived_at IS NULL DO NOTHING
        RETURNING id
    """, (brand_id, name, Jsonb(layout), [session.user_id]))
    created = await result.fetchone()
    if created is None:
        raise ApiError(409, "SCAN_TEMPLATE_NAME_EXISTS", "该品牌下已存在同名扫码页模板。")
    row = await named_template(connection, brand_id, created[0])
    await audit_template(connection, row, session, request_id, "create", {"after": {"name": name, "layout": layout}})
    return row


def ensure_review_not_pending(row: dict) -> None:
    if row["review_status"] == "pending":
        raise ApiError(409, "SCAN_TEMPLATE_REVIEW_PENDING", "扫码页模板已有待审核申请。")


async def save_template(connection, row: dict, layout: dict, session, request_id: str) -> None:
    ensure_review_not_pending(row)
    layout = brand_template_layout(layout)
    previous = row["draft"] if row["draft"] is not None else row["approved"]
    if layout == previous:
        return
    editors = sorted({*row["draft_editors"], session.user_id})
    await connection.execute("""
        UPDATE public.named_brand_scan_templates SET draft = %s, draft_editors = %s, version = version + 1
        WHERE brand_id = %s AND id = %s
    """, (Jsonb(layout), editors, row["brand_id"], row["id"]))
    await audit_template(connection, row, session, request_id, "update", {"before": previous or {}, "after": layout})


async def restore_template(connection, row: dict, revision_id: UUID, replace_draft: bool, session, request_id: str) -> None:
    revision = await scan_template_revision(connection, row["brand_id"], revision_id)
    if revision["template_id"] != row["id"]:
        raise resource_not_found()
    if revision["status"] != "approved" or revision_id in {row["active_revision_id"], row["approved_revision_id"]}:
        raise ApiError(409, "SCAN_TEMPLATE_RESTORE_UNAVAILABLE", "只能恢复这套模板已批准的历史版本。")
    ensure_review_not_pending(row)
    layout = brand_template_layout(revision["layout"])
    if revision_id == row["draft_restored_from_revision_id"] and layout == row["draft"]:
        return
    if row["draft"] is not None and not replace_draft:
        raise ApiError(409, "SCAN_TEMPLATE_RESTORE_REPLACE_DRAFT", "恢复历史版本将替换现有草稿，请确认后继续。")
    await connection.execute("""
        UPDATE public.named_brand_scan_templates SET draft = %s, draft_editors = %s, version = version + 1,
            draft_restored_from_revision_id = %s, draft_restored_by = %s, draft_restored_at = clock_timestamp()
        WHERE brand_id = %s AND id = %s
    """, (Jsonb(layout), [session.user_id], revision_id, session.user_id, row["brand_id"], row["id"]))
    previous = row["draft"] if row["draft"] is not None else row["approved"]
    await audit_template(connection, row, session, request_id, "restore", {
        "before": previous or {}, "after": layout, "restored_from_revision_id": revision_id,
        "restored_from_revision_number": revision["revision_number"],
    })


def ensure_template_deletable(row: dict) -> None:
    if row["is_default"] or row["is_active"]:
        raise ApiError(409, "SCAN_TEMPLATE_DELETE_PROTECTED", "默认模板及正在使用的模板不能申请删除。")


async def template_review_impact(connection, brand_id: UUID, operation: str, activate_on_approval: bool) -> dict:
    activates = operation == "activate" or activate_on_approval
    result = await connection.execute("""
        SELECT b.internal_name, COALESCE((
            SELECT jsonb_agg(jsonb_build_object('id', m.id, 'brand_model', m.brand_model)
                             ORDER BY lower(m.brand_model), m.id)
            FROM public.product_models m
            WHERE %s AND m.brand_id = b.id AND m.status = 'active' AND m.deleted_at IS NULL
        ), '[]'::jsonb)
        FROM public.brand_workspaces b WHERE b.id = %s AND b.deleted_at IS NULL
    """, (activates, brand_id))
    row = await result.fetchone()
    if row is None:
        raise resource_not_found()
    return {
        "brand_id": str(brand_id), "brand_name": row[0], "operation": operation,
        "affects_future_codes": activates, "models": row[1], "existing_pages_updated": 0,
    }


async def submit_template_review(
    connection, row: dict, operation: str, activate_on_approval: bool, session, request_id: str,
    expected_impact_digest: str | None = None, translations: dict | None = None,
) -> bool:
    if row["review_status"] == "pending" and row["operation"] == operation and row["activate_on_approval"] == activate_on_approval:
        return False
    ensure_review_not_pending(row)
    brand_id, template_id = row["brand_id"], row["id"]
    if operation == "activate" or activate_on_approval:
        result = await connection.execute("""
            SELECT 1 FROM public.brand_scan_template_reviews
            WHERE brand_id = %s AND status = 'pending' AND (operation = 'activate' OR activate_on_approval)
        """, (brand_id,))
        if await result.fetchone():
            raise ApiError(409, "SCAN_TEMPLATE_ACTIVATION_PENDING", "当前品牌已有待审核的启用申请。")
    if operation == "activate":
        if row["approved"] is None or row["draft"] is not None:
            raise ApiError(409, "SCAN_TEMPLATE_ACTIVATION_UNAVAILABLE", "只有审核通过的模板可以申请启用。")
        if row["is_active"] and row["approved_revision_id"] == row["active_revision_id"]:
            raise ApiError(409, "SCAN_TEMPLATE_ALREADY_ACTIVE", "这套扫码页模板已经在使用。")
    if operation == "delete":
        ensure_template_deletable(row)
    impact = await template_review_impact(connection, brand_id, operation, activate_on_approval)
    if expected_impact_digest is not None and expected_impact_digest != calculate_digest(impact):
        raise ApiError(409, "SCAN_TEMPLATE_IMPACT_CHANGED", "适用范围已变化，请核对最新清单后重新提交。")
    participants = sorted({session.user_id, *(row["draft_editors"] if operation == "content" else [])})
    revision_id = row["approved_revision_id"]
    revision_number = None
    if operation == "content":
        if row["draft"] is None:
            raise ApiError(409, "SCAN_TEMPLATE_NO_CHANGES", "扫码页模板没有待审核的草稿。")
        result = await connection.execute("""
            SELECT COALESCE(max(revision_number), 0) + 1 FROM public.brand_scan_template_revisions
            WHERE brand_id = %s AND template_id = %s
        """, (brand_id, template_id))
        revision_number = (await result.fetchone())[0]
        result = await connection.execute("""
            INSERT INTO public.brand_scan_template_revisions
                (brand_id, template_id, revision_number, layout, participants, submitted_by, translations,
                 restored_from_revision_id, restored_by, restored_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id
        """, (brand_id, template_id, revision_number, Jsonb(brand_template_layout(row["draft"])), participants, session.user_id,
              Jsonb(translations or {}),
              row["draft_restored_from_revision_id"], row["draft_restored_by"], row["draft_restored_at"]))
        revision_id = (await result.fetchone())[0]
    elif revision_id is not None:
        revision_number = (await scan_template_revision(connection, brand_id, revision_id))["revision_number"]
    comparison = await freeze_comparison(connection, row, operation, operation == "activate" or activate_on_approval,
                                         revision_id, revision_number, translations)
    result = await connection.execute("""
        INSERT INTO public.brand_scan_template_reviews
            (id, brand_id, template_id, revision_id, operation, activate_on_approval, participants, submitted_by,
             impact_snapshot, comparison_snapshot)
        VALUES (COALESCE(%s, gen_random_uuid()), %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id
    """, (revision_id if operation == "content" else None, brand_id, template_id, revision_id, operation,
          activate_on_approval, participants, session.user_id, Jsonb(impact), Jsonb(comparison)))
    review_id = (await result.fetchone())[0]
    await connection.execute("""
        UPDATE public.named_brand_scan_templates SET version = version + 1 WHERE brand_id = %s AND id = %s
    """, (brand_id, template_id))
    await audit_template(connection, row, session, request_id, "submit", {
        **review_audit_data(review_id, "pending", session.user_id, session.display_name),
        "operation": operation, "activate_on_approval": activate_on_approval,
        "revision_id": revision_id, "revision_number": revision_number,
    })
    return True


async def activate_template(connection, row: dict, decided_at) -> None:
    brand_id, revision_id = row["brand_id"], row["revision_id"]
    if not row["is_active"]:
        await connection.execute("""
            UPDATE public.named_brand_scan_templates SET version = version + 1
            WHERE brand_id = %s AND id = COALESCE((
                SELECT template_id FROM public.brand_scan_template_revisions WHERE brand_id = %s AND id = %s
            ), %s)
        """, (brand_id, brand_id, row["brand_active_revision_id"], brand_id))
    await connection.execute("""
        UPDATE public.brand_scan_templates SET active_revision_id = %s, version = version + 1 WHERE brand_id = %s
    """, (revision_id, brand_id))
    if revision_id is not None:
        await connection.execute("""
            UPDATE public.brand_scan_template_revisions SET effective_at = COALESCE(effective_at, %s)
            WHERE brand_id = %s AND id = %s
        """, (decided_at, brand_id, revision_id))


async def decide_template_review(connection, row: dict, review_id: UUID | None, approved: bool, reason: str, session, request_id: str) -> None:
    if row["review_status"] != "pending" or (review_id is not None and row["review_id"] != review_id):
        raise ApiError(409, "SCAN_TEMPLATE_REVIEW_NOT_PENDING", "当前模板没有等待处理的该审核申请。")
    if session.user_id in row["participants"]:
        raise ApiError(403, "SCAN_TEMPLATE_SELF_REVIEW", "参与修改或提交此模板的员工不能处理本次审核。")
    status = "approved" if approved else "returned"
    brand_id, template_id = row["brand_id"], row["id"]
    operation = row["operation"]
    archive = approved and operation == "delete"
    if archive:
        ensure_template_deletable(row)
    result = await connection.execute("""
        UPDATE public.brand_scan_template_reviews SET status = %s, decided_by = %s, decided_at = clock_timestamp(), reason = %s
        WHERE id = %s RETURNING decided_at
    """, (status, session.user_id, reason or None, row["review_id"]))
    decided_at = (await result.fetchone())[0]
    if operation == "content":
        await connection.execute("""
            UPDATE public.brand_scan_template_revisions SET status = %s, decided_by = %s, decided_at = %s, reason = %s
            WHERE brand_id = %s AND id = %s
        """, (status, session.user_id, decided_at, reason or None, brand_id, row["revision_id"]))
    if approved and (operation == "activate" or row["activate_on_approval"]):
        await activate_template(connection, row, decided_at)
    clear_draft = approved and operation == "content"
    await connection.execute("""
        UPDATE public.named_brand_scan_templates SET version = version + 1,
            draft = CASE WHEN %s THEN NULL ELSE draft END,
            draft_editors = CASE WHEN %s THEN '{}'::uuid[] ELSE draft_editors END,
            draft_restored_from_revision_id = CASE WHEN %s THEN NULL ELSE draft_restored_from_revision_id END,
            draft_restored_by = CASE WHEN %s THEN NULL ELSE draft_restored_by END,
            draft_restored_at = CASE WHEN %s THEN NULL ELSE draft_restored_at END,
            archived_at = CASE WHEN %s THEN %s ELSE archived_at END
        WHERE brand_id = %s AND id = %s
    """, (clear_draft, clear_draft, clear_draft, clear_draft, clear_draft, archive, decided_at, brand_id, template_id))
    submitted_name = await review_submitter_name(
        connection, "brand_scan_template", brand_id, "brand_scan_template_submit", row["review_id"], row["submitted_by"],
    )
    await audit_template(connection, row, session, request_id, status, {
        **review_audit_data(row["review_id"], status, row["submitted_by"], submitted_name, reviewer=session),
        "operation": operation, "activate_on_approval": row["activate_on_approval"],
        "revision_id": row["revision_id"], "revision_number": row["review_revision_number"],
    }, reason or None)


async def list_template_reviews(connection, query, session) -> dict:
    brand_id = query.brand_id
    employee_id = session.user_id if query.mine else None
    where = """
        WHERE (%s::uuid IS NULL OR r.brand_id = %s) AND (%s::text IS NULL OR r.status = %s)
          AND (%s::uuid IS NULL OR r.submitted_by = %s)
          AND strpos(lower(concat_ws(' ', b.internal_name, t.name, submitter.display_name)), lower(%s)) > 0
    """
    relations = """
        FROM public.brand_scan_template_reviews r
        JOIN public.brand_workspaces b ON b.id = r.brand_id
        JOIN public.named_brand_scan_templates t ON t.brand_id = r.brand_id AND t.id = r.template_id
        JOIN public.app_users submitter ON submitter.id = r.submitted_by
        LEFT JOIN public.app_users reviewer ON reviewer.id = r.decided_by
        LEFT JOIN public.brand_scan_template_revisions rev ON rev.brand_id = r.brand_id AND rev.id = r.revision_id
    """
    params = (brand_id, brand_id, query.status, query.status, employee_id, employee_id, query.q)
    total = await connection.execute(f"SELECT count(*) {relations} {where}", params)
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(f"""
            SELECT r.id, r.brand_id, b.internal_name AS brand_name, b.status AS brand_status,
                r.template_id, t.name AS template_name,
                r.operation, r.status, r.status AS review_status, r.submitted_by,
                r.submitted_at, submitter.display_name AS submitted_by_name,
                r.decided_by, r.decided_at, reviewer.display_name AS decided_by_name, r.reason, r.participants,
                r.activate_on_approval, r.revision_id, rev.revision_number, t.version,
                t.is_default, t.archived_at IS NOT NULL AS is_archived
            {relations} {where}
            ORDER BY r.submitted_at DESC, r.id DESC LIMIT %s OFFSET %s
        """, (*params, query.page_size, (query.page - 1) * query.page_size))
        items = await cursor.fetchall()
    for item in items:
        item["can_decide"] = can_decide(item, session)
        del item["brand_status"], item["review_status"], item["participants"]
    return {"items": items, "total": (await total.fetchone())[0], "page": query.page, "page_size": query.page_size}
