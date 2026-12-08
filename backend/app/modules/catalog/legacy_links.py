import json
from hashlib import sha256
from typing import Annotated
from uuid import UUID

from psycopg.errors import CheckViolation, UniqueViolation
from psycopg.rows import dict_row
from pydantic import Field, StringConstraints, field_validator

from app.errors import ApiError
from app.modules.auth.repository import StaffSession
from app.modules.catalog.batch_links import current_route, route_target
from app.modules.catalog.brand_support import lock_brand_admin, match_version, validate_display_text, write_brand_audit
from app.modules.catalog.entry_schemas import EntryInput, PageQuery
from app.modules.catalog.identity import canonical_public_host
from app.modules.catalog.legacy_address import (
    MAX_LEGACY_URL_SIZE, legacy_path_key, parse_legacy_address, query_values, select_identity_query,
)


LEGACY_FIELDS = "id, original_url, identity_keys, evidence_ref, reason, registered_at"
DESTINATION_FIELDS = "r.brand_id, r.batch_id, r.id AS route_id, r.state"
IdentityQueryKey = Annotated[str, StringConstraints(strict=True, min_length=1, max_length=64)]


class RegisterLegacyRoute(EntryInput):
    legacy_url: Annotated[str, StringConstraints(strict=True, min_length=1, max_length=MAX_LEGACY_URL_SIZE)]
    evidence_ref: Annotated[str, StringConstraints(strict=True, min_length=1, max_length=200)]
    reason: Annotated[str, StringConstraints(strict=True, min_length=1, max_length=500)]
    identity_keys: Annotated[list[IdentityQueryKey], Field(max_length=16)] | None = None

    @field_validator("evidence_ref", "reason", mode="before")
    @classmethod
    def clean_text(cls, value: object) -> object:
        return validate_display_text(value) if isinstance(value, str) else value


def legacy_view(row: dict) -> dict:
    return {
        **{key: row[key] for key in ("id", "original_url", "identity_keys", "evidence_ref", "reason", "registered_at")},
        "status": "registered",
    }


def route_conflict() -> ApiError:
    return ApiError(409, "LEGACY_ROUTE_CONFLICT", "历史地址或身份参数已登记或存在归属冲突，请核对原始码样。")


async def list_legacy_routes(connection, brand_id: UUID, batch_id: UUID, query: PageQuery) -> dict:
    await route_target(connection, brand_id, batch_id)
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(f"""
            WITH matches AS (
                SELECT {LEGACY_FIELDS} FROM public.legacy_qr_routes
                WHERE brand_id = %s AND batch_id = %s
                  AND (position(lower(%s) IN lower(original_url)) > 0 OR position(lower(%s) IN lower(evidence_ref)) > 0)
            ), page_rows AS (
                SELECT * FROM matches ORDER BY registered_at DESC, id LIMIT %s OFFSET %s
            )
            SELECT (SELECT count(*) FROM matches) AS total,
                   COALESCE((SELECT jsonb_agg(p ORDER BY p.registered_at DESC, p.id) FROM page_rows p), '[]') AS items
        """, (brand_id, batch_id, query.q, query.q, query.page_size, (query.page - 1) * query.page_size))
        result = await cursor.fetchone()
    return {
        "items": [legacy_view(row) for row in result["items"]], "total": result["total"],
        "page": query.page, "page_size": query.page_size,
    }


