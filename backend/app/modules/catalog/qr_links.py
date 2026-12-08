from uuid import UUID

from psycopg.rows import dict_row

from app.modules.catalog.batch_links import PLANNED_DOMAIN_ORDER
from app.modules.catalog.identity import production_host
from app.modules.catalog.qr_images import encode_qr_preview


MAX_QR_BATCHES = 1000
MODEL_QR_EXPORT_JOB = "model_qr.export"
QR_JOB = "catalog.qr_export"
RETENTION_DAYS = 7

LINKS = f"""
    SELECT b.id AS batch_id, b.brand_id, w.internal_name AS brand_name,
           m.id AS model_id, m.brand_model AS product_label, v.id AS variant_id,
           v.color_name AS color_label, b.batch_code, b.manufacture_month, b.usage_class,
           r.id AS route_id, r.host, r.exact_path, r.issued_query, r.issued_at, r.preprinted_at,
           CASE WHEN r.id IS NOT NULL AND d.state <> 'retired' THEN r.host
                WHEN r.id IS NULL THEN planned.host END AS preprint_host,
           r.qr_verified_at, r.qr_confirmation_id, h.confirmation_id AS publication_id,
           h.generation, h.manifest_sha256, h.verified_at AS publication_verified_at,
           c.review_data->'identity' AS published_identity,
           COALESCE(r.state, 'unassigned') AS state,
           CASE
             WHEN b.usage_class <> 'production' THEN 'test_batch'
             WHEN w.status <> 'active' OR b.status <> 'active' OR m.status <> 'active' THEN 'inactive'
             WHEN r.id IS NULL AND b.legacy_model_duplicate THEN 'model_batch_duplicate'
             WHEN r.id IS NULL THEN 'route_required'
             WHEN r.state = 'tombstone' THEN 'route_withdrawn'
             WHEN d.state IS DISTINCT FROM 'verified'
               OR d.tls_expires_at IS NULL OR d.tls_expires_at <= clock_timestamp() THEN 'domain_unverified'
             WHEN NOT r.ever_served OR h.verified_at IS NULL OR c.route_id IS DISTINCT FROM r.id
               OR c.review_data->>'public_url' IS DISTINCT FROM 'https://' || r.host || r.exact_path
               OR c.review_data->'identity'->>'model_id' IS DISTINCT FROM m.id::text
               OR c.review_data->'identity'->>'usage_class' IS DISTINCT FROM 'production' THEN 'publication_unverified'
           END AS blocked_reason
    FROM public.production_batches b
    JOIN public.brand_workspaces w ON w.id = b.brand_id
    JOIN public.product_models m ON m.brand_id = b.brand_id AND m.id = b.model_id
    LEFT JOIN public.model_variants v ON v.brand_id = b.brand_id AND v.id = b.variant_id
    LEFT JOIN public.batch_routes r ON r.brand_id = b.brand_id AND r.batch_id = b.id AND r.kind = 'primary'
    LEFT JOIN public.brand_domains d ON d.brand_id = r.brand_id AND d.id = r.domain_id AND d.host = r.host
    LEFT JOIN LATERAL (
        SELECT host FROM public.brand_domains
        WHERE brand_id = b.brand_id AND state <> 'retired'
        ORDER BY {PLANNED_DOMAIN_ORDER} LIMIT 1
    ) AS planned ON r.id IS NULL
    LEFT JOIN public.batch_publication_heads h ON h.brand_id = b.brand_id AND h.batch_id = b.id
    LEFT JOIN public.emergency_publication_confirmations c
        ON c.brand_id = h.brand_id AND c.batch_id = h.batch_id AND c.id = h.confirmation_id
    WHERE b.status <> 'deleted_test' AND w.deleted_at IS NULL AND m.deleted_at IS NULL
"""


def safety_block(row: dict, *, isolation: bool, purpose: str = "publication") -> str | None:
    if purpose == "preprint":
        if not row["batch_code"]:
            return "route_required"
        if row["blocked_reason"] in {"test_batch", "inactive", "route_withdrawn", "model_batch_duplicate"}:
            return row["blocked_reason"]
        if row["preprint_host"] is None or not production_host(row["preprint_host"]):
            return "domain_unverified"
        return None
    if row["blocked_reason"]:
        return row["blocked_reason"]
    if not production_host(row["host"]) and not isolation:
        return "domain_unverified"
    return None


def qr_payload(row: dict) -> str | None:
    if row["host"] is None:
        return None
    url = f'https://{row["host"]}{row["exact_path"]}'
    return f'{url}?{row["issued_query"]}' if row["issued_query"] else url


