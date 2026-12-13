import json
from hashlib import sha256
from os import SEEK_END
from pathlib import Path
from typing import Annotated
from uuid import UUID

from fastapi.encoders import jsonable_encoder
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import StrictBool, StringConstraints, field_validator
from starlette.concurrency import run_in_threadpool

from app.config import Settings
from app.errors import ApiError
from app.modules.auth.repository import StaffSession
from app.modules.catalog.batch_attachments import draft_for_attachments
from app.modules.catalog.batch_links import route_target
from app.modules.catalog.batch_review_lock import ensure_batch_review_editable
from app.modules.catalog.brand_profiles import load_profile, profile_view
from app.modules.catalog.brand_support import lock_brand_admin, match_version, validate_display_text, write_brand_audit
from app.modules.catalog.entry_content import BASIC_FIELDS, basic_fields
from app.modules.catalog.entry_repository import BATCH, fetch_entry
from app.modules.catalog.identity import production_host
from app.modules.catalog.entry_schemas import EntryInput
from app.modules.catalog.product_content import missing_required_fields, visible_files
from app.modules.catalog.publication_page import project_for_page, scan_layout_title_values
from app.modules.catalog.publication_queue import enqueue_publication, publication_progress
from app.modules.catalog.scan_title_inheritance import batch_scan_page


class ConfirmPublication(EntryInput):
    preview_digest: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$", min_length=64, max_length=64)]
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    materials_confirmed: StrictBool

    @field_validator("reason")
    @classmethod
    def clean_reason(cls, value: str) -> str:
        return validate_display_text(value)


def digest(data: dict) -> bytes:
    return sha256(json.dumps(jsonable_encoder(data), sort_keys=True, separators=(",", ":")).encode()).digest()


def visible_basic_info(document: dict) -> list[dict]:
    block = next((item for item in document.get("blocks", []) if item.get("semantic_key") == "battery_basic"), None)
    if block is None or not block.get("visible", True):
        return []
    fields = basic_fields(document, block["block_id"])
    return [
        {"key": key, "value": field["value"].strip()}
        for key in BASIC_FIELDS
        if (field := fields.get(key)) and field.get("type") == "text" and field.get("visible", True)
        and isinstance(field.get("value"), str) and field["value"].strip()
    ]


async def bound_domain(connection, brand_id: UUID, route: dict, *, locked: bool) -> dict:
    lock = "FOR SHARE OF r, d" if locked else ""
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(f"""
            SELECT r.id, r.host, r.exact_path, r.state AS route_state, d.state AS domain_state,
                   d.tls_expires_at, d.tls_expires_at > CURRENT_TIMESTAMP AS tls_current
            FROM public.batch_routes r
            JOIN public.brand_domains d ON d.brand_id = r.brand_id AND d.id = r.domain_id AND d.host = r.host
            WHERE r.brand_id = %s AND r.id = %s AND r.kind = 'primary'
            {lock}
        """, (brand_id, route["id"]))
        return await cursor.fetchone()


def blob_present(root: Path, key: str, expected_size: int) -> bool:
    try:
        with (root / key).open("rb") as source:
            return source.seek(0, SEEK_END) == expected_size
    except OSError:
        return False


def unavailable_blobs(root: Path, rows: list[dict]) -> set[str]:
    unavailable = set()
    checked = {}
    for row in rows:
        if row["storage_backend"] == "cos":
            if not row["available"]:
                unavailable.add(row["slot_key"])
            continue
        key = row["storage_key"]
        if row["available"] and key not in checked:
            checked[key] = blob_present(root, key, row["byte_size"])
        if not checked.get(key) or not row["available"]:
            unavailable.add(row["slot_key"])
    return unavailable


async def publication_files(connection, brand_id: UUID, revision_id: UUID, root: Path, *, locked: bool):
    lock = "FOR SHARE OF g, v, f, b" if locked else ""
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(f"""
            SELECT r.slot_key, r.role, r.display_name, r.description, r.version_label, r.file_version_id, r.grant_id,
                   v.file_id, v.version_no, v.original_filename, b.media_type,
                   b.byte_size, encode(b.sha256, 'hex') AS sha256, b.storage_key, b.storage_backend, r.sort_order,
                   (g.revoked_at IS NULL AND g.revocation_requested_at IS NULL
                    AND v.trashed_at IS NULL AND f.trashed_at IS NULL AND b.state = 'ready') AS available
            FROM public.revision_file_refs r
            JOIN public.file_brand_grants g
              ON g.brand_id = r.brand_id AND g.file_version_id = r.file_version_id AND g.id = r.grant_id
            JOIN public.file_versions v ON v.id = r.file_version_id
            JOIN public.library_files f ON f.id = v.file_id
            JOIN public.file_blobs b ON b.id = v.blob_id
            WHERE r.brand_id = %s AND r.revision_id = %s AND r.visible
            ORDER BY r.sort_order, r.slot_key
            {lock}
        """, (brand_id, revision_id))
        files = await cursor.fetchall()
        await cursor.execute("""
            SELECT slot_key, role, display_name, description, version_label, file_version_id, grant_id,
                   NULL AS file_id, NULL AS version_no, NULL AS original_filename, NULL AS media_type,
                   NULL AS byte_size, NULL AS sha256, external_url, sort_order, true AS available
            FROM public.revision_file_refs
            WHERE brand_id = %s AND revision_id = %s AND visible AND external_url IS NOT NULL
        """, (brand_id, revision_id))
        links = await cursor.fetchall()
    unavailable = await run_in_threadpool(unavailable_blobs, root, files) if files else set()
    for item in files:
        item.pop("storage_key")
        item.pop("storage_backend")
        item["available"] = item["slot_key"] not in unavailable
    result = sorted([*files, *links], key=lambda item: (item["sort_order"], item["slot_key"]))
    for item in result:
        item.pop("sort_order")
    return result


