from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from psycopg.rows import dict_row
from pydantic import AfterValidator, StringConstraints

from app.errors import ApiError
from app.modules.auth.permissions import require_page
from app.modules.auth.repository import StaffSession
from app.modules.catalog.brand_support import (
    brand_connection, lock_brand_admin, require_brand_admin, require_idempotency_key,
    validate_display_text, write_brand_audit,
)
from app.modules.catalog.content_routes import brand_preview_assets, preview_attachment_url
from app.modules.catalog.entry_schemas import EntryInput, PaginationQuery
from app.modules.catalog.model_qr_diff import compare_qr_snapshots
from app.modules.catalog.model_qr_repository import check_withdrawal_idle, one_qr, queue_model_qr_job
from app.modules.catalog.publication_page import localized_approved, render_page
from app.modules.catalog.scan_translation import ScanTranslationLocale
from app.responses import success


router = APIRouter(prefix="/api/v1", tags=["二维码公开版本"], dependencies=[Depends(require_page("page.models", "page.links"))])
Admin = Annotated[StaffSession, Depends(require_brand_admin)]
QR_ITEM = "/brands/{brand_id}/models/{model_id}/qr-codes/{qr_id}"
HISTORY = f"{QR_ITEM}/publication-history"
VERIFIED = """
    kind = 'model_qr.publish' AND payload->>'qr_id' = %s
    AND state = 'succeeded' AND result->>'status' = 'verified'
"""


class RollbackModelQr(EntryInput):
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500),
                      AfterValidator(validate_display_text)]
    expected_release_id: UUID


def missing_release() -> ApiError:
    return ApiError(404, "MODEL_QR_RELEASE_NOT_FOUND", "该二维码没有这条已核验的公开版本。")


async def read_release(connection, qr_id: UUID, release_id: UUID) -> dict:
    result = await connection.execute(
        f"SELECT payload FROM public.background_jobs WHERE id = %s AND {VERIFIED}", (release_id, str(qr_id)),
    )
    if not (row := await result.fetchone()):
        raise missing_release()
    return row[0]


async def base_release(connection, qr_id: UUID, snapshot: dict, submitted_at) -> dict | None:
    if "base_release_id" in snapshot:
        release_id = snapshot["base_release_id"]
        return await read_release(connection, qr_id, UUID(release_id)) if release_id else None
    result = await connection.execute(
        f"""
        SELECT payload FROM public.background_jobs WHERE {VERIFIED} AND finished_at <= %s
        ORDER BY finished_at DESC, id DESC LIMIT 1
        """,
        (str(qr_id), submitted_at),
    )
    return release[0] if (release := await result.fetchone()) else None


@router.get(HISTORY)
async def get_model_qr_publication_history(
    request: Request, brand_id: UUID, model_id: UUID, qr_id: UUID, query: Annotated[PaginationQuery, Query()],
):
    async with brand_connection(request) as connection, connection.transaction():
        await connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        qr = await one_qr(connection, brand_id, model_id, qr_id)
        active_release = qr["published_release_id"]
        async with connection.cursor(row_factory=dict_row) as cursor:
            await cursor.execute(f"""
                WITH verified AS (
                    SELECT id, (payload->>'version')::bigint AS version, finished_at AS published_at,
                           COALESCE(id = %s, false) AS active,
                           payload #>> '{{rollback,source_release_id}}' AS rollback_source_id
                    FROM public.background_jobs WHERE {VERIFIED}
                ), selected AS (
                    SELECT * FROM verified ORDER BY published_at DESC, id DESC LIMIT %s OFFSET %s
                )
                SELECT COALESCE(jsonb_agg(to_jsonb(selected) ORDER BY published_at DESC, id DESC), '[]') AS items,
                       (SELECT count(*) FROM verified) AS total FROM selected
            """, (active_release, str(qr_id), query.page_size, (query.page - 1) * query.page_size))
            history = await cursor.fetchone()
    return success(request, {**history, "page": query.page, "page_size": query.page_size,
                             "active_release_id": active_release})


def snapshot_locales(snapshot: dict) -> list[str]:
    approved = snapshot["approved"]
    return approved.get("required_languages") or [approved["locale"]]


def snapshot_comparison(current: dict | None, proposed: dict, brand_id: UUID, locale: str | None) -> dict:
    current_locales = snapshot_locales(current) if current else []
    proposed_locales = snapshot_locales(proposed)
    locales = list(dict.fromkeys((*proposed_locales, *current_locales)))
    selected = locale or proposed["approved"]["locale"]
    if selected not in locales:
        raise ApiError(422, "MODEL_QR_REVIEW_LANGUAGE_UNAVAILABLE", "审核的两个版本都没有这门语言。")
    language_changes = []
    changes = []
    for language in locales:
        if language not in current_locales:
            status = "added"
            if current is None and language == selected:
                changes = compare_qr_snapshots(None, localized_snapshot(proposed, language))
        elif language not in proposed_locales:
            status = "removed"
        else:
            differences = compare_qr_snapshots(localized_snapshot(current, language), localized_snapshot(proposed, language))
            status = "modified" if differences else "unchanged"
            if language == selected:
                changes = differences
        language_changes.append({"locale": language, "status": status})
    return {
        "current_html": snapshot_html(current, brand_id, selected) if selected in current_locales else None,
        "proposed_html": snapshot_html(proposed, brand_id, selected) if selected in proposed_locales else None,
        "current_version": current["version"] if current else None,
        "proposed_version": proposed["version"],
        "changes": changes,
        "locales": locales,
        "locale": selected,
        "language_changes": language_changes,
        "translation_progress": proposed["approved"].get("translation_progress", []),
    }


