from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request

from app.modules.auth.permissions import require_page
from app.modules.auth.repository import StaffSession
from app.modules.auth.routes import require_staff
from app.modules.catalog.batch_publication import ConfirmPublication, collect_preview, confirm_publication
from app.modules.catalog.brand_support import brand_connection, require_brand_admin, require_idempotency_key, require_version
from app.modules.catalog.publication_queue import retry_publication
from app.responses import success


router = APIRouter(prefix="/api/v1", tags=["批次发布准备"], dependencies=[Depends(require_page("page.batches")), Depends(require_staff)])
Admin = Annotated[StaffSession, Depends(require_brand_admin)]
BATCH = "/brands/{brand_id}/batches/{batch_id}"


@router.get(f"{BATCH}/publication-preview")
async def get_publication_preview(request: Request, brand_id: UUID, batch_id: UUID):
    async with brand_connection(request) as connection, connection.transaction():
        await connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        preview = await collect_preview(connection, brand_id, batch_id, request.app.state.settings)
    return success(request, preview)


@router.post(f"{BATCH}/confirm-publish", status_code=201)
async def post_confirm_publication(
    request: Request, brand_id: UUID, batch_id: UUID, body: ConfirmPublication, session: Admin,
):
    expected = require_version(request)
    key = require_idempotency_key(request, "确认发布")
    async with brand_connection(request) as connection, connection.transaction():
        data, created = await confirm_publication(
            connection, brand_id, batch_id, body, expected, key, session,
            request.state.request_id, request.app.state.settings,
        )
    return success(request, data, status_code=201 if created else 200)


@router.post(f"{BATCH}/publication-confirmations/{{confirmation_id}}/retry", status_code=202)
async def post_retry_publication(request: Request, brand_id: UUID, batch_id: UUID, confirmation_id: UUID, session: Admin):
    async with brand_connection(request) as connection, connection.transaction():
        progress = await retry_publication(
            connection, brand_id, batch_id, confirmation_id, session, request.state.request_id,
        )
    return success(request, progress, status_code=202)
