from dataclasses import dataclass
from hashlib import sha256
from uuid import UUID, uuid4

from fastapi.encoders import jsonable_encoder
from psycopg import sql
from psycopg.errors import UniqueViolation
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.errors import ApiError
from app.modules.auth.permissions import is_admin, lock_permissions
from app.modules.catalog.batch_review_lock import ensure_batch_review_editable
from app.modules.auth.repository import StaffSession
from app.modules.catalog.brand_support import brand_not_found, match_version, write_brand_audit
from app.modules.catalog.entry_content import (
    BASIC_FIELDS, adopted_source, basic_info_view, create_entry_subject, entry_draft,
    model_defaults_view, read_product_template_source, save_basic_info, save_entry_basics, source_view,
)
from app.modules.catalog.entry_schemas import BatchCreate, BatchPatch, BatchQuery, ModelBatchCreate, ModelCreate, ModelPatch, NamedQuery, PageQuery, VariantCreate, VariantPatch
from app.modules.catalog.identity import new_route_slug, parse_manufacture_month


@dataclass(frozen=True)
class Entry:
    name: str
    table: str
    subject_kind: str
    select: str
    relations: str
    search_columns: tuple[str, ...]
    name_column: str | None = None


COMMON_COLUMNS = """
    e.id, e.brand_id, e.status, e.lock_version AS version,
    e.updated_by, updater.display_name AS updated_by_name, e.updated_at, e.created_at
"""
MODEL = Entry(
    "model", "product_models", "model_default", f"""
    {COMMON_COLUMNS}, e.model_key, e.factory_model, e.brand_model,
    e.import_batch_code, to_char(e.import_manufacture_month, 'YYYY-MM') AS import_manufacture_month,
    brand.code AS brand_code, brand.internal_name AS brand_name,
    e.product_template_id, p.name AS product_template_name,
    s.id AS default_subject_id,
    ARRAY(SELECT v.color_name FROM public.model_variants v
          WHERE v.brand_id = e.brand_id AND v.model_id = e.id
          ORDER BY v.color_name, v.id) AS color_names,
    (SELECT count(*) FROM public.model_variants v WHERE v.brand_id = e.brand_id AND v.model_id = e.id) AS variant_count
    """, """
    FROM public.product_models e
    JOIN public.brand_workspaces brand ON brand.id = e.brand_id
    JOIN public.app_users updater ON updater.id = e.updated_by
    JOIN public.content_subjects s ON s.brand_id = e.brand_id AND s.model_id = e.id
    LEFT JOIN public.product_content_templates p ON p.brand_id = e.brand_id AND p.id = e.product_template_id
    """, ("e.factory_model", "e.brand_model", "e.model_key"), "brand_model",
)
VARIANT = Entry(
    "variant", "model_variants", "variant_default", f"""
    {COMMON_COLUMNS}, e.model_id, e.color_key, e.color_name, e.route_slug,
    s.id AS default_subject_id,
    (SELECT count(*) FROM public.production_batch_colors bc
     JOIN public.production_batches b ON b.brand_id = bc.brand_id AND b.id = bc.batch_id
     WHERE bc.brand_id = e.brand_id AND bc.variant_id = e.id AND b.status <> 'deleted_test') AS batch_count
    """, """
    FROM public.model_variants e
    JOIN public.brand_workspaces brand ON brand.id = e.brand_id
    JOIN public.app_users updater ON updater.id = e.updated_by
    JOIN public.content_subjects s ON s.brand_id = e.brand_id AND s.variant_id = e.id
    """, ("e.color_name", "e.color_key"), "color_name",
)
VISIBLE_VARIANT_PARENT = """
    EXISTS (SELECT 1 FROM public.product_models m
            WHERE m.brand_id = e.brand_id AND m.id = e.model_id AND m.deleted_at IS NULL)
"""
BATCH_PUBLICATION_JOB_STATE = """
    CASE WHEN latest_job.state IN ('queued', 'running') THEN 'publishing'
         WHEN latest_job.state = 'failed' THEN 'failed'
    END
"""
BATCH_PUBLICATION_STATE = f"""
    CASE WHEN publication.verified_at IS NOT NULL THEN 'effective'
         ELSE COALESCE(({BATCH_PUBLICATION_JOB_STATE}), 'unpublished') END
"""
BATCH_PUBLICATION_RELATIONS = """
    LEFT JOIN public.batch_publication_heads publication ON publication.brand_id = e.brand_id AND publication.batch_id = e.id
    LEFT JOIN LATERAL (
        SELECT j.state FROM public.emergency_publication_confirmations c
        LEFT JOIN public.background_jobs j ON j.id = c.publication_job_id
        WHERE c.brand_id = e.brand_id AND c.batch_id = e.id
        ORDER BY c.confirmed_at DESC, c.id DESC LIMIT 1
    ) latest_job ON true
"""
BATCH_DRAFT_STATE = """
    CASE (SELECT review.status FROM public.batch_reviews review
          WHERE review.brand_id = e.brand_id AND review.batch_id = e.id
          ORDER BY review.submitted_at DESC, review.id DESC LIMIT 1)
        WHEN 'pending' THEN 'pending_review'
        WHEN 'returned' THEN 'returned'
        ELSE 'draft'
    END
"""

