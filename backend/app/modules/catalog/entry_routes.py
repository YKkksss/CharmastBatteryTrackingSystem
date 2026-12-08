from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response

from app.modules.auth.repository import StaffSession
from app.modules.auth.routes import require_staff
from app.modules.catalog.batch_attachments import BatchAttachmentsWrite, read_batch_attachments, save_batch_attachments
from app.modules.catalog.batch_deletion import DeleteTestBatch, delete_test_batch, preview_test_batch_deletion
from app.modules.catalog.brand_support import (
    brand_connection, require_brand_admin, require_idempotency_key, require_version, version_response,
)
from app.modules.catalog.entry_repository import (
    BATCH, MODEL, VARIANT, Entry, create_catalog_entry, create_model_batches, dashboard_summary, fetch_entry, list_batches, list_entries,
    list_models, list_owners, read_batch_defaults, read_model_defaults, update_catalog_entry, update_model_defaults,
)
from app.modules.catalog.entry_schemas import (
    BatchCreate, BatchPatch, BatchQuery, ModelBatchCreate, ModelCreate, ModelDefaultsPatch, ModelPatch, NamedQuery, PageQuery,
    VariantCreate, VariantPatch,
)
from app.modules.catalog.model_copy import duplicate_model
from app.modules.catalog.model_deletion import delete_model
from app.responses import success


router = APIRouter(prefix="/api/v1", dependencies=[Depends(require_staff)])
Staff = Annotated[StaffSession, Depends(require_staff)]
Admin = Annotated[StaffSession, Depends(require_brand_admin)]
MODELS = "/brands/{brand_id}/models"
MODEL_DETAIL = f"{MODELS}/{{model_id}}"
VARIANTS = f"{MODEL_DETAIL}/variants"
VARIANT_DETAIL = f"{VARIANTS}/{{variant_id}}"
BATCHES = "/brands/{brand_id}/batches"
BATCH_DETAIL = f"{BATCHES}/{{batch_id}}"


async def read_list(
    request: Request, entry: Entry, brand_id: UUID, query: NamedQuery, parent_id: UUID | None = None,
):
    async with brand_connection(request) as connection:
        data = await list_entries(connection, entry, brand_id, query, parent_id)
    return success(request, data)


async def read_entry(
    request: Request, entry: Entry, brand_id: UUID, entry_id: UUID, parent_id: UUID | None = None,
):
    async with brand_connection(request) as connection:
        data = await fetch_entry(connection, entry, brand_id, entry_id, parent_id)
    return version_response(request, data)


async def add_entry(
    request: Request, entry: Entry, brand_id: UUID, body: ModelCreate | VariantCreate | BatchCreate,
    session: StaffSession, parent_id: UUID | None = None,
):
    key = require_idempotency_key(request, "新增建档")
    async with brand_connection(request) as connection, connection.transaction():
        data = await create_catalog_entry(
            connection, entry, brand_id, body, session, request.state.request_id, key, parent_id,
        )
    response = version_response(request, data, status_code=201)
    response.headers["Location"] = f'{request.url.path}/{data["id"]}'
    return response


async def edit_entry(
    request: Request, entry: Entry, brand_id: UUID, entry_id: UUID,
    body: ModelPatch | VariantPatch | BatchPatch, session: StaffSession, parent_id: UUID | None = None,
):
    expected = require_version(request)
    async with brand_connection(request) as connection, connection.transaction():
        data = await update_catalog_entry(
            connection, entry, brand_id, entry_id, body, expected, session, request.state.request_id, parent_id,
        )
    return version_response(request, data)


@router.get("/dashboard/summary")
async def get_dashboard_summary(request: Request):
    async with brand_connection(request) as connection:
        data = await dashboard_summary(connection)
    return success(request, data)


@router.get("/catalog/owners")
async def get_owners(request: Request, query: Annotated[PageQuery, Query()]):
    async with brand_connection(request) as connection:
        data = await list_owners(connection, query)
    return success(request, data)


@router.get(MODELS)
async def get_models(request: Request, brand_id: UUID, query: Annotated[NamedQuery, Query()]):
    return await read_list(request, MODEL, brand_id, query)


@router.get("/catalog/models")
async def get_catalog_models(request: Request, query: Annotated[NamedQuery, Query()]):
    async with brand_connection(request) as connection:
        data = await list_models(connection, query)
    return success(request, data)


@router.post(MODELS, status_code=201)
async def post_model(request: Request, brand_id: UUID, body: ModelCreate, session: Staff):
    return await add_entry(request, MODEL, brand_id, body, session)


@router.get(MODEL_DETAIL)
async def get_model(request: Request, brand_id: UUID, model_id: UUID):
    return await read_entry(request, MODEL, brand_id, model_id)


@router.patch(MODEL_DETAIL)
async def patch_model(request: Request, brand_id: UUID, model_id: UUID, body: ModelPatch, session: Staff):
    return await edit_entry(request, MODEL, brand_id, model_id, body, session)


@router.delete(MODEL_DETAIL, status_code=204)
async def delete_catalog_model(request: Request, brand_id: UUID, model_id: UUID, session: Admin):
    expected = require_version(request)
    async with brand_connection(request) as connection, connection.transaction():
        blocked = await delete_model(connection, brand_id, model_id, expected, session, request.state.request_id)
    if blocked is not None:
        raise blocked
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


@router.post(f"{MODEL_DETAIL}/copy", status_code=201)
async def post_model_copy(request: Request, brand_id: UUID, model_id: UUID, session: Staff):
    key = require_idempotency_key(request, "复制型号")
    async with brand_connection(request) as connection, connection.transaction():
        data = await duplicate_model(connection, brand_id, model_id, session, request.state.request_id, key)
    response = version_response(request, data, status_code=201)
    response.headers["Location"] = request.url_for("get_model", brand_id=brand_id, model_id=data["id"]).path
    return response


