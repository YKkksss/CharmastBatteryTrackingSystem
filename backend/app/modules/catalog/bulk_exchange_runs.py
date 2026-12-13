import csv
import io
import json
from hashlib import sha256
from uuid import UUID

from fastapi.encoders import jsonable_encoder
from psycopg.rows import class_row, dict_row
from psycopg.types.json import Jsonb

from app.errors import ApiError
from app.modules.auth.permissions import check_pages, check_permissions, lock_permissions
from app.modules.auth.repository import StaffSession
from app.modules.catalog.brand_support import match_version
from app.modules.catalog.qr_tasks import csv_value


EXCHANGE_JOB = "catalog.bulk_exchange"
MAX_UPLOAD_BYTES = 32 * 1024 * 1024
VIEW_FIELDS = """
    r.id, r.operation, r.dataset, r.format, r.mode, r.version,
    CASE WHEN r.status IN ('pending', 'executing') AND j.state = 'running'
         THEN r.summary || COALESCE(j.result->'progress', '{}') ELSE r.summary END AS summary,
    r.validation_digest,
    r.created_at, COALESCE(r.finished_at, j.finished_at) AS finished_at,
    CASE
        WHEN r.status IN ('pending', 'executing') AND j.state = 'failed' THEN 'failed'
        WHEN r.status IN ('pending', 'executing', 'ready') AND r.expires_at <= now() THEN 'failed'
        WHEN r.status = 'pending' AND j.state = 'running' AND r.operation = 'import' THEN 'validating'
        WHEN r.status = 'pending' AND j.state = 'running' THEN 'executing'
        ELSE r.status
    END AS status, COALESCE(j.result->>'phase', r.phase) AS phase,
    COALESCE(r.error,
        CASE WHEN j.state = 'failed' THEN '后台任务失败，请重新发起。'
             WHEN r.status IN ('ready', 'pending', 'executing') AND r.expires_at <= now()
                THEN '任务文件已过期，请重新上传。' END
    ) AS error,
    COALESCE((SELECT jsonb_agg(jsonb_build_object(
        'id', f.id, 'filename', f.filename, 'media_type', f.media_type,
        'byte_size', octet_length(f.content), 'expires_at', f.expires_at
    ) ORDER BY f.id) FROM public.bulk_exchange_files f
    WHERE f.run_id = r.id AND f.id <> 'source' AND f.expires_at > now()), '[]') AS artifacts
"""
RUN_TABLE = "public.bulk_exchange_runs r LEFT JOIN public.background_jobs j ON j.id = r.job_id"


def missing_run() -> ApiError:
    return ApiError(404, "BULK_EXCHANGE_NOT_FOUND", "找不到该批量资料任务。")


def expired() -> ApiError:
    return ApiError(410, "BULK_EXCHANGE_EXPIRED", "任务文件已过期，请重新生成。")


def access_check(session: StaffSession, dataset: str, operation: str) -> None:
    check_pages(session, "page.models", "page.batches", "page.links")
    if operation == "import":
        required = {"products": ("model.import",), "batches": ("batch.import",),
                    "full": ("model.import", "batch.import")}
        check_permissions(session, *required[dataset])
    elif dataset == "links":
        check_pages(session, "page.models", "page.links")
    else:
        pages = {"products": ("page.models",), "batches": ("page.batches",), "full": ("page.models", "page.batches")}
        for page in pages[dataset]:
            check_pages(session, page)


async def worker_session(connection, session_id: UUID, actor_id: UUID) -> StaffSession:
    async with connection.cursor(row_factory=class_row(StaffSession)) as cursor:
        await cursor.execute("""
            SELECT s.id, u.id AS user_id, u.username, u.display_name, u.role, u.status,
                   s.auth_version, s.created_at, s.last_seen_at, s.expires_at, s.mfa_verified_at,
                   u.operation_permissions, u.page_permissions
            FROM public.user_sessions s JOIN public.app_users u ON u.id = s.user_id
            WHERE s.id = %s AND u.id = %s AND s.revoked_at IS NULL AND s.expires_at > now()
              AND u.status = 'active' AND s.auth_version = u.auth_version
        """, (session_id, actor_id))
        session = await cursor.fetchone()
    if session is None:
        raise ApiError(403, "ACCESS_DENIED", "发起人的登录会话已失效，请重新登录后发起任务。")
    return session


async def read_run(connection, run_id: UUID, actor_id: UUID) -> dict:
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(
            f"SELECT {VIEW_FIELDS} FROM {RUN_TABLE} WHERE r.id = %s AND r.actor_id = %s",
            (run_id, actor_id),
        )
        row = await cursor.fetchone()
    if row is None:
        raise missing_run()
    return row


async def list_runs(connection, actor_id: UUID, page: int, size: int) -> dict:
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(f"""
            WITH selected AS (
                SELECT {VIEW_FIELDS} FROM {RUN_TABLE}
                WHERE r.actor_id = %s ORDER BY r.created_at DESC, r.id DESC LIMIT %s OFFSET %s
            )
            SELECT (SELECT count(*) FROM public.bulk_exchange_runs WHERE actor_id = %s) AS total,
                   COALESCE(jsonb_agg(to_jsonb(selected) ORDER BY created_at DESC, id DESC), '[]') AS items
            FROM selected
        """, (actor_id, size, (page - 1) * size, actor_id))
        data = await cursor.fetchone()
    return {**data, "page": page, "page_size": size}