BATCH = Entry(
    "batch", "production_batches", "batch", f"""
    {COMMON_COLUMNS}, e.model_id, array_to_string(colors.color_names, '、') AS color_name,
    e.variant_id, m.factory_model, m.brand_model,
    COALESCE(colors.variant_ids, ARRAY[]::uuid[]) AS variant_ids,
    COALESCE(colors.color_names, ARRAY[]::text[]) AS color_names,
    e.batch_code, to_char(e.manufacture_month, 'YYYY-MM') AS manufacture_month, e.usage_class, e.owner_id,
    CASE WHEN owner.id IS NOT NULL THEN jsonb_build_object('id', owner.id, 'display_name', owner.display_name) END AS owner,
    s.id AS content_subject_id, s.draft_version,
    CASE WHEN link.id IS NOT NULL THEN jsonb_build_object(
        'id', link.id, 'url', 'https://' || link.host || link.exact_path, 'state', link.state
    ) END AS route, {BATCH_PUBLICATION_STATE} AS published_state, {BATCH_DRAFT_STATE} AS draft_state,
    CASE WHEN inherited.id IS NOT NULL THEN jsonb_build_object(
        'kind', CASE WHEN revision.variant_source_revision_id IS NOT NULL THEN 'variant_default'
                     WHEN revision.model_source_revision_id IS NOT NULL THEN 'model_default'
                     WHEN revision.product_template_source_revision_id IS NOT NULL THEN 'product_template'
                     ELSE 'brand_template' END,
        'revision_id', inherited.id, 'version', inherited.revision_no
    ) END AS source,
    COALESCE((
        SELECT jsonb_object_agg(field.value->>'semantic_key', field.value->'value')
        FROM jsonb_array_elements(revision.source_data->'fields') AS field(value)
        WHERE field.value->>'type' = 'text'
          AND jsonb_typeof(field.value->'value') = 'string'
          AND field.value->>'semantic_key' IN ({", ".join(f"'{key}'" for key in BASIC_FIELDS)})
          AND field.value->>'block_id' = (
              SELECT block.value->>'block_id'
              FROM jsonb_array_elements(revision.source_data->'blocks') AS block(value)
              WHERE block.value->>'semantic_key' = 'battery_basic'
              LIMIT 1
          )
    ), '{{}}'::jsonb) AS basic_info
    """, f"""
    FROM public.production_batches e
    JOIN public.brand_workspaces brand ON brand.id = e.brand_id
    JOIN public.app_users updater ON updater.id = e.updated_by
    JOIN public.product_models m ON m.brand_id = e.brand_id AND m.id = e.model_id
    LEFT JOIN LATERAL (
        SELECT array_agg(selected.id ORDER BY selected.color_name, selected.id) AS variant_ids,
               array_agg(selected.color_name ORDER BY selected.color_name, selected.id) AS color_names
        FROM public.production_batch_colors bc
        JOIN public.model_variants selected ON selected.brand_id = bc.brand_id AND selected.id = bc.variant_id
        WHERE bc.brand_id = e.brand_id AND bc.batch_id = e.id
    ) colors ON true
    JOIN public.content_subjects s ON s.brand_id = e.brand_id AND s.batch_id = e.id
    JOIN public.content_revisions revision
      ON revision.brand_id = s.brand_id AND revision.subject_id = s.id AND revision.id = s.draft_revision_id
    LEFT JOIN public.content_revisions inherited
      ON inherited.brand_id = s.brand_id
      AND inherited.id = COALESCE(revision.variant_source_revision_id, revision.model_source_revision_id,
                                  revision.product_template_source_revision_id,
                                  revision.template_revision_id)
    LEFT JOIN public.app_users owner ON owner.id = e.owner_id
    LEFT JOIN public.batch_routes link ON link.brand_id = e.brand_id AND link.batch_id = e.id AND link.kind = 'primary'
    {BATCH_PUBLICATION_RELATIONS}
    """, ("e.batch_code", "m.brand_model", "m.factory_model", "array_to_string(colors.color_names, ' ')"),
)


def resource_not_found() -> ApiError:
    return ApiError(404, "RESOURCE_NOT_FOUND", "当前品牌下没有该记录。")