async def confirmation_row(connection, brand_id: UUID, batch_id: UUID, *, digest_key: str | None = None):
    clause = "AND preview_digest = %s" if digest_key else ""
    params = (brand_id, batch_id, digest_key) if digest_key else (brand_id, batch_id)
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(f"""
            SELECT id, draft_version, preview_digest, confirmed_at
            FROM public.emergency_publication_confirmations
            WHERE brand_id = %s AND batch_id = %s {clause}
            ORDER BY confirmed_at DESC, id DESC LIMIT 1
        """, params)
        return await cursor.fetchone()


def confirmation_view(row: dict) -> dict:
    return {"id": row["id"], "draft_version": row["draft_version"], "confirmed_at": row["confirmed_at"], "status": "confirmed"}


async def collect_preview(
    connection, brand_id: UUID, batch_id: UUID, settings: Settings, *, locked: bool = False,
) -> dict:
    target = await route_target(connection, brand_id, batch_id, locked=locked)
    draft = await draft_for_attachments(connection, brand_id, batch_id, locked=locked)
    if locked:
        await connection.execute("""
            SELECT id FROM public.content_subjects
            WHERE brand_id = %s AND subject_kind = 'brand_template' FOR SHARE
        """, (brand_id,))
    profile = await load_profile(connection, brand_id)
    theme = profile_view(profile)
    batch = await fetch_entry(connection, BATCH, brand_id, batch_id)
    document, layout = batch_scan_page(draft["source_data"])
    route = target["current_route"]
    domain = await bound_domain(connection, brand_id, route, locked=locked) if route else None
    files = await publication_files(connection, brand_id, draft["id"], settings.file_root, locked=locked)
    assets = await publication_files(connection, brand_id, profile["revision_id"], settings.file_root, locked=locked)
    files = [*visible_files(document, files, layout), *assets]
    basic_info = visible_basic_info(document)
    required_languages = settings.emergency_publication_languages.get(profile["code"], ())
    locale = draft["source_locale"]
    blockers = []
    if any(target[key] != "active" for key in ("brand_status", "model_status", "variant_status", "batch_status")):
        blockers.append({"code": "INACTIVE_BATCH"})
    if batch["usage_class"] != "production":
        blockers.append({"code": "TEST_BATCH"})
    if not route:
        blockers.append({"code": "ROUTE_REQUIRED"})
    elif (
        domain is None or domain["route_state"] not in {"reserved", "serving"}
        or domain["domain_state"] != "verified" or not domain["tls_current"]
        or not production_host(domain["host"])
    ):
        blockers.append({"code": "DOMAIN_NOT_VERIFIED"})
    if not theme["public_name"] or not all(target[key] for key in ("product_label", "color_label", "batch_code")):
        blockers.append({"code": "IDENTITY_REQUIRED"})
    if not basic_info:
        blockers.append({"code": "BASIC_INFO_REQUIRED"})
    if not required_languages:
        blockers.append({"code": "LANGUAGES_NOT_APPROVED"})
    missing = [language for language in required_languages if language != locale]
    if missing:
        blockers.append({"code": "LANGUAGE_CONTENT_MISSING", "languages": missing})
    for item in files:
        if not item["available"]:
            blockers.append({"code": "ATTACHMENT_UNAVAILABLE", "slot_key": item["slot_key"]})
    review_data = {
        "brand_id": brand_id, "batch_id": batch_id, "subject_id": draft["subject_id"],
        "draft_revision_id": draft["id"], "draft_version": draft["draft_version"],
        "template_revision_id": draft["template_revision_id"], "brand_revision_id": profile["revision_id"],
        "route_id": route["id"] if route else None,
        "public_url": f'https://{route["host"]}{route["exact_path"]}' if route else None,
        "tls_expires_at": domain["tls_expires_at"] if domain else None,
        "identity": {
            "brand_name": theme["public_name"], "model": target["product_label"], "model_id": target["model_id"],
            "variant_id": target["variant_id"], "color": target["color_label"], "batch_code": target["batch_code"],
            "manufacture_month": batch["manufacture_month"], "usage_class": batch["usage_class"],
        },
        "brand_theme": {name: theme[name] for name in ("official_website_url", "primary_color", "logo_file_id",
                                                       "logo_width", "logo_href") if name in theme},
        "locale": locale, "required_languages": list(required_languages), "basic_info": basic_info, "attachments": files,
    }
    if layout:
        review_data["layout"] = layout
        review_data["title_format"] = 1
        review_data["identity"]["factory_model"] = batch["factory_model"]
        blockers.extend(
            {"code": "REQUIRED_FIELD_MISSING", **field}
            for field in missing_required_fields(document, basic_info, review_data["identity"], locale, layout, files)
        )
    page_content = project_for_page(document, basic_info, {
        **review_data["identity"], "factory_model": batch["factory_model"],
    }, locale, layout=layout)
    if page_content is not None:
        review_data["page_content"] = page_content
    if titles := scan_layout_title_values(review_data):
        review_data["layout_titles"] = titles
    preview_digest = digest(review_data).hex()
    confirmation = await confirmation_row(connection, brand_id, batch_id)
    return {
        **review_data, "preview_digest": preview_digest, "blockers": blockers,
        "publication": await publication_progress(connection, brand_id, batch_id),
        "confirmation": {
            **confirmation_view(confirmation), "matches_preview": confirmation["preview_digest"] == preview_digest,
        } if confirmation else None,
    }


