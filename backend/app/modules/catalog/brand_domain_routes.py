from hashlib import sha256
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.errors import ApiError
from app.modules.auth.permissions import lock_permissions, require_page
from app.modules.auth.repository import StaffSession
from app.modules.catalog.brand_domain_verification import DOMAIN_VERIFY_JOB
from app.modules.catalog.brand_profiles import BrandProfilePatch
from app.modules.catalog.brand_support import (
    brand_connection, brand_not_found, match_version, require_brand_admin, require_idempotency_key,
    require_version, version_response, write_brand_audit,
)
from app.modules.catalog.identity import canonical_public_host, production_host
from app.responses import success


Platform = Literal["shopify", "wordpress", "custom"]
BindingState = Literal["unbound", "pending", "checking", "failed", "verified", "retired", "historical"]
BrandAdmin = Annotated[StaffSession, Depends(require_brand_admin)]
router = APIRouter(tags=["网站绑定"], dependencies=[Depends(require_page("page.sites"))])
DOMAIN = "/brands/{brand_id}/domains/{domain_id}"
CHECKS_IN_PROGRESS = {"queued", "running"}


class DomainCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    host: str = Field(min_length=1, max_length=254)
    platform: Platform
    official_site_url: str = Field(min_length=1, max_length=2048)

    @field_validator("host")
    @classmethod
    def normalize_host(cls, value: str) -> str:
        host = canonical_public_host(value)
        if not production_host(host):
            raise ValueError("请填写可公开使用的发布域名。")
        return host

    @field_validator("official_site_url")
    @classmethod
    def check_official_site(cls, value: str) -> str:
        return BrandProfilePatch.check_website(value)


class DomainPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    platform: Platform | None = None
    official_site_url: str | None = Field(default=None, min_length=1, max_length=2048)
    active_for_new_routes: bool | None = None

    @model_validator(mode="after")
    def validate_update(self):
        changes = self.model_dump(exclude_unset=True)
        if not changes or None in changes.values():
            raise ValueError("请填写需要更新的网站绑定信息。")
        if "official_site_url" in changes:
            self.official_site_url = BrandProfilePatch.check_website(self.official_site_url)
        return self


DOMAIN_COLUMNS = """
    d.id, b.id AS brand_id, b.code AS brand_code, b.internal_name AS brand_name, b.status AS brand_status,
    d.host, d.platform, d.official_site_url, d.state, d.active_for_new_routes,
    d.dns_verified_at, d.tls_verified_at, d.tls_expires_at, d.last_checked_at, d.last_error,
    d.lock_version AS version, d.tls_expires_at > clock_timestamp() AS tls_current,
    j.state AS verification_status, j.result AS verification_result, j.last_error AS verification_job_error,
    paths.has_existing_routes,
    CASE WHEN d.id IS NULL THEN 'unbound'
         WHEN j.state IN ('queued', 'running') THEN 'checking'
         WHEN d.state = 'verified' AND NOT d.active_for_new_routes AND paths.has_existing_routes THEN 'historical'
         ELSE d.state END AS binding_status
"""
DOMAIN_RELATIONS = """
    FROM public.brand_workspaces b
    LEFT JOIN public.brand_domains d ON d.brand_id = b.id
    LEFT JOIN LATERAL (
        SELECT state, result, last_error
        FROM public.background_jobs WHERE kind = 'brand.domain.verify' AND payload->>'domain_id' = d.id::text
        ORDER BY created_at DESC, id DESC LIMIT 1
    ) j ON true
    CROSS JOIN LATERAL (
        SELECT EXISTS (SELECT 1 FROM public.batch_routes r WHERE r.brand_id = d.brand_id AND r.domain_id = d.id)
            OR EXISTS (SELECT 1 FROM public.legacy_qr_routes r WHERE r.brand_id = d.brand_id AND r.domain_id = d.id)
            OR EXISTS (SELECT 1 FROM public.model_qr_codes r WHERE r.brand_id = d.brand_id AND r.domain_id = d.id)
            AS has_existing_routes
    ) paths
"""


async def read_domain(connection, domain_id: UUID, brand_id: UUID | None = None) -> dict:
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(f"""
            SELECT {DOMAIN_COLUMNS} {DOMAIN_RELATIONS}
            WHERE b.deleted_at IS NULL AND d.id = %s AND (%s::uuid IS NULL OR b.id = %s)
        """, (domain_id, brand_id, brand_id))
        result = await cursor.fetchone()
    if result is None:
        raise ApiError(404, "RESOURCE_NOT_FOUND", "网站绑定不存在。")
    return result


