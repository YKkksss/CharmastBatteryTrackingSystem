from uuid import UUID

from psycopg.rows import dict_row

from app.errors import ApiError
from app.modules.files.schemas import ReferenceQuery


REFERENCES = """
    WITH target_versions AS (
        SELECT id, jsonb_build_array(jsonb_build_object('file_version_id', id)) AS filter
        FROM public.file_versions
        WHERE file_id = %s AND (%s::uuid IS NULL OR id = %s)
    ), revision_links AS (
        SELECT v.id AS file_version_id, ref.grant_id, s.brand_id, r.id AS source_id,
               CASE s.subject_kind WHEN 'model_default' THEN 'model'
                   WHEN 'variant_default' THEN 'model' ELSE s.subject_kind END AS kind,
               COALESCE(s.batch_id, m.id, s.product_template_id, s.id) AS object_id,
               COALESCE(b.batch_code, NULLIF(concat_ws(' / ', m.brand_model, variant.color_name), ''), t.name,
                        w.internal_name) AS display_name,
               CASE WHEN r.id = s.draft_revision_id THEN 'draft'
                    WHEN r.id = s.effective_revision_id THEN 'current' ELSE 'history' END AS stage
        FROM target_versions v
        JOIN public.revision_file_refs ref ON ref.file_version_id = v.id
        JOIN public.content_revisions r ON r.id = ref.revision_id
        JOIN public.content_subjects s ON s.id = r.subject_id
        JOIN public.brand_workspaces w ON w.id = s.brand_id
        LEFT JOIN public.production_batches b ON b.id = s.batch_id
        LEFT JOIN public.model_variants variant ON variant.id = s.variant_id
        LEFT JOIN public.product_models m ON m.id = COALESCE(s.model_id, variant.model_id)
        LEFT JOIN public.product_content_templates t ON t.id = s.product_template_id
        WHERE (b.id IS NULL OR b.status <> 'deleted_test')
          AND (m.id IS NULL OR m.deleted_at IS NULL)
          AND (s.batch_id IS NULL OR r.id = s.draft_revision_id)
    ), batch_links AS (
        SELECT v.id, x.grant_id, c.brand_id, c.id, 'batch', c.batch_id, b.batch_code,
               CASE WHEN h.confirmation_id = c.id THEN 'current'
                    WHEN published.confirmation_id IS NOT NULL THEN 'history' ELSE 'draft' END
        FROM target_versions v
        JOIN public.emergency_publication_confirmations c ON (c.review_data->'attachments') @> v.filter
        JOIN public.production_batches b ON b.id = c.batch_id AND b.brand_id = c.brand_id
        LEFT JOIN public.batch_publication_heads h ON h.brand_id = c.brand_id AND h.batch_id = c.batch_id
        LEFT JOIN public.batch_publication_versions published ON published.confirmation_id = c.id
        LEFT JOIN public.background_jobs j ON j.id = c.publication_job_id
        CROSS JOIN LATERAL jsonb_to_recordset(c.review_data->'attachments') x(file_version_id text, grant_id uuid)
        WHERE x.file_version_id = v.id::text
          AND (h.confirmation_id = c.id OR published.confirmation_id IS NOT NULL OR j.state IN ('queued', 'running'))
    ), template_links AS (
        SELECT v.id, x.grant_id, t.brand_id, t.id, 'brand_template', t.id, t.name, 'draft'
        FROM target_versions v
        JOIN public.named_brand_scan_templates t ON (t.draft->'default_attachments') @> v.filter
        CROSS JOIN LATERAL jsonb_to_recordset(t.draft->'default_attachments') x(file_version_id uuid, grant_id uuid)
        WHERE t.archived_at IS NULL AND x.file_version_id = v.id
        UNION ALL
        SELECT v.id, x.grant_id, t.brand_id, r.id, 'brand_template', t.id, t.name,
               CASE WHEN b.active_revision_id = r.id THEN 'current' ELSE 'history' END
        FROM target_versions v
        JOIN public.brand_scan_template_revisions r ON (r.layout->'default_attachments') @> v.filter
        JOIN public.named_brand_scan_templates t ON t.id = r.template_id AND t.archived_at IS NULL
        LEFT JOIN public.brand_scan_templates b ON b.brand_id = t.brand_id
        CROSS JOIN LATERAL jsonb_to_recordset(r.layout->'default_attachments') x(file_version_id uuid, grant_id uuid)
        WHERE r.status = 'approved' AND x.file_version_id = v.id
    ), qr_drafts AS (
        SELECT v.id, x.grant_id, q.brand_id, q.id, 'model_qr', q.id, m.brand_model, 'draft'
        FROM target_versions v
        JOIN public.model_qr_pages p ON (p.source_data->'attachments') @> v.filter
        JOIN public.model_qr_codes q ON q.id = p.qr_id AND q.deleted_at IS NULL
        JOIN public.product_models m ON m.id = q.model_id
        CROSS JOIN LATERAL jsonb_to_recordset(p.source_data->'attachments') x(file_version_id text, grant_id uuid)
        WHERE x.file_version_id = v.id::text
    ), qr_review_links AS (
        SELECT v.id, x.grant_id, q.brand_id, q.id, 'model_qr', q.id, m.brand_model, 'draft'
        FROM target_versions v
        JOIN public.model_qr_reviews review ON (review.snapshot #> '{approved,attachments}') @> v.filter
        JOIN public.model_qr_codes q ON q.id = review.qr_id AND q.deleted_at IS NULL
        JOIN public.product_models m ON m.id = q.model_id
        CROSS JOIN LATERAL jsonb_to_recordset(review.snapshot #> '{approved,attachments}') x(file_version_id text, grant_id uuid)
        WHERE x.file_version_id = v.id::text AND review.status = 'pending'
    ), qr_publish_links AS (
        SELECT v.id, x.grant_id, q.brand_id,
               CASE WHEN j.state IN ('queued', 'running') THEN q.id ELSE j.id END,
               'model_qr', q.id, m.brand_model,
               CASE WHEN q.published_release_id = j.id THEN 'current'
                    WHEN j.result->>'status' = 'verified' THEN 'history' ELSE 'draft' END
        FROM target_versions v
        JOIN public.background_jobs j ON (j.payload #> '{approved,attachments}') @> v.filter
            AND j.kind = 'model_qr.publish'
        JOIN public.model_qr_codes q ON q.id::text = j.payload->>'qr_id'
        JOIN public.product_models m ON m.id = q.model_id
        CROSS JOIN LATERAL jsonb_to_recordset(j.payload #> '{approved,attachments}') x(file_version_id text, grant_id uuid)
        WHERE x.file_version_id = v.id::text AND (q.published_release_id = j.id
            OR (j.state = 'succeeded' AND j.result->>'status' = 'verified')
            OR (j.state IN ('queued', 'running') AND q.deleted_at IS NULL AND q.job_id = j.id))
    ), all_references AS (
        SELECT * FROM revision_links
        UNION SELECT * FROM template_links
        UNION SELECT * FROM batch_links
        UNION SELECT * FROM qr_drafts
        UNION SELECT * FROM qr_review_links
        UNION SELECT * FROM qr_publish_links
    ), matching AS (
        SELECT DISTINCT file_version_id, brand_id, source_id, kind, object_id, display_name, stage
        FROM all_references WHERE (%s::uuid IS NULL OR grant_id = %s)
    )
"""


