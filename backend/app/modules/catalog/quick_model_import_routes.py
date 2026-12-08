from collections import defaultdict
from hashlib import sha256
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import Field, StrictBool, StringConstraints, ValidationError, model_validator

from app.errors import ApiError
from app.modules.auth.permissions import check_permissions, lock_permissions, require_page
from app.modules.auth.repository import StaffSession
from app.modules.catalog.brand_support import brand_connection, require_idempotency_key
from app.modules.catalog.entry_repository import store_catalog_create_request
from app.modules.catalog.entry_schemas import EntryInput, EntryText, ModelCreate
from app.modules.catalog.identity import production_host
from app.modules.catalog.model_import_parser import MAX_SHEET_ROWS, key_text, quick_import_cells
from app.modules.catalog.model_import_routes import (
    MAX_ITEMS, ModelImporter, active_import_brands, import_replay, read_import_catalog, read_selection,
    read_workbooks, require_valid_import, resolve_import_brand, save_import_model,
)
from app.modules.catalog.model_qr_repository import read_qr_domain
from app.modules.catalog.product_templates import ContentEdit
from app.responses import success


router = APIRouter(prefix="/api/v1", tags=["快速建档"], dependencies=[Depends(require_page("page.models"))])


class QuickModelImportItem(EntryInput):
    filename: Annotated[str, StringConstraints(min_length=1, max_length=255)]
    sheet: Annotated[str, StringConstraints(min_length=1, max_length=128)]
    column: Annotated[str, StringConstraints(pattern=r"^(?:[B-Z]|[A-Z]{2,3})$")] | None = Field(
        default=None, exclude_if=lambda value: value is None,
    )
    row: Annotated[int, Field(strict=True, ge=2, le=MAX_SHEET_ROWS)] | None = Field(
        default=None, exclude_if=lambda value: value is None,
    )
    brand_hint: EntryText
    brand_model: EntryText
    brand_id: UUID
    generate_qr: StrictBool

    @model_validator(mode="after")
    def require_one_location(self):
        if (self.row is None) == (self.column is None):
            raise ValueError("请提供一项 Excel 行号或列号。")
        return self

    def source(self) -> dict:
        source = {"filename": self.filename, "sheet": self.sheet}
        if self.row is not None:
            return {**source, "row": self.row}
        return {**source, "column": self.column}


class QuickModelImportSelection(EntryInput):
    items: Annotated[list[QuickModelImportItem], Field(min_length=1, max_length=MAX_ITEMS)]


async def validate_quick_import(connection, rows: list[dict], session: StaffSession):
    brands = await active_import_brands(connection)
    seen = set()
    grouped = defaultdict(list)
    accepted = {}
    for index, row in enumerate(rows):
        expected_brand_id = row.get("brand_id")
        brand_cell, model_cell, _ = quick_import_cells(row)
        hint = row["brand_hint"]
        brand_id = None
        errors = row.setdefault("errors", [])
        row.update(skipped_duplicate=False, planned_qr_count=0, existing_model_id=None)
        if hint:
            if len(hint) > 120:
                errors.append(f"{brand_cell} 品牌须为 1 至 120 位有效文字。")
            else:
                brand_id, _, error = resolve_import_brand(brands, hint, None, cell=f"{brand_cell}")
                if error:
                    errors.append(error)
        if expected_brand_id is not None and brand_id != expected_brand_id:
            errors.append(f"{brand_cell} 品牌归属已变更，请重新预检。")
        elif brand_id is not None:
            row.update(brand_id=brand_id, brand_name=brands.labels[brand_id])
            if row["brand_model"]:
                identity = (brand_id, key_text(row["brand_model"]))
                if identity in seen:
                    row.update(skipped_duplicate=True, errors=[])
                    continue
                seen.add(identity)
            grouped[brand_id].append(index)
        if row["brand_model"]:
            try:
                accepted[index] = ModelCreate(brand_model=row["brand_model"])
            except ValidationError:
                errors.append(f"{model_cell} 品牌型号须为 1 至 120 位有效文字。")
    required = set()
    for brand_id, indexes in grouped.items():
        catalog = await read_import_catalog(
            connection, brand_id, (rows[index]["brand_model"] for index in indexes), include_batches=False,
        )
        domain = await read_qr_domain(connection, brand_id) if any(rows[index]["generate_qr"] for index in indexes) else None
        for index in indexes:
            row = rows[index]
            errors = row["errors"]
            _, model_cell, choice_cell = quick_import_cells(row)
            matches = catalog.models.get(key_text(row["brand_model"]), [])
            existing_id = None
            if len(matches) > 1:
                errors.append(f"{model_cell} 匹配到多个型号，无法确定归属。")
            elif matches:
                existing_id, _, state = matches[0]
                if row["generate_qr"] and state != "active":
                    errors.append(f"{model_cell} 型号已归档，不能生成二维码。")
            row["existing_model_id"] = existing_id
            if row["generate_qr"] and (domain is None or not production_host(domain[1])):
                errors.append(f"{choice_cell} 请先为品牌登记正式扫码子域名。")
            if not errors and index in accepted:
                try:
                    permissions = quick_write_permissions(session, existing_id, row["generate_qr"])
                except ApiError as exc:
                    if exc.code not in {"ACCESS_DENIED", "PAGE_ACCESS_DENIED"}:
                        raise
                    errors.append(exc.message)
                else:
                    required.update(permissions)
                    row["planned_qr_count"] = int(row["generate_qr"])
    return accepted, required


