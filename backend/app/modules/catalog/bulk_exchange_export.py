from fastapi.encoders import jsonable_encoder
from psycopg.rows import dict_row

from app.errors import ApiError
from app.modules.auth.permissions import check_pages
from app.modules.catalog.batch_attachments import attachment_fields
from app.modules.catalog.bulk_exchange_translations import export_qr_translations, qr_translation_records
from app.modules.catalog.identity import parse_manufacture_month
from app.modules.catalog.product_content import form_from_document
from app.modules.catalog.scan_title_inheritance import inherited_batch_layout, model_scan_layout, saved_scan_layout


BATCH_STATE = """
    CASE WHEN publication.verified_at IS NOT NULL THEN 'published' ELSE 'draft' END
"""
BATCH_EXPORT = f"""
    SELECT e.id, e.brand_id, w.code AS brand, m.model_key, m.brand_model, e.model_id, e.batch_code,
           to_char(e.manufacture_month, 'YYYY-MM') AS manufacture_month, e.usage_class, e.owner_id,
           e.status, e.lock_version AS version, v.color_key, draft.source_data, draft.source_locale,
           draft.id AS revision_id, ({BATCH_STATE}) AS publication_status,
           'https://' || link.host || link.exact_path AS url,
           ARRAY(SELECT color.color_key FROM public.production_batch_colors c
                 JOIN public.model_variants color ON color.id = c.variant_id WHERE c.batch_id = e.id
                 ORDER BY color.color_key) AS color_keys
    FROM public.production_batches e
    JOIN public.product_models m ON m.id = e.model_id AND m.brand_id = e.brand_id AND m.deleted_at IS NULL
    JOIN public.brand_workspaces w ON w.id = e.brand_id AND w.deleted_at IS NULL
    LEFT JOIN public.model_variants v ON v.id = e.variant_id
    JOIN public.content_subjects s ON s.brand_id = e.brand_id AND s.batch_id = e.id
    JOIN public.content_revisions draft ON draft.id = s.draft_revision_id
    LEFT JOIN public.batch_publication_heads publication ON publication.brand_id = e.brand_id AND publication.batch_id = e.id
    LEFT JOIN public.batch_routes link ON link.brand_id = e.brand_id AND link.batch_id = e.id AND link.kind = 'primary'
"""
MODEL_EXPORT = """
    SELECT e.id, e.brand_id, w.code AS brand, e.model_key, e.brand_model, e.factory_model, e.status,
           e.lock_version AS version, draft.source_data, draft.source_locale, draft.id AS revision_id
    FROM public.product_models e
    JOIN public.brand_workspaces w ON w.id = e.brand_id AND w.deleted_at IS NULL
    JOIN public.content_subjects s ON s.brand_id = e.brand_id AND s.model_id = e.id
    JOIN public.content_revisions draft ON draft.id = s.draft_revision_id
"""
VARIANT_EXPORT = """
    SELECT e.id, e.brand_id, w.code AS brand, m.model_key, e.color_key, e.color_name,
           e.status, e.lock_version AS version, draft.source_data, draft.source_locale, draft.id AS revision_id
    FROM public.model_variants e
    JOIN public.product_models m ON m.id = e.model_id AND m.brand_id = e.brand_id AND m.deleted_at IS NULL
    JOIN public.brand_workspaces w ON w.id = e.brand_id AND w.deleted_at IS NULL
    JOIN public.content_subjects s ON s.brand_id = e.brand_id AND s.variant_id = e.id
    JOIN public.content_revisions draft ON draft.id = s.draft_revision_id
"""
QR_EXPORT = """
    SELECT e.id, e.brand_id, e.model_id, w.code AS brand, m.model_key, m.brand_model, e.url, p.version, p.source_data,
           p.source_locale, p.layout, t.layout AS template_layout,
           CASE WHEN e.published_at IS NULL THEN 'draft' ELSE 'published' END AS status
    FROM public.model_qr_codes e
    JOIN public.model_qr_pages p ON p.qr_id = e.id
    JOIN public.product_models m ON m.id = e.model_id AND m.brand_id = e.brand_id AND m.deleted_at IS NULL
    JOIN public.brand_workspaces w ON w.id = e.brand_id AND w.deleted_at IS NULL
    LEFT JOIN public.brand_scan_template_revisions t ON t.id = e.template_revision_id
"""
FIELDS = {
    "models": ("brand", "model_key", "brand_model", "factory_model", "id", "version", "status"),
    "variants": ("brand", "model_key", "color_key", "color_name", "id", "version", "status"),
    "batches": ("brand", "model_key", "color_key", "color_keys", "batch_code", "manufacture_month", "usage_class",
                "owner_id", "id", "version", "status"),
    "qr_pages": ("brand", "model_key", "id", "version", "url", "status"),
    "links": ("brand", "model_key", "brand_model", "color_key", "batch_code", "id", "url", "status"),
}
EXPORT_LIMIT = 5000


