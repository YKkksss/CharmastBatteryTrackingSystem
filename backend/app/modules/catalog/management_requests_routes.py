from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Body, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.config import ManagementRequestType
from app.errors import ApiError
from app.modules.auth.permissions import check_pages, is_admin, lock_permissions, require_page
from app.modules.auth.repository import StaffSession
from app.modules.auth.routes import require_staff
from app.modules.catalog.brand_support import (
    brand_connection, match_version, require_brand_admin, require_idempotency_key,
    require_version, validate_display_text, version_response,
)
from app.modules.catalog.brand_domain_routes import DomainCreate, DomainPatch
from app.modules.catalog.brands import BrandCreate, BrandPatch
from app.modules.catalog.management_requests import (
    decide_request, list_requests, mark_applied, read_request, submit_request, withdraw_request,
)
from app.responses import success


router = APIRouter(prefix="/api/v1/admin-change-requests", tags=["管理变更申请"])
Staff = Annotated[StaffSession, Depends(require_staff)]
Administrator = Annotated[StaffSession, Depends(require_brand_admin)]
ReviewPage = Depends(require_page("page.reviews"))
TARGET_PAGES = {
    "domain_create": "page.sites", "domain_update": "page.sites", "model": "page.models",
    "batch": "page.batches", "file": "page.files", "file_version": "page.files",
}
RequestState = Literal["pending", "approved", "rejected", "applied", "conflict", "withdrawn"]


class Submission(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=1, max_length=2000)

    @field_validator("reason", mode="before")
    @classmethod
    def clean_reason(cls, value: object) -> object:
        return validate_display_text(value, "\n\r\t") if isinstance(value, str) else value


class CreateBrandRequest(Submission):
    request_type: Literal["brand_create"]
    brand: BrandCreate


class UpdateBrandRequest(Submission):
    target_version: int | None = Field(default=None, ge=1)
    request_type: Literal["brand_update"]
    brand_id: UUID
    changes: BrandPatch


class DeleteBrandRequest(Submission):
    target_version: int | None = Field(default=None, ge=1)
    request_type: Literal["brand_delete"]
    brand_id: UUID


class ManualRequest(Submission):
    target_kind: Literal["domain_create", "domain_update", "model", "batch", "file", "file_version"] | None = None
    target_id: UUID | None = None
    target_version: int | None = Field(default=None, ge=1)
    binding: DomainCreate | DomainPatch | None = None

    @model_validator(mode="after")
    def validate_target(self):
        if self.target_kind is None:
            if self.target_id or self.target_version or self.binding:
                raise ValueError("申请对象类型不完整。")
            return self
        if not self.brand_id and self.target_kind not in ("file", "file_version"):
            raise ValueError("请选择所属品牌。")
        if self.target_kind == "domain_create":
            if self.request_type != "domain_change" or not isinstance(self.binding, DomainCreate) or self.target_id:
                raise ValueError("新增绑定参数不完整。")
        elif not self.target_id or not self.target_version:
            raise ValueError("缺少目标或版本。")
        elif self.target_kind == "domain_update":
            if self.request_type != "domain_change" or not isinstance(self.binding, DomainPatch):
                raise ValueError("域名变更参数不完整。")
        elif self.request_type != "formal_delete" or self.binding or len(self.reason) > 500:
            raise ValueError("删除申请须说明删除对象，理由限 500 字。")
        return self

    request_type: Literal["domain_change", "security_change", "member_change", "formal_delete"]
    brand_id: UUID | None = None
    target_label: str = Field(min_length=1, max_length=200)
    current_description: str | None = Field(default=None, max_length=2000)
    proposed_description: str = Field(min_length=1, max_length=2000)

    @field_validator("target_label", mode="before")
    @classmethod
    def clean_target(cls, value: object) -> object:
        return validate_display_text(value) if isinstance(value, str) else value

    @field_validator("current_description", "proposed_description", mode="before")
    @classmethod
    def clean_text(cls, value: object) -> object:
        return validate_display_text(value, "\n\r\t") if isinstance(value, str) else value


ChangeSubmission = Annotated[
    CreateBrandRequest | UpdateBrandRequest | DeleteBrandRequest | ManualRequest,
    Body(discriminator="request_type"),
]


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["approve", "reject"]
    note: str | None = Field(default=None, max_length=2000)

    @field_validator("note", mode="before")
    @classmethod
    def clean_note(cls, value: object) -> object:
        return (validate_display_text(value, "\n\r\t") or None) if isinstance(value, str) else value

    @model_validator(mode="after")
    def require_reason(self):
        if self.decision == "reject" and not self.note:
            raise ValueError("请填写退回理由。")
        return self


class Application(BaseModel):
    model_config = ConfigDict(extra="forbid")
    note: str = Field(min_length=1, max_length=2000)

    @field_validator("note", mode="before")
    @classmethod
    def clean_note(cls, value: object) -> object:
        return validate_display_text(value, "\n\r\t") if isinstance(value, str) else value


