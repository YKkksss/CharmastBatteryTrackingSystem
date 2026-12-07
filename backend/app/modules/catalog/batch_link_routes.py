from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request

from app.modules.auth.permissions import require_page
from app.modules.auth.repository import StaffSession
from app.modules.auth.routes import require_staff
from app.modules.catalog.batch_links import read_batch_link, reserve_batch_link
from app.modules.catalog.brand_support import (
    brand_connection, require_brand_admin, require_idempotency_key, require_version, version_response,
)
from app.modules.catalog.entry_schemas import EntryInput, PageQuery
from app.modules.catalog.legacy_links import RegisterLegacyRoute, list_legacy_routes, register_legacy_route
from app.responses import success


router = APIRouter(prefix="/api/v1", dependencies=[Depends(require_page("page.batches")), Depends(require_staff)])
Admin = Annotated[StaffSession, Depends(require_brand_admin)]
BATCH_LINK = "/brands/{brand_id}/batches/{batch_id}/route"
LEGACY_LINKS = f"{BATCH_LINK}/aliases"


class ReserveBatchLink(EntryInput):
    pass


@router.get(BATCH_LINK)
async def get_batch_link(request: Request, brand_id: UUID, batch_id: UUID):
    async with brand_connection(request) as connection:
        data = await read_batch_link(connection, brand_id, batch_id)
    return version_response(request, data)


@router.put(BATCH_LINK, status_code=201)
async def put_batch_link(request: Request, brand_id: UUID, batch_id: UUID, session: Admin, body: ReserveBatchLink):
    async with brand_connection(request) as connection, connection.transaction():
        data, created = await reserve_batch_link(connection, brand_id, batch_id, session, request.state.request_id)
    response = version_response(request, data, status_code=201 if created else 200)
    if created:
        response.headers["Location"] = request.url.path
    return response


@router.get(LEGACY_LINKS)
async def get_legacy_links(request: Request, brand_id: UUID, batch_id: UUID, query: Annotated[PageQuery, Query()]):
    async with brand_connection(request) as connection:
        data = await list_legacy_routes(connection, brand_id, batch_id, query)
    return success(request, data)


@router.post(LEGACY_LINKS, status_code=201)
async def post_legacy_link(
    request: Request, brand_id: UUID, batch_id: UUID, session: Admin, body: RegisterLegacyRoute,
):
    request_key = require_idempotency_key(request, "历史二维码登记")
    expected = require_version(request)
    async with brand_connection(request) as connection, connection.transaction():
        data, created = await register_legacy_route(
            connection, brand_id, batch_id, body, expected, request_key, session, request.state.request_id,
        )
    response = version_response(request, data, status_code=201 if created else 200)
    if created:
        response.headers["Location"] = request.url.path
    return response