async def find_references(connection, file_id: UUID, query: ReferenceQuery, *, grant_id: UUID | None = None) -> dict:
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(REFERENCES + """
            , page AS (
                SELECT * FROM matching
                ORDER BY stage, kind, object_id, source_id, file_version_id LIMIT %s OFFSET %s
            )
            SELECT count(*) AS total,
                   jsonb_build_object('draft', count(*) FILTER (WHERE stage = 'draft'),
                                      'current', count(*) FILTER (WHERE stage = 'current'),
                                      'history', count(*) FILTER (WHERE stage = 'history')) AS counts,
                   COALESCE((SELECT jsonb_agg(page ORDER BY stage, kind, object_id, source_id, file_version_id)
                             FROM page), '[]') AS items
            FROM matching
        """, (file_id, query.version_id, query.version_id, grant_id, grant_id,
                query.page_size, (query.page - 1) * query.page_size))
        result = await cursor.fetchone()
    return {**result, "page": query.page, "page_size": query.page_size}


async def require_no_references(connection, file_id: UUID, version_id: UUID | None = None) -> None:
    data = await find_references(connection, file_id, ReferenceQuery(version_id=version_id, page_size=20))
    if data["total"]:
        raise ApiError(409, "FILE_IN_USE", "文件仍被资料引用，请先核对受影响对象。", details=data)
