from typing import Annotated, Literal
from urllib.parse import urlsplit, urlunsplit
from uuid import UUID

from fastapi.encoders import jsonable_encoder
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import Field, StrictBool, StringConstraints, field_validator, model_validator

from app.errors import ApiError
from app.modules.auth.permissions import lock_permissions
from app.modules.catalog.batch_review_lock import ensure_batch_review_editable
from app.modules.auth.repository import StaffSession
from app.modules.catalog.brand_support import match_version, validate_display_text, write_brand_audit
from app.modules.catalog.entry_content import append_entry_revision, entry_draft
from app.modules.catalog.entry_repository import BATCH, fetch_entry, read_brand_status
from app.modules.catalog.entry_schemas import EntryInput
from app.modules.catalog.identity import canonical_public_host


class BatchAttachment(EntryInput):
    slot_key: UUID
    file_version_id: UUID | None = None
    grant_id: UUID | None = None
    external_url: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2048)] | None = None
    display_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
    description: Annotated[str, StringConstraints(max_length=500)] = ""
    visible: StrictBool = True
    role: Literal["attachment", "report", "manual", "product_image", "declaration", "symbol"] = "attachment"

    @field_validator("display_name", "description")
    @classmethod
    def clean_text(cls, value: str, info):
        return validate_display_text(value, "\n\r\t" if info.field_name == "description" else "")

    @field_validator("external_url")
    @classmethod
    def validate_external_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        try:
            if any(character.isspace() or ord(character) < 32 for character in value) or "\\" in value:
                raise ValueError
            address = urlsplit(value)
            if address.scheme != "https" or address.username is not None or address.port not in {None, 443}:
                raise ValueError
            host = canonical_public_host((address.hostname or "").encode("idna").decode("ascii"))
            if host.rsplit(".", 1)[-1] in {"local", "localhost", "internal"}:
                raise ValueError
            return urlunsplit(("https", host, address.path, address.query, address.fragment))
        except (ValueError, UnicodeError):
            raise ValueError("请填写有效的外部 HTTPS 文件地址。") from None

    @model_validator(mode="after")
    def validate_source(self):
        if self.external_url:
            if self.file_version_id or self.grant_id or self.role not in {"attachment", "report", "manual"}:
                raise ValueError("外链附件仅填写 HTTPS 地址，并选择报告、说明书或普通附件用途。")
        elif self.file_version_id is None or self.grant_id is None:
            raise ValueError("请选择文件库中的具体版本。")
        return self


class BatchAttachmentsWrite(EntryInput):
    attachments: Annotated[list[BatchAttachment], Field(max_length=100)]

    @model_validator(mode="after")
    def unique_slots(self):
        if len({item.slot_key for item in self.attachments}) != len(self.attachments):
            raise ValueError("同一批次草稿中的附件位置不能重复。")
        return self


async def list_revision_refs(connection, brand_id: UUID, revision_id: UUID) -> list[dict]:
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute("""
            SELECT r.slot_key, r.role, r.file_version_id, r.grant_id, r.category_id, r.display_name,
                   r.description, r.version_label, r.visible, r.sort_order, v.file_id, r.external_url,
                   v.version_no, v.original_filename, b.media_type, c.display_name AS category_name,
                   (r.external_url IS NOT NULL OR (g.revoked_at IS NULL AND g.revocation_requested_at IS NULL
                    AND v.trashed_at IS NULL AND f.trashed_at IS NULL AND b.state = 'ready')) AS available
            FROM public.revision_file_refs r
            LEFT JOIN public.file_brand_grants g
              ON g.brand_id = r.brand_id AND g.file_version_id = r.file_version_id AND g.id = r.grant_id
            LEFT JOIN public.file_versions v ON v.id = r.file_version_id
            LEFT JOIN public.library_files f ON f.id = v.file_id
            LEFT JOIN public.file_blobs b ON b.id = v.blob_id
            LEFT JOIN public.file_categories c ON c.id = r.category_id
            WHERE r.brand_id = %s AND r.revision_id = %s
            ORDER BY r.sort_order, r.slot_key
        """, (brand_id, revision_id))
        return await cursor.fetchall()


async def draft_for_attachments(connection, brand_id: UUID, batch_id: UUID, *, locked: bool = False) -> dict:
    row = await entry_draft(connection, brand_id, "batch", batch_id, locked=locked)
    if row is None:
        raise ApiError(409, "STATE_CONFLICT", "当前批次没有可编辑的资料草稿。")
    return row


async def read_batch_attachments(connection, brand_id: UUID, batch_id: UUID) -> dict:
    await fetch_entry(connection, BATCH, brand_id, batch_id)
    row = await draft_for_attachments(connection, brand_id, batch_id)
    return {
        "revision_id": row["id"], "version": row["draft_version"],
        "attachments": await list_revision_refs(connection, brand_id, row["id"]),
    }


def attachment_fields(item: dict) -> dict:
    return {name: item.get(name) for name in BatchAttachment.model_fields}