async def confirm_publication(
    connection, brand_id: UUID, batch_id: UUID, body: ConfirmPublication, version: int, key: str,
    session: StaffSession, request_id: str, settings: Settings,
) -> tuple[dict, bool]:
    if settings.publication_review_required:
        raise ApiError(409, "PUBLICATION_REVIEW_REQUIRED", "请先提交审核，批准后系统会自动发布。")
    await ensure_batch_review_editable(connection, brand_id, batch_id)
    await lock_brand_admin(connection, session)
    await connection.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (
        f"emergency-publication:{brand_id}:{batch_id}:{session.user_id}:{key}",
    ))
    request_hash = digest({"version": version, "body": body.model_dump()})
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute("""
            SELECT id, draft_version, confirmed_at, request_hash
            FROM public.emergency_publication_confirmations
            WHERE brand_id = %s AND batch_id = %s AND confirmed_by = %s AND request_key = %s
        """, (brand_id, batch_id, session.user_id, key))
        replay = await cursor.fetchone()
    if replay:
        if replay["request_hash"] != request_hash:
            raise ApiError(409, "IDEMPOTENCY_CONFLICT", "该请求标识已用于另一笔发布确认。")
        return confirmation_view(replay), False
    if not body.materials_confirmed:
        raise ApiError(422, "PUBLICATION_MATERIALS_NOT_CONFIRMED", "请确认已核对真实批次、资料、附件和首发语言。")
    preview = await collect_preview(connection, brand_id, batch_id, settings, locked=True)
    match_version(version, preview["draft_version"])
    if body.preview_digest != preview["preview_digest"]:
        raise ApiError(412, "PUBLICATION_PREVIEW_CHANGED", "预览资料已更新，请重新核对。")
    if preview["blockers"]:
        raise ApiError(409, "PUBLICATION_PRECONDITION_FAILED", "当前资料未满足发布确认条件。", details={
            "blockers": preview["blockers"],
        })
    review_data = {
        name: value for name, value in preview.items() if name not in {"confirmation", "blockers", "publication"}
    }
    record = await persist_publication_confirmation(
        connection, brand_id, batch_id, review_data, body.preview_digest, body.reason, session,
        request_id, key, request_hash,
    )
    return record, True


async def persist_publication_confirmation(
    connection, brand_id: UUID, batch_id: UUID, reviewed_data: dict, preview_digest: str, reason: str,
    session: StaffSession, request_id: str, key: str, request_hash: bytes,
) -> dict:
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute("""
            INSERT INTO public.emergency_publication_confirmations (
                brand_id, batch_id, subject_id, draft_revision_id, brand_revision_id, route_id, draft_version,
                preview_digest, review_data, reason, confirmed_by, request_key, request_hash, confirmed_at
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, clock_timestamp())
            ON CONFLICT DO NOTHING
            RETURNING id, draft_version, confirmed_at
        """, (
            brand_id, batch_id, reviewed_data["subject_id"], reviewed_data["draft_revision_id"], reviewed_data["brand_revision_id"],
            reviewed_data["route_id"], reviewed_data["draft_version"], preview_digest, Jsonb(jsonable_encoder(reviewed_data)),
            reason, session.user_id, key, request_hash,
        ))
        record = await cursor.fetchone()
    if record is None:
        existing = await confirmation_row(connection, brand_id, batch_id, digest_key=preview_digest)
        raise ApiError(409, "PUBLICATION_ALREADY_CONFIRMED", "该版本已经确认发布。", details={
            "confirmation": confirmation_view(existing) if existing else None,
        })
    job_id = await enqueue_publication(connection, record["id"])
    await write_brand_audit(
        connection, request_id, session, brand_id, action="batch_publication_confirm", object_kind="production_batches",
        object_id=batch_id, reason=reason, changes={
            "confirmation_id": record["id"], "draft_revision_id": reviewed_data["draft_revision_id"], "job_id": job_id,
            "public_url": reviewed_data["public_url"], "required_languages": reviewed_data["required_languages"],
        },
    )
    return confirmation_view(record)
