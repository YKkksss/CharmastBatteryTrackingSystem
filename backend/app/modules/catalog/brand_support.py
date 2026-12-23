import re
from contextlib import asynccontextmanager
from unicodedata import category
from uuid import UUID

import psycopg
from fastapi import Depends, Request
from fastapi.encoders import jsonable_encoder
from psycopg.types.json import Jsonb
from psycopg_pool import PoolTimeout

from app.errors import ApiError
from app.modules.auth.permissions import is_admin
from app.modules.auth.repository import StaffSession
from app.modules.auth.routes import require_staff
from app.responses import success


VERSION_PATTERN = re.compile(r'"[1-9][0-9]{0,18}"')
IDEMPOTENCY_KEY_PATTERN = re.compile(r"[A-Za-z0-9._:-]{1,128}")


@asynccontextmanager
async def brand_connection(request: Request):
    try:
        async with request.app.state.database.pool.connection() as connection:
            yield connection
    except psycopg.errors.CheckViolation as error:
        if error.diag.message_primary == "该品牌正在申请删除，暂不能新增型号或绑定域名。":
            raise ApiError(409, "BRAND_DELETE_PENDING", error.diag.message_primary) from None
        raise
    except (psycopg.OperationalError, PoolTimeout):
        raise ApiError(503, "SERVICE_UNAVAILABLE", "数据库暂时不可用，请稍后重试。") from None


def brand_access_denied() -> ApiError:
    return ApiError(403, "ACCESS_DENIED", "只有管理员能维护品牌资料。")


async def require_brand_admin(session: StaffSession = Depends(require_staff)) -> StaffSession:
    if not is_admin(session.role):
        raise brand_access_denied()
    return session


async def lock_brand_admin(connection, session: StaffSession) -> None:
    if not is_admin(session.role):
        raise brand_access_denied()
    result = await connection.execute("""
        SELECT id FROM public.app_users
        WHERE id = %s AND role = %s AND status = 'active' AND auth_version = %s
        FOR SHARE
    """, (session.user_id, session.role, session.auth_version))
    if await result.fetchone() is None:
        raise brand_access_denied()


async def write_brand_audit(
    connection,
    request_id: str,
    session: StaffSession,
    brand_id: UUID | None,
    *,
    action: str,
    object_kind: str,
    object_id: UUID,
    changes: dict,
    outcome: str = "success",
    reason: str | None = None,
) -> None:
    await connection.execute("""
        INSERT INTO public.audit_events
            (occurred_at, actor_id, actor_kind, actor_snapshot, brand_id, object_kind, object_id,
             action, outcome, changes, reason, correlation_id)
        VALUES (clock_timestamp(), %s, 'employee', %s, %s, %s, %s, %s, %s, %s, %s, %s)
    """, (
        session.user_id, session.display_name, brand_id, object_kind, str(object_id), action,
        outcome, Jsonb(jsonable_encoder(changes)), reason, UUID(request_id),
    ))


def version_response(request: Request, data: dict, *, status_code: int = 200):
    response = success(request, data, status_code=status_code)
    response.headers["ETag"] = f'"{data["version"]}"'
    return response


def require_version(request: Request) -> int:
    values = request.headers.getlist("if-match")
    if not values:
        raise ApiError(428, "PRECONDITION_REQUIRED", "请重新读取资料并提交当前版本。")
    if len(values) != 1 or not VERSION_PATTERN.fullmatch(values[0]):
        raise ApiError(400, "BAD_REQUEST", "If-Match 须为单个强版本标记。")
    return int(values[0][1:-1])


def match_version(expected: int, current: int) -> None:
    if expected != current:
        raise ApiError(
            412, "VERSION_MISMATCH", "资料已更新，请重新加载并核对你的修改。",
            details={"current_version": current}, headers={"ETag": f'"{current}"'},
        )


def require_idempotency_key(request: Request, operation: str = "新增品牌") -> str:
    values = request.headers.getlist("idempotency-key")
    if not values:
        raise ApiError(400, "IDEMPOTENCY_KEY_REQUIRED", f"{operation}需要提供幂等键。")
    if len(values) != 1 or not IDEMPOTENCY_KEY_PATTERN.fullmatch(values[0]):
        raise ApiError(400, "BAD_REQUEST", "Idempotency-Key 格式无效。")
    return values[0]


def brand_not_found() -> ApiError:
    return ApiError(404, "RESOURCE_NOT_FOUND", "品牌工作区不存在。")


def validate_display_text(value: str, allowed_whitespace: str = "") -> str:
    for character in value:
        if character not in allowed_whitespace and category(character) in {"Cc", "Cf", "Cs", "Zl", "Zp"}:
            raise ValueError("文字包含无法存储的字符。")
    return value.strip()
