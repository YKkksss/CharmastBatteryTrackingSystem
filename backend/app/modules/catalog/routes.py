from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from psycopg.rows import dict_row

from app.errors import ApiError
from app.modules.auth.permissions import lock_permissions, require_page, require_permission
from app.modules.auth.repository import StaffSession
from app.modules.auth.routes import require_staff
from app.modules.catalog.brand_profiles import (
    BrandProfilePatch, load_profile, lock_profile, profile_editor_view, profile_view, save_profile_revision,
)
from app.modules.catalog.brand_domain_routes import router as brand_domain_router
from app.modules.catalog.brand_seo_routes import router as brand_seo_router
from app.modules.catalog.brand_settings import router as brand_settings_router
from app.modules.catalog.brand_support import (
    brand_connection,
    lock_brand_admin,
    require_brand_admin,
    require_idempotency_key,
    require_version,
    validate_display_text,
    version_response,
)
from app.modules.catalog.brands import (
    BRAND_COLUMNS, BRAND_RELATIONS, BrandCreate, BrandPatch, create_brand, delete_brand, find_brand, update_brand,
)
from app.modules.catalog.scan_template_routes import router as scan_template_router
from app.responses import success


router = APIRouter(prefix="/api/v1", dependencies=[Depends(require_staff)])
BrandAdmin = Annotated[StaffSession, Depends(require_brand_admin)]
BrandDraftEditor = Annotated[StaffSession, Depends(require_permission("brand.draft.edit"))]
BrandSelectors = Depends(require_page(
    "page.brands", "page.models", "page.batches", "page.reviews", "page.links", "page.sites", "page.files", "page.audit",
))
BRAND_OPTION_FIELDS = ("id", "code", "internal_name", "status", "public_name", "primary_domain")


async def query_brands(
    request: Request,
    page: int,
    page_size: int,
    q: str | None,
    status: Literal["active", "archived"] | None,
):
    if page_size not in {10, 20, 50, 100}:
        raise ApiError(
            422,
            "VALIDATION_FAILED",
            "每页数量只支持 10、20、50、100",
            details={"fields": [{"path": "/page_size", "code": "INVALID_PAGE_SIZE"}]},
        )
    try:
        search = validate_display_text(q) if q else ""
    except ValueError:
        raise ApiError(422, "VALIDATION_FAILED", "品牌关键字包含无效字符。", details={
            "fields": [{"path": "/q", "code": "INVALID_VALUE"}],
        }) from None
    async with brand_connection(request) as connection, connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(f"""
            WITH matched AS (
                SELECT {BRAND_COLUMNS} {BRAND_RELATIONS}
                WHERE b.deleted_at IS NULL AND (%s::text IS NULL OR b.status = %s)
                  AND (strpos(lower(b.code), lower(%s)) > 0 OR
                       strpos(lower(b.internal_name), lower(%s)) > 0)
            ), selected AS (
                SELECT * FROM matched ORDER BY updated_at DESC, id
                LIMIT %s OFFSET %s
            )
            SELECT (SELECT count(*) FROM matched) AS total,
                   COALESCE(jsonb_agg(to_jsonb(selected) ORDER BY updated_at DESC, id), '[]') AS items
            FROM selected
        """, (status, status, search, search, page_size, (page - 1) * page_size))
        result = await cursor.fetchone()
    return {**result, "page": page, "page_size": page_size}


@router.get("/brands", dependencies=[Depends(require_page("page.brands"))])
async def list_brands(
    request: Request,
    page: Annotated[int, Query(ge=1, le=2_147_483_647)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    q: Annotated[str | None, Query(max_length=120)] = None,
    status: Literal["active", "archived"] | None = None,
):
    return success(request, await query_brands(request, page, page_size, q, status))


@router.get("/catalog/brand-options", dependencies=[BrandSelectors])
async def list_brand_options(
    request: Request,
    page: Annotated[int, Query(ge=1, le=2_147_483_647)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
):
    result = await query_brands(request, page, page_size, None, None)
    items = [{key: brand[key] for key in BRAND_OPTION_FIELDS} for brand in result["items"]]
    return success(request, {**result, "items": items})


@router.get("/catalog/brand-options/{brand_id}", dependencies=[Depends(require_page("page.models"))])
async def read_brand_option(request: Request, brand_id: UUID):
    async with brand_connection(request) as connection:
        brand = await find_brand(connection, brand_id)
        profile = profile_view(await load_profile(connection, brand_id))
    return success(request, {
        **{key: brand[key] for key in BRAND_OPTION_FIELDS},
        "public_name": profile["public_name"],
    })


@router.post("/brands", status_code=201, dependencies=[Depends(require_page("page.brands"))])
async def add_brand(request: Request, body: BrandCreate, session: BrandAdmin):
    request_key = require_idempotency_key(request)
    async with brand_connection(request) as connection, connection.transaction():
        await lock_brand_admin(connection, session)
        brand = await create_brand(connection, body, session, request.state.request_id, request_key)
    response = version_response(request, brand, status_code=201)
    response.headers["Location"] = f'/api/v1/brands/{brand["id"]}'
    return response


@router.get("/brands/{brand_id}", dependencies=[Depends(require_page("page.brands"))])
async def read_brand(request: Request, brand_id: UUID):
    async with brand_connection(request) as connection:
        brand = await find_brand(connection, brand_id)
    return version_response(request, brand)


@router.patch("/brands/{brand_id}", dependencies=[Depends(require_page("page.brands"))])
async def edit_brand(request: Request, brand_id: UUID, body: BrandPatch, session: BrandAdmin):
    expected = require_version(request)
    async with brand_connection(request) as connection, connection.transaction():
        await lock_brand_admin(connection, session)
        brand = await update_brand(connection, brand_id, body, expected, session, request.state.request_id)
    return version_response(request, brand)


@router.delete("/brands/{brand_id}", dependencies=[Depends(require_page("page.brands"))])
async def remove_brand(request: Request, brand_id: UUID, session: BrandAdmin):
    expected = require_version(request)
    async with brand_connection(request) as connection, connection.transaction():
        await lock_brand_admin(connection, session)
        blocker = await delete_brand(connection, brand_id, expected, session, request.state.request_id)
    if blocker is not None:
        raise blocker
    return success(request, {"id": brand_id, "deleted": True})


@router.get("/brands/{brand_id}/profile-draft", dependencies=[Depends(require_page("page.brands"))])
async def read_brand_profile(request: Request, brand_id: UUID):
    async with brand_connection(request) as connection:
        profile = await profile_editor_view(connection, await load_profile(connection, brand_id))
    return version_response(request, profile)


@router.patch("/brands/{brand_id}/profile-draft", dependencies=[Depends(require_page("page.brands"))])
async def edit_brand_profile(request: Request, brand_id: UUID, body: BrandProfilePatch, session: BrandDraftEditor):
    expected = require_version(request)
    async with brand_connection(request) as connection, connection.transaction():
        await lock_permissions(connection, session, "brand.draft.edit")
        row = await lock_profile(connection, brand_id, expected)
        await save_profile_revision(
            connection, row, body.model_dump(exclude_unset=True), session, request.state.request_id,
        )
        profile = await profile_editor_view(connection, await load_profile(connection, brand_id))
    return version_response(request, profile)


router.include_router(brand_settings_router)
router.include_router(brand_domain_router)
router.include_router(brand_seo_router)
router.include_router(scan_template_router)
