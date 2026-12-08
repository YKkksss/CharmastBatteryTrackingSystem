from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request

from app.modules.auth.permissions import require_page
from app.modules.auth.repository import StaffSession
from app.modules.catalog.brand_support import brand_connection, require_brand_admin, require_idempotency_key
from app.modules.catalog.entry_schemas import PaginationQuery
from app.modules.catalog.publication_history import (
    RollbackPublication, read_publication_history, read_publication_version, rollback_publication,
)
from app.responses import success


router = APIRouter(prefix="/api/v1", tags=["批次公开版本"], dependencies=[Depends(require_page("page.batches"))])
Admin = Annotated[StaffSession, Depends(require_brand_admin)]
HISTORY = "/brands/{brand_id}/batches/{batch_id}/publication-history"


@router.get(HISTORY)
async def get_publication_history(
    request: Request, brand_id: UUID, batch_id: UUID, query: Annotated[PaginationQuery, Query()],
):
    async with brand_connection(request) as connection, connection.transaction():
        await connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        data = await read_publication_history(connection, brand_id, batch_id, query.page, query.page_size)
    return success(request, {**data, "review_required": request.app.state.settings.publication_review_required})


@router.get(f"{HISTORY}/{{release_id}}")
async def get_publication_version(request: Request, brand_id: UUID, batch_id: UUID, release_id: UUID):
    async with brand_connection(request) as connection, connection.transaction():
        await connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        data = await read_publication_version(connection, brand_id, batch_id, release_id)
    return success(request, data)


@router.post(f"{HISTORY}/{{release_id}}/rollback", status_code=202)
async def post_publication_rollback(
    request: Request, brand_id: UUID, batch_id: UUID, release_id: UUID, body: RollbackPublication, session: Admin,
):
    key = require_idempotency_key(request, "回滚公开版本")
    async with brand_connection(request) as connection, connection.transaction():
        data = await rollback_publication(
            connection, brand_id, batch_id, release_id, body, session, request.state.request_id, key,
        )
    return success(request, data, status_code=202)