def rejected_filter(field: str, message: str) -> ApiError:
    return ApiError(422, "VALIDATION_FAILED", message, details={
        "fields": [{"path": f"/{field}", "code": "INVALID_RELATION"}],
    })


async def read_brand_status(connection, brand_id: UUID, *, write: bool = False, exclusive: bool = False) -> str:
    lock = "FOR SHARE" if write else ""
    if exclusive:
        lock = "FOR NO KEY UPDATE"
    result = await connection.execute(f"""
        SELECT status FROM public.brand_workspaces WHERE id = %s AND deleted_at IS NULL {lock}
    """, (brand_id,))
    row = await result.fetchone()
    if row is None:
        raise brand_not_found()
    if (write or exclusive) and row[0] != "active":
        raise ApiError(409, "STATE_CONFLICT", "已归档的品牌资料只读。")
    return row[0]


async def check_parent(connection, entry: Entry, brand_id: UUID | None, item_id: UUID, *, write: bool = False):
    lock = "FOR SHARE" if write else ""
    columns = "status, model_id" if entry is VARIANT else "status"
    conditions = ["id = %s"]
    params = [item_id]
    if brand_id is not None:
        conditions.append("brand_id = %s")
        params.append(brand_id)
    if entry is MODEL:
        conditions.append("deleted_at IS NULL")
    if entry is VARIANT:
        conditions.append(VISIBLE_VARIANT_PARENT)
    result = await connection.execute(
        f"SELECT {columns} FROM public.{entry.table} e WHERE {' AND '.join(conditions)} {lock}",
        params,
    )
    row = await result.fetchone()
    if row is None:
        raise resource_not_found()
    if write and row[0] != "active":
        raise ApiError(409, "STATE_CONFLICT", "已归档的上级记录不能用于新增。")
    return row


async def check_owner(connection, owner_id: UUID | None) -> None:
    if owner_id is None:
        return
    result = await connection.execute(
        "SELECT id FROM public.app_users WHERE id = %s AND status = 'active' FOR SHARE", (owner_id,),
    )
    if await result.fetchone() is None:
        raise rejected_filter("owner_id", "负责人必须是有效员工。")


async def read_model_defaults(connection, brand_id: UUID, model_id: UUID) -> dict:
    await read_brand_status(connection, brand_id)
    await check_parent(connection, MODEL, brand_id, model_id)
    row = await entry_draft(connection, brand_id, MODEL.subject_kind, model_id)
    if row is None:
        raise resource_not_found()
    return model_defaults_view(row)


async def update_model_defaults(
    connection, brand_id: UUID, model_id: UUID, values: dict[str, str],
    expected: int, session: StaffSession, request_id: str,
) -> dict:
    await lock_permissions(connection, session, "model.content.edit")
    await read_brand_status(connection, brand_id, write=True)
    await check_parent(connection, MODEL, brand_id, model_id, write=True)
    row = await entry_draft(connection, brand_id, MODEL.subject_kind, model_id, locked=True)
    if row is None:
        raise resource_not_found()
    match_version(expected, row["draft_version"])
    before = model_defaults_view(row)
    if not await save_entry_basics(connection, brand_id, session.user_id, row, values, adopt=True):
        return before
    after = await read_model_defaults(connection, brand_id, model_id)
    await write_brand_audit(
        connection, request_id, session, brand_id, action="model_default_basics_update",
        object_kind=MODEL.subject_kind, object_id=row["subject_id"], changes={"before": before, "after": after},
    )
    return after


async def read_batch_defaults(connection, brand_id: UUID, model_id: UUID, variant_id: UUID | None = None) -> dict:
    await check_parent(connection, MODEL, brand_id, model_id)
    if variant_id is not None:
        _, owner_model_id = await check_parent(connection, VARIANT, brand_id, variant_id)
        if owner_model_id != model_id:
            raise resource_not_found()
    source = await adopted_source(connection, brand_id, model_id, variant_id)
    return {
        "basic_info": basic_info_view(source["source_data"]) if source else {},
        "source": source_view(source),
    }


def scoped(entry: Entry, brand_id: UUID | None, parent_id: UUID | None = None) -> tuple[list[str], list]:
    conditions = ["brand.deleted_at IS NULL"]
    params = []
    if brand_id is not None:
        conditions.append("e.brand_id = %s")
        params.append(brand_id)
    if entry is MODEL:
        conditions.append("e.deleted_at IS NULL")
    if entry is VARIANT:
        conditions.extend(("e.model_id = %s", VISIBLE_VARIANT_PARENT))
        params.append(parent_id)
    if entry is BATCH:
        conditions.append("e.status <> 'deleted_test'")
    return conditions, params