async def query_rows(connection, statement: str, conditions: list[str], values=()) -> list[dict]:
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(f"{statement} WHERE {' AND '.join(conditions)} ORDER BY e.id LIMIT %s", [*values, EXPORT_LIMIT + 1])
        rows = await cursor.fetchall()
    if len(rows) > EXPORT_LIMIT:
        raise ApiError(422, "EXPORT_LIMIT", f"单个资料表最多导出 {EXPORT_LIMIT} 条，请缩小筛选范围。")
    return rows


async def revision_attachments(connection, revision_ids: list) -> dict:
    if not revision_ids:
        return {}
    result = await connection.execute("""
        SELECT revision_id, array_agg(jsonb_build_object(
            'slot_key', slot_key, 'role', role, 'file_version_id', file_version_id, 'grant_id', grant_id,
            'display_name', display_name, 'description', description, 'visible', visible, 'external_url', external_url
        ) ORDER BY sort_order, slot_key)
        FROM public.revision_file_refs WHERE revision_id = ANY(%s::uuid[]) GROUP BY revision_id
    """, (revision_ids,))
    return dict(await result.fetchall())


def row_content(table: str, row: dict, ref_map: dict) -> dict:
    document = row["source_data"]
    values = form_from_document(document, row["source_locale"])
    if "translations" in document:
        values["translations"] = document["translations"]
    if table == "qr_pages":
        defaults = document.get("scan_title_defaults")
        if defaults is None:
            defaults = {key: value for key, value in (row["template_layout"] or {}).items()
                        if key in {"h1", "title"} and value}
        overrides = document.get("scan_title_overrides")
        if overrides is None:
            overrides = {key: value for key, value in row["layout"].items()
                         if key in {"h1", "title"} and value != defaults.get(key)}
        return {
            **values, "layout": row["layout"], "title_overrides": overrides, "inherited_layout": defaults,
            "attachments": [attachment_fields(item) for item in document.get("attachments", [])],
        }
    if table == "models":
        values["layout"] = model_scan_layout(row["source_data"])
    elif table == "batches":
        values["layout"] = saved_scan_layout(row["source_data"])
        if "inherited_scan_layout" in document:
            values["inherited_layout"] = inherited_batch_layout(document)
    return {**values, "attachments": ref_map.get(row["revision_id"], [])}