async def lock_active_brand(connection, brand_id: UUID) -> None:
    cursor = await connection.execute("""
        SELECT status FROM public.brand_workspaces WHERE id = %s AND deleted_at IS NULL FOR UPDATE
    """, (brand_id,))
    row = await cursor.fetchone()
    if not row:
        raise brand_not_found()
    if row[0] != "active":
        raise ApiError(409, "STATE_CONFLICT", "请先启用品牌工作区。")


def check_editable_domain(domain: dict, expected: int) -> None:
    match_version(expected, domain["version"])
    if domain["verification_status"] in CHECKS_IN_PROGRESS or domain["state"] == "retired":
        raise ApiError(409, "STATE_CONFLICT", "请在本次核验完成后维护当前绑定。"
                       if domain["state"] != "retired" else "归档域名保留用于原有公开地址。")


@router.get("/brand-domains")
async def list_domains(
    request: Request,
    brand_id: UUID | None = None,
    host: Annotated[str, Query(max_length=253)] = "",
    platform: Platform | None = None,
    state: BindingState | None = None,
    page: Annotated[int, Query(ge=1, le=2_147_483_647)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
):
    async with brand_connection(request) as connection, connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(f"""
            WITH options AS (
                SELECT {DOMAIN_COLUMNS} {DOMAIN_RELATIONS} WHERE b.deleted_at IS NULL
                  AND (%s::uuid IS NULL OR b.id = %s)
                  AND (%s = '' OR strpos(d.host, lower(%s)) > 0)
                  AND (%s::text IS NULL OR d.platform = %s)
            ), matched AS (
                SELECT * FROM options WHERE %s::text IS NULL OR binding_status = %s
            ), selected AS (
                SELECT * FROM matched ORDER BY brand_code, active_for_new_routes DESC, host, id LIMIT %s OFFSET %s
            )
            SELECT (SELECT count(*) FROM matched) AS total,
                COALESCE(jsonb_agg(to_jsonb(selected) ORDER BY brand_code, active_for_new_routes DESC, host, id), '[]') AS items
            FROM selected
        """, (brand_id, brand_id, host, host, platform, platform, state, state, page_size, (page - 1) * page_size))
        result = await cursor.fetchone()
    return success(request, {**result, "page": page, "page_size": page_size})


@router.get("/brand-domains/{domain_id}")
@router.get(DOMAIN)
async def get_domain(request: Request, domain_id: UUID, brand_id: UUID | None = None):
    async with brand_connection(request) as connection:
        domain = await read_domain(connection, domain_id, brand_id)
        async with connection.cursor(row_factory=dict_row) as cursor:
            await cursor.execute("""
                SELECT id, state, result, last_error, created_at, finished_at
                FROM public.background_jobs
                WHERE kind = 'brand.domain.verify' AND payload->>'domain_id' = %s
                ORDER BY created_at DESC, id DESC LIMIT 20
            """, (str(domain_id),))
            history = await cursor.fetchall()
    return version_response(request, {**domain, "history": history})


@router.post("/brands/{brand_id}/domains", status_code=201)
async def add_domain(request: Request, brand_id: UUID, body: DomainCreate, session: BrandAdmin):
    request_key = require_idempotency_key(request, "新增网站绑定")
    request_hash = sha256(f"{brand_id}:{body.model_dump_json()}".encode()).digest()
    async with brand_connection(request) as connection, connection.transaction():
        await lock_permissions(connection, session)
        await connection.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                                 (f"domain-create:{session.user_id}:{request_key}",))
        replay = await connection.execute("""
            SELECT request_hash, domain_id FROM public.brand_domain_create_requests
            WHERE actor_id = %s AND request_key = %s
        """, (session.user_id, request_key))
        previous = await replay.fetchone()
        if previous and previous[0] != request_hash:
            raise ApiError(409, "IDEMPOTENCY_CONFLICT", "此幂等键已用于其他新增绑定操作。")
        if previous:
            domain = await read_domain(connection, previous[1], brand_id)
        else:
            domain = await create_binding(connection, brand_id, body, session, request.state.request_id)
            await connection.execute("""
                INSERT INTO public.brand_domain_create_requests (actor_id, request_key, request_hash, domain_id)
                VALUES (%s, %s, %s, %s)
            """, (session.user_id, request_key, request_hash, domain["id"]))
    response = version_response(request, domain, status_code=201)
    response.headers["Location"] = f"/api/v1/brands/{brand_id}/domains/{domain['id']}"
    return response


@router.patch(DOMAIN)
async def edit_domain(request: Request, brand_id: UUID, domain_id: UUID, body: DomainPatch, session: BrandAdmin):
    expected = require_version(request)
    async with brand_connection(request) as connection, connection.transaction():
        await lock_permissions(connection, session)
        updated = await update_binding(connection, brand_id, domain_id, body, expected, session, request.state.request_id)
    return version_response(request, updated)