async def fetch_entry(
    connection, entry: Entry, brand_id: UUID, entry_id: UUID,
    parent_id: UUID | None = None, *, locked: bool = False,
) -> dict:
    conditions, params = scoped(entry, brand_id, parent_id)
    conditions.append("e.id = %s")
    params.append(entry_id)
    lock = "FOR UPDATE OF e" if locked else ""
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(
            f"SELECT {entry.select} {entry.relations} WHERE {' AND '.join(conditions)} {lock}",
            params,
        )
        row = await cursor.fetchone()
    if row is None:
        raise resource_not_found()
    return row


async def page_result(connection, selection: str, order: str, params: list, query: PageQuery) -> dict:
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(f"""
            WITH matched AS NOT MATERIALIZED ({selection}),
            selected AS (
                SELECT * FROM matched ORDER BY {order} LIMIT %s OFFSET %s
            )
            SELECT (SELECT count(*) FROM matched) AS total,
                   COALESCE(jsonb_agg(to_jsonb(selected) ORDER BY {order}), '[]'::jsonb) AS items
            FROM selected
        """, [*params, query.page_size, (query.page - 1) * query.page_size])
        data = await cursor.fetchone()
    return {**data, "page": query.page, "page_size": query.page_size}


def add_search(
    conditions: list[str], params: list, columns: tuple[str, ...], keyword: str,
    *, model_colors: bool = False,
) -> None:
    if keyword:
        expressions = [f"strpos(lower({field}), lower(%s)) > 0" for field in columns]
        if model_colors:
            expressions.append("""
                EXISTS (SELECT 1 FROM public.model_variants search_variant
                        WHERE search_variant.brand_id = e.brand_id AND search_variant.model_id = e.id
                          AND strpos(lower(search_variant.color_name), lower(%s)) > 0)
            """)
        conditions.append(f"({' OR '.join(expressions)})")
        params.extend([keyword] * len(expressions))


async def list_entries(
    connection, entry: Entry, brand_id: UUID, query: NamedQuery,
    parent_id: UUID | None = None,
) -> dict:
    await read_brand_status(connection, brand_id)
    conditions, params = scoped(entry, brand_id, parent_id)
    if entry is VARIANT:
        await check_parent(connection, MODEL, brand_id, parent_id)
    return await entry_page(connection, entry, query, conditions, params)


async def list_batches(connection, query: BatchQuery, brand_id: UUID | None = None) -> dict:
    if brand_id is not None:
        await read_brand_status(connection, brand_id)
    conditions, params = scoped(BATCH, brand_id)
    await add_batch_filters(connection, brand_id, query, conditions, params)
    return await entry_page(connection, BATCH, query, conditions, params)


async def list_models(connection, query: NamedQuery) -> dict:
    conditions, params = scoped(MODEL, None)
    return await entry_page(connection, MODEL, query, conditions, params)


async def entry_page(
    connection, entry: Entry, query: NamedQuery | BatchQuery, conditions: list[str], params: list,
) -> dict:
    if query.status is not None:
        conditions.append("e.status = %s")
        params.append(query.status)
    add_search(conditions, params, entry.search_columns, query.q, model_colors=entry is MODEL)
    sort_field = query.sort.removeprefix("-")
    column = entry.name_column if sort_field == "name" else sort_field
    direction = "DESC" if query.sort.startswith("-") else "ASC"
    where = f" WHERE {' AND '.join(conditions)}" if conditions else ""
    return await page_result(
        connection, f"SELECT {entry.select} {entry.relations}{where}",
        f"{column} {direction}, id", params, query,
    )


async def add_batch_filters(
    connection, brand_id: UUID | None, query: BatchQuery, conditions: list[str], params: list,
) -> None:
    if query.model_id is not None:
        await check_parent(connection, MODEL, brand_id, query.model_id)
    if query.variant_id is not None:
        _, actual_model_id = await check_parent(connection, VARIANT, brand_id, query.variant_id)
        if query.model_id is not None and query.model_id != actual_model_id:
            raise rejected_filter("variant_id", "颜色不属于所选型号。")

    filters = (
        ("e.model_id = %s", query.model_id),
        ("""EXISTS (SELECT 1 FROM public.production_batch_colors bc
                    WHERE bc.brand_id = e.brand_id AND bc.batch_id = e.id AND bc.variant_id = %s)""", query.variant_id),
        ("e.owner_id = %s", query.owner_id),
        ("e.usage_class = %s", query.usage_class),
        ("e.manufacture_month >= %s", parse_manufacture_month(query.month_from) if query.month_from else None),
        ("e.manufacture_month <= %s", parse_manufacture_month(query.month_to) if query.month_to else None),
    )
    for condition, value in filters:
        if value is not None:
            conditions.append(condition)
            params.append(value)
    if query.unassigned:
        conditions.append("e.owner_id IS NULL")
    if query.published_state is not None:
        conditions.append(f"({BATCH_PUBLICATION_STATE}) = %s")
        params.append(query.published_state)
    if query.publication_job_state is not None:
        conditions.append(f"({BATCH_PUBLICATION_JOB_STATE}) = %s")
        params.append(query.publication_job_state)
    if query.draft_state is not None:
        conditions.append(f"({BATCH_DRAFT_STATE}) = %s")
        params.append(query.draft_state)


