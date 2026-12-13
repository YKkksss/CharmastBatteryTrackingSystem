from uuid import UUID

from psycopg.rows import dict_row

from app.modules.catalog.entry_repository import resource_not_found
from app.modules.catalog.scan_layout import brand_template_layout


async def active_scan_template(connection, brand_id: UUID) -> tuple[UUID | None, dict]:
    result = await connection.execute("""
        SELECT r.id, r.layout FROM public.brand_scan_templates t
        JOIN public.brand_scan_template_revisions r ON r.brand_id = t.brand_id AND r.id = t.active_revision_id
        WHERE t.brand_id = %s AND r.status = 'approved'
    """, (brand_id,))
    revision_id, layout = await result.fetchone() or (None, {})
    return revision_id, brand_template_layout(layout)


async def list_scan_template_revisions(connection, brand_id: UUID, template_id: UUID) -> list[dict]:
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute("""
            SELECT r.id, r.revision_number, r.status, r.submitted_by, submitter.display_name AS submitted_by_name,
                r.submitted_at, r.decided_by, reviewer.display_name AS decided_by_name, r.decided_at, r.reason,
                r.effective_at, r.restored_from_revision_id, source.revision_number AS restored_from_revision_number,
                r.restored_by, restorer.display_name AS restored_by_name, r.restored_at,
                COALESCE(r.id = t.active_revision_id, false) AS is_active
            FROM public.brand_scan_template_revisions r
            JOIN public.app_users submitter ON submitter.id = r.submitted_by
            LEFT JOIN public.app_users reviewer ON reviewer.id = r.decided_by
            LEFT JOIN public.app_users restorer ON restorer.id = r.restored_by
            LEFT JOIN public.brand_scan_template_revisions source ON source.brand_id = r.brand_id AND source.id = r.restored_from_revision_id
            LEFT JOIN public.brand_scan_templates t ON t.brand_id = r.brand_id
            WHERE r.brand_id = %s AND r.template_id = %s
            ORDER BY r.revision_number DESC
        """, (brand_id, template_id))
        return await cursor.fetchall()


async def scan_template_revision(connection, brand_id: UUID, revision_id: UUID) -> dict:
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute("""
            SELECT id, template_id, revision_number, status, layout, translations
            FROM public.brand_scan_template_revisions WHERE brand_id = %s AND id = %s
        """, (brand_id, revision_id))
        revision = await cursor.fetchone()
    if revision is None:
        raise resource_not_found()
    return revision