@router.get("", dependencies=[ReviewPage])
async def index(
    request: Request,
    session: Staff,
    page: Annotated[int, Query(ge=1, le=2_147_483_647)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    request_type: ManagementRequestType | None = None,
    brand_id: UUID | None = None,
    state: RequestState | None = None,
    mine: bool = False,
):
    async with brand_connection(request) as connection:
        result = await list_requests(
            connection, session, page=page, page_size=page_size,
            brand_id=brand_id, request_type=request_type, state=state, mine=mine,
        )
    return success(request, {**result, "enabled_types": sorted(request.app.state.settings.management_request_types)})


@router.get("/active")
async def active(request: Request, session: Staff, brand_id: UUID | None = None):
    check_pages(session, "page.reviews", "page.brands", *TARGET_PAGES.values())
    review_access = "page.reviews" in session.pages
    targets = [kind for kind, page in TARGET_PAGES.items() if page in session.pages]
    async with brand_connection(request) as connection:
        cursor = await connection.execute("""
            SELECT CASE WHEN applicant_id = %s OR %s THEN id END, brand_id, request_type, target_kind, target_id
            FROM public.management_change_requests
            WHERE state IN ('pending', 'approved') AND (brand_id IS NOT NULL OR target_id IS NOT NULL)
                AND (%s::uuid IS NULL OR brand_id = %s)
                AND ((request_type IN ('brand_delete','brand_update') AND %s)
                     OR (target_kind IS NOT NULL AND (%s OR target_kind = ANY(%s::text[]))))
        """, (session.user_id, is_admin(session.role), brand_id, brand_id,
              review_access or "page.brands" in session.pages, review_access, targets))
        rows = await cursor.fetchall()
    return success(request, [
        dict(zip(("id", "brand_id", "request_type", "target_kind", "target_id"), row)) for row in rows
    ])


@router.post("", status_code=201)
async def create(request: Request, body: ChangeSubmission, session: Staff):
    if isinstance(body, ManualRequest):
        if body.target_kind:
            check_pages(session, "page.reviews", TARGET_PAGES[body.target_kind])
        else:
            check_pages(session, "page.reviews")
    else:
        check_pages(session, "page.reviews", "page.brands")
    key = require_idempotency_key(request, "提交管理变更申请")
    async with brand_connection(request) as connection, connection.transaction():
        await lock_permissions(connection, session)
        record = await submit_request(
            connection, body, session, key, request.state.request_id, request.app.state.settings.management_request_types,
        )
    response = version_response(request, record, status_code=201)
    response.headers["Location"] = f"/api/v1/admin-change-requests/{record['id']}"
    return response


@router.get("/{request_id}", dependencies=[ReviewPage])
async def detail(request: Request, request_id: UUID, session: Staff):
    async with brand_connection(request) as connection:
        record = await read_request(connection, request_id, session)
    return version_response(request, record)


def check_processing(record, session, expected, state):
    if record["applicant_id"] == session.user_id:
        raise ApiError(403, "MANAGEMENT_REQUEST_SELF_REVIEW", "申请人不能处理自己的管理变更申请。")
    match_version(expected, record["version"])
    if record["state"] != state:
        raise ApiError(409, "MANAGEMENT_REQUEST_ALREADY_PROCESSED", "该申请当前不可执行此操作，请刷新查看处理结果。")


@router.post("/{request_id}/decision", dependencies=[ReviewPage])
async def decision(request: Request, request_id: UUID, body: Decision, session: Administrator):
    expected = require_version(request)
    async with brand_connection(request) as connection, connection.transaction():
        await lock_permissions(connection, session)
        record = await read_request(connection, request_id, session, locked=True)
        check_processing(record, session, expected, "pending")
        result = await decide_request(connection, record, body, session, request.state.request_id)
    return version_response(request, result)


@router.post("/{request_id}/apply", dependencies=[ReviewPage])
async def apply(request: Request, request_id: UUID, body: Application, session: Administrator):
    expected = require_version(request)
    async with brand_connection(request) as connection, connection.transaction():
        await lock_permissions(connection, session)
        record = await read_request(connection, request_id, session, locked=True)
        check_processing(record, session, expected, "approved")
        result = await mark_applied(connection, record, body.note, session, request.state.request_id)
    return version_response(request, result)


@router.post("/{request_id}/withdraw", dependencies=[ReviewPage])
async def withdraw(request: Request, request_id: UUID, session: Staff):
    expected = require_version(request)
    async with brand_connection(request) as connection, connection.transaction():
        await lock_permissions(connection, session)
        record = await read_request(connection, request_id, session, locked=True)
        if record["applicant_id"] != session.user_id:
            raise ApiError(403, "ACCESS_DENIED", "只能撤回本人的申请。")
        match_version(expected, record["version"])
        if record["state"] != "pending":
            raise ApiError(409, "MANAGEMENT_REQUEST_ALREADY_PROCESSED", "申请已处理，无法撤回。")
        result = await withdraw_request(connection, record, session, request.state.request_id)
    return version_response(request, result)