async def dashboard_summary(connection) -> dict:
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(f"""
            WITH batch_states AS (
                SELECT e.brand_id, ({BATCH_PUBLICATION_STATE}) AS published_state,
                       ({BATCH_PUBLICATION_JOB_STATE}) AS job_state
                FROM public.production_batches e
                {BATCH_PUBLICATION_RELATIONS}
                WHERE e.status <> 'deleted_test'
            ), counts AS (
                SELECT brand_id, count(*) FILTER (WHERE published_state = 'effective') AS effective,
                       count(*) FILTER (WHERE job_state = 'publishing') AS publishing,
                       count(*) FILTER (WHERE job_state = 'failed') AS failed
                FROM batch_states GROUP BY brand_id
            )
            SELECT b.id, b.code, b.internal_name,
                   COALESCE(c.effective, 0) AS effective, COALESCE(c.publishing, 0) AS publishing,
                   COALESCE(c.failed, 0) AS failed
            FROM public.brand_workspaces b LEFT JOIN counts c ON c.brand_id = b.id
            WHERE b.deleted_at IS NULL
            ORDER BY b.code, b.id
        """)
        return {"brands": await cursor.fetchall()}


async def list_owners(connection, query: PageQuery) -> dict:
    conditions = ["status = 'active'"]
    params = []
    add_search(conditions, params, ("display_name",), query.q)
    return await page_result(
        connection, f"SELECT id, display_name FROM public.app_users WHERE {' AND '.join(conditions)}",
        "display_name, id", params, query,
    )


def creation_conflict(entry: Entry) -> ApiError:
    if entry is BATCH:
        return ApiError(409, "BATCH_DUPLICATE", "该型号已登记相同的实际批号。")
    if entry is MODEL:
        return ApiError(409, "MODEL_KEY_CONFLICT", "这个品牌已使用该型号标识。")
    return ApiError(409, "COLOR_KEY_CONFLICT", "这个型号已使用该颜色标识。")


async def insert_catalog_row(connection, entry: Entry, values: dict) -> UUID:
    has_slug = entry is VARIANT or entry is BATCH
    color_key = values.get("color_key")
    if has_slug:
        values = {**values, "route_slug": None}
    statement = sql.SQL("INSERT INTO public.{} ({}) VALUES ({}) ON CONFLICT DO NOTHING RETURNING id").format(
        sql.Identifier(entry.table), sql.SQL(", ").join(map(sql.Identifier, values)),
        sql.SQL(", ").join(sql.Placeholder() for _ in values),
    )
    for _ in range(5 if has_slug else 1):
        if has_slug:
            slug = new_route_slug()
            values["route_slug"] = slug
            if entry is VARIANT:
                values["color_key"] = color_key or slug
        try:
            result = await connection.execute(statement, list(values.values()))
        except UniqueViolation as error:
            if error.diag.constraint_name == "production_batches_model_identity_idx":
                raise creation_conflict(BATCH) from None
            raise
        if row := await result.fetchone():
            return row[0]
    raise creation_conflict(entry)


