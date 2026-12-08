from uuid import UUID

from psycopg.errors import CheckViolation
from psycopg.rows import dict_row

from app.errors import ApiError
from app.modules.auth.repository import StaffSession
from app.modules.catalog.brand_support import lock_brand_admin, write_brand_audit
from app.modules.catalog.entry_repository import resource_not_found
from app.modules.catalog.identity import (
    BatchIdentity, BatchRouteAddress, BrandDomainBinding, IdentityInputError, canonical_public_host,
    batch_url_path, production_host, propose_batch_route,
)

from app.modules.catalog.qr_images import qr_fits


ROUTE_COLUMNS = "id, domain_id, host, exact_path, issued_query, state, version, issued_at"
PLANNED_DOMAIN_ORDER = "(state = 'verified' AND active_for_new_routes) DESC, created_at, id"


async def route_target(connection, brand_id: UUID, batch_id: UUID, *, locked: bool = False) -> dict:
    lock = "FOR UPDATE OF e FOR SHARE OF b, m" if locked else ""
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(f"""
            SELECT e.brand_id, e.id AS batch_id, e.model_id, e.variant_id,
                   e.legacy_model_duplicate,
                   m.brand_model AS product_label, v.color_name AS color_label, e.batch_code, e.usage_class,
                   e.lock_version + COALESCE(v.lock_version, 0) + m.lock_version AS identity_version,
                   e.status AS batch_status,
                   m.status AS model_status, b.status AS brand_status, row_to_json(r) AS current_route,
                   h.confirmation_id AS publication_id,
                   CASE WHEN r.qr_confirmation_id = h.confirmation_id THEN r.qr_verified_at END AS qr_verified_at,
                   ARRAY(
                       SELECT legacy.original_url FROM public.legacy_qr_routes legacy
                       WHERE legacy.brand_id = e.brand_id AND legacy.batch_id = e.id
                       ORDER BY legacy.registered_at DESC, legacy.id
                   ) AS legacy_urls
            FROM public.production_batches e
            JOIN public.brand_workspaces b ON b.id = e.brand_id
            JOIN public.product_models m ON m.brand_id = e.brand_id AND m.id = e.model_id
            LEFT JOIN public.model_variants v ON v.brand_id = e.brand_id AND v.id = e.variant_id
            LEFT JOIN public.batch_routes r ON r.brand_id = e.brand_id AND r.batch_id = e.id AND r.kind = 'primary'
            LEFT JOIN public.batch_publication_heads h ON h.brand_id = e.brand_id AND h.batch_id = e.id
            WHERE e.brand_id = %s AND e.id = %s AND e.status <> 'deleted_test' AND b.deleted_at IS NULL AND m.deleted_at IS NULL
            {lock}
        """, (brand_id, batch_id))
        target = await cursor.fetchone()
    if target is None:
        raise resource_not_found()
    return target


async def current_route(connection, brand_id: UUID, batch_id: UUID) -> dict | None:
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(f"""
            SELECT {ROUTE_COLUMNS} FROM public.batch_routes
            WHERE brand_id = %s AND batch_id = %s AND kind = 'primary'
        """, (brand_id, batch_id))
        return await cursor.fetchone()


def link_view(target: dict, route: dict | None) -> dict:
    data = {key: target[key] for key in (
        "brand_id", "batch_id", "model_id", "variant_id", "product_label", "color_label", "batch_code",
    )}
    url = f'https://{route["host"]}{route["exact_path"]}' if route else None
    return {
        **data,
        "route_id": route["id"] if route else None,
        "canonical_url": url,
        "qr_url": f'{url}?{route["issued_query"]}' if route and route["issued_query"] else url,
        "state": route["state"] if route else "unassigned",
        "version": target["identity_version"] + (route["version"] if route else 0),
        "issued_at": route["issued_at"] if route else None,
        "legacy_urls": target["legacy_urls"],
        "publication_id": target["publication_id"],
        "verified_at": target["qr_verified_at"],
        "verification_status": "passed" if target["qr_verified_at"] else "not_checked",
    }


async def read_batch_link(connection, brand_id: UUID, batch_id: UUID) -> dict:
    target = await route_target(connection, brand_id, batch_id)
    return link_view(target, target["current_route"])


