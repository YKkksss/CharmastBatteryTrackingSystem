from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.rows import class_row, dict_row
from psycopg.types.json import Jsonb

from app.errors import ApiError
from app.modules.auth.permissions import (
    OPERATION_PERMISSIONS, PAGE_PERMISSIONS, assigned_permissions, check_managed_role, effective_pages, effective_permissions,
    lock_permissions,
)


AUDIT_SQL = """
    INSERT INTO public.audit_events
        (actor_id, actor_kind, actor_snapshot, object_kind, object_id, action, outcome, correlation_id)
    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
"""
MEMBER_COLUMNS = "id, username, display_name, role, status, created_at, updated_at"


@dataclass(frozen=True, slots=True)
class StaffAccount:
    id: UUID
    username: str
    display_name: str
    role: str
    status: str
    password_hash: str | None
    auth_version: int

    def summary(self) -> dict[str, str | UUID]:
        return {
            "id": self.id,
            "username": self.username,
            "display_name": self.display_name,
            "role": self.role,
            "status": self.status,
        }


@dataclass(frozen=True, slots=True)
class StaffSession:
    id: UUID
    user_id: UUID
    username: str
    display_name: str
    role: str
    status: str
    auth_version: int
    created_at: datetime
    last_seen_at: datetime
    expires_at: datetime
    mfa_verified_at: datetime | None
    operation_permissions: list[str] | None = None
    page_permissions: list[str] | None = None

    @property
    def permissions(self) -> frozenset[str]:
        return effective_permissions(self.role, self.operation_permissions, self.page_permissions)

    @property
    def pages(self) -> frozenset[str]:
        return effective_pages(self.role, self.page_permissions)

    def view(self) -> dict:
        pages = sorted(self.pages)
        operations = sorted(self.permissions)
        return {
            "id": self.id,
            "created_at": self.created_at,
            "last_seen_at": self.last_seen_at,
            "expires_at": self.expires_at,
            "current": True,
            "user": {
                "id": self.user_id,
                "username": self.username,
                "display_name": self.display_name,
                "role": self.role,
                "status": self.status,
            },
            "capabilities": ["catalog.read", *(["team.manage"] if "page.members" in pages else ()), *operations, *pages],
            "pages": pages,
            "mfa_verified_at": self.mfa_verified_at,
        }


async def reserve_credential_attempt(
    connection: AsyncConnection,
    now: datetime,
    source_bucket: str,
    account_bucket: str,
    *,
    password_change: bool = False,
    account_limit: int = 6,
) -> None:
    window_start = now.replace(second=0, microsecond=0)
    global_bucket = "change-password:all" if password_change else "all"
    async with connection.transaction():
        for bucket, limit in [(global_bucket, 90), (source_bucket, 30), (account_bucket, account_limit)]:
            result = await connection.execute("""
                INSERT INTO public.auth_login_limits (bucket, window_start, attempts)
                VALUES (%s, %s, 1)
                ON CONFLICT (bucket, window_start) DO UPDATE
                SET attempts = auth_login_limits.attempts + 1
                WHERE auth_login_limits.attempts < %s
                RETURNING attempts
            """, (bucket, window_start, limit))
            row = await result.fetchone()
            if row is None:
                message = "修改密码尝试过于频繁，请稍后再试。" if password_change else "登录尝试过于频繁，请稍后再试。"
                raise ApiError(429, "RATE_LIMITED", message, headers={
                    "Retry-After": str(60 - now.second),
                })
            if bucket == global_bucket and row[0] == 1:
                await connection.execute(
                    "DELETE FROM public.auth_login_limits WHERE window_start < %s",
                    (window_start - timedelta(hours=1),),
                )


async def find_account(connection: AsyncConnection, username: str) -> StaffAccount | None:
    async with connection.cursor(row_factory=class_row(StaffAccount)) as cursor:
        await cursor.execute("""
            SELECT id, username, display_name, role, status, password_hash, auth_version
            FROM public.app_users
            WHERE username = %s OR (btrim(email) <> '' AND lower(btrim(email)) = %s)
        """, (username, username))
        return await cursor.fetchone()