def public_link(row: dict, *, isolation: bool) -> dict:
    result = {key: row[key] for key in (
        "batch_id", "brand_id", "model_id", "variant_id", "brand_name", "product_label", "color_label",
        "batch_code", "manufacture_month", "usage_class", "state", "route_id", "publication_id", "issued_at",
    )}
    if identity := row["published_identity"]:
        for target, source in (("brand_name", "brand_name"), ("product_label", "model"), ("color_label", "color"),
                               ("batch_code", "batch_code"), ("manufacture_month", "manufacture_month")):
            result[target] = identity.get(source) or result[target]
    result["canonical_url"] = f'https://{row["host"]}{row["exact_path"]}' if row["host"] else None
    result["qr_url"] = qr_payload(row)
    result["blocked_reason"] = safety_block(row, isolation=isolation)
    result["preprint_blocked_reason"] = safety_block(row, isolation=isolation, purpose="preprint")
    result["preprint_host"] = row["preprint_host"]
    result["preprinted_at"] = row["preprinted_at"]
    is_verified = row["qr_confirmation_id"] is not None and row["qr_confirmation_id"] == row["publication_id"]
    result["verified_at"] = row["qr_verified_at"] if is_verified else None
    result["verification_status"] = "passed" if is_verified else "not_checked"
    return result


def add_link_previews(items: list[dict]) -> None:
    for item in items:
        can_preview = (
            (item["blocked_reason"] is None and item["verification_status"] == "passed")
            or (item["preprint_blocked_reason"] is None and item["preprinted_at"] is not None)
        )
        item["preview_png"] = encode_qr_preview(item["qr_url"]) if can_preview and item["qr_url"] else None


def preprint_identity(row: dict) -> dict:
    month = row["manufacture_month"]
    return {
        "brand_name": row["brand_name"], "model": row["product_label"], "color": row["color_label"],
        "manufacture_month": month.isoformat()[:7] if month else None, "batch_code": row["batch_code"],
        "usage_class": row["usage_class"],
    }


def selection_pin(row: dict, *, purpose: str = "publication") -> dict:
    pin = {
        "batch_id": str(row["batch_id"]), "brand_id": str(row["brand_id"]),
        "route_id": str(row["route_id"]), "url": qr_payload(row),
    }
    if purpose == "preprint":
        return {**pin, "publication_id": None, "identity": preprint_identity(row)}
    return {**pin, "publication_id": str(row["publication_id"]), "generation": row["generation"],
            "manifest_sha256": row["manifest_sha256"]}


async def selected_links(connection, batch_ids: list[UUID]) -> list[dict]:
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(LINKS + " AND b.id = ANY(%s) ORDER BY b.id", (batch_ids,))
        return await cursor.fetchall()


def worker_links(connection, batch_ids: list[str]) -> list[dict]:
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(LINKS + " AND b.id = ANY(%s::uuid[]) ORDER BY b.id", (batch_ids,))
        return cursor.fetchall()


async def list_links(connection, query, *, isolation: bool) -> dict:
    filters = []
    parameters: list[object] = []
    for field in ("brand_id", "model_id", "variant_id", "state"):
        if (value := getattr(query, field)) is not None:
            filters.append(f"{field} = %s")
            parameters.append(value)
    if query.q:
        filters.append("""strpos(lower(concat_ws(' ', brand_name, product_label, color_label, batch_code,
            published_identity->>'brand_name', published_identity->>'model', published_identity->>'color',
            published_identity->>'batch_code')), lower(%s)) > 0""")
        parameters.append(query.q.strip())
    if query.verification_status:
        match = "COALESCE(qr_confirmation_id = publication_id, false)"
        filters.append(match if query.verification_status == "passed" else f"NOT {match}")
    where = f"WHERE {' AND '.join(filters)}" if filters else ""
    if query.qr_action:
        async with connection.cursor(row_factory=dict_row) as cursor:
            await cursor.execute(f"""
                SELECT * FROM ({LINKS}) AS available {where}
                ORDER BY manufacture_month DESC, batch_code, batch_id
            """, parameters)
            candidates = [public_link(row, isolation=isolation) for row in await cursor.fetchall()]
        if query.qr_action == "generate":
            items = [item for item in candidates if item["preprint_blocked_reason"] is None
                     and item["preprinted_at"] is None and item["verification_status"] != "passed"]
        else:
            items = [item for item in candidates if
                     (item["blocked_reason"] is None and item["verification_status"] == "passed")
                     or (item["preprint_blocked_reason"] is None and item["preprinted_at"] is not None)]
        offset = (query.page - 1) * query.page_size
        return {"items": items[offset:offset + query.page_size], "total": len(items),
                "page": query.page, "page_size": query.page_size}
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(f"""
            WITH matched AS (SELECT * FROM ({LINKS}) AS available {where}),
            page_rows AS (
                SELECT * FROM matched ORDER BY brand_name, product_label, color_label, batch_code, batch_id
                LIMIT %s OFFSET %s
            )
            SELECT (SELECT count(*) FROM matched) AS total,
                   COALESCE(jsonb_agg(page_rows ORDER BY brand_name, product_label, color_label, batch_code, batch_id), '[]') AS items
            FROM page_rows
        """, (*parameters, query.page_size, (query.page - 1) * query.page_size))
        result = await cursor.fetchone()
    return {
        "items": [public_link(row, isolation=isolation) for row in result["items"]],
        "total": result["total"], "page": query.page, "page_size": query.page_size,
    }
