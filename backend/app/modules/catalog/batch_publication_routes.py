from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request

from app.errors import ApiError
from app.modules.auth.permissions import require_page
from app.modules.auth.repository import StaffSession
from app.modules.auth.routes import require_staff
from app.modules.catalog.batch_publication import ConfirmPublication, collect_preview, confirm_publication
from app.modules.catalog.batch_review_lock import lock_batch_review_state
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
    return success(request, {**preview, "review_required": request.app.state.settings.publication_review_required})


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
        await lock_batch_review_state(connection, brand_id, batch_id)
        if request.app.state.settings.publication_review_required:
            result = await connection.execute("""
                SELECT c.rollback_source_id IS NOT NULL OR EXISTS (
                    SELECT 1 FROM public.batch_reviews r WHERE r.confirmation_id = c.id AND r.status = 'approved'
                )
                FROM public.emergency_publication_confirmations c
                WHERE c.brand_id = %s AND c.batch_id = %s AND c.id = %s
            """, (brand_id, batch_id, confirmation_id))
            if (state := await result.fetchone()) is not None and not state[0]:
                raise ApiError(409, "PUBLICATION_REVIEW_REQUIRED", "此旧版发布尚未经过正式审核，请重新提交审核。")
        progress = await retry_publication(
            connection, brand_id, batch_id, confirmation_id, session, request.state.request_id,
        )
    return success(request, progress, status_code=202)