async def find_session(
    connection: AsyncConnection,
    token_digest: bytes,
    touch: bool = False,
) -> StaffSession | None:
    async with connection.cursor(row_factory=class_row(StaffSession)) as cursor:
        await cursor.execute("""
            SELECT s.id, u.id AS user_id, u.username, u.display_name, u.role, u.status,
                   s.auth_version, s.created_at, s.last_seen_at, s.expires_at, s.mfa_verified_at,
                   u.operation_permissions, u.page_permissions
            FROM public.user_sessions AS s
            JOIN public.app_users AS u ON u.id = s.user_id
            WHERE s.token_digest = %s AND s.revoked_at IS NULL AND s.expires_at > CURRENT_TIMESTAMP
              AND u.status = 'active' AND u.role IN ('super_admin', 'admin', 'editor') AND u.auth_version = s.auth_version
        """, (token_digest,))
        session = await cursor.fetchone()

    if session is not None and touch:
        result = await connection.execute("""
            UPDATE public.user_sessions
            SET last_seen_at = CURRENT_TIMESTAMP
            WHERE id = %s AND revoked_at IS NULL AND expires_at > CURRENT_TIMESTAMP
              AND last_seen_at < CURRENT_TIMESTAMP - INTERVAL '5 minutes'
            RETURNING last_seen_at
        """, (session.id,))
        row = await result.fetchone()
        if row:
            session = replace(session, last_seen_at=row[0])
    return session


async def create_session(
    connection: AsyncConnection,
    account: StaffAccount,
    token_digest: bytes,
    duration_seconds: int,
    previous_token_digest: bytes | None,
    request_id: UUID,
    concurrent: bool = True,
) -> tuple[StaffAccount, datetime] | None:
    async with connection.transaction():
        async with connection.cursor(row_factory=class_row(StaffAccount)) as cursor:
            await cursor.execute("""
                SELECT id, username, display_name, role, status, password_hash, auth_version
                FROM public.app_users
                WHERE id = %s AND status = 'active' AND role = %s
                      AND auth_version = %s AND password_hash = %s
                FOR UPDATE
            """, (account.id, account.role, account.auth_version, account.password_hash))
            current = await cursor.fetchone()
        if current is None:
            return None

        if not concurrent:
            await revoke_member_sessions(connection, account.id)
        if previous_token_digest is not None:
            await connection.execute("""
                UPDATE public.user_sessions SET revoked_at = CURRENT_TIMESTAMP
                WHERE token_digest = %s AND revoked_at IS NULL
            """, (previous_token_digest,))

        result = await connection.execute("""
            INSERT INTO public.user_sessions (user_id, token_digest, auth_version, expires_at)
            VALUES (%s, %s, %s, CURRENT_TIMESTAMP + make_interval(secs => %s))
            RETURNING id, expires_at
        """, (current.id, token_digest, current.auth_version, duration_seconds))
        session_id, expires_at = await result.fetchone()
        await connection.execute(
            AUDIT_SQL,
            (current.id, "employee", current.display_name, "user_session", str(session_id), "login", "success", request_id),
        )
        return current, expires_at


async def revoke_session(connection: AsyncConnection, session: StaffSession, request_id: UUID) -> None:
    async with connection.transaction():
        result = await connection.execute("""
            UPDATE public.user_sessions SET revoked_at = CURRENT_TIMESTAMP
            WHERE id = %s AND revoked_at IS NULL
            RETURNING id
        """, (session.id,))
        if await result.fetchone() is None:
            return
        await connection.execute(
            AUDIT_SQL,
            (session.user_id, "employee", session.display_name, "user_session", str(session.id),
             "logout", "success", request_id),
        )


