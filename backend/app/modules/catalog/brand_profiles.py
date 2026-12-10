import re
from typing import Literal
from urllib.parse import urlsplit, urlunsplit
from uuid import UUID

from fastapi.encoders import jsonable_encoder
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.errors import ApiError
from app.modules.catalog.batch_attachments import BatchAttachment, insert_revision_refs, list_revision_refs, resolve_refs
from app.modules.catalog.brand_support import brand_not_found, match_version, validate_display_text, write_brand_audit
from app.modules.catalog.identity import canonical_public_host


HEX_COLOR_PATTERN = re.compile(r"#[0-9A-Fa-f]{6}")
BRAND_ASSET_ROLES = {"logo": UUID(int=1), "favicon": UUID(int=2)}


class BrandLibraryAsset(BaseModel):
    model_config = ConfigDict(extra="forbid")

    file_version_id: UUID
    grant_id: UUID


class BrandAssetAttachment(BatchAttachment):
    role: Literal["logo", "favicon"]


class BrandProfilePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    public_name: str | None = Field(default=None, min_length=1, max_length=120)
    official_website_url: str | None = Field(default=None, min_length=1, max_length=2048)
    primary_color: str | None = None
    logo_file_id: UUID | None = None
    library_logo: BrandLibraryAsset | None = None
    library_favicon: BrandLibraryAsset | None = None
    logo_width: int | None = Field(default=None, ge=40, le=240)
    logo_href: str | None = Field(default=None, max_length=2048)

    @field_validator("public_name", mode="before")
    @classmethod
    def clean_name(cls, value: object) -> object:
        return validate_display_text(value) if isinstance(value, str) else value

    @field_validator("official_website_url", "logo_href")
    @classmethod
    def check_website(cls, value: str | None) -> str | None:
        if value is None:
            return None
        try:
            if validate_display_text(value) != value or "\\" in value or any(c.isspace() for c in value):
                raise ValueError
            url = urlsplit(value)
            if url.scheme != "https" or url.username is not None or url.port not in {None, 443}:
                raise ValueError
            host = canonical_public_host((url.hostname or "").encode("idna").decode("ascii"))
            if host.rsplit(".", 1)[-1] in {"localhost", "local", "internal"}:
                raise ValueError
            return urlunsplit(("https", host, url.path, url.query, url.fragment))
        except (ValueError, UnicodeError):
            raise ValueError("请填写有效的 HTTPS 官网地址。") from None

    @field_validator("primary_color")
    @classmethod
    def check_color(cls, value: str | None) -> str | None:
        if value is not None and not HEX_COLOR_PATTERN.fullmatch(value):
            raise ValueError("品牌主色须为六位十六进制颜色。")
        return value

    @model_validator(mode="after")
    def require_change(self):
        if not self.model_fields_set:
            raise ValueError("请提供至少一个要修改的公开资料字段。")
        return self


def profile_view(row: dict) -> dict:
    theme = row["source_data"].get("theme", {})
    return {
        "public_name": theme.get("public_brand_name"),
        "official_website_url": theme.get("official_website_url"),
        "primary_color": theme.get("palette", {}).get("primary"),
        "logo_file_id": row["logo_file_id"],
        "version": row["version"],
        **{key: theme[key] for key in ("library_logo", "library_favicon", "logo_width", "logo_href") if key in theme},
    }


async def profile_editor_view(connection, row: dict) -> dict:
    profile = profile_view(row)
    if not (profile.get("library_logo") or profile.get("library_favicon")):
        return profile
    items = await list_revision_refs(connection, row["brand_id"], row["revision_id"])
    return {
        **profile,
        **{f'library_{item["role"]}_preview_url': (
            f'/api/v1/files/{item["file_id"]}/versions/{item["file_version_id"]}/content'
        ) for item in items if item["role"] in BRAND_ASSET_ROLES and item["available"]},
    }


async def load_profile(connection, brand_id: UUID) -> dict:
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute("""
            SELECT s.brand_id, b.code, s.draft_version AS version, s.id AS subject_id,
                   r.id AS revision_id, r.schema_version, r.source_locale, r.source_data, r.logo_file_id
            FROM public.content_subjects AS s
            JOIN public.brand_workspaces AS b ON b.id = s.brand_id
            JOIN public.content_revisions AS r
              ON r.brand_id = s.brand_id AND r.subject_id = s.id AND r.id = s.draft_revision_id
            WHERE s.brand_id = %s AND s.subject_kind = 'brand_template' AND b.deleted_at IS NULL
        """, (brand_id,))
        row = await cursor.fetchone()
    if row is None:
        raise brand_not_found()
    return row


