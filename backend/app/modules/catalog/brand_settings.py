from base64 import b64decode
from binascii import Error as Base64Error
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from app.errors import ApiError
from app.modules.auth.permissions import lock_permissions, require_page, require_permission
from app.modules.auth.repository import StaffSession
from app.modules.catalog.brand_profiles import BrandProfilePatch, lock_profile, save_profile_revision
from app.modules.catalog.brand_support import brand_connection, lock_brand_admin, require_brand_admin, require_idempotency_key, version_response
from app.modules.catalog.brands import BrandCreate, BrandPatch, WorkspaceInput, create_brand, update_brand
from app.modules.catalog.identity import validate_brand_code
from app.modules.catalog.logos import LOGO_MEDIA_TYPES, MAX_UPLOAD_BYTES, prepare_logo, read_upload, store_brand_logo


router = APIRouter(dependencies=[Depends(require_page("page.brands")), Depends(require_permission("brand.draft.edit"))])
BrandAdmin = Annotated[StaffSession, Depends(require_brand_admin)]
MAX_LOGO_BASE64_BYTES = 4 * ((MAX_UPLOAD_BYTES + 2) // 3)
MAX_SETTINGS_BYTES = MAX_LOGO_BASE64_BYTES + 32 * 1024


class LogoInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content_type: str = Field(max_length=64)
    data: str = Field(min_length=1, max_length=MAX_LOGO_BASE64_BYTES)

    @field_validator("content_type")
    @classmethod
    def check_content_type(cls, value: str) -> str:
        value = value.strip().lower()
        if value not in LOGO_MEDIA_TYPES:
            raise ValueError("Logo 图片格式不受支持。")
        return value


class PublicProfileInput(BrandProfilePatch):
    public_name: str = Field(min_length=1, max_length=120)


class BrandSettingsInput(WorkspaceInput):
    internal_name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(max_length=2000)
    profile: PublicProfileInput
    logo: LogoInput | None = None

    @model_validator(mode="after")
    def check_logo_change(self):
        if self.logo is not None and "logo_file_id" in self.profile.model_fields_set:
            raise ValueError("上传新 Logo 与修改已有 Logo 引用只能选一项。")
        return self


class BrandSettingsCreate(BrandSettingsInput):
    code: str = Field(min_length=1, max_length=64)

    @field_validator("code")
    @classmethod
    def check_code(cls, value: str) -> str:
        return validate_brand_code(value)


class BrandSettingsUpdate(BrandSettingsInput):
    workspace_version: int = Field(ge=1, le=2**63 - 1, strict=True)
    profile_version: int = Field(ge=1, le=2**63 - 1, strict=True)


async def read_settings[Settings: BrandSettingsInput](request: Request, schema: type[Settings]) -> Settings:
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type != "application/json":
        raise ApiError(415, "UNSUPPORTED_MEDIA_TYPE", "品牌资料保存请求须使用 JSON。")
    payload = await read_upload(request, MAX_SETTINGS_BYTES, "品牌资料超过请求大小限制。", "品牌资料上传未完成，请重试。")
    try:
        return schema.model_validate_json(payload)
    except ValidationError as exc:
        fields = []
        for error in exc.errors(include_input=False, include_context=False, include_url=False):
            path = "/".join(str(part) for part in error["loc"])
            if error["type"] != "extra_forbidden":
                fields.append({"path": f"/{path}" if path else "", "code": error["type"].upper()})
        raise ApiError(422, "VALIDATION_FAILED", "请核对品牌名称、官网、主色和 Logo 后重试。", details={"fields": fields}) from None


async def read_logo(request: Request, logo: LogoInput | None) -> bytes | None:
    if logo is None:
        return None
    try:
        data = b64decode(logo.data, validate=True)
    except (Base64Error, ValueError):
        raise ApiError(422, "VALIDATION_FAILED", "无法读取 Logo，请重新选择图片。") from None
    return await prepare_logo(request, logo.content_type, data)


@router.post("/brands/settings", status_code=201)
async def create_settings(request: Request, session: BrandAdmin):
    request_key = require_idempotency_key(request)
    body = await read_settings(request, BrandSettingsCreate)
    logo_data = await read_logo(request, body.logo)
    workspace = BrandCreate(
        code=body.code, internal_name=body.internal_name or body.profile.public_name, description=body.description,
    )
    async with brand_connection(request) as connection, connection.transaction():
        await lock_brand_admin(connection, session)
        await lock_permissions(connection, session, "brand.draft.edit")
        brand = await create_brand(
            connection, workspace, session, request.state.request_id, request_key,
            initial_profile=body.profile.model_dump(exclude_unset=True), logo_data=logo_data,
        )
    response = version_response(request, brand, status_code=201)
    response.headers["Location"] = f'/api/v1/brands/{brand["id"]}'
    return response


@router.put("/brands/{brand_id}/settings")
async def update_settings(request: Request, brand_id: UUID, session: BrandAdmin):
    body = await read_settings(request, BrandSettingsUpdate)
    logo_data = await read_logo(request, body.logo)
    workspace = BrandPatch(**body.model_dump(include={"internal_name", "description"}, exclude_unset=True))
    updates = body.profile.model_dump(exclude_unset=True)
    async with brand_connection(request) as connection, connection.transaction():
        await lock_brand_admin(connection, session)
        await lock_permissions(connection, session, "brand.draft.edit")
        brand = await update_brand(connection, brand_id, workspace, body.workspace_version, session, request.state.request_id)
        profile = await lock_profile(connection, brand_id, body.profile_version)
        if logo_data is not None:
            updates["logo_file_id"] = await store_brand_logo(connection, brand_id, logo_data, session.user_id)
        saved_profile = await save_profile_revision(connection, profile, updates, session, request.state.request_id)
    return version_response(request, {**brand, "draft_logo_file_id": saved_profile["logo_file_id"]})