async def personal_profile(connection: AsyncConnection, session: StaffSession) -> dict:
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute("""
            SELECT id, username, display_name, role, status, email, avatar, created_at
            FROM public.app_users WHERE id = %s AND status = 'active' AND auth_version = %s
        """, (session.user_id, session.auth_version))
        profile = await cursor.fetchone()
        if not profile:
            raise ApiError(401, "SESSION_REQUIRED", "请重新登录。")
        await cursor.execute("""
            SELECT id, id = %s AS current, created_at, last_seen_at, expires_at
            FROM public.user_sessions
            WHERE user_id = %s AND auth_version = %s AND revoked_at IS NULL AND expires_at > CURRENT_TIMESTAMP
            ORDER BY current DESC, last_seen_at DESC, created_at DESC
        """, (session.id, session.user_id, session.auth_version))
        return {**profile, "sessions": await cursor.fetchall()}


async def revoke_other_session(
    connection: AsyncConnection, session: StaffSession, target: UUID, request_id: UUID,
) -> None:
    if target == session.id:
        raise ApiError(409, "CURRENT_SESSION", "如需退出当前会话，请使用退出登录。")
    async with connection.transaction():
        result = await connection.execute("""
            UPDATE public.user_sessions SET revoked_at = CURRENT_TIMESTAMP
            WHERE id = %s AND user_id = %s AND auth_version = %s
              AND revoked_at IS NULL AND expires_at > CURRENT_TIMESTAMP
        """, (target, session.user_id, session.auth_version))
        if not result.rowcount:
            raise ApiError(404, "SESSION_NOT_FOUND", "该会话不存在或已结束。")
        await connection.execute(
            AUDIT_SQL,
            (session.user_id, "employee", session.display_name, "user_session", str(target),
             "logout", "success", request_id),
        )


async def list_members(
    connection: AsyncConnection, q: str, role: str | None, status: str | None, page: int, page_size: int,
) -> dict:
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(f"""
            WITH matches AS NOT MATERIALIZED (
                SELECT {MEMBER_COLUMNS}, CASE WHEN status='invited' THEN email END AS pending_email FROM public.app_users
                WHERE (%s::text IS NULL OR role = %s)
                  AND (%s::text IS NULL OR status = %s)
                  AND (%s = '' OR strpos(lower(username), lower(%s)) > 0
                               OR strpos(lower(display_name), lower(%s)) > 0)
            ), page AS (
                SELECT * FROM matches
                ORDER BY (role='super_admin') DESC, (role='admin') DESC, created_at DESC, id LIMIT %s OFFSET %s
            )
            SELECT (SELECT count(*) FROM matches) AS total,
                   COALESCE((SELECT jsonb_agg(page ORDER BY (role='super_admin') DESC, (role='admin') DESC,
                             created_at DESC, id) FROM page), '[]') AS items
        """, (role, role, status, status, q, q, q, page_size, (page - 1) * page_size))
        result = await cursor.fetchone()
    return {**result, "page": page, "page_size": page_size}


def permission_view(actor: StaffSession, member: dict) -> dict:
    role = member["role"]
    permissions = assigned_permissions(role, member["operation_permissions"])
    pages = effective_pages(role, member["page_permissions"])
    available_pages = effective_pages(role)
    actor_permissions = actor.permissions
    actor_pages = actor.pages
    return {
        "permissions": [code for code in OPERATION_PERMISSIONS if code in permissions],
        "available": [
            {"code": code, "group": group, "label": label, "assignable": code in actor_permissions}
            for code, (group, label) in OPERATION_PERMISSIONS.items()
        ],
        "pages": [code for code in PAGE_PERMISSIONS if code in pages],
        "available_pages": [
            {"code": code, "label": label, "required": False, "assignable": code in actor_pages}
            for code, label in PAGE_PERMISSIONS.items() if code in available_pages
        ],
        "version": member["permissions_version"],
        "role": role,
        "status": member["status"],
    }


async def read_member_permissions(connection: AsyncConnection, member_id: UUID, *, lock: bool = False):
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute("""
            SELECT username, role, status, operation_permissions, page_permissions, permissions_version,
                   password_hash IS NOT NULL AS has_password
            FROM public.app_users WHERE id = %s
        """ + (" FOR UPDATE" if lock else ""), (member_id,))
        member = await cursor.fetchone()
    if member is None:
        raise ApiError(404, "MEMBER_NOT_FOUND", "没有找到该成员。")
    return member