async def create_binding(connection, brand_id, body, session, request_id):
    await lock_active_brand(connection, brand_id)
    created = await connection.execute("""
        INSERT INTO public.brand_domains (brand_id, host, platform, official_site_url)
        VALUES (%s, %s, %s, %s) ON CONFLICT (host) DO NOTHING RETURNING id
    """, (brand_id, body.host, body.platform, body.official_site_url))
    row = await created.fetchone()
    if row is None:
        raise ApiError(409, "DOMAIN_ALREADY_BOUND", "此域名已经登记，品牌归属须保留。")
    domain = await read_domain(connection, row[0], brand_id)
    await write_brand_audit(
        connection, request_id, session, brand_id, action="brand_domain_create",
        object_kind="brand_domain", object_id=row[0], changes=body.model_dump(),
    )
    return domain


async def update_binding(connection, brand_id, domain_id, body, expected, session, request_id):
    updates = body.model_dump(exclude_unset=True)
    await lock_active_brand(connection, brand_id)
    domain = await read_domain(connection, domain_id, brand_id)
    check_editable_domain(domain, expected)
    previous_id = None
    if body.active_for_new_routes:
        if domain["state"] != "verified" or not domain["tls_current"]:
            raise ApiError(409, "PUBLIC_DOMAIN_NOT_VERIFIED", "启用新发码前须完成 DNS、HTTPS 和品牌身份核验。")
        previous = await connection.execute("""
            UPDATE public.brand_domains SET active_for_new_routes = false, lock_version = lock_version + 1
            WHERE brand_id = %s AND active_for_new_routes AND id <> %s RETURNING id
        """, (brand_id, domain_id))
        preceding = await previous.fetchone()
        previous_id = preceding[0] if preceding else None
    await connection.execute("""
        UPDATE public.brand_domains
        SET platform = COALESCE(%s, platform), official_site_url = COALESCE(%s, official_site_url),
            active_for_new_routes = COALESCE(%s, active_for_new_routes), lock_version = lock_version + 1
        WHERE brand_id = %s AND id = %s
    """, (body.platform, body.official_site_url, body.active_for_new_routes, brand_id, domain_id))
    await write_brand_audit(
        connection, request_id, session, brand_id, action="brand_domain_update",
        object_kind="brand_domain", object_id=domain_id,
        changes={
            "before": {key: domain[key] for key in updates}, "after": updates,
            "previous_active_domain_id": previous_id,
        },
    )
    updated = await read_domain(connection, domain_id, brand_id)
    return updated


@router.post(f"{DOMAIN}/verify", status_code=202)
async def verify_domain(request: Request, brand_id: UUID, domain_id: UUID, session: BrandAdmin):
    expected = require_version(request)
    request_key = require_idempotency_key(request, "域名核验")
    key = f"brand-domain-verify:{session.user_id}:{request_key}"
    async with brand_connection(request) as connection, connection.transaction():
        await lock_permissions(connection, session)
        await connection.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (key,))
        await lock_active_brand(connection, brand_id)
        domain = await read_domain(connection, domain_id, brand_id)
        replay = await connection.execute(
            "SELECT id, state, payload FROM public.background_jobs WHERE idempotency_key = %s AND kind = %s",
            (key, DOMAIN_VERIFY_JOB),
        )
        previous = await replay.fetchone()
        if previous:
            if (previous[2]["domain_id"] != str(domain_id) or previous[2]["version"] != expected + 1):
                raise ApiError(409, "IDEMPOTENCY_CONFLICT", "此幂等键已用于其他域名核验操作。")
            job_id, status = previous[:2]
        else:
            check_editable_domain(domain, expected)
            added = await connection.execute("""
                INSERT INTO public.background_jobs (kind, payload, idempotency_key)
                VALUES (%s, %s, %s) RETURNING id, state
            """, (DOMAIN_VERIFY_JOB, Jsonb({
                "domain_id": str(domain_id), "brand_id": str(brand_id), "version": expected + 1,
                "actor_id": str(session.user_id), "session_id": str(session.id), "auth_version": session.auth_version,
                "request_id": request.state.request_id,
            }), key))
            job_id, status = await added.fetchone()
            await connection.execute("""
                UPDATE public.brand_domains SET lock_version = lock_version + 1 WHERE id = %s
            """, (domain_id,))
            await write_brand_audit(
                connection, request.state.request_id, session, brand_id, action="brand_domain_verify_request",
                object_kind="brand_domain", object_id=domain_id,
                changes={"job_id": job_id, "host": domain["host"]},
            )
            await connection.execute("NOTIFY pbdmps_jobs")
    return success(request, {"job_id": job_id, "state": status}, status_code=202)
