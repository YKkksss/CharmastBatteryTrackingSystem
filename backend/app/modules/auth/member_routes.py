from asyncio import to_thread
from datetime import datetime, timezone
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator, model_validator

from app.errors import ApiError
from app.modules.auth.platform_policy import load_policy
from app.modules.auth.permissions import (
    OPERATION_PERMISSIONS, PAGE_PERMISSIONS, check_managed_role, check_pages, is_admin,
)
from app.modules.auth.repository import (
    personal_profile, revoke_other_session,
    StaffSession, change_password, create_member, find_account, list_members, permission_view, read_member_permissions,
    reserve_credential_attempt, reset_member_password, update_member_access, update_member_permissions,
)
from app.modules.auth.routes import (
    UsernameBody, auth_connection, auth_context, auth_cookie_names, clear_cookie, password_slots, require_staff,
    validate_password_text,
)
from app.modules.auth.security import (
    NEW_PASSWORD_MAX_LENGTH, NEW_PASSWORD_MIN_LENGTH, cookie_digest, hash_password, verify_password,
)
from app.responses import success


router = APIRouter(prefix="/api/v1", tags=["成员管理"])
Role = Literal["admin", "editor"]
Status = Literal["active", "disabled", "invited"]
Staff = Annotated[StaffSession, Depends(require_staff)]


def validate_new_password(value: str) -> str:
    if not value.strip():
        raise ValueError("密码不能只含空白字符。")
    return validate_password_text(value)


NewPassword = Annotated[
    str, Field(min_length=NEW_PASSWORD_MIN_LENGTH, max_length=NEW_PASSWORD_MAX_LENGTH), AfterValidator(validate_new_password),
]
CurrentPassword = Annotated[str, Field(min_length=1, max_length=1024), AfterValidator(validate_password_text)]


class MemberQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    q: str = Field(default="", max_length=120)
    role: Role | Literal["super_admin"] | None = None
    status: Status | None = None
    page: int = Field(default=1, ge=1, le=1_000_000)
    page_size: int = Field(default=20, ge=1, le=100)

    @field_validator("q")
    @classmethod
    def normalize_search(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("查询关键字包含无效字符。")
        return value.strip()

    @field_validator("page_size")
    @classmethod
    def validate_page_size(cls, value: int) -> int:
        if value not in {10, 20, 50, 100}:
            raise ValueError("每页数量只支持 10、20、50、100。")
        return value


class CreateMemberBody(UsernameBody):
    password: NewPassword = Field(repr=False)
    role: Role = "editor"


class UpdatePermissionsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int = Field(ge=1, strict=True)
    permissions: list[str] = Field(max_length=len(OPERATION_PERMISSIONS))
    pages: list[str] | None = Field(default=None, max_length=len(PAGE_PERMISSIONS))

    @field_validator("permissions")
    @classmethod
    def validate_permissions(cls, items: list[str]) -> list[str]:
        if len(set(items)) != len(items) or any(item not in OPERATION_PERMISSIONS for item in items):
            raise ValueError("权限包含无效或重复的操作。")
        return items

    @field_validator("pages")
    @classmethod
    def validate_pages(cls, items: list[str] | None) -> list[str] | None:
        if items is not None and (len(set(items)) != len(items) or any(item not in PAGE_PERMISSIONS for item in items)):
            raise ValueError("权限包含无效或重复的页面。")
        return items


class UpdateAccessBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int = Field(ge=1, strict=True)
    role: Role
    status: Literal["active", "disabled"]


class ResetPasswordBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    password: NewPassword = Field(repr=False)


class ChangePasswordBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    current_password: CurrentPassword = Field(repr=False)
    new_password: NewPassword = Field(repr=False)

    @model_validator(mode="after")
    def require_different_password(self):
        if self.current_password == self.new_password:
            raise ValueError("新密码须与当前密码不同。")
        return self


def require_admin_page(page: str):
    async def dependency(session: Staff) -> StaffSession:
        if not is_admin(session.role):
            raise ApiError(403, "ACCESS_DENIED", "只有管理员可以执行此操作。")
        check_pages(session, page)
        return session
    return dependency


require_member_admin = require_admin_page("page.members")
Admin = Annotated[StaffSession, Depends(require_admin_page("page.members"))]
SettingsAdmin = Annotated[StaffSession, Depends(require_admin_page("page.settings"))]
require_audit_admin = require_admin_page("page.audit")
AuditAdmin = Annotated[StaffSession, Depends(require_audit_admin)]


@router.get("/team/users")
async def get_members(request: Request, query: Annotated[MemberQuery, Query()], _session: Admin) -> Response:
    async with auth_connection(request) as connection:
        data = await list_members(connection, query.q, query.role, query.status, query.page, query.page_size)
    return success(request, data)


@router.post("/team/users", status_code=201)
async def post_member(request: Request, body: CreateMemberBody, session: Admin) -> Response:
    check_managed_role(session.role, body.role)
    async with auth_connection(request) as connection:
        (await load_policy(connection)).validate_password(body.password)
    async with password_slots(request):
        password_hash = await to_thread(hash_password, body.password)
    async with auth_connection(request) as connection:
        member = await create_member(
            connection, session, body.username, body.role, password_hash, UUID(request.state.request_id),
        )
    return success(request, member, status_code=201)


@router.get("/team/users/{member_id}/permissions")
async def get_member_permissions(request: Request, member_id: UUID, session: Admin) -> Response:
    async with auth_connection(request) as connection:
        member = await read_member_permissions(connection, member_id)
    check_managed_role(session.role, member["role"])
    return success(request, permission_view(session, member))


@router.put("/team/users/{member_id}/permissions")
async def put_member_permissions(request: Request, member_id: UUID, body: UpdatePermissionsBody, session: Admin) -> Response:
    async with auth_connection(request) as connection:
        updated = await update_member_permissions(
            connection, session, member_id, body.permissions, body.version, UUID(request.state.request_id), pages=body.pages,
        )
    return success(request, updated)


@router.patch("/team/users/{member_id}/access")
async def patch_member_access(request: Request, member_id: UUID, body: UpdateAccessBody, session: Admin) -> Response:
    async with auth_connection(request) as connection:
        updated = await update_member_access(
            connection, session, member_id, body.role, body.status, body.version, UUID(request.state.request_id),
        )
    return success(request, updated)


@router.post("/team/users/{member_id}/reset-password", status_code=204)
async def post_member_password_reset(request: Request, member_id: UUID, body: ResetPasswordBody, session: Admin) -> Response:
    if member_id == session.user_id:
        raise ApiError(409, "USE_CHANGE_PASSWORD", "请通过个人设置修改自己的密码。")
    async with auth_connection(request) as connection:
        (await load_policy(connection)).validate_password(body.password)
    async with password_slots(request):
        password_hash = await to_thread(hash_password, body.password)
    async with auth_connection(request) as connection:
        await reset_member_password(connection, session, member_id, password_hash, UUID(request.state.request_id))
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


@router.get("/me/profile")
async def get_personal_profile(request: Request, session: Staff) -> Response:
    async with auth_connection(request) as connection:
        return success(request, await personal_profile(connection, session))


@router.delete("/me/sessions/{session_id}")
async def end_personal_session(request: Request, session_id: UUID, session: Staff) -> Response:
    async with auth_connection(request) as connection:
        await revoke_other_session(connection, session, session_id, UUID(request.state.request_id))
    return success(request, {"revoked": True})


async def check_current_password(request: Request, session: StaffSession, current_password: str) -> str:
    source = request.client.host if request.client else "unknown"
    async with auth_connection(request) as connection:
        await reserve_credential_attempt(
            connection, datetime.now(timezone.utc), f"change-password:ip:{cookie_digest(source).hex()}",
            f"change-password:account:{session.user_id}", password_change=True,
        )
        account = await find_account(connection, session.username)
    if (account is None or account.id != session.user_id or account.status != "active"
            or account.role != session.role or account.auth_version != session.auth_version or not account.password_hash):
        raise ApiError(401, "SESSION_EXPIRED", "登录会话已失效，请重新登录。")
    async with password_slots(request):
        if not await to_thread(verify_password, current_password, account.password_hash):
            raise ApiError(403, "CURRENT_PASSWORD_INVALID", "当前密码不正确。")
    return account.password_hash


@router.post("/me/password", status_code=204)
async def post_password(request: Request, body: ChangePasswordBody, session: Staff) -> Response:
    _, secure = auth_context(request, require_header=True)
    current_hash = await check_current_password(request, session, body.current_password)
    async with auth_connection(request) as connection:
        (await load_policy(connection)).validate_password(body.new_password)
    async with password_slots(request):
        new_hash = await to_thread(hash_password, body.new_password)
    async with auth_connection(request) as connection:
        await change_password(connection, session, current_hash, new_hash, UUID(request.state.request_id))
    response = Response(status_code=204, headers={"Cache-Control": "no-store"})
    session_cookie, preauth_cookie = auth_cookie_names(request, secure)
    clear_cookie(response, session_cookie, secure)
    clear_cookie(response, preauth_cookie, secure)
    return response