async def lock_managed_member(connection: AsyncConnection, actor: StaffSession, member_id: UUID) -> dict:
    await connection.execute("SELECT pg_advisory_xact_lock(27314427)")
    await lock_permissions(connection, actor)
    member = await read_member_permissions(connection, member_id, lock=True)
    check_managed_role(actor.role, member["role"])
    return member


async def update_member_permissions(
    connection: AsyncConnection, actor: StaffSession, member_id: UUID, permissions: list[str], version: int, request_id: UUID,
    *, pages: list[str] | None = None,
) -> dict:
    async with connection.transaction():
        member = await lock_managed_member(connection, actor, member_id)
        if member["permissions_version"] != version:
            raise ApiError(409, "VERSION_MISMATCH", "成员权限已被修改，请刷新后重新核对。")
        role = member["role"]
        before = assigned_permissions(role, member["operation_permissions"])
        before_pages = effective_pages(role, member["page_permissions"])
        after = frozenset(permissions)
        after_pages = before_pages if pages is None else frozenset(pages)
        if not after_pages <= effective_pages(role):
            raise ApiError(403, "ACCESS_DENIED", "不能向维护专员分配管理员专属页面。")
        if not (before ^ after) <= actor.permissions or not (before_pages ^ after_pages) <= actor.pages:
            raise ApiError(403, "ACCESS_DENIED", "只能调整本人拥有的页面和操作权限。")
        if before == after and before_pages == after_pages:
            return permission_view(actor, member)
        stored = sorted(after) if before != after else member["operation_permissions"]
        stored_pages = sorted(after_pages) if before_pages != after_pages else member["page_permissions"]
        await connection.execute("""
            UPDATE public.app_users SET operation_permissions = %s, page_permissions = %s,
                permissions_version = permissions_version + 1,
                updated_at = CURRENT_TIMESTAMP WHERE id = %s
        """, (stored, stored_pages, member_id))
        await connection.execute("""
            INSERT INTO public.audit_events
                (actor_id, actor_kind, actor_snapshot, object_kind, object_id, action, outcome, changes, correlation_id)
            VALUES (%s, 'employee', %s, 'app_user', %s, 'member_permissions_update', 'success', %s, %s)
        """, (actor.user_id, actor.display_name, str(member_id), Jsonb({
            "before": {"username": member["username"], "permissions": sorted(before), "pages": sorted(before_pages)},
            "after": {"username": member["username"], "permissions": sorted(after), "pages": sorted(after_pages)},
        }), request_id))
        member.update(operation_permissions=stored, page_permissions=stored_pages, permissions_version=version + 1)
        return permission_view(actor, member)


async def revoke_member_sessions(connection: AsyncConnection, member_id: UUID) -> None:
    await connection.execute("""
        UPDATE public.user_sessions SET revoked_at = CURRENT_TIMESTAMP
        WHERE user_id = %s AND revoked_at IS NULL
    """, (member_id,))


async def update_member_access(
    connection: AsyncConnection, actor: StaffSession, member_id: UUID, role: str, status: str, version: int, request_id: UUID,
) -> dict:
    async with connection.transaction():
        member = await lock_managed_member(connection, actor, member_id)
        check_managed_role(actor.role, role)
        if member["permissions_version"] != version:
            raise ApiError(409, "VERSION_MISMATCH", "成员信息已被修改，请刷新后重新核对。")
        if status == "active" and not member["has_password"]:
            raise ApiError(409, "PASSWORD_REQUIRED", "启用该成员前请先重置密码。")
        before = {"username": member["username"], "role": member["role"], "status": member["status"]}
        after = {"username": member["username"], "role": role, "status": status}
        if before == after:
            return {**after, "version": version}
        await connection.execute("""
            UPDATE public.app_users SET role = %s, status = %s,
                disabled_at = CASE WHEN %s = 'disabled' THEN COALESCE(disabled_at, CURRENT_TIMESTAMP) ELSE NULL END,
                auth_version = auth_version + 1, permissions_version = permissions_version + 1,
                updated_at = CURRENT_TIMESTAMP WHERE id = %s
        """, (role, status, status, member_id))
        await revoke_member_sessions(connection, member_id)
        await connection.execute("""
            INSERT INTO public.audit_events
                (actor_id, actor_kind, actor_snapshot, object_kind, object_id, action, outcome, changes, correlation_id)
            VALUES (%s, 'employee', %s, 'app_user', %s, 'member_access_update', 'success', %s, %s)
        """, (actor.user_id, actor.display_name, str(member_id), Jsonb({"before": before, "after": after}), request_id))
    return {**after, "version": version + 1}


