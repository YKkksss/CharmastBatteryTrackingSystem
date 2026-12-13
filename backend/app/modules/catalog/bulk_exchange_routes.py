from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from psycopg.rows import dict_row

from app.errors import ApiError
from app.modules.auth.permissions import require_page
from app.modules.auth.repository import StaffSession
from app.modules.catalog.brand_support import brand_connection, require_idempotency_key, require_version, version_response
from app.modules.catalog.bulk_exchange_codec import exchange_artifact, exchange_template
from app.modules.catalog.bulk_exchange_runs import (
    MAX_UPLOAD_BYTES, access_check, confirm_run, create_run, expired, list_runs, missing_run, read_run,
)
from app.modules.catalog.bulk_schemas import BulkConfirm
from app.modules.catalog.entry_schemas import EntryInput, MonthText, PaginationQuery
from app.responses import success


router = APIRouter(prefix="/api/v1/bulk-exchange", tags=["批量资料导入导出"])
Staff = Annotated[StaffSession, Depends(require_page("page.models", "page.batches", "page.links"))]
Dataset = Literal["products", "batches", "full"]
ExportDataset = Literal["products", "batches", "full", "links"]
FileFormat = Literal["csv", "xlsx"]
Mode = Literal["create_drafts", "update_drafts"]


class ImportParams(EntryInput):
    dataset: Dataset
    format: FileFormat
    mode: Mode = "create_drafts"


class ExportParams(EntryInput):
    dataset: ExportDataset
    format: FileFormat
    brand_id: UUID | None = None
    model_id: UUID | None = None
    manufacture_month: MonthText | None = None
    status: Literal["active", "archived", "draft", "published"] | None = None


def attachment(data: bytes, filename: str, media_type: str) -> Response:
    return Response(data, media_type=media_type, headers={
        "Content-Disposition": f'attachment; filename="{filename}"', "Cache-Control": "private, no-store",
    })


@router.get("/templates/{dataset}")
async def get_template(dataset: Dataset, format: FileFormat, session: Staff, example: bool = False):
    access_check(session, dataset, "import")
    filename, media_type = exchange_artifact(dataset, format)
    return attachment(exchange_template(dataset, format, example=example), f"template-{filename}", media_type)


@router.post("/imports", status_code=202)
async def post_import(request: Request, query: Annotated[ImportParams, Query()], session: Staff):
    access_check(session, query.dataset, "import")
    key = require_idempotency_key(request, "批量资料导入")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_UPLOAD_BYTES:
            raise ApiError(413, "BULK_EXCHANGE_FILE_TOO_LARGE", "导入文件超过 32 MiB，请分批上传。")
        data.extend(chunk)
    if not data:
        raise ApiError(422, "BULK_EXCHANGE_FILE_EMPTY", "请选择有内容的导入文件。")
    async with brand_connection(request) as connection, connection.transaction():
        result = await create_run(
            connection, session, operation="import", dataset=query.dataset, file_format=query.format,
            key=key, request_id=request.state.request_id, mode=query.mode, data=bytes(data),
        )
    return version_response(request, result, status_code=202)


@router.post("/exports", status_code=202)
async def post_export(request: Request, body: ExportParams, session: Staff):
    key = require_idempotency_key(request, "批量资料导出")
    selection = body.model_dump(mode="json", exclude={"format", "dataset"}, exclude_none=True)
    async with brand_connection(request) as connection, connection.transaction():
        result = await create_run(
            connection, session, operation="export", dataset=body.dataset, file_format=body.format,
            key=key, request_id=request.state.request_id, selection=selection,
        )
    return version_response(request, result, status_code=202)


@router.get("/runs")
async def get_runs(request: Request, query: Annotated[PaginationQuery, Query()], session: Staff):
    async with brand_connection(request) as connection:
        data = await list_runs(connection, session.user_id, query.page, query.page_size)
    for item in data["items"]:
        try:
            access_check(session, item["dataset"], item["operation"])
        except ApiError:
            item["artifacts"] = []
    return success(request, data)


@router.get("/runs/{run_id}")
async def get_run(request: Request, run_id: UUID, session: Staff):
    async with brand_connection(request) as connection:
        result = await read_run(connection, run_id, session.user_id)
    access_check(session, result["dataset"], result["operation"])
    return version_response(request, result)


@router.get("/runs/{run_id}/rows")
async def get_rows(request: Request, run_id: UUID, query: Annotated[PaginationQuery, Query()], session: Staff):
    async with brand_connection(request) as connection:
        run = await read_run(connection, run_id, session.user_id)
        access_check(session, run["dataset"], run["operation"])
        async with connection.cursor(row_factory=dict_row) as cursor:
            await cursor.execute("""
                WITH matched AS (
                    SELECT row, ordinality FROM public.bulk_exchange_runs r,
                    jsonb_array_elements(r.row_results) WITH ORDINALITY AS result(row, ordinality)
                    WHERE r.id = %s AND r.expires_at > now() AND row->>'outcome' IN ('invalid', 'duplicate')
                ), selected AS (
                    SELECT * FROM matched ORDER BY ordinality LIMIT %s OFFSET %s
                )
                SELECT (SELECT count(*) FROM matched) AS total,
                       COALESCE(jsonb_agg(row ORDER BY ordinality), '[]') AS items FROM selected
            """, (run_id, query.page_size, (query.page - 1) * query.page_size))
            data = await cursor.fetchone()
    return success(request, {**data, "page": query.page, "page_size": query.page_size})


@router.post("/runs/{run_id}/confirm", status_code=202)
async def post_confirm(request: Request, run_id: UUID, body: BulkConfirm, session: Staff):
    key = require_idempotency_key(request, "确认批量导入")
    version = require_version(request)
    async with brand_connection(request) as connection, connection.transaction():
        result = await confirm_run(
            connection, session, run_id, version, body.validation_digest, key, request.state.request_id,
        )
    return version_response(request, result, status_code=202)


@router.get("/runs/{run_id}/artifacts/{file_id}")
async def get_artifact(request: Request, run_id: UUID, file_id: Literal["data", "errors"], session: Staff):
    async with brand_connection(request) as connection:
        run = await read_run(connection, run_id, session.user_id)
        access_check(session, run["dataset"], run["operation"])
        result = await connection.execute("""
            SELECT f.filename, f.media_type,
                   CASE WHEN f.expires_at > now() THEN f.content END, r.expires_at <= now()
            FROM public.bulk_exchange_runs r
            LEFT JOIN public.bulk_exchange_files f ON f.run_id = r.id AND f.id = %s
            WHERE r.id = %s
        """, (file_id, run_id))
        filename, media_type, data, is_expired = await result.fetchone()
    if is_expired:
        raise expired()
    if data is None:
        raise missing_run()
    return attachment(data, filename, media_type)
