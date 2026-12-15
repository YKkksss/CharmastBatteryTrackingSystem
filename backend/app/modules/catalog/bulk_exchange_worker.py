import asyncio
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.config import DEFAULT_MAX_ATTACHMENT_BYTES
from app.errors import ApiError
from app.modules.auth.permissions import lock_permissions
from app.modules.catalog.brand_support import write_brand_audit
from app.modules.catalog.bulk_exchange_codec import exchange_artifact, read_exchange, write_exchange
from app.modules.catalog.bulk_exchange_data import apply_exchange, validate_exchange
from app.modules.catalog.bulk_exchange_export import export_exchange
from app.modules.catalog.bulk_exchange_runs import (
    MAX_UPLOAD_BYTES, access_check, error_report, expired, finish_run, store_file, summarize, worker_session,
)
from app.modules.catalog.bulk_repository import stale_validation


EXPECTED = {"validate": "pending", "apply": "executing", "export": "pending"}


async def get_pending_run(connection, run_id: UUID, job_id: UUID, step: str) -> dict | None:
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute("""
            SELECT id, actor_id, dataset, format, mode, operation, summary, selection, validation_digest,
                   expires_at <= now() AS expired
            FROM public.bulk_exchange_runs WHERE id = %s AND job_id = %s AND status = %s
        """, (run_id, job_id, EXPECTED[step]))
        return await cursor.fetchone()


async def source_tables(connection, run: dict) -> dict:
    result = await connection.execute("""
        SELECT content FROM public.bulk_exchange_files WHERE run_id = %s AND id = 'source' AND expires_at > now()
    """, (run["id"],))
    row = await result.fetchone()
    if row is None:
        raise expired()
    return read_exchange(row[0], run["dataset"], run["format"])


async def report_progress(connection, job_id: UUID, phase: str, processed: int = 0, total: int | None = None) -> None:
    progress = {"processed": processed}
    if total is not None:
        progress["total"] = total
    await connection.execute("UPDATE public.background_jobs SET result = %s WHERE id = %s AND state = 'running'",
                             (Jsonb({"phase": phase, "progress": progress}), job_id))


async def execute_exchange(dsn: str, job_id: UUID, payload: dict, max_bytes: int) -> dict:
    run_id = UUID(payload["run_id"])
    step = payload["step"]
    async with await psycopg.AsyncConnection.connect(dsn, autocommit=True) as connection:
        if (run := await get_pending_run(connection, run_id, job_id, step)) is None:
            return {"run_id": str(run_id)}
        try:
            if run["expired"]:
                raise expired()
            await report_progress(connection, job_id, "reading" if step != "export" else "selecting")
            tables = await source_tables(connection, run) if step != "export" else None
            total = sum(map(len, tables.values())) if tables is not None else None
            phase = {"validate": "checking", "apply": "writing", "export": "selecting"}[step]
            async with await psycopg.AsyncConnection.connect(dsn, autocommit=True) as progress_connection:
                await report_progress(progress_connection, job_id, phase, total=total)

                async def progress(processed: int, count: int) -> None:
                    await report_progress(progress_connection, job_id, phase, processed, count)

                async with connection.transaction():
                    if step != "apply":
                        await connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
                    session = await worker_session(connection, UUID(payload["session_id"]), run["actor_id"])
                    access_check(session, run["dataset"], run["operation"])
                    await lock_permissions(connection, session)
                    await process_exchange(connection, run, step, session, tables, payload["request_id"], progress, max_bytes)
        except (ApiError, psycopg.errors.SerializationFailure, psycopg.errors.DeadlockDetected) as failure:
            if not isinstance(failure, ApiError):
                if step != "apply":
                    raise
                error = stale_validation()
            else:
                error = failure
            async with connection.transaction():
                rows = None
                details = error.details or {}
                if "sheet_name" in details and "source_row" in details:
                    rows = [{
                        "sheet_name": details["sheet_name"], "source_row": details["source_row"],
                        "outcome": "invalid", "issues": [{"field": "row", "code": error.code, "message": error.message}],
                    }]
                    await store_file(connection, run_id, "errors", "import-errors.csv", "text/csv", error_report(rows))
                await finish_run(connection, run_id, "failed", run["summary"], rows=rows, error=error.message)
    return {"run_id": str(run_id)}


async def process_exchange(connection, run: dict, step: str, session, tables, request_id, progress, max_bytes: int) -> None:
    run_id = run["id"]
    if step == "validate":
        plan = await validate_exchange(connection, session, tables, mode=run["mode"], progress=progress, max_bytes=max_bytes)
        summary = summarize(plan.rows)
        ready = summary["total"] and not (summary["invalid"] or summary["duplicates"])
        if not ready:
            await store_file(connection, run_id, "errors", "import-errors.csv", "text/csv", error_report(plan.rows))
        await finish_run(connection, run_id, "ready" if ready else "invalid", summary,
                         rows=plan.rows, digest=plan.validation_digest,
                         error="文件中没有可导入的资料。" if not summary["total"] else None)
        return
    if step == "apply":
        rows = await apply_exchange(connection, session, tables, mode=run["mode"],
                                    validation_digest=run["validation_digest"], request_id=request_id,
                                    run_id=run_id, progress=progress, max_bytes=max_bytes)
        summary = summarize(rows)
        await finish_run(connection, run_id, "succeeded", summary, rows=rows)
        await write_brand_audit(connection, request_id, session, None, action="bulk_exchange_import",
                                object_kind="bulk_exchange_runs", object_id=run_id,
                                changes={"dataset": run["dataset"], "format": run["format"], **summary})
        return
    tables = await export_exchange(connection, session, dataset=run["dataset"], selection=run["selection"])
    total = sum(map(len, tables.values()))
    await progress(total, total)
    filename, media_type = exchange_artifact(run["dataset"], run["format"])
    output = write_exchange(tables, run["dataset"], run["format"])
    if len(output) > MAX_UPLOAD_BYTES:
        raise ApiError(413, "BULK_EXCHANGE_FILE_TOO_LARGE", "导出文件超过 32 MiB，请缩小筛选范围。")
    await store_file(connection, run_id, "data", filename, media_type, output)
    summary = {"total": total, "valid": total, "duplicates": 0, "invalid": 0, "processed": total}
    await finish_run(connection, run_id, "succeeded", summary)
    await write_brand_audit(connection, request_id, session, run["selection"].get("brand_id"),
                            action="bulk_exchange_export", object_kind="bulk_exchange_runs", object_id=run_id,
                            changes={"dataset": run["dataset"], "format": run["format"], **summary})


def run_exchange(_connection, job_id: UUID, payload: dict, *, dsn: str,
                 max_bytes: int = DEFAULT_MAX_ATTACHMENT_BYTES) -> dict:
    with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
        return runner.run(execute_exchange(dsn, job_id, payload, max_bytes))