def localized_snapshot(snapshot: dict, locale: str) -> dict:
    return {**snapshot, "approved": localized_approved(snapshot["approved"], locale)}


def snapshot_html(snapshot: dict, brand_id: UUID, locale: str | None = None) -> str:
    approved = snapshot["approved"]
    languages = snapshot_locales(snapshot)
    if locale in languages:
        approved = localized_approved(approved, locale)
    elif locale and "en" in languages:
        approved = localized_approved(approved, "en")
    files = approved["attachments"]
    assets = {item["slot_key"]: preview_attachment_url(item) for item in files}
    if logo := approved["brand_theme"].get("logo_file_id"):
        assets["logo"] = f"/api/v1/brands/{brand_id}/profile-draft/logo-files/{logo}"
    assets.update(brand_preview_assets(files))
    return render_page({**approved, "draft_preview": True}, assets, model_preview=True,
                       dynamic_titles=approved.get("title_format") == 1).decode()


@router.get(f"{HISTORY}/{{release_id}}")
async def get_model_qr_publication_version(request: Request, brand_id: UUID, model_id: UUID, qr_id: UUID,
                                           release_id: UUID, locale: str | None = None):
    async with brand_connection(request) as connection, connection.transaction():
        await one_qr(connection, brand_id, model_id, qr_id)
        snapshot = await read_release(connection, qr_id, release_id)
    return success(request, {"html": snapshot_html(snapshot, brand_id, locale), "version": snapshot["version"],
                             "locales": snapshot_locales(snapshot)})


@router.get(f"{QR_ITEM}/reviews/comparison")
async def get_model_qr_review_comparison(request: Request, brand_id: UUID, model_id: UUID, qr_id: UUID,
                                        locale: ScanTranslationLocale | None = None):
    async with brand_connection(request) as connection, connection.transaction():
        await connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        qr = await one_qr(connection, brand_id, model_id, qr_id)
        if qr["review_status"] != "pending":
            raise ApiError(404, "MODEL_QR_REVIEW_NOT_PENDING", "该二维码没有正在审核的版本。")
        result = await connection.execute(
            "SELECT snapshot, submitted_at FROM public.model_qr_reviews WHERE id = %s", (qr["review_id"],),
        )
        proposed, submitted_at = await result.fetchone()
        current = await base_release(connection, qr_id, proposed, submitted_at)
    return success(request, snapshot_comparison(current, proposed, brand_id, locale))


@router.post(f"{HISTORY}/{{release_id}}/rollback", status_code=202)
async def post_model_qr_rollback(
    request: Request, brand_id: UUID, model_id: UUID, qr_id: UUID, release_id: UUID,
    body: RollbackModelQr, session: Admin,
):
    key = require_idempotency_key(request, "回滚二维码公开版本")
    rollback = {
        "source_release_id": str(release_id), "expected_release_id": str(body.expected_release_id),
        "reason": body.reason, "request_key": key,
    }
    async with brand_connection(request) as connection, connection.transaction():
        await lock_brand_admin(connection, session)
        qr = await one_qr(connection, brand_id, model_id, qr_id, locked=True)
        result = await connection.execute("""
            SELECT id, payload->'rollback' FROM public.background_jobs
            WHERE kind = 'model_qr.publish' AND payload->>'qr_id' = %s AND payload->>'confirmed_by' = %s
                AND payload #>> '{rollback,request_key}' = %s LIMIT 1
        """, (str(qr_id), str(session.user_id), key))
        if existing := await result.fetchone():
            if existing[1] != rollback:
                raise ApiError(409, "IDEMPOTENCY_CONFLICT", "该回滚请求标识已用于其他操作。")
            job_id = existing[0]
        else:
            check_withdrawal_idle(qr)
            if qr["job_state"] in {"queued", "running"} or qr["review_status"] == "pending":
                raise ApiError(409, "MODEL_QR_PUBLICATION_IN_PROGRESS", "请等待当前审核或发布完成后再回滚。")
            if qr["published_release_id"] != body.expected_release_id:
                raise ApiError(409, "MODEL_QR_RELEASE_CONFLICT", "当前公开版本已变更，请重新核对后再回滚。")
            if qr["published_release_id"] == release_id:
                raise ApiError(409, "MODEL_QR_RELEASE_CURRENT", "所选版本已在线上生效。")
            source = await read_release(connection, qr_id, release_id)
            if source["approved"]["public_url"] != qr["url"]:
                raise ApiError(409, "PUBLICATION_ROUTE_INVALID", "所选版本与二维码的固定地址不一致。")
            payload = {**source, "confirmed_by": session.user_id, "formal_review": True, "rollback": rollback}
            job_id = await queue_model_qr_job(connection, "model_qr.publish", payload)
            await connection.execute("UPDATE public.model_qr_codes SET job_id = %s WHERE id = %s", (job_id, qr_id))
            await write_brand_audit(
                connection, request.state.request_id, session, brand_id, action="model_qr_rollback",
                object_kind="model_qr_codes", object_id=qr_id, reason=body.reason,
                changes={"job_id": job_id, "review_id": source.get("review_id"),
                         "source_release_id": release_id, "before_release_id": body.expected_release_id},
            )
    return success(request, {"job_id": job_id, "source_release_id": release_id}, status_code=202)
