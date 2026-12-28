from asyncio import to_thread
from collections import Counter
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import Field, model_validator
from starlette.responses import FileResponse

from app.errors import ApiError
from app.modules.auth.permissions import check_pages, check_permissions, is_admin, lock_permissions, require_page
from app.modules.auth.repository import StaffSession
from app.modules.auth.routes import require_staff
from app.modules.catalog.batch_links import reserve_batch_link
from app.modules.catalog.brand_support import brand_connection, lock_brand_admin, require_idempotency_key, write_brand_audit
from app.modules.catalog.entry_schemas import EntryInput, PaginationQuery, SearchText
from app.modules.catalog.identity import canonical_public_host
from app.modules.catalog.model_qr_export import (
    MODEL_EXPORT_FORMATS, ModelExportFormat, model_export_pin, model_export_selection_current, select_model_export_rows,
)
from app.modules.catalog.qr_images import DEFAULT_QR_OUTPUT_SIZE, QR_IMAGE_STANDARD
from app.modules.catalog.qr_links import (
    MAX_QR_BATCHES, MODEL_QR_EXPORT_JOB, QR_JOB, RETENTION_DAYS, add_link_previews, list_links, public_link, qr_export_permission,
    safety_block, selected_links, selection_pin,
)
from app.modules.catalog.qr_tasks import ARTIFACT_TYPES, artifact_sha256, export_folder
from app.responses import success


router = APIRouter(prefix="/api/v1", dependencies=[Depends(require_staff)])
Staff = Annotated[StaffSession, Depends(require_staff)]
EXPORTS = "/bulk-runs/qr-exports"
RUN = "/bulk-runs/{run_id}"


class LinkQuery(PaginationQuery):
    brand_id: UUID | None = None
    include_preview: bool = False
    model_id: UUID | None = None
    variant_id: UUID | None = None
    q: SearchText = ""
    state: Literal["unassigned", "reserved", "serving", "tombstone"] | None = None
    verification_status: Literal["passed", "not_checked"] | None = None


class QrSelection(EntryInput):
    batch_ids: list[UUID] = Field(min_length=1, max_length=MAX_QR_BATCHES)


class QrExportInput(EntryInput):
    delivery: Literal["single", "package"]
    selection: QrSelection
    purpose: Literal["publication", "preprint"] = "publication"
    confirmed_hosts: Annotated[dict[UUID, str], Field(max_length=MAX_QR_BATCHES)] | None = None

    @model_validator(mode="after")
    def validate_selection(self):
        ids = self.selection.batch_ids
        if len(ids) != len(set(ids)):
            raise ValueError("批次选择不能重复。")
        if self.delivery == "single" and len(ids) != 1:
            raise ValueError("单批下载只能选择一个批次。")
        if self.purpose == "preprint":
            if self.confirmed_hosts is None or set(self.confirmed_hosts) != set(ids):
                raise ValueError("请核对所选批次的全部印刷域名。")
            if any(canonical_public_host(host) != host for host in self.confirmed_hosts.values()):
                raise ValueError("请核对印刷域名。")
        elif self.confirmed_hosts is not None:
            raise ValueError("印刷域名仅用于提前出码。")
        return self


class ModelQrSelection(EntryInput):
    qr_ids: list[UUID] = Field(min_length=1, max_length=MAX_QR_BATCHES)


class ModelQrExportInput(EntryInput):
    delivery: Literal["package"] = "package"
    selection: ModelQrSelection
    purpose: Literal["preprint"] = "preprint"
    formats: tuple[ModelExportFormat, ...] = Field(default=MODEL_EXPORT_FORMATS, min_length=1, max_length=4)
    size: Literal["6.5", "7.5", "9", "10"] = DEFAULT_QR_OUTPUT_SIZE

    @model_validator(mode="after")
    def validate_selection(self):
        ids = self.selection.qr_ids
        if len(ids) != len(set(ids)):
            raise ValueError("二维码选择不能重复。")
        if len(self.formats) != len(set(self.formats)):
            raise ValueError("导出内容不能重复。")
        return self