async def resolve_refs(
    connection, brand_id: UUID, attachments: list[BatchAttachment], current: list[dict],
    *, preview: bool = False, max_bytes: int | None = None,
) -> list[dict]:
    if not attachments:
        return []
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute("""
            SELECT v.id AS file_version_id, g.id AS grant_id, f.category_id, v.version_label, b.media_type,
                   v.file_id, b.byte_size, c.display_name AS category_name
            FROM unnest(%s::uuid[], %s::uuid[]) AS requested(version_id, grant_id)
            JOIN public.file_brand_grants g ON g.brand_id = %s AND g.file_version_id = requested.version_id
                AND g.id = requested.grant_id AND g.revoked_at IS NULL AND g.revocation_requested_at IS NULL
            JOIN public.file_versions v ON v.id = g.file_version_id AND v.trashed_at IS NULL
            JOIN public.library_files f ON f.id = v.file_id AND f.trashed_at IS NULL
            JOIN public.file_blobs b ON b.id = v.blob_id AND b.state = 'ready'
            LEFT JOIN public.file_categories c ON c.id = f.category_id
            ORDER BY v.id, g.id
            FOR SHARE OF g, v, f, b
        """, (
            [item.file_version_id for item in attachments], [item.grant_id for item in attachments], brand_id,
        ))
        allowed = {(row["file_version_id"], row["grant_id"]): row for row in await cursor.fetchall()}
    previous = {row["slot_key"]: row for row in current}
    result = []
    total_bytes = 0
    for order, item in enumerate(attachments):
        if item.external_url:
            result.append({**item.model_dump(), "slot_key": str(item.slot_key), "sort_order": order,
                           "category_id": None, "version_label": None})
            continue
        file_key = (item.file_version_id, item.grant_id)
        info = allowed.get(file_key)
        if info is None:
            if preview:
                continue
            raise ApiError(409, "FILE_GRANT_REQUIRED", "所选文件版本已不可用，或未授权给当前品牌。", details={
                "slot_key": str(item.slot_key),
            })
        old = previous.get(str(item.slot_key))
        total_bytes += info["byte_size"]
        if max_bytes is not None and total_bytes > max_bytes:
            raise ApiError(413, "ATTACHMENT_CAPACITY_EXCEEDED", "附件总大小超过此页面可用额度。", details={
                "max_bytes": max_bytes,
            })
        if old and (old["file_version_id"], old["grant_id"]) == file_key:
            info = old
        role = old["role"] if old and "role" not in item.model_fields_set else item.role
        media_type = info["media_type"]
        if (role in {"product_image", "symbol", "logo", "favicon"} and not media_type.startswith("image/")) or (
            role == "declaration" and media_type != "application/pdf"
        ):
            if preview:
                continue
            raise ApiError(422, "ATTACHMENT_ROLE_MISMATCH", "图片栏目请选择图片，符合性声明请选择 PDF。")
        result.append({
            **item.model_dump(), "slot_key": str(item.slot_key), "role": role, "sort_order": order,
            "category_id": info["category_id"], "version_label": info["version_label"],
        })
        if preview:
            result[-1].update(file_id=info["file_id"], media_type=media_type, category_name=info.get("category_name"))
    return result


async def insert_revision_refs(connection, brand_id: UUID, revision_id: UUID, manifest: list[dict]) -> None:
    if manifest:
        await connection.execute("""
            INSERT INTO public.revision_file_refs (
                brand_id, revision_id, slot_key, role, file_version_id, grant_id,
                category_id, display_name, description, version_label, visible, sort_order, external_url
            )
            SELECT %s, %s, slot_key, role, file_version_id, grant_id, category_id,
                   display_name, description, version_label, visible, sort_order, external_url
            FROM jsonb_to_recordset(%s) AS refs(
                slot_key text, role text, file_version_id uuid, grant_id uuid, category_id uuid,
                display_name text, description text, version_label text, visible boolean, sort_order integer, external_url text
            )
        """, (brand_id, revision_id, Jsonb(manifest)))


async def save_batch_attachments(
    connection, brand_id: UUID, batch_id: UUID, body: BatchAttachmentsWrite,
    expected: int, session: StaffSession, request_id: str, *, max_bytes: int | None = None,
) -> dict:
    await ensure_batch_review_editable(connection, brand_id, batch_id)
    await lock_permissions(connection, session, "batch.attachments.edit")
    await read_brand_status(connection, brand_id, write=True)
    batch = await fetch_entry(connection, BATCH, brand_id, batch_id, locked=True)
    if batch["status"] != "active" or batch["draft_state"] not in {"draft", "returned"}:
        raise ApiError(409, "STATE_CONFLICT", "当前批次的附件草稿只读。")
    row = await draft_for_attachments(connection, brand_id, batch_id, locked=True)
    match_version(expected, row["draft_version"])
    current = await list_revision_refs(connection, brand_id, row["id"])
    resolved = await resolve_refs(connection, brand_id, body.attachments, current, max_bytes=max_bytes)
    before = [attachment_fields(item) for item in current]
    after = [attachment_fields(item) for item in resolved]
    if before == after:
        return {"revision_id": row["id"], "version": expected, "attachments": current}
    manifest = jsonable_encoder(resolved)
    revision_id = await append_entry_revision(
        connection, brand_id, row["subject_id"], session.user_id,
        {**row["source_data"], "attachments": manifest}, row["source_locale"],
        version=expected + 1, previous_id=row["id"], template_id=row["template_revision_id"],
        model_source_id=row["model_source_revision_id"], variant_source_id=row["variant_source_revision_id"],
        schema_version=row["schema_version"], logo_file_id=row["logo_file_id"], copy_refs=False,
    )
    await insert_revision_refs(connection, brand_id, revision_id, manifest)
    await connection.execute("""
        UPDATE public.production_batches
        SET lock_version = lock_version + 1, updated_by = %s, updated_at = CURRENT_TIMESTAMP
        WHERE brand_id = %s AND id = %s
    """, (session.user_id, brand_id, batch_id))
    await write_brand_audit(
        connection, request_id, session, brand_id, action="batch_attachment_update", object_kind="production_batches",
        object_id=batch_id, changes={"before": before, "after": after, "draft_revision_id": revision_id},
    )
    return {
        "revision_id": revision_id, "version": expected + 1,
        "attachments": await list_revision_refs(connection, brand_id, revision_id),
    }