async def register_legacy_route(
    connection, brand_id: UUID, batch_id: UUID, body: RegisterLegacyRoute,
    expected: int, request_key: str, session: StaffSession, request_id: str,
) -> tuple[dict, bool]:
    await lock_brand_admin(connection, session)
    target = await route_target(connection, brand_id, batch_id, locked=True)
    primary = await current_route(connection, brand_id, batch_id)
    if primary is None:
        raise ApiError(409, "BATCH_ROUTE_REQUIRED", "请先为批次分配主地址，再登记历史二维码。")

    version = target["identity_version"] + primary["version"]
    request_digest = sha256(json.dumps(body.model_dump(), sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(f"""
            SELECT {LEGACY_FIELDS}, request_digest FROM public.legacy_qr_routes
            WHERE confirmed_by = %s AND brand_id = %s AND batch_id = %s AND request_key = %s
        """, (session.user_id, brand_id, batch_id, request_key))
        replay = await cursor.fetchone()
        if replay:
            if replay["request_digest"] != request_digest:
                raise ApiError(409, "IDEMPOTENCY_CONFLICT", "该操作标识已用于不同的历史地址登记。")
            return {**legacy_view(replay), "version": version}, False

        match_version(expected, version)
        try:
            address = parse_legacy_address(body.legacy_url, body.identity_keys)
        except ValueError as exc:
            raise ApiError(422, "VALIDATION_FAILED", f"历史地址或身份参数有误。{exc}") from exc

        await cursor.execute("""
            SELECT id FROM public.brand_domains
            WHERE brand_id = %s AND host = %s AND state = 'verified' AND tls_expires_at > CURRENT_TIMESTAMP
            FOR NO KEY UPDATE
        """, (brand_id, address.host))
        domain = await cursor.fetchone()
        if domain is None:
            raise ApiError(409, "LEGACY_DOMAIN_NOT_VERIFIED", "历史地址必须使用本品牌已验证且证书有效的域名。")

        try:
            await cursor.execute(f"""
                INSERT INTO public.legacy_qr_routes (
                    brand_id, domain_id, host, batch_id, route_id, original_url, exact_path, path_key,
                    identity_keys, identity_query, evidence_ref, reason, confirmed_by, request_key, request_digest
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING {LEGACY_FIELDS}
            """, (
                brand_id, domain["id"], address.host, batch_id, primary["id"], body.legacy_url, address.exact_path,
                address.path_key, address.identity_keys, address.identity_query, body.evidence_ref,
                body.reason, session.user_id, request_key, request_digest,
            ))
            record = await cursor.fetchone()
        except (CheckViolation, UniqueViolation) as exc:
            if exc.diag.constraint_name in {"legacy_qr_route_conflict", "legacy_qr_routes_original_url_key"}:
                raise route_conflict() from exc
            raise

    await connection.execute("UPDATE public.batch_routes SET version = version + 1 WHERE id = %s", (primary["id"],))
    await write_brand_audit(
        connection, request_id, session, brand_id, action="batch_legacy_route_register", object_kind="legacy_qr_routes",
        object_id=record["id"], changes={
            "batch_id": batch_id, "route_id": primary["id"], "host": address.host,
            "evidence_ref": body.evidence_ref, "reason": body.reason,
        },
    )
    return {**legacy_view(record), "version": version + 1}, True


async def resolve_batch_address(connection, host: str, request_target: str) -> dict | None:
    try:
        if len(request_target.encode("utf-8")) > MAX_LEGACY_URL_SIZE:
            return None
        dns_host = canonical_public_host(host)
        path, _, query = request_target.partition("?")
    except ValueError:
        return None

    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(f"""
            SELECT {DESTINATION_FIELDS} FROM public.batch_routes r
            JOIN public.brand_domains d ON d.brand_id = r.brand_id AND d.id = r.domain_id AND d.host = r.host
            WHERE d.host = %s AND r.exact_path = %s AND r.kind = 'primary'
        """, (dns_host, path.removesuffix("/")))
        primary = await cursor.fetchone()
        if primary:
            return {**primary, "matched_by": "primary"}

        try:
            path_key = legacy_path_key(path)
        except ValueError:
            return None
        await cursor.execute("""
            SELECT l.identity_keys FROM public.legacy_qr_routes l
            JOIN public.brand_domains d ON d.brand_id = l.brand_id AND d.id = l.domain_id AND d.host = l.host
            WHERE d.host = %s AND l.path_key = %s
            LIMIT 1
        """, (dns_host, path_key))
        selector = await cursor.fetchone()
        if selector is None:
            return None

        try:
            identity = select_identity_query(query_values(query), selector["identity_keys"]) if selector["identity_keys"] else ""
        except ValueError:
            return None
        await cursor.execute(f"""
            SELECT {DESTINATION_FIELDS} FROM public.legacy_qr_routes l
            JOIN public.brand_domains d ON d.brand_id = l.brand_id AND d.id = l.domain_id AND d.host = l.host
            JOIN public.batch_routes r ON r.brand_id = l.brand_id AND r.batch_id = l.batch_id AND r.id = l.route_id
            WHERE d.host = %s AND l.path_key = %s AND l.identity_query = %s
            LIMIT 1
        """, (dns_host, path_key, identity))
        matched = await cursor.fetchone()
    return {**matched, "matched_by": "legacy"} if matched else None