async def insert_entry(
    connection, entry: Entry, brand_id: UUID, parent_id: UUID | None,
    body: ModelCreate | VariantCreate | BatchCreate, actor: UUID, *, template_snapshot: dict | None = None,
    import_batch: tuple[str, str] | None = None,
) -> UUID:
    values = {"brand_id": brand_id, "updated_by": actor}
    model_id = None
    variant_id = None
    basic_info = None
    source = None
    if entry is MODEL:
        values.update(factory_model=body.factory_model, brand_model=body.brand_model,
                      model_key=body.model_key or f"m-{uuid4().hex}")
        if import_batch is not None:
            code, month = import_batch
            values.update(import_batch_code=code or None, import_manufacture_month=parse_manufacture_month(month) if month else None)
        if body.product_template_id is not None:
            source = template_snapshot or await read_product_template_source(
                connection, brand_id, template_id=body.product_template_id,
            )
            if source is None:
                raise resource_not_found()
            values["product_template_id"] = body.product_template_id
    elif entry is VARIANT:
        model_id = parent_id
        await check_parent(connection, MODEL, brand_id, parent_id, write=True)
        values.update(model_id=parent_id, color_name=body.color_name, color_key=body.color_key)
    else:
        source = template_snapshot
        model_id = body.model_id
        variant_id = body.variant_id
        if variant_id is not None:
            _, variant_model_id = await check_parent(connection, VARIANT, brand_id, variant_id, write=True)
            if model_id is not None and model_id != variant_model_id:
                raise rejected_filter("variant_id", "颜色不属于所选型号。")
            model_id = variant_model_id
        await check_parent(connection, MODEL, brand_id, model_id, write=True)
        await check_owner(connection, body.owner_id)
        values.update(
            model_id=model_id, variant_id=variant_id,
            manufacture_month=parse_manufacture_month(body.manufacture_month) if body.manufacture_month else None,
            batch_code=body.batch_code, normalized_batch_code=body.batch_code, usage_class=body.usage_class,
            owner_id=body.owner_id, created_by=actor,
        )
        if body.basic_info is not None:
            basic_info = body.basic_info.overrides_for_draft()
    if source is None:
        source = await adopted_source(connection, brand_id, model_id, variant_id)
    if isinstance(body, BatchCreate) and "expected_source_revision_id" in body.model_fields_set:
        actual = source["id"] if source else None
        if body.expected_source_revision_id != actual:
            raise ApiError(409, "DEFAULT_SOURCE_CHANGED", "默认资料已更新，请重新读取后再建档。", details={
                "source": source_view(source),
            })
    entry_id = await insert_catalog_row(connection, entry, values)
    await create_entry_subject(
        connection, brand_id, entry.subject_kind, entry_id, actor, source, basic_info, model_id=model_id,
    )
    return entry_id


async def resolve_batch_colors(
    connection, brand_id: UUID, model_id: UUID, selected: list[UUID], new_names: list[str],
    session: StaffSession, request_id: str,
) -> list[UUID]:
    colors = dict.fromkeys(selected)
    for variant_id in colors:
        _, variant_model_id = await check_parent(connection, VARIANT, brand_id, variant_id, write=True)
        if variant_model_id != model_id:
            raise rejected_filter("variant_ids", "颜色不属于当前型号。")
    if new_names:
        await connection.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (
            f"batch-codes:{brand_id}:{model_id}",
        ))
    for name in dict.fromkeys(new_names):
        result = await connection.execute("""
            SELECT id FROM public.model_variants
            WHERE brand_id = %s AND model_id = %s AND color_name = %s AND status = 'active'
            ORDER BY created_at, id LIMIT 1 FOR SHARE
        """, (brand_id, model_id, name))
        existing = await result.fetchone()
        if existing is not None:
            colors[existing[0]] = None
            continue
        color = VariantCreate(color_name=name)
        variant_id = await insert_entry(connection, VARIANT, brand_id, model_id, color, session.user_id)
        colors[variant_id] = None
        await write_brand_audit(
            connection, request_id, session, brand_id, action="variant_create",
            object_kind=VARIANT.table, object_id=variant_id, changes={"after": color.model_dump()},
        )
    if len(colors) > 100:
        raise rejected_filter("variant_ids", "每条批次最多关联 100 种颜色。")
    return list(colors)


async def replace_batch_colors(
    connection, brand_id: UUID, model_id: UUID, batch_id: UUID, variant_ids: list[UUID],
) -> None:
    await connection.execute("""
        DELETE FROM public.production_batch_colors
        WHERE brand_id = %s AND batch_id = %s AND NOT (variant_id = ANY(%s::uuid[]))
    """, (brand_id, batch_id, variant_ids))
    await connection.execute("""
        INSERT INTO public.production_batch_colors (brand_id, model_id, batch_id, variant_id)
        SELECT %s, %s, %s, variant_id FROM unnest(%s::uuid[]) AS colors(variant_id)
        ON CONFLICT DO NOTHING
    """, (brand_id, model_id, batch_id, variant_ids))


def catalog_request_hash(entry: Entry, parent_id: UUID | None, body_json: str) -> bytes:
    return sha256(f"{entry.name}:{parent_id}:{body_json}".encode("utf-8")).digest()


async def lock_catalog_create_request(connection, actor_id: UUID, brand_id: UUID, request_key: str) -> tuple | None:
    await connection.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (
        f"catalog-create:{actor_id}:{brand_id}:{request_key}",
    ))
    result = await connection.execute("""
        SELECT request_hash, response_data FROM public.catalog_create_requests
        WHERE actor_id = %s AND brand_id = %s AND request_key = %s
    """, (actor_id, brand_id, request_key))
    return await result.fetchone()


async def store_catalog_create_request(
    connection, actor_id: UUID, brand_id: UUID, request_key: str, request_hash: bytes, response_data: dict,
) -> None:
    await connection.execute("""
        INSERT INTO public.catalog_create_requests (actor_id, brand_id, request_key, request_hash, response_data)
        VALUES (%s, %s, %s, %s, %s)
    """, (actor_id, brand_id, request_key, request_hash, Jsonb(jsonable_encoder(response_data))))