@router.get(f"{MODEL_DETAIL}/default-basics")
async def get_model_defaults(request: Request, brand_id: UUID, model_id: UUID):
    async with brand_connection(request) as connection:
        data = await read_model_defaults(connection, brand_id, model_id)
    return version_response(request, data)


@router.patch(f"{MODEL_DETAIL}/default-basics")
async def patch_model_defaults(
    request: Request, brand_id: UUID, model_id: UUID, body: ModelDefaultsPatch, session: Staff,
):
    version = require_version(request)
    async with brand_connection(request) as connection, connection.transaction():
        data = await update_model_defaults(
            connection, brand_id, model_id, body.basic_info.values_for_draft(),
            version, session, request.state.request_id,
        )
    return version_response(request, data)


@router.get(VARIANTS)
async def get_variants(request: Request, brand_id: UUID, model_id: UUID, query: Annotated[NamedQuery, Query()]):
    return await read_list(request, VARIANT, brand_id, query, model_id)


@router.post(VARIANTS, status_code=201)
async def post_variant(request: Request, brand_id: UUID, model_id: UUID, body: VariantCreate, session: Staff):
    return await add_entry(request, VARIANT, brand_id, body, session, model_id)


@router.get(VARIANT_DETAIL)
async def get_variant(request: Request, brand_id: UUID, model_id: UUID, variant_id: UUID):
    return await read_entry(request, VARIANT, brand_id, variant_id, model_id)


@router.patch(VARIANT_DETAIL)
async def patch_variant(
    request: Request, brand_id: UUID, model_id: UUID, variant_id: UUID, body: VariantPatch, session: Staff,
):
    return await edit_entry(request, VARIANT, brand_id, variant_id, body, session, model_id)


@router.get(f"{VARIANT_DETAIL}/batch-defaults")
async def get_batch_defaults(request: Request, brand_id: UUID, model_id: UUID, variant_id: UUID):
    async with brand_connection(request) as connection:
        data = await read_batch_defaults(connection, brand_id, model_id, variant_id)
    return success(request, data)


@router.get(f"{MODEL_DETAIL}/batch-defaults")
async def get_model_batch_defaults(request: Request, brand_id: UUID, model_id: UUID):
    async with brand_connection(request) as connection:
        data = await read_batch_defaults(connection, brand_id, model_id)
    return success(request, data)


@router.get(BATCHES)
async def get_batches(request: Request, brand_id: UUID, query: Annotated[BatchQuery, Query()]):
    async with brand_connection(request) as connection:
        data = await list_batches(connection, query, brand_id)
    return success(request, data)


@router.get("/catalog/batches")
async def get_catalog_batches(request: Request, query: Annotated[BatchQuery, Query()]):
    async with brand_connection(request) as connection:
        data = await list_batches(connection, query)
    return success(request, data)


@router.post(BATCHES, status_code=201)
async def post_batch(request: Request, brand_id: UUID, body: BatchCreate, session: Staff):
    return await add_entry(request, BATCH, brand_id, body, session)


@router.post(f"{MODEL_DETAIL}/batches", status_code=201)
async def post_model_batches(request: Request, brand_id: UUID, model_id: UUID, body: ModelBatchCreate, session: Staff):
    key = require_idempotency_key(request, "批量建档")
    async with brand_connection(request) as connection, connection.transaction():
        result = await create_model_batches(connection, brand_id, model_id, body, session, request.state.request_id, key)
    return success(request, result, status_code=201)


@router.get(BATCH_DETAIL)
async def get_batch(request: Request, brand_id: UUID, batch_id: UUID):
    return await read_entry(request, BATCH, brand_id, batch_id)


@router.patch(BATCH_DETAIL)
async def patch_batch(request: Request, brand_id: UUID, batch_id: UUID, body: BatchPatch, session: Staff):
    return await edit_entry(request, BATCH, brand_id, batch_id, body, session)


@router.get(f"{BATCH_DETAIL}/draft/attachments")
async def get_batch_attachments(request: Request, brand_id: UUID, batch_id: UUID):
    async with brand_connection(request) as connection:
        data = await read_batch_attachments(connection, brand_id, batch_id)
    return version_response(request, data)


@router.put(f"{BATCH_DETAIL}/draft/attachments")
async def put_batch_attachments(request: Request, brand_id: UUID, batch_id: UUID, body: BatchAttachmentsWrite, session: Staff):
    expected = require_version(request)
    async with brand_connection(request) as connection, connection.transaction():
        data = await save_batch_attachments(
            connection, brand_id, batch_id, body, expected, session, request.state.request_id,
        )
    return version_response(request, data)


@router.get(f"{BATCH_DETAIL}/delete-test", dependencies=[Depends(require_brand_admin)])
async def get_test_batch_delete_eligibility(request: Request, brand_id: UUID, batch_id: UUID):
    async with brand_connection(request) as connection:
        eligibility = await preview_test_batch_deletion(connection, brand_id, batch_id)
    return version_response(request, eligibility)


@router.post(f"{BATCH_DETAIL}/delete-test", status_code=204)
async def post_delete_test_batch(request: Request, brand_id: UUID, batch_id: UUID, body: DeleteTestBatch, session: Admin):
    key = require_idempotency_key(request, "删除测试批次")
    expected = require_version(request)
    async with brand_connection(request) as connection, connection.transaction():
        blocked = await delete_test_batch(connection, brand_id, batch_id, body, expected, key, session, request.state.request_id)
    if blocked is not None:
        raise blocked
    return Response(status_code=204, headers={"Cache-Control": "no-store"})
