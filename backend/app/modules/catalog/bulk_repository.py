from collections import Counter
from uuid import UUID

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.errors import ApiError
from app.modules.auth.permissions import lock_permissions
from app.modules.auth.repository import StaffSession
from app.modules.catalog.brand_support import match_version, write_brand_audit
from app.modules.catalog.bulk_schemas import BULK_SCHEMA_VERSION, BulkImport
from app.modules.catalog.bulk_validation import CheckedRow, calculate_digest, check_rows
from app.modules.catalog.entry_repository import BATCH, insert_entry, read_brand_status


RUN_FIELDS = "id, brand_id, dataset, format, mode, schema_version, status, version, validation_digest, summary"


def run_response(row: dict) -> dict:
    return {key: row[key] for key in (
        "id", "brand_id", "dataset", "format", "mode", "schema_version",
        "status", "version", "validation_digest", "summary",
    )}


def stale_validation() -> ApiError:
    return ApiError(409, "IMPORT_VALIDATION_STALE", "品牌资料、批号或默认资料已变更，请重新校验后再确认。")


async def read_run(connection, run_id: UUID, actor_id: UUID, *, locked: bool = False) -> dict:
    lock = "FOR UPDATE" if locked else ""
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(f"""
            SELECT {RUN_FIELDS}, confirm_key, confirm_version FROM public.bulk_runs
            WHERE id = %s AND requested_by = %s {lock}
        """, (run_id, actor_id))
        row = await cursor.fetchone()
    if row is None:
        raise ApiError(404, "RESOURCE_NOT_FOUND", "没有找到该批量录入记录。")
    return row


async def save_rows(connection, run_id: UUID, brand_id: UUID, rows: list[CheckedRow]) -> None:
    async with connection.cursor() as cursor:
        await cursor.executemany("""
            INSERT INTO public.bulk_rows
                (run_id, brand_id, source_row, payload, model_id, variant_id, existing_batch_id,
                 source_revision_id, batch_code, model_name, color_name, outcome, issues)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """, [(
            run_id, brand_id, row.source_row, Jsonb(row.payload), row.model_id, row.variant_id,
            row.existing_batch_id, row.source_revision_id, row.batch_code, row.model_name,
            row.color_name, row.outcome, Jsonb(row.issues),
        ) for row in rows])


async def create_run(connection, body: BulkImport, session: StaffSession, request_key: str) -> dict:
    await lock_permissions(connection, session, "batch.import", "batch.create")
    payload_digest = calculate_digest(body.model_dump(mode="json"))
    await connection.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (
        f"bulk-intake:{session.user_id}:{request_key}",
    ))
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(f"""
            SELECT {RUN_FIELDS}, input_digest FROM public.bulk_runs
            WHERE requested_by = %s AND request_key = %s
        """, (session.user_id, request_key))
        existing = await cursor.fetchone()
        if existing is not None:
            if existing["input_digest"] != payload_digest:
                raise ApiError(409, "IDEMPOTENCY_CONFLICT", "此幂等键已用于另一笔批量校验请求。")
            return run_response(existing)

        await read_brand_status(connection, body.brand_id, write=True)
        rows, validation_digest = await check_rows(connection, body.brand_id, body.rows)
        outcomes = Counter(row.outcome for row in rows)
        summary = {
            "total": len(rows), "valid": outcomes["valid"], "duplicates": outcomes["duplicate"],
            "invalid": outcomes["invalid"], "processed": 0,
        }
        status = "ready" if summary["total"] == summary["valid"] else "invalid"
        await cursor.execute(f"""
            INSERT INTO public.bulk_runs
                (brand_id, requested_by, request_key, input_digest, schema_version, dataset,
                 format, mode, status, validation_digest, summary)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING {RUN_FIELDS}
        """, (
            body.brand_id, session.user_id, request_key, payload_digest, body.schema_version, body.dataset,
            body.format, body.mode, status, validation_digest, Jsonb(summary),
        ))
        run = await cursor.fetchone()

    await save_rows(connection, run["id"], body.brand_id, rows)
    return run