async def reserve_batch_link(
    connection, brand_id: UUID, batch_id: UUID, session: StaffSession, request_id: str,
    *, preprint_host: str | None = None,
) -> tuple[dict, bool]:
    await lock_brand_admin(connection, session)
    target = await route_target(connection, brand_id, batch_id, locked=True)
    existing = await current_route(connection, brand_id, batch_id)
    if existing:
        if preprint_host is not None and existing["host"] != preprint_host:
            raise ApiError(409, "PREPRINT_DOMAIN_CHANGED", "该批次的固定地址已分配，请重新核对印刷域名。")
        return await read_batch_link(connection, brand_id, batch_id), False

    if target["legacy_model_duplicate"]:
        raise ApiError(409, "MODEL_BATCH_DUPLICATE", "该型号和批号已有对应批次，请使用原批次的二维码。")
    if not target["batch_code"]:
        raise ApiError(409, "BATCH_CODE_REQUIRED", "批次旧版链接需要实际批号。")
    if any(target[key] != "active" for key in ("brand_status", "model_status", "batch_status")):
        raise ApiError(409, "STATE_CONFLICT", "只有启用品牌和型号下的有效批次可以分配固定链接。")

    if preprint_host is not None:
        if target["usage_class"] != "production" or not production_host(preprint_host):
            raise ApiError(409, "QR_NOT_READY", "提前印刷需要量产批次及已登记的正式品牌域名。")
        result = await connection.execute(f"""
            SELECT id, brand_id, host FROM public.brand_domains
            WHERE brand_id = %s AND state <> 'retired'
            ORDER BY {PLANNED_DOMAIN_ORDER} LIMIT 1 FOR NO KEY UPDATE
        """, (brand_id,))
    else:
        result = await connection.execute("""
            SELECT id, brand_id, host FROM public.brand_domains
            WHERE brand_id = %s AND state = 'verified' AND active_for_new_routes
              AND tls_expires_at > CURRENT_TIMESTAMP
            FOR NO KEY UPDATE
        """, (brand_id,))
    domain = await result.fetchone()
    if preprint_host is not None and (domain is None or domain[2] != preprint_host):
        raise ApiError(409, "PREPRINT_DOMAIN_CHANGED", "品牌子域名已变化或未配置，请重新核对印刷域名。")
    if domain is None:
        raise ApiError(409, "PUBLIC_DOMAIN_NOT_VERIFIED", "该品牌需要先启用已完成 DNS 和 HTTPS 验证的正式域名。")

    identity = BatchIdentity(brand_id, target["model_id"], target["variant_id"], batch_id)
    try:
        if preprint_host is not None:
            address = BatchRouteAddress(canonical_public_host(domain[2]), batch_url_path(target["product_label"], target["batch_code"]))
        else:
            address = propose_batch_route(
                identity, BrandDomainBinding(domain[1], domain[2], True), target["product_label"], target["batch_code"],
            )
    except IdentityInputError as exc:
        if exc.field in {"brand_model", "batch_code", "path"}:
            raise ApiError(409, exc.code, "品牌型号或实际批号无法用于生成链接，请核对原值。") from exc
        raise ApiError(409, exc.code, "该品牌的正式域名暂时不能用于分配固定链接。") from exc
    if not qr_fits(address.qr_url):
        raise ApiError(409, "BATCH_ROUTE_TOO_LONG", "型号和批号生成的地址超过二维码容量，请核对后重试。")

    try:
        async with connection.cursor(row_factory=dict_row) as cursor:
            await cursor.execute(f"""
                INSERT INTO public.batch_routes (brand_id, domain_id, host, batch_id, exact_path, issued_query, kind)
                VALUES (%s, %s, %s, %s, %s, 'source=qr', 'primary')
                ON CONFLICT DO NOTHING
                RETURNING {ROUTE_COLUMNS}
            """, (brand_id, domain[0], address.host, batch_id, address.path))
            route = await cursor.fetchone()
    except CheckViolation as exc:
        if exc.diag.constraint_name == "batch_route_legacy_conflict":
            raise ApiError(409, "BATCH_ROUTE_CONFLICT", "该路径已经登记为其他批次的历史地址。") from exc
        raise
    if route is None:
        raise ApiError(409, "BATCH_ROUTE_CONFLICT", "该域名下此型号和批号的地址已被占用，请联系管理员核对原批次。")

    await connection.execute("""
        UPDATE public.production_batches
        SET lock_version = lock_version + 1, updated_at = CURRENT_TIMESTAMP, updated_by = %s
        WHERE brand_id = %s AND id = %s
    """, (session.user_id, brand_id, batch_id))
    await write_brand_audit(
        connection, request_id, session, brand_id, action="batch_route_reserve", object_kind="batch_routes",
        object_id=route["id"], changes={
            "batch_id": batch_id, "canonical_url": address.url,
            **({"purpose": "preprint"} if preprint_host is not None else {}),
        },
    )
    target["identity_version"] += 1
    return link_view(target, route), True