async def enqueue(connection, run_id: UUID, session: StaffSession, step: str, request_id: UUID) -> None:
    payload = {"run_id": str(run_id), "session_id": str(session.id), "step": step, "request_id": str(request_id)}
    result = await connection.execute("""
        INSERT INTO public.background_jobs (kind, payload, idempotency_key)
        VALUES (%s, %s, %s) RETURNING id
    """, (EXCHANGE_JOB, Jsonb(payload), f"{EXCHANGE_JOB}:{run_id}:{step}"))
    job_id = (await result.fetchone())[0]
    await connection.execute("UPDATE public.bulk_exchange_runs SET job_id = %s WHERE id = %s", (job_id, run_id))
    await connection.execute("NOTIFY pbdmps_jobs")


async def store_file(connection, run_id: UUID, file_id: str, filename: str, media_type: str, data: bytes) -> None:
    await connection.execute("""
        INSERT INTO public.bulk_exchange_files (run_id, id, filename, media_type, content, expires_at)
        SELECT id, %s, %s, %s, %s, expires_at FROM public.bulk_exchange_runs WHERE id = %s
    """, (file_id, filename, media_type, data, run_id))


async def create_run(connection, session: StaffSession, *, operation: str, dataset: str, file_format: str,
                     key: str, request_id: UUID, mode: str | None = None, selection: dict | None = None,
                     data: bytes | None = None) -> dict:
    access_check(session, dataset, operation)
    await lock_permissions(connection, session)
    selection = selection or {}
    payload = [operation, dataset, file_format, mode, selection, sha256(data).hexdigest() if data else None]
    digest = sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    result = await connection.execute("""
        INSERT INTO public.bulk_exchange_runs (actor_id, operation, dataset, format, mode, selection, idempotency_key, request_hash)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (actor_id, idempotency_key) DO NOTHING RETURNING id
    """, (session.user_id, operation, dataset, file_format, mode, Jsonb(selection), key, digest))
    created = await result.fetchone()
    if created is not None:
        run_id = created[0]
        if data is not None:
            await store_file(connection, run_id, "source", "source", "application/octet-stream", data)
        await enqueue(connection, run_id, session, "validate" if operation == "import" else "export", request_id)
    else:
        existing = await connection.execute("""
            SELECT id, request_hash FROM public.bulk_exchange_runs WHERE actor_id = %s AND idempotency_key = %s
        """, (session.user_id, key))
        run_id, old_digest = await existing.fetchone()
        if old_digest != digest:
            raise ApiError(409, "IDEMPOTENCY_CONFLICT", "此请求标识已用于另一笔批量任务。")
    return await read_run(connection, run_id, session.user_id)


async def confirm_run(connection, session: StaffSession, run_id: UUID, expected: int, digest: str, key: str,
                      request_id: UUID) -> dict:
    await lock_permissions(connection, session)
    result = await connection.execute("""
        SELECT dataset, version, status, validation_digest, confirmation_key, expires_at <= now()
        FROM public.bulk_exchange_runs WHERE id = %s AND actor_id = %s AND operation = 'import' FOR UPDATE
    """, (run_id, session.user_id))
    if (run := await result.fetchone()) is None:
        raise missing_run()
    dataset, version, status, saved_digest, confirmation_key, is_expired = run
    access_check(session, dataset, "import")
    if confirmation_key == key and saved_digest == digest:
        return await read_run(connection, run_id, session.user_id)
    match_version(expected, version)
    if is_expired:
        raise expired()
    if status != "ready" or saved_digest != digest:
        raise ApiError(409, "IMPORT_NOT_READY", "请在本次预检全部通过后确认写入。")
    await connection.execute("""
        UPDATE public.bulk_exchange_runs SET status = 'executing', phase = 'queued', version = version + 1,
            confirmation_key = %s, finished_at = NULL, summary = jsonb_set(summary, '{processed}', '0')
        WHERE id = %s
    """, (key, run_id))
    await enqueue(connection, run_id, session, "apply", request_id)
    return await read_run(connection, run_id, session.user_id)


def summarize(rows: list[dict]) -> dict:
    counts = {"total": len(rows), "valid": 0, "duplicates": 0, "invalid": 0, "processed": len(rows)}
    for row in rows:
        outcome = row["outcome"]
        counts[{"valid": "valid", "applied": "valid", "duplicate": "duplicates", "invalid": "invalid"}[outcome]] += 1
    return counts


def error_report(rows: list[dict]) -> bytes:
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(("工作表", "行号", "状态", "字段", "代码", "原因"))
    for row in rows:
        for issue in row["issues"]:
            writer.writerow(csv_value(value) for value in (
                row["sheet_name"], row["source_row"], row["outcome"], issue["field"], issue["code"], issue["message"],
            ))
    return stream.getvalue().encode("utf-8-sig")


async def finish_run(connection, run_id: UUID, status: str, summary: dict, *, rows: list[dict] | None = None,
                     digest: str | None = None, error: str | None = None) -> None:
    await connection.execute("""
        UPDATE public.bulk_exchange_runs SET status = %s, phase = %s, summary = %s, error = %s,
            row_results = COALESCE(%s, row_results), validation_digest = COALESCE(%s, validation_digest),
            version = version + 1, finished_at = clock_timestamp() WHERE id = %s
    """, (status, status, Jsonb(summary), error, Jsonb(jsonable_encoder(rows)) if rows is not None else None, digest, run_id))
    if status != "ready":
        await connection.execute("DELETE FROM public.bulk_exchange_files WHERE run_id = %s AND id = 'source'", (run_id,))


def expire_exchange_files(connection) -> None:
    connection.execute("DELETE FROM public.bulk_exchange_files WHERE expires_at <= now()")
    connection.execute("""
        UPDATE public.bulk_exchange_runs SET row_results = '[]'
        WHERE expires_at <= now() AND row_results <> '[]'
    """)