class QrItemsQuery(PaginationQuery):
    decode_status: Literal["passed", "failed"] | None = None
    sample_status: Literal["passed", "failed", "not_sampled", "pending_publication"] | None = None


def test_environment(request: Request) -> bool:
    settings = request.app.state.settings
    return settings.publication_verify_port != 443 or settings.publication_verify_ca_file is not None


def obsolete_qr_artifact(job: dict, payload: dict) -> bool:
    if payload.get("image_standard") == QR_IMAGE_STANDARD:
        return job["state"] == "succeeded" and job["image_standard"] != QR_IMAGE_STANDARD
    return payload["test_only"] or payload["delivery"] == "single"


@router.get("/batch-links", dependencies=[Depends(require_page("page.links"))])
async def get_batch_links(request: Request, query: Annotated[LinkQuery, Query()], session: Staff):
    test_only = test_environment(request)
    async with brand_connection(request) as connection:
        data = await list_links(connection, query, isolation=test_only)
    if query.include_preview and "qr.export.single" in session.permissions:
        await to_thread(add_link_previews, data["items"], allow_preprint=is_admin(session.role))
    return success(request, {**data, "test_only": test_only})


@router.get("/batch-links/{batch_id}", dependencies=[Depends(require_page("page.batches", "page.links"))])
async def get_batch_qr_link(request: Request, batch_id: UUID, session: Staff):
    test_only = test_environment(request)
    async with brand_connection(request) as connection:
        rows = await selected_links(connection, [batch_id])
        if not rows:
            raise ApiError(404, "RESOURCE_NOT_FOUND", "找不到该批次。")
        row = rows[0]
        link = public_link(row, isolation=test_only)
        run_ids = {"publication": None, "preprint": None}
        purposes = run_ids if is_admin(session.role) else ("publication",)
        if "qr.export.single" not in session.permissions:
            purposes = ()
        for purpose in purposes:
            if row["route_id"] is None or safety_block(
                row, isolation=test_only, purpose=purpose, issued_only=not is_admin(session.role),
            ):
                continue
            identity = {
                "actor_id": str(session.user_id), "batch_ids": [str(batch_id)],
                "delivery": "single", "pins": [selection_pin(row, purpose=purpose)], "test_only": test_only,
                "image_standard": QR_IMAGE_STANDARD, "auth_version": session.auth_version,
            }
            result = await connection.execute("""
                SELECT id FROM public.background_jobs
                WHERE kind = %s AND payload @> %s
                  AND COALESCE(payload->>'purpose', 'publication') = %s
                  AND (state IN ('queued', 'running')
                       OR (state = 'succeeded' AND result->>'image_standard' = %s
                           AND finished_at + %s * interval '1 day' > CURRENT_TIMESTAMP))
                ORDER BY created_at DESC, id DESC LIMIT 1
            """, (QR_JOB, Jsonb(identity), purpose, QR_IMAGE_STANDARD, RETENTION_DAYS))
            previous = await result.fetchone()
            if previous:
                run_ids[purpose] = previous[0]
    return success(request, {
        "link": link, "single_run_id": run_ids["publication"], "preprint_run_id": run_ids["preprint"], "test_only": test_only,
    })


def check_export_rows(
    rows: list[dict], batch_ids: list[UUID], *, isolation: bool, purpose: str, hosts: dict[str, str] | None,
    issued_only: bool = False,
) -> None:
    if len(rows) != len(batch_ids):
        raise ApiError(404, "RESOURCE_NOT_FOUND", "所选批次中有记录已无法访问。")
    blocked = [
        {"batch_id": row["batch_id"], "reason": reason}
        for row in rows
        if (reason := safety_block(row, isolation=isolation, purpose=purpose, issued_only=issued_only))
    ]
    if blocked:
        raise ApiError(409, "QR_NOT_READY", "所选批次中有记录尚未达到二维码导出条件。", details={"items": blocked})
    if hosts is not None and any(hosts[str(row["batch_id"])] != row["preprint_host"] for row in rows):
        raise ApiError(409, "PREPRINT_DOMAIN_CHANGED", "印刷域名已变化，请重新核对所选批次的域名。")


