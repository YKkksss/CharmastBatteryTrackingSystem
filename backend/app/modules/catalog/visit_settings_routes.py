from typing import Annotated

from fastapi import APIRouter, Depends, Request
from psycopg.rows import dict_row
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from app.errors import ApiError
from app.modules.auth.permissions import is_admin
from app.modules.auth.repository import StaffSession
from app.modules.auth.routes import require_staff
from app.modules.catalog.brand_support import brand_connection, lock_brand_admin, write_brand_audit
from app.responses import success


router = APIRouter(prefix="/api/v1/analytics", tags=["访问统计"])
Staff = Annotated[StaffSession, Depends(require_staff)]
READY = "coalesce(collector_at > now() - interval '90 seconds', false)"
SETTINGS_COLUMNS = f"""enabled_at, coverage_start, processed_through_at, retention_days, enabled,
    {READY} AS ready, collecting AND {READY} AS collecting, geo_ready AND {READY} AS geo_ready"""


class VisitRetention(BaseModel):
    model_config = ConfigDict(extra="forbid")

    retention_days: Annotated[int, Field(strict=True, ge=1, le=365)]


class VisitSwitch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: StrictBool


@router.get("/settings")
async def visit_settings(request: Request, session: Staff):
    async with brand_connection(request) as connection, connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(f"""
            SELECT {SETTINGS_COLUMNS} FROM public.visit_statistics_settings WHERE singleton
        """)
        settings = await cursor.fetchone()
    return success(request, {**settings, "can_edit": is_admin(session.role)})


@router.patch("/settings")
async def update_visit_retention(request: Request, body: VisitRetention | VisitSwitch, session: Staff):
    if not is_admin(session.role):
        raise ApiError(403, "ACCESS_DENIED", "只有管理员可以修改访问统计设置。")
    async with brand_connection(request) as connection, connection.transaction():
        await lock_brand_admin(connection, session)
        retention, enabled, ready = await (await connection.execute(f"""
            SELECT retention_days, enabled, {READY} FROM public.visit_statistics_settings WHERE singleton FOR UPDATE
        """)).fetchone()
        if isinstance(body, VisitSwitch):
            if body.enabled and not ready:
                raise ApiError(409, "VISIT_COLLECTOR_UNAVAILABLE", "采集服务尚未就绪，请检查服务器配置。")
            if body.enabled != enabled:
                if body.enabled:
                    await connection.execute("UPDATE public.visit_statistics_pauses SET resumed_at=clock_timestamp() WHERE resumed_at IS NULL")
                else:
                    await connection.execute("INSERT INTO public.visit_statistics_pauses DEFAULT VALUES")
        async with connection.cursor(row_factory=dict_row) as cursor:
            await cursor.execute(f"""
                UPDATE public.visit_statistics_settings SET retention_days = %s, enabled = %s WHERE singleton
                RETURNING {SETTINGS_COLUMNS}
            """, (getattr(body, "retention_days", retention), getattr(body, "enabled", enabled)))
            settings = await cursor.fetchone()
        field, before = ("enabled", enabled) if isinstance(body, VisitSwitch) else ("retention_days", retention)
        if before != settings[field]:
            await write_brand_audit(
                connection, request.state.request_id, session, None,
                action="update_visit_collection" if field == "enabled" else "update_visit_retention",
                object_kind="visit_statistics_settings", object_id="global",
                changes={field: {"before": before, "after": settings[field]}},
            )
    return success(request, {**settings, "can_edit": True})
