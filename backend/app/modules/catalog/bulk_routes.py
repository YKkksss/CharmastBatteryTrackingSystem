from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response

from app.modules.auth.permissions import require_page, require_permission
from app.modules.auth.repository import StaffSession
from app.modules.catalog.brand_support import (
    brand_connection, require_idempotency_key, require_version, version_response,
)
from app.modules.catalog.bulk_repository import confirm_run, create_run, list_run_rows, read_run, run_response
from app.modules.catalog.bulk_schemas import BATCH_TEMPLATE_COLUMNS, BulkConfirm, BulkImport, BulkRowsQuery
from app.responses import success


batch_import_permission = require_permission("batch.import")
router = APIRouter(prefix="/api/v1", dependencies=[Depends(require_page("page.batches")), Depends(batch_import_permission)])
BatchImporter = Annotated[StaffSession, Depends(batch_import_permission)]
IMPORTS = "/bulk-runs/imports"
RUN_DETAIL = "/bulk-runs/{run_id}"


@router.get("/bulk-templates/batches")
async def get_batch_template(format: Literal["csv"] = "csv", schema_version: Literal["v1"] = "v1"):
    return Response(
        ",".join(BATCH_TEMPLATE_COLUMNS) + "\r\n", media_type="text/csv",
        headers={
            "Cache-Control": "no-store",
            "Content-Disposition": f'attachment; filename="pbdmps-batches-{schema_version}.{format}"',
        },
    )


@router.post(IMPORTS, status_code=201)
async def post_import(request: Request, body: BulkImport, session: BatchImporter):
    key = require_idempotency_key(request, "批量录入校验")
    async with brand_connection(request) as connection, connection.transaction():
        data = await create_run(connection, body, session, key)
    response = version_response(request, data, status_code=201)
    response.headers["Location"] = f'/api/v1/bulk-runs/{data["id"]}'
    return response


@router.get(RUN_DETAIL)
async def get_import(request: Request, run_id: UUID, session: BatchImporter):
    async with brand_connection(request) as connection:
        run = await read_run(connection, run_id, session.user_id)
    return version_response(request, run_response(run))


@router.get(f"{RUN_DETAIL}/rows")
async def get_import_rows(request: Request, run_id: UUID, query: Annotated[BulkRowsQuery, Query()], session: BatchImporter):
    async with brand_connection(request) as connection:
        data = await list_run_rows(connection, run_id, session.user_id, query.page, query.page_size)
    return success(request, data)


@router.post(f"{RUN_DETAIL}/confirm")
async def post_import_confirm(request: Request, run_id: UUID, body: BulkConfirm, session: BatchImporter):
    key = require_idempotency_key(request, "确认批量录入")
    expected = require_version(request)
    async with brand_connection(request) as connection, connection.transaction():
        data = await confirm_run(
            connection, run_id, session, request.state.request_id, key, expected, body.validation_digest,
        )
    return version_response(request, data)