async def create_catalog_entry(
    connection, entry: Entry, brand_id: UUID,
    body: ModelCreate | VariantCreate | BatchCreate, session: StaffSession, request_id: str,
    request_key: str, parent_id: UUID | None = None,
) -> dict:
    permissions = [f"{entry.name}.create"]
    if isinstance(body, ModelCreate):
        if body.color_names:
            permissions.append("variant.create")
        if body.product_template_id is not None:
            permissions.append("template.bind")
    if isinstance(body, BatchCreate):
        if body.basic_info is not None:
            permissions.append("batch.content.edit")
        if body.new_color_names:
            permissions.append("variant.create")
    await lock_permissions(connection, session, *permissions)
    legacy_batch = isinstance(body, BatchCreate) and "expected_source_revision_id" not in body.model_fields_set
    excluded = {}
    if legacy_batch:
        excluded["expected_source_revision_id"] = True
    if isinstance(body, BatchCreate) and body.basic_info is not None:
        excluded["basic_info"] = set(type(body.basic_info).model_fields) - body.basic_info.model_fields_set
    request_hash = catalog_request_hash(entry, parent_id, body.model_dump_json(exclude=excluded))
    existing = await lock_catalog_create_request(connection, session.user_id, brand_id, request_key)
    if existing is not None:
        stored_hash, stored_response = existing
        if stored_hash == request_hash:
            return stored_response
        if legacy_batch and "source" not in stored_response:
            legacy_payload = body.model_dump_json(exclude={"expected_source_revision_id"})
            if stored_hash == catalog_request_hash(entry, parent_id, legacy_payload):
                return stored_response
        raise ApiError(409, "IDEMPOTENCY_CONFLICT", "此幂等键已用于另一笔建档请求。")

    await read_brand_status(connection, brand_id, write=True)
    entry_id = await insert_entry(connection, entry, brand_id, parent_id, body, session.user_id)
    if isinstance(body, ModelCreate):
        for color_name in body.color_names:
            color = VariantCreate(color_name=color_name)
            variant_id = await insert_entry(connection, VARIANT, brand_id, entry_id, color, session.user_id)
            await write_brand_audit(
                connection, request_id, session, brand_id, action="variant_create",
                object_kind=VARIANT.table, object_id=variant_id, changes={"after": color.model_dump()},
            )
    if isinstance(body, BatchCreate) and (body.variant_ids or body.new_color_names):
        current = await fetch_entry(connection, BATCH, brand_id, entry_id)
        variant_ids = await resolve_batch_colors(
            connection, brand_id, current["model_id"], [*current["variant_ids"], *body.variant_ids],
            body.new_color_names, session, request_id,
        )
        await replace_batch_colors(connection, brand_id, current["model_id"], entry_id, variant_ids)
    created = await fetch_entry(connection, entry, brand_id, entry_id, parent_id)
    await store_catalog_create_request(connection, session.user_id, brand_id, request_key, request_hash, created)
    await write_brand_audit(
        connection, request_id, session, brand_id, action=f"{entry.name}_create",
        object_kind=entry.table, object_id=entry_id, changes={"after": body.model_dump()},
    )
    return created


async def create_model_batches(
    connection, brand_id: UUID, model_id: UUID, body: ModelBatchCreate, session: StaffSession,
    request_id: str, request_key: str,
) -> dict:
    permissions = ["batch.create"]
    if any(row.new_color_names for row in body.batches):
        permissions.append("variant.create")
    await lock_permissions(connection, session, *permissions)
    request_hash = sha256(f"model-batches:{model_id}:{body.model_dump_json()}".encode("utf-8")).digest()
    existing = await lock_catalog_create_request(connection, session.user_id, brand_id, request_key)
    if existing is not None:
        stored_hash, stored_response = existing
        if stored_hash != request_hash:
            raise ApiError(409, "IDEMPOTENCY_CONFLICT", "此幂等键已用于另一笔建档请求。")
        return stored_response

    await read_brand_status(connection, brand_id, write=True)
    await check_parent(connection, MODEL, brand_id, model_id, write=True)
    items = []
    for index, row in enumerate(body.batches, start=1):
        try:
            batch = BatchCreate(model_id=model_id, **row.model_dump())
            batch_id = await insert_entry(connection, BATCH, brand_id, model_id, batch, session.user_id)
            if row.variant_ids or row.new_color_names:
                variant_ids = await resolve_batch_colors(
                    connection, brand_id, model_id, row.variant_ids, row.new_color_names, session, request_id,
                )
                await replace_batch_colors(connection, brand_id, model_id, batch_id, variant_ids)
            await write_brand_audit(
                connection, request_id, session, brand_id, action="batch_create",
                object_kind=BATCH.table, object_id=batch_id, changes={"after": batch.model_dump()},
            )
            items.append(await fetch_entry(connection, BATCH, brand_id, batch_id))
        except ApiError as exc:
            raise ApiError(
                exc.status_code, exc.code, f"第 {index} 条批次：{exc.message}",
                details={**(exc.details or {}), "row": index}, headers=exc.headers,
            ) from exc
    response = {"items": items}
    await store_catalog_create_request(connection, session.user_id, brand_id, request_key, request_hash, response)
    return response


