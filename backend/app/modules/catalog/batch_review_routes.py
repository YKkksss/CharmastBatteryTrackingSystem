from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request

from app.modules.auth.permissions import require_page, require_permission
from app.modules.auth.repository import StaffSession
from app.modules.catalog.batch_review import (
    BatchReviewQuery, DecideBatchReview, SubmitBatchReview, decide_batch_review, read_batch_review, read_batch_reviews,
    read_latest_batch_review, submit_batch_review,
)
from app.modules.catalog.brand_support import brand_connection, require_brand_admin, require_idempotency_key, require_version
from app.responses import success


router = APIRouter(prefix="/api/v1", tags=["批次审核"])
Approve = Annotated[StaffSession, Depends(require_brand_admin)]
ReviewReader = Annotated[StaffSession, Depends(require_page("page.reviews"))]
BatchReader = Annotated[StaffSession, Depends(require_page("page.batches"))]
Submitter = Annotated[StaffSession, Depends(require_permission("batch.review.submit"))]
BATCH_REVIEWS = "/brands/{brand_id}/batches/{batch_id}/reviews"
REVIEWS = "/batch-reviews"


@router.get(REVIEWS)
async def get_batch_reviews(request: Request, query: Annotated[BatchReviewQuery, Query()], session: ReviewReader):
    async with brand_connection(request) as connection, connection.transaction():
        await connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        data = await read_batch_reviews(connection, query, session, request.app.state.settings)
    return success(request, data)


@router.get(f"{REVIEWS}/{{review_id}}")
async def get_batch_review(request: Request, review_id: UUID, session: ReviewReader):
    async with brand_connection(request) as connection:
        data = await read_batch_review(connection, review_id, session, request.app.state.settings)
    return success(request, data)


@router.get(f"{BATCH_REVIEWS}/latest")
async def get_latest_batch_review(request: Request, brand_id: UUID, batch_id: UUID, session: BatchReader):
    async with brand_connection(request) as connection:
        data = await read_latest_batch_review(connection, brand_id, batch_id, session, request.app.state.settings)
    return success(request, data)


@router.post(BATCH_REVIEWS, status_code=201)
async def post_batch_review(
    request: Request, brand_id: UUID, batch_id: UUID, body: SubmitBatchReview, session: Submitter,
):
    version = require_version(request)
    key = require_idempotency_key(request, "提交审核")
    settings = request.app.state.settings
    async with brand_connection(request) as connection, connection.transaction():
        review_id, created = await submit_batch_review(connection, brand_id, batch_id, body, version, key,
                                                       session, request.state.request_id, settings)
        data = await read_batch_review(connection, review_id, session, settings)
    response = success(request, data, status_code=201 if created else 200)
    response.headers["Location"] = f"/api/v1/batch-reviews/{review_id}"
    return response


@router.post(f"{REVIEWS}/{{review_id}}/decision", dependencies=[Depends(require_page("page.reviews"))])
async def post_batch_review_decision(request: Request, review_id: UUID, body: DecideBatchReview, session: Approve):
    settings = request.app.state.settings
    async with brand_connection(request) as connection, connection.transaction():
        await decide_batch_review(connection, review_id, body, session, request.state.request_id, settings)
        data = await read_batch_review(connection, review_id, session, settings)
    return success(request, data)
