from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request

from app.modules.auth.repository import StaffSession
from app.modules.catalog.batch_links import read_batch_link, reserve_batch_link
from app.modules.catalog.brand_support import brand_connection, require_brand_admin, version_response
from app.modules.catalog.entry_schemas import EntryInput


router = APIRouter(prefix="/api/v1", dependencies=[Depends(require_brand_admin)])
Admin = Annotated[StaffSession, Depends(require_brand_admin)]
BATCH_LINK = "/brands/{brand_id}/batches/{batch_id}/route"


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