async def list_run_rows(connection, run_id: UUID, actor_id: UUID, page: int, page_size: int) -> dict:
    run = await read_run(connection, run_id, actor_id)
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute("""
            SELECT source_row, outcome, issues, batch_code, model_name, color_name, batch_id, existing_batch_id
            FROM public.bulk_rows WHERE run_id = %s ORDER BY source_row LIMIT %s OFFSET %s
        """, (run_id, page_size, (page - 1) * page_size))
        rows = await cursor.fetchall()
    return {"items": rows, "page": page, "page_size": page_size, "total": run["summary"]["total"]}


async def confirm_run(
    connection, run_id: UUID, session: StaffSession, request_id: str,
    request_key: str, expected_version: int, validation_digest: str,
) -> dict:
    await lock_permissions(connection, session, "batch.import", "batch.create")
    run = await read_run(connection, run_id, session.user_id, locked=True)
    if run["confirm_key"] == request_key:
        if run["validation_digest"] != validation_digest or run["confirm_version"] != expected_version:
            raise ApiError(409, "IDEMPOTENCY_CONFLICT", "此幂等键已用于另一笔确认请求。")
        return run_response(run)
    if run["status"] != "ready":
        raise ApiError(409, "IMPORT_NOT_READY", "只有全部行通过校验且尚未完成的录入可以确认。")
    match_version(expected_version, run["version"])
    if run["validation_digest"] != validation_digest or run["schema_version"] != BULK_SCHEMA_VERSION:
        raise stale_validation()

    brand_id = run["brand_id"]
    try:
        await read_brand_status(connection, brand_id, write=True)
    except ApiError as exc:
        if exc.code == "STATE_CONFLICT":
            raise stale_validation() from exc
        raise

    result = await connection.execute("""
        SELECT source_row, payload FROM public.bulk_rows WHERE run_id = %s ORDER BY source_row
    """, (run_id,))
    raw_rows = [{**payload, "row_no": source_row} for source_row, payload in await result.fetchall()]
    rows, current_digest = await check_rows(connection, brand_id, raw_rows, locked=True)
    if current_digest != validation_digest or any(row.outcome != "valid" for row in rows):
        raise stale_validation()

    for row in sorted(rows, key=lambda item: item.identity):
        try:
            batch_id = await insert_entry(connection, BATCH, brand_id, None, row.create_body, session.user_id)
        except ApiError as exc:
            if exc.code in {"BATCH_DUPLICATE", "DEFAULT_SOURCE_CHANGED", "STATE_CONFLICT", "RESOURCE_NOT_FOUND", "VALIDATION_FAILED"}:
                raise stale_validation() from exc
            raise
        await connection.execute("""
            UPDATE public.bulk_rows SET batch_id = %s, outcome = 'applied'
            WHERE run_id = %s AND source_row = %s
        """, (batch_id, run_id, row.source_row))
        await write_brand_audit(
            connection, request_id, session, brand_id, action="batch_create", object_kind=BATCH.table,
            object_id=batch_id, changes={"after": row.create_body.model_dump(), "bulk_run_id": run_id, "source_row": row.source_row},
        )

    summary = {**run["summary"], "processed": len(rows)}
    await write_brand_audit(
        connection, request_id, session, brand_id, action="bulk_import_confirm", object_kind="bulk_runs",
        object_id=run_id, changes={"summary": summary, "validation_digest": validation_digest},
    )
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(f"""
            UPDATE public.bulk_runs SET status = 'succeeded', version = version + 1, summary = %s,
                confirm_key = %s, confirm_version = %s, confirmed_at = CURRENT_TIMESTAMP
            WHERE id = %s RETURNING {RUN_FIELDS}
        """, (Jsonb(summary), request_key, expected_version, run_id))
        return await cursor.fetchone()