def authorize_qr_export(session: StaffSession, delivery: str, purpose: str) -> None:
    pages = ("page.links",) if delivery == "package" else ("page.batches", "page.links")
    check_pages(session, *pages)
    if purpose == "preprint" and not is_admin(session.role):
        raise ApiError(403, "ACCESS_DENIED", "只有管理员可以提前生成印刷二维码。")
    check_permissions(session, qr_export_permission(delivery))


async def audit_export_request(connection, run_id: UUID, payload: dict, session: StaffSession) -> None:
    action = "model_qr_export_request" if "qr_ids" in payload else "batch_qr_export_request"
    brand_counts = Counter(pin["brand_id"] for pin in payload["pins"])
    for brand_id, count in brand_counts.items():
        await write_brand_audit(
            connection, payload["request_id"], session, UUID(brand_id),
            action=action, object_kind="qr_export", object_id=run_id,
            changes={
                "count": count, "delivery": payload["delivery"], "purpose": payload["purpose"],
                "test_only": payload["test_only"], "size": payload.get("size", DEFAULT_QR_OUTPUT_SIZE),
                **({"formats": payload["formats"]} if "formats" in payload else {}),
            },
        )


async def queue_model_export(request: Request, body: ModelQrExportInput, session: StaffSession) -> UUID:
    check_permissions(session, "qr.export.bulk")
    request_key = require_idempotency_key(request, "二维码导出")
    job_key = f"model-qr-export:{session.user_id}:{request_key}"
    qr_ids = sorted(body.selection.qr_ids)
    selection = [str(qr_id) for qr_id in qr_ids]
    formats = sorted(body.formats)
    test_only = test_environment(request)
    async with brand_connection(request) as connection, connection.transaction():
        await lock_permissions(connection, session, "qr.export.bulk")
        await connection.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (job_key,))
        existing = await connection.execute("""
            SELECT id, payload FROM public.background_jobs WHERE kind = %s AND idempotency_key = %s
        """, (MODEL_QR_EXPORT_JOB, job_key))
        if previous := await existing.fetchone():
            run_id, payload = previous
            if (payload["qr_ids"], payload["test_only"], sorted(payload.get("formats", MODEL_EXPORT_FORMATS)),
                payload.get("size", DEFAULT_QR_OUTPUT_SIZE)) != (selection, test_only, formats, body.size):
                raise ApiError(409, "IDEMPOTENCY_CONFLICT", "此幂等键已用于另一笔二维码导出。")
            return run_id

        await connection.execute("""
            SELECT id FROM public.model_qr_codes WHERE id = ANY(%s::uuid[]) ORDER BY id FOR UPDATE
        """, (qr_ids,))
        rows = await select_model_export_rows(connection, qr_ids)
        if len(rows) != len(qr_ids):
            raise ApiError(404, "RESOURCE_NOT_FOUND", "所选二维码中有记录已无法访问。")
        payload = {
            "actor_id": str(session.user_id), "actor_name": session.display_name, "auth_version": session.auth_version,
            "request_id": request.state.request_id, "qr_ids": selection, "pins": [model_export_pin(row) for row in rows],
            "formats": formats, "size": body.size,
            "delivery": "package", "test_only": test_only, "purpose": "preprint", "image_standard": QR_IMAGE_STANDARD,
        }
        created = await connection.execute("""
            INSERT INTO public.background_jobs (kind, payload, idempotency_key)
            VALUES (%s, %s, %s) RETURNING id
        """, (MODEL_QR_EXPORT_JOB, Jsonb(payload), job_key))
        run_id = (await created.fetchone())[0]
        await connection.execute("""
            UPDATE public.model_qr_codes SET export_job_id = %s WHERE id = ANY(%s::uuid[])
        """, (run_id, qr_ids))
        await audit_export_request(connection, run_id, payload, session)
        await connection.execute("NOTIFY pbdmps_jobs")
    return run_id