async def update_catalog_entry(
    connection, entry: Entry, brand_id: UUID, entry_id: UUID,
    body: ModelPatch | VariantPatch | BatchPatch, expected: int, session: StaffSession, request_id: str,
    parent_id: UUID | None = None, *, audit_context: dict | None = None,
) -> dict:
    permissions = [f"{entry.name}.edit"]
    if entry is BATCH:
        await ensure_batch_review_editable(connection, brand_id, entry_id)
    if isinstance(body, BatchPatch):
        if body.basic_info is not None:
            permissions.append("batch.content.edit")
        if body.new_color_names:
            permissions.append("variant.create")
    await lock_permissions(connection, session, *permissions)
    await read_brand_status(connection, brand_id, write=True)
    current = await fetch_entry(connection, entry, brand_id, entry_id, parent_id, locked=True)
    match_version(expected, current["version"])
    if body.status == "archived" and not is_admin(session.role):
        raise ApiError(403, "ACCESS_DENIED", "只有管理员可以申请归档。")
    if current["status"] != "active" or (body.status is not None and body.status != current["status"]):
        raise ApiError(409, "STATE_CONFLICT", "当前状态不能修改，此阶段仅支持在用记录的资料维护。")

    updates = body.model_dump(exclude_unset=True, exclude={"status", "basic_info", "variant_ids", "new_color_names"})
    changes = {field: value for field, value in updates.items() if value != current[field]}
    audit_changes = dict(changes)
    if entry is BATCH:
        if "usage_class" in changes and not is_admin(session.role):
            issued = await connection.execute("""
                SELECT 1 FROM public.batch_routes
                WHERE brand_id = %s AND batch_id = %s
                  AND (ever_served OR issued_at IS NOT NULL OR preprinted_at IS NOT NULL)
            """, (brand_id, entry_id))
            if await issued.fetchone() is not None:
                raise ApiError(403, "ACCESS_DENIED", "已出码或公开的批次仅管理员可更改用途。")
        if "owner_id" in changes:
            await check_owner(connection, changes["owner_id"])
        if changes.get("manufacture_month"):
            changes["manufacture_month"] = parse_manufacture_month(changes["manufacture_month"])
        if "batch_code" in changes:
            changes["normalized_batch_code"] = changes["batch_code"]
        if "variant_ids" in body.model_fields_set or body.new_color_names:
            selected = body.variant_ids if "variant_ids" in body.model_fields_set else current["variant_ids"]
            variant_ids = await resolve_batch_colors(
                connection, brand_id, current["model_id"], selected, body.new_color_names, session, request_id,
            )
            if set(variant_ids) != set(current["variant_ids"]):
                await replace_batch_colors(connection, brand_id, current["model_id"], entry_id, variant_ids)
                audit_changes["variant_ids"] = variant_ids
        if body.basic_info is not None:
            values = body.basic_info.values_for_draft()
            if await save_basic_info(connection, brand_id, entry_id, session.user_id, values):
                audit_changes["basic_info"] = values
    if not audit_changes:
        return current
    changes["updated_by"] = session.user_id

    assignments = sql.SQL(", ").join(
        sql.SQL("{} = %s").format(sql.Identifier(column)) for column in changes
    )
    statement = sql.SQL("""
        UPDATE public.{}
        SET {}, lock_version = lock_version + 1, updated_at = CURRENT_TIMESTAMP
        WHERE brand_id = %s AND id = %s
    """).format(sql.Identifier(entry.table), assignments)
    try:
        await connection.execute(statement, [*changes.values(), brand_id, entry_id])
    except UniqueViolation as error:
        if error.diag.constraint_name in {"production_batches_identity_idx", "production_batches_model_identity_idx"}:
            raise creation_conflict(BATCH) from None
        raise
    await write_brand_audit(
        connection, request_id, session, brand_id, action=f"{entry.name}_update", object_kind=entry.table,
        object_id=entry_id, changes={
            **(audit_context or {}),
            "before": {name: current[name] for name in audit_changes},
            "after": audit_changes,
        },
    )
    return await fetch_entry(connection, entry, brand_id, entry_id, parent_id)