async def export_exchange(connection, session, *, dataset: str, selection: dict, progress=None) -> dict[str, list[dict]]:
    if dataset in {"products", "full"}:
        check_pages(session, "page.models")
    if dataset in {"batches", "full"}:
        check_pages(session, "page.batches")
    if dataset == "links":
        check_pages(session, "page.links")

    status = selection.get("status")
    model_filter = selection.get("model_id")
    brand_filter = selection.get("brand_id")
    month_from = selection.get("month_from") or selection.get("manufacture_month")
    month_to = selection.get("month_to") or selection.get("manufacture_month")
    common = ["true"]
    common_values = []
    if brand_filter:
        common.append("e.brand_id = %s")
        common_values.append(brand_filter)
    months = bool(month_from or month_to)
    catalog_status = status in {"active", "archived"}
    published_status = status in {"published", "draft"}
    batch_filter = [*common, "e.status <> 'deleted_test'"]
    batch_values = list(common_values)
    for predicate, value in (
        ("e.model_id = %s", model_filter), ("e.status = %s", status if catalog_status else None),
        (f"({BATCH_STATE}) = %s", status if published_status else None),
        ("e.manufacture_month >= %s", parse_manufacture_month(month_from) if month_from else None),
        ("e.manufacture_month <= %s", parse_manufacture_month(month_to) if month_to else None),
    ):
        if value is not None:
            batch_filter.append(predicate)
            batch_values.append(value)
    need_batches = dataset in {"batches", "full", "links"} or months or published_status
    batches = await query_rows(connection, BATCH_EXPORT, batch_filter, batch_values) if need_batches else []
    filtered_model_ids = sorted({row["model_id"] for row in batches})
    model_conditions = [*common, "e.deleted_at IS NULL"]
    model_values = list(common_values)
    for predicate, value in (
        ("e.id = %s", model_filter), ("e.status = %s", status if catalog_status else None),
        ("e.id = ANY(%s::uuid[])", filtered_model_ids if months else None),
    ):
        if value is not None:
            model_conditions.append(predicate)
            model_values.append(value)
    qrs = []
    if dataset in {"full", "links"} or (dataset == "products" and published_status):
        qr_conditions, qr_values = [*common, "e.deleted_at IS NULL"], list(common_values)
        for predicate, value in (
            ("e.model_id = %s", model_filter), ("m.status = %s", status if catalog_status else None),
            ("e.published_at IS NOT NULL" if status == "published" else "e.published_at IS NULL", None),
            ("e.model_id = ANY(%s::uuid[])", filtered_model_ids if months else None),
        ):
            if predicate.startswith("e.published_at"):
                if published_status:
                    qr_conditions.append(predicate)
            elif value is not None:
                qr_conditions.append(predicate)
                qr_values.append(value)
        qrs = await query_rows(connection, QR_EXPORT + " ", qr_conditions, qr_values)
    if dataset == "links":
        rows = [row for row in [*batches, *qrs] if row["url"]]
        if len(rows) > EXPORT_LIMIT:
            raise ApiError(422, "EXPORT_LIMIT", f"链接表最多导出 {EXPORT_LIMIT} 条，请缩小筛选范围。")
        rows.sort(key=lambda row: (row["brand"], row["model_key"], str(row["id"])))
        return jsonable_encoder({"links": [
            {**{field: row.get(field) for field in FIELDS["links"]}, "status": row.get("publication_status", row["status"])}
            for row in rows
        ]})

    models, variants = [], []
    if dataset in {"products", "full"}:
        if published_status:
            model_conditions.append("e.id = ANY(%s::uuid[])")
            model_values.append(sorted({row["model_id"] for row in qrs} | set(filtered_model_ids)))
        models = await query_rows(connection, MODEL_EXPORT, model_conditions, model_values)
    if dataset == "full":
        model_ids = sorted({row["id"] for row in models} | set(filtered_model_ids))
        missing = set(model_ids) - {row["id"] for row in models}
        if missing:
            models.extend(await query_rows(connection, MODEL_EXPORT, ["e.id = ANY(%s::uuid[])"], [sorted(missing)]))
        variants = await query_rows(connection, VARIANT_EXPORT, ["e.model_id = ANY(%s::uuid[])"], [model_ids])
    tables = {"models": models} if dataset == "products" else {"batches": batches}
    if dataset == "full":
        tables.update(models=models, variants=variants, qr_pages=qrs)
    references = await revision_attachments(connection, [
        row["revision_id"] for table, rows in tables.items() if table != "qr_pages" for row in rows
    ])
    translations = await qr_translation_records(connection, [row["id"] for row in tables.get("qr_pages", [])],
                                                include_text=True)
    output = {}
    for table, rows in tables.items():
        selected = []
        for row in rows:
            values = {key: row[key] for key in FIELDS[table]}
            content = row_content(table, row, references)
            if table == "qr_pages":
                content["scan_translations"] = export_qr_translations(row["id"], translations.get(row["id"], []))
            selected.append({**values, "content": content})
        output[table] = selected
    return jsonable_encoder(output)