@router.post(EXPORTS, status_code=202)
async def create_qr_export(request: Request, body: QrExportInput | ModelQrExportInput, session: Staff):
    if isinstance(body, ModelQrExportInput):
        run_id = await queue_model_export(request, body, session)
        response = success(request, {"resource_id": run_id}, status_code=202)
        response.headers["Location"] = f"/api/v1{EXPORTS}/{run_id}"
        return response
    request_key = require_idempotency_key(request, "二维码导出")
    job_key = f"qr-export:{session.user_id}:{request_key}"
    batch_ids = sorted(body.selection.batch_ids)
    selection = [str(batch_id) for batch_id in batch_ids]
    test_only = test_environment(request)
    purpose = body.purpose
    authorize_qr_export(session, body.delivery, purpose)
    issued_only = not is_admin(session.role)
    hosts = {str(batch_id): host for batch_id, host in body.confirmed_hosts.items()} if body.confirmed_hosts else None
    async with brand_connection(request) as connection, connection.transaction():
        await lock_permissions(connection, session, qr_export_permission(body.delivery))
        if purpose == "preprint":
            await lock_brand_admin(connection, session)
        await connection.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (job_key,))
        existing = await connection.execute("""
            SELECT id, payload FROM public.background_jobs WHERE kind = %s AND idempotency_key = %s
        """, (QR_JOB, job_key))
        previous = await existing.fetchone()
        if previous:
            run_id, payload = previous
            if (
                payload["batch_ids"], payload["delivery"], payload["test_only"],
                payload.get("purpose", "publication"), payload.get("confirmed_hosts"),
            ) != (selection, body.delivery, test_only, purpose, hosts):
                raise ApiError(409, "IDEMPOTENCY_CONFLICT", "此幂等键已用于另一笔二维码导出。")
        else:
            rows = await selected_links(connection, batch_ids)
            check_export_rows(rows, batch_ids, isolation=test_only, purpose=purpose, hosts=hosts, issued_only=issued_only)
            if hosts is not None:
                for row in sorted(rows, key=lambda item: (item["brand_id"], item["batch_id"])):
                    if row["route_id"] is None:
                        await reserve_batch_link(
                            connection, row["brand_id"], row["batch_id"], session, request.state.request_id,
                            preprint_host=hosts[str(row["batch_id"])],
                        )
                rows = await selected_links(connection, batch_ids)
                check_export_rows(rows, batch_ids, isolation=test_only, purpose=purpose, hosts=hosts)
            payload = {
                "actor_id": str(session.user_id), "actor_name": session.display_name, "auth_version": session.auth_version,
                "request_id": request.state.request_id, "batch_ids": selection,
                "pins": [selection_pin(row, purpose=purpose) for row in rows], "delivery": body.delivery, "test_only": test_only,
                "purpose": purpose, "issued_only": issued_only, "size": body.size,
                **({"confirmed_hosts": hosts} if hosts is not None else {}),
                "image_standard": QR_IMAGE_STANDARD,
            }
            created = await connection.execute("""
                INSERT INTO public.background_jobs (kind, payload, idempotency_key)
                VALUES (%s, %s, %s) RETURNING id
            """, (QR_JOB, Jsonb(payload), job_key))
            run_id = (await created.fetchone())[0]
            await audit_export_request(connection, run_id, payload, session)
            await connection.execute("NOTIFY pbdmps_jobs")
    response = success(request, {"resource_id": run_id}, status_code=202)
    response.headers["Location"] = f"/api/v1{EXPORTS}/{run_id}"
    return response