async def reset_member_password(
    connection: AsyncConnection, actor: StaffSession, member_id: UUID, password_hash: str, request_id: UUID,
) -> None:
    async with connection.transaction():
        await lock_managed_member(connection, actor, member_id)
        await connection.execute("""
            UPDATE public.app_users SET password_hash = %s, auth_version = auth_version + 1, updated_at = CURRENT_TIMESTAMP
            WHERE id = %s
        """, (password_hash, member_id))
        await revoke_member_sessions(connection, member_id)
        await connection.execute(AUDIT_SQL, (
            actor.user_id, "employee", actor.display_name, "app_user", str(member_id),
            "member_password_reset", "success", request_id,
        ))


async def create_member(
    connection: AsyncConnection, session: StaffSession, username: str, role: str, password_hash: str, request_id: UUID,
) -> dict:
    async with connection.transaction():
        await lock_permissions(connection, session)
        check_managed_role(session.role, role)
        async with connection.cursor(row_factory=dict_row) as cursor:
            await cursor.execute(f"""
                INSERT INTO public.app_users (username, display_name, role, status, password_hash)
                VALUES (%s, %s, %s, 'active', %s)
                ON CONFLICT (username) DO NOTHING
                RETURNING {MEMBER_COLUMNS}
            """, (username, username, role, password_hash))
            member = await cursor.fetchone()
        if member is None:
            raise ApiError(409, "USERNAME_TAKEN", "该用户名已存在。")
        await connection.execute("""
            INSERT INTO public.audit_events
                (actor_id, actor_kind, actor_snapshot, object_kind, object_id, action, outcome, changes, correlation_id)
            VALUES (%s, 'employee', %s, 'app_user', %s, 'member_create', 'success', %s, %s)
        """, (session.user_id, session.display_name, str(member["id"]), Jsonb({
            "after": {"username": username, "role": role, "status": "active"},
        }), request_id))
        return member


async def change_password(
    connection: AsyncConnection, session: StaffSession, current_hash: str, new_hash: str, request_id: UUID,
) -> None:
    async with connection.transaction():
        result = await connection.execute("""
            UPDATE public.app_users
            SET password_hash = %s, auth_version = auth_version + 1, updated_at = CURRENT_TIMESTAMP
            WHERE id = %s AND status = 'active' AND role = %s AND auth_version = %s AND password_hash = %s
            RETURNING id
        """, (new_hash, session.user_id, session.role, session.auth_version, current_hash))
        if await result.fetchone() is None:
            raise ApiError(401, "SESSION_EXPIRED", "登录会话已失效，请重新登录。")
        current_session = await connection.execute("""
            SELECT 1 FROM public.user_sessions
            WHERE id = %s AND user_id = %s AND revoked_at IS NULL AND expires_at > CURRENT_TIMESTAMP
            FOR UPDATE
        """, (session.id, session.user_id))
        if await current_session.fetchone() is None:
            raise ApiError(401, "SESSION_EXPIRED", "登录会话已失效，请重新登录。")
        await connection.execute("""
            UPDATE public.user_sessions SET revoked_at = CURRENT_TIMESTAMP
            WHERE user_id = %s AND revoked_at IS NULL
        """, (session.user_id,))
        await connection.execute(
            AUDIT_SQL,
            (session.user_id, "employee", session.display_name, "app_user", str(session.user_id),
             "password_change", "success", request_id),
        )