def quick_write_permissions(session: StaffSession, model_id: UUID | None, generate_qr: bool) -> list[str]:
    required = ["model.create"] if model_id is None else []
    if generate_qr:
        required.append("model.qr.create")
    check_permissions(session, *required)
    return required


@router.post("/models/quick-import-preview")
async def post_quick_model_import_preview(request: Request, session: ModelImporter):
    rows, _, files, _, _ = await read_workbooks(request, global_import=True, quick_import=True)
    async with brand_connection(request) as connection:
        await validate_quick_import(connection, rows, session)
    return success(request, {
        "items": rows, "files": files, "planned_qr_count": sum(row["planned_qr_count"] for row in rows),
        "skipped_duplicates": sum(row["skipped_duplicate"] for row in rows),
    })


@router.post("/models/quick-import", status_code=201)
async def post_quick_model_import(request: Request, session: ModelImporter):
    key = require_idempotency_key(request, "快速建档")
    request_key = "model-quick-import:" + sha256(key.encode()).hexdigest()
    body = await read_selection(request, QuickModelImportSelection)
    digest = sha256(b"model-quick-import\0" + body.model_dump_json().encode()).digest()
    proposed_ids = sorted({item.brand_id for item in body.items})
    async with brand_connection(request) as connection, connection.transaction():
        await lock_permissions(connection, session, "model.import")
        await connection.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (
            f"catalog-create:{session.user_id}:{request_key}",
        ))
        existing = await connection.execute("""
            SELECT request_hash, response_data FROM public.catalog_create_requests
            WHERE actor_id = %s AND request_key = %s
        """, (session.user_id, request_key))
        if (replay := import_replay(await existing.fetchone(), digest)) is not None:
            return success(request, replay, status_code=201)

        await connection.execute("""
            SELECT id FROM public.brand_workspaces WHERE id = ANY(%s) ORDER BY id FOR UPDATE
        """, (proposed_ids,))
        rows = [item.model_dump() for item in body.items]
        models, required = await validate_quick_import(connection, rows, session)
        require_valid_import([{**item.source(), "errors": row["errors"]} for item, row in zip(body.items, rows, strict=True)])
        await lock_permissions(connection, session, *sorted(required))
        created = []
        empty_page = ContentEdit(locale="en", basic_info={}, content={}, attachments=[])
        for index, (item, row) in enumerate(zip(body.items, rows, strict=True)):
            if row["skipped_duplicate"]:
                continue
            record = await save_import_model(
                connection, item.brand_id, row["existing_model_id"], models[index], item.source(),
                session, request.state.request_id, f"{request_key}:{index}",
                page=empty_page if item.generate_qr else None,
            )
            created.append({**record, "brand_id": item.brand_id})
        response = {
            "items": created, "total": len(created), "created_qrs": sum("qr_id" in item for item in created),
            "skipped_duplicates": sum(row["skipped_duplicate"] for row in rows),
        }
        await store_catalog_create_request(connection, session.user_id, proposed_ids[0], request_key, digest, response)
    return success(request, response, status_code=201)
