from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from psycopg.rows import dict_row
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.errors import ApiError
from app.modules.auth.permissions import lock_permissions, require_page
from app.modules.auth.repository import StaffSession
from app.modules.catalog.brand_support import (
    brand_connection, brand_not_found, match_version, require_brand_admin, require_version,
    validate_display_text, version_response, write_brand_audit,
)


router = APIRouter(tags=["品牌 SEO"], dependencies=[Depends(require_page("page.sites"))])
BrandAdmin = Annotated[StaffSession, Depends(require_brand_admin)]
SEO_SETTINGS = "/brands/{brand_id}/seo-settings"
SEARCH_CONSOLE_GUIDE = "https://support.google.com/webmasters/answer/9008080?hl=zh-Hans"


class SeoPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    verification_status: Literal["not_started", "pending", "verified"] | None = None
    verification_host: str | None = Field(default=None, min_length=1, max_length=253)
    verification_note: str | None = Field(default=None, max_length=500)
    batch_noindex: bool | None = Field(default=None, strict=True)
    support_enabled: bool | None = Field(default=None, strict=True)
    support_indexable: bool | None = Field(default=None, strict=True)

    @field_validator("verification_note")
    @classmethod
    def clean_verification_note(cls, value: str | None) -> str | None:
        return (validate_display_text(value, "\n\r\t") or None) if value is not None else None

    @model_validator(mode="after")
    def require_changes(self):
        fields = self.model_dump(exclude_unset=True)
        if not fields or any(fields.get(field, True) is None for field in (
            "verification_status", "batch_noindex", "support_enabled", "support_indexable",
        )):
            raise ValueError("请填写需要更新的 SEO 设置。")
        return self


async def read_settings(connection, brand_id: UUID) -> dict:
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute("""
            SELECT b.id AS brand_id, b.code AS brand_code, b.internal_name AS brand_name, b.status AS brand_status,
                COALESCE(s.batch_policy, 'noindex') = 'noindex' AS batch_noindex,
                COALESCE(s.support_enabled, false) AS support_enabled,
                COALESCE(s.support_indexable, false) AS support_indexable,
                ARRAY(SELECT d.host FROM public.brand_domains d
                    WHERE d.brand_id = b.id AND d.state = 'verified'
                    ORDER BY d.active_for_new_routes DESC, d.host) AS verified_hosts,
                COALESCE(s.verification_status, 'not_started') AS verification_status,
                s.verification_host, s.verification_note, s.updated_at, COALESCE(s.lock_version, 1) AS version
            FROM public.brand_workspaces b LEFT JOIN public.brand_seo_settings s ON s.brand_id = b.id
            WHERE b.id = %s AND b.deleted_at IS NULL
        """, (brand_id,))
        settings = await cursor.fetchone()
    if settings is None:
        raise brand_not_found()
    return {**settings, "search_console_guide_url": SEARCH_CONSOLE_GUIDE}


@router.get(SEO_SETTINGS)
async def get_settings(request: Request, brand_id: UUID):
    async with brand_connection(request) as connection:
        settings = await read_settings(connection, brand_id)
    return version_response(request, settings)


@router.patch(SEO_SETTINGS)
async def update_settings(request: Request, brand_id: UUID, body: SeoPatch, session: BrandAdmin):
    expected = require_version(request)
    if body.batch_noindex is False or body.support_enabled or body.support_indexable:
        raise ApiError(409, "FEATURE_NOT_ENABLED", "一期批次页保持禁止收录。支持中心由甲方确认后单独启用。")
    async with brand_connection(request) as connection, connection.transaction():
        await lock_permissions(connection, session)
        await connection.execute("SELECT id FROM public.brand_workspaces WHERE id = %s FOR UPDATE", (brand_id,))
        current = await read_settings(connection, brand_id)
        match_version(expected, current["version"])
        if current["brand_status"] != "active":
            raise ApiError(409, "STATE_CONFLICT", "请先启用品牌工作区。")
        keys = ("verification_status", "verification_host", "verification_note")
        previous = {key: current[key] for key in keys}
        changes = {**previous, **body.model_dump(include=set(keys), exclude_unset=True)}
        if changes == previous:
            return version_response(request, current)
        if changes["verification_host"] and changes["verification_host"] not in current["verified_hosts"]:
            raise ApiError(422, "VALIDATION_FAILED", "请选择本品牌已核验的网站域名。")
        if changes["verification_status"] == "verified" and not (
            changes["verification_host"] and changes["verification_note"]
        ):
            raise ApiError(422, "VALIDATION_FAILED", "请登记已验证域名及其验证依据。")
        await connection.execute("""
            INSERT INTO public.brand_seo_settings
                (brand_id, verification_status, verification_host, verification_note, lock_version, updated_by)
            VALUES (%s, %s, %s, %s, 2, %s)
            ON CONFLICT (brand_id) DO UPDATE SET
                verification_status = excluded.verification_status,
                verification_host = excluded.verification_host,
                verification_note = excluded.verification_note,
                lock_version = brand_seo_settings.lock_version + 1,
                updated_by = excluded.updated_by,
                updated_at = clock_timestamp()
        """, (brand_id, *(changes[key] for key in keys), session.user_id))
        await write_brand_audit(
            connection, request.state.request_id, session, brand_id, action="brand_seo_settings_update",
            object_kind="brand_seo_settings", object_id=brand_id,
            changes={"before": {key: previous[key] for key in keys[:2]},
                     "after": {key: changes[key] for key in keys[:2]},
                     "verification_note_changed": changes["verification_note"] != previous["verification_note"]},
        )
        settings = await read_settings(connection, brand_id)
    return version_response(request, settings)