async def owned_run(connection, run_id: UUID, session: StaffSession) -> dict:
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute("""
            SELECT id, state, attempts, last_error, payload, created_at, finished_at, result->'artifacts' AS artifacts,
                   result->>'image_standard' AS image_standard,
                   COALESCE(jsonb_array_length(result->'items'), 0) AS processed,
                   (SELECT COALESCE(jsonb_object_agg(sample_status, count), '{}')
                    FROM (
                        SELECT item->>'sample_status' AS sample_status, count(*) AS count
                        FROM jsonb_array_elements(result->'items') AS item
                        WHERE item->>'sample_status' IS NOT NULL GROUP BY 1
                    ) counts) AS sample_summary,
                   finished_at + %s * interval '1 day' AS expires_at,
                   COALESCE(finished_at + %s * interval '1 day' <= CURRENT_TIMESTAMP, false) AS expired
            FROM public.background_jobs
            WHERE id = %s AND kind IN (%s, %s) AND payload->>'actor_id' = %s
        """, (RETENTION_DAYS, RETENTION_DAYS, run_id, QR_JOB, MODEL_QR_EXPORT_JOB, str(session.user_id)))
        job = await cursor.fetchone()
    if job is None:
        raise ApiError(404, "RESOURCE_NOT_FOUND", "找不到该二维码导出任务。")
    payload = job["payload"]
    if "qr_ids" in payload:
        check_permissions(session, "qr.export.bulk")
    else:
        authorize_qr_export(session, payload["delivery"], payload.get("purpose", "publication"))
    return job


@router.get(f"{EXPORTS}/{{run_id}}")
async def get_qr_export(request: Request, run_id: UUID, session: Staff):
    async with brand_connection(request) as connection:
        job = await owned_run(connection, run_id, session)
        payload = job.pop("payload")
        reason = "QR_IMAGE_STANDARD_CHANGED" if obsolete_qr_artifact(job, payload) else None
        if reason is None and job["state"] == "succeeded" and not job["expired"] and "qr_ids" in payload:
            rows = await select_model_export_rows(connection, [UUID(qr_id) for qr_id in payload["qr_ids"]])
            if not model_export_selection_current(rows, payload["pins"]):
                reason = "QR_SELECTION_CHANGED"
    if job["expired"] or job["state"] != "succeeded" or reason:
        job["artifacts"] = []
    return success(request, {
        **job, "batch_ids": payload.get("batch_ids", []),
        **({"qr_ids": payload["qr_ids"], "formats": payload.get("formats", MODEL_EXPORT_FORMATS),
            "size": payload.get("size", DEFAULT_QR_OUTPUT_SIZE)} if "qr_ids" in payload else {}),
        "total": len(payload.get("qr_ids", payload.get("batch_ids", []))),
        "delivery": payload["delivery"], "test_only": payload["test_only"],
        "purpose": payload.get("purpose", "publication"), "confirmed_hosts": payload.get("confirmed_hosts"),
        "requires_regeneration": reason is not None, "regeneration_reason": reason,
    })


@router.get(f"{RUN}/qr-items")
async def get_qr_items(request: Request, run_id: UUID, query: Annotated[QrItemsQuery, Query()], session: Staff):
    async with brand_connection(request) as connection:
        await owned_run(connection, run_id, session)
        async with connection.cursor(row_factory=dict_row) as cursor:
            await cursor.execute("""
                WITH matched AS (
                    SELECT value AS item, ordinality FROM public.background_jobs j,
                        jsonb_array_elements(j.result->'items') WITH ORDINALITY
                    WHERE j.id = %s AND (%s::text IS NULL OR value->>'sample_status' = %s)
                      AND (%s::text IS NULL OR (
                          CASE WHEN value->>'png_status' = 'failed' OR value->>'svg_status' = 'failed'
                               THEN 'failed'
                               WHEN value->>'png_status' = 'passed' AND value->>'svg_status' = 'passed'
                               THEN 'passed' END
                      ) = %s)
                ), selected AS (SELECT * FROM matched ORDER BY ordinality LIMIT %s OFFSET %s)
                SELECT (SELECT count(*) FROM matched) AS total,
                       COALESCE(jsonb_agg(item ORDER BY ordinality), '[]') AS items FROM selected
            """, (
                run_id, query.sample_status, query.sample_status, query.decode_status, query.decode_status,
                query.page_size, (query.page - 1) * query.page_size,
            ))
            result = await cursor.fetchone()
    return success(request, {**result, "page": query.page, "page_size": query.page_size})


