from typing import Annotated

from fastapi import APIRouter, Depends, Request
from psycopg.rows import dict_row
from pydantic import BaseModel, ConfigDict, Field

from app.errors import ApiError
from app.modules.auth.repository import StaffSession
from app.modules.auth.routes import require_staff
from app.modules.catalog.brand_support import brand_connection, lock_brand_admin, write_brand_audit
from app.responses import success


router = APIRouter(prefix="/api/v1/analytics", tags=["访问统计"])
Staff = Annotated[StaffSession, Depends(require_staff)]
SETTINGS_COLUMNS = "enabled_at, coverage_start, processed_through_at, retention_days"


class VisitRetention(BaseModel):
    model_config = ConfigDict(extra="forbid")

    retention_days: Annotated[int, Field(strict=True, ge=1, le=365)]


@router.get("/settings")
async def visit_settings(request: Request, session: Staff):
    async with brand_connection(request) as connection, connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(f"""
            SELECT {SETTINGS_COLUMNS} FROM public.visit_statistics_settings WHERE singleton
        """)
        settings = await cursor.fetchone()
    return success(request, {**settings, "can_edit": session.role == "admin"})


@router.patch("/settings")
async def update_visit_retention(request: Request, body: VisitRetention, session: Staff):
    if session.role != "admin":
        raise ApiError(403, "ACCESS_DENIED", "只有管理员可以修改访问统计保留期限。")
    async with brand_connection(request) as connection, connection.transaction():
        await lock_brand_admin(connection, session)
        before = (await (await connection.execute("""
            SELECT retention_days FROM public.visit_statistics_settings WHERE singleton FOR UPDATE
        """)).fetchone())[0]
        async with connection.cursor(row_factory=dict_row) as cursor:
            await cursor.execute(f"""
                UPDATE public.visit_statistics_settings SET retention_days = %s WHERE singleton
                RETURNING {SETTINGS_COLUMNS}
            """, (body.retention_days,))
            settings = await cursor.fetchone()
        if before != body.retention_days:
            await write_brand_audit(
                connection, request.state.request_id, session, None,
                action="update_visit_retention", object_kind="visit_statistics_settings", object_id="global",
                changes={"retention_days": {"before": before, "after": body.retention_days}},
            )
    return success(request, {**settings, "can_edit": True})