async def lock_profile(connection, brand_id: UUID, expected_version: int) -> dict:
    result = await connection.execute("""
        SELECT s.draft_version, b.status
        FROM public.brand_workspaces AS b
        JOIN public.content_subjects AS s ON s.brand_id = b.id AND s.subject_kind = 'brand_template'
        WHERE b.id = %s AND b.deleted_at IS NULL FOR SHARE OF b FOR UPDATE OF s
    """, (brand_id,))
    row = await result.fetchone()
    if row is None:
        raise brand_not_found()
    match_version(expected_version, row[0])
    if row[1] != "active":
        raise ApiError(409, "STATE_CONFLICT", "已归档品牌的公开资料草稿不能修改。")
    return await load_profile(connection, brand_id)


async def save_profile_revision(connection, profile_row: dict, updates: dict, session, request_id: str) -> dict:
    updates = {key: jsonable_encoder(value) if key.startswith("library_") else value for key, value in updates.items()}
    before = profile_view(profile_row)
    after = {**before, **updates}
    brand_id = profile_row["brand_id"]
    subject_id = profile_row["subject_id"]
    if updates.get("library_logo") is not None:
        after["logo_file_id"] = None
    elif updates.get("logo_file_id") is not None:
        after["library_logo"] = None
    logo_file_id = after["logo_file_id"]
    if profile_row["code"] == "charmast" and after["public_name"] != "charmast":
        raise ApiError(422, "VALIDATION_FAILED", "此品牌的公开名称固定为 charmast。", details={
            "fields": [{"path": "/public_name", "code": "FIXED_BRAND_NAME"}],
        })
    if after == before:
        return before
    if "logo_file_id" in updates and logo_file_id is not None:
        result = await connection.execute("""
            SELECT 1 FROM public.brand_logo_files WHERE brand_id = %s AND id = %s
        """, (brand_id, logo_file_id))
        if await result.fetchone() is None:
            raise ApiError(404, "RESOURCE_NOT_FOUND", "此品牌的 Logo 文件不存在。")

    document = profile_row["source_data"]
    theme = document.get("theme", {})
    updated_theme = {
        **theme,
        "public_brand_name": after["public_name"],
        "official_website_url": after["official_website_url"],
        "palette": {**theme.get("palette", {}), "primary": after["primary_color"]},
    }
    for key in ("library_logo", "library_favicon", "logo_width", "logo_href"):
        if key in after:
            updated_theme[key] = after[key]
    assets = [
        BrandAssetAttachment(slot_key=slot, role=role, display_name=role, **selected)
        for role, slot in BRAND_ASSET_ROLES.items() if (selected := after.get(f"library_{role}"))
    ]
    manifest = await resolve_refs(connection, brand_id, assets, [])
    for item in manifest:
        item["slot_key"] = f'brand-{item["role"]}'
    if "logo_file_id" in updates:
        updated_theme["logo_slot_key"] = "brand-logo" if logo_file_id is not None else None
    updated_document = {**document, "theme": updated_theme}
    result = await connection.execute("""
        WITH next_revision AS (
            INSERT INTO public.content_revisions
                (brand_id, subject_id, revision_no, revision_kind, parent_revision_id, schema_version,
                 source_locale, source_data, content_hash, logo_file_id, created_by)
            SELECT %s, %s,
                   (SELECT COALESCE(MAX(revision_no), 0) + 1 FROM public.content_revisions
                    WHERE brand_id = %s AND subject_id = %s),
                   'draft', %s, %s, %s, document,
                   sha256(convert_to(document::text || COALESCE(logo_id::text, ''), 'UTF8')),
                   logo_id, %s
            FROM (VALUES (%s::jsonb, %s::uuid)) AS updated(document, logo_id)
            RETURNING id
        )
        UPDATE public.content_subjects SET draft_revision_id = next_revision.id,
            draft_version = draft_version + 1
        FROM next_revision WHERE content_subjects.brand_id = %s AND content_subjects.id = %s
        RETURNING next_revision.id
    """, (
        brand_id, subject_id, brand_id, subject_id, profile_row["revision_id"], profile_row["schema_version"],
        profile_row["source_locale"], session.user_id, Jsonb(updated_document), logo_file_id, brand_id, subject_id,
    ))
    await insert_revision_refs(connection, brand_id, (await result.fetchone())[0], jsonable_encoder(manifest))
    after["version"] += 1
    await write_brand_audit(
        connection, request_id, session, brand_id,
        action="brand_profile_update", object_kind="brand_template", object_id=subject_id,
        changes={"before": before, "after": after},
    )
    return after