@router.get(f"{RUN}/qr-artifacts/{{artifact_id}}")
async def download_qr_artifact(
    request: Request, run_id: UUID,
    artifact_id: Literal["batch.png", "batch.svg", "batch.pdf", "qr-export.zip", "manifest.csv", "manifest.xlsx", "verification.json"],
    session: Staff,
    preview: bool = False,
):
    if preview and artifact_id != "batch.png":
        raise ApiError(422, "VALIDATION_FAILED", "仅支持预览 PNG 二维码。")
    async with brand_connection(request) as connection, connection.transaction():
        job = await owned_run(connection, run_id, session)
        if job["expired"]:
            raise ApiError(410, "ARTIFACT_EXPIRED", "二维码下载已过期，请重新导出。")
        payload = job["payload"]
        await lock_permissions(connection, session, qr_export_permission(payload["delivery"]))
        if obsolete_qr_artifact(job, payload):
            raise ApiError(409, "QR_IMAGE_STANDARD_CHANGED", "二维码生成标准已更新，请重新导出。")
        artifact = next((item for item in job["artifacts"] or [] if item["id"] == artifact_id), None)
        if job["state"] != "succeeded" or artifact is None:
            raise ApiError(404, "RESOURCE_NOT_FOUND", "二维码文件当前不可下载。")
        if payload["test_only"] != test_environment(request):
            raise ApiError(409, "QR_ENVIRONMENT_MISMATCH", "二维码文件来自另一种核验环境。")
        purpose = payload.get("purpose", "publication")
        if "qr_ids" in payload:
            rows = await select_model_export_rows(connection, [UUID(qr_id) for qr_id in payload["qr_ids"]])
            if not model_export_selection_current(rows, payload["pins"]):
                raise ApiError(409, "QR_SELECTION_CHANGED", "二维码归属或公开版本已变化，请重新导出。")
            action = "model_qr_download"
        else:
            rows = await selected_links(connection, [UUID(batch_id) for batch_id in payload["batch_ids"]])
            if [selection_pin(row, purpose=purpose) for row in rows] != payload["pins"] or any(
                safety_block(
                    row, isolation=payload["test_only"], purpose=purpose, issued_only=not is_admin(session.role),
                ) for row in rows
            ):
                raise ApiError(409, "QR_SELECTION_CHANGED", "批次发布状态或版本已变化，请重新导出。")
            action = "batch_qr_download"
        path = export_folder(request.app.state.settings.file_root, run_id) / artifact_id
        try:
            intact = await to_thread(artifact_sha256, path) == artifact["sha256"]
        except OSError:
            intact = False
        if not intact:
            raise ApiError(404, "RESOURCE_NOT_FOUND", "二维码文件不可用，请重新导出。")
        if not preview:
            for brand_id in sorted({row["brand_id"] for row in rows}):
                await write_brand_audit(
                    connection, request.state.request_id, session, brand_id,
                    action=action, object_kind="qr_export", object_id=run_id,
                    changes={"artifact": artifact_id, "test_only": payload["test_only"], "purpose": purpose},
                )
    return FileResponse(
        path, filename=artifact["filename"], media_type=ARTIFACT_TYPES[artifact_id],
        content_disposition_type="inline" if preview else "attachment",
        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
    )
