import argparse
import json
import os
import shutil
import signal
import sys
import tempfile
from collections.abc import Callable
from functools import partial
from pathlib import Path
from threading import Event
from time import monotonic
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb

from app.config import (
    DEFAULT_FILE_CAPACITY_BYTES, DEFAULT_MAX_ATTACHMENT_BYTES, AliyunMTSettings, CosSettings, DomainVerificationTargets,
    FileMonitorSettings, VisitCollectionSettings,
    get_settings,
)
from app.modules.auth.login_events import expire_login_events
from app.modules.catalog.visit_archive import archive_visit_details
from app.modules.catalog.brand_domain_verification import DOMAIN_VERIFY_JOB, run_brand_domain_verification
from app.modules.catalog.bulk_exchange_runs import EXCHANGE_JOB, expire_exchange_files
from app.modules.catalog.bulk_exchange_worker import run_exchange
from app.modules.catalog.model_qr_publication import (
    MODEL_QR_PUBLISH, MODEL_QR_WITHDRAW, model_qr_audit, publish_model_qr, recover_model_qr, withdraw_model_qr,
)
from app.modules.catalog.publication_store import PublicationError
from app.modules.catalog.publication_verification import OnlineVerificationError
from app.modules.catalog.publication_worker import (
    PUBLICATION_JOB, build_publication, publication_audit, recover_interrupted_publication,
)
from app.modules.catalog.model_qr_export import build_model_qr_export
from app.modules.catalog.model_qr_precompute import MODEL_QR_PRECOMPUTE_JOB, precompute_model_qr_images
from app.modules.catalog.qr_links import MODEL_QR_EXPORT_JOB, QR_JOB
from app.modules.catalog.qr_tasks import QrExportFailure, audit_export, build_qr_export, expire_qr_exports
from app.modules.catalog.visit_collection import collect_visits, expire_visit_statistics, read_country_prefixes
from app.modules.files.health import NOTIFICATION_JOB, check_file_health, deliver_file_health
from app.modules.files.storage import UPLOAD_JOB
from app.modules.files.tasks import clean_staged_uploads, verify_file_upload
from app.modules.translation.aliyun_mt import AliyunMTError
from app.modules.translation.engine import TRANSLATION_JOB
from app.modules.translation.job_permissions import TranslationJobRejected
from app.modules.translation.translate_worker import run_translation


WORKER_LOCK = 708213002
Handler = Callable[[psycopg.Connection, UUID, dict], dict]


class IdempotencyConflict(ValueError):
    pass


def enqueue_job(
    connection: psycopg.Connection, kind: str, payload: dict, max_attempts: int = 3,
    *, idempotency_key: str | None = None,
) -> UUID:
    with connection.transaction():
        created = connection.execute("""
            INSERT INTO public.background_jobs (kind, payload, max_attempts, idempotency_key)
            VALUES (%s, %s, %s, %s) ON CONFLICT (idempotency_key) DO NOTHING RETURNING id
        """, (kind, Jsonb(payload), max_attempts, idempotency_key)).fetchone()
        if created is None:
            job_id, matches = connection.execute("""
                SELECT id, kind = %s AND payload = %s AND max_attempts = %s
                FROM public.background_jobs WHERE idempotency_key = %s
            """, (kind, Jsonb(payload), max_attempts, idempotency_key)).fetchone()
            if not matches:
                raise IdempotencyConflict("该任务幂等键已用于不同请求")
            return job_id
        connection.execute("NOTIFY pbdmps_jobs")
        return created[0]


def check_runtime(connection: psycopg.Connection, job_id: UUID, payload: dict) -> dict:
    if payload:
        raise ValueError("诊断任务无需参数")
    connection.execute("SELECT id FROM public.brand_workspaces LIMIT 1")
    directory = os.environ.get("TMPDIR") or tempfile.gettempdir()
    with tempfile.TemporaryFile(dir=directory) as probe:
        probe.write(b"pbdmps")
        probe.flush()
    return {"database": "ready", "work_disk_free_bytes": shutil.disk_usage(directory).free}


HANDLERS: dict[str, Handler] = {"system.check": check_runtime}


def acquire_worker(connection: psycopg.Connection, publication_root: Path | None = None) -> bool:
    acquired = connection.execute("SELECT pg_try_advisory_lock(%s)", (WORKER_LOCK,)).fetchone()[0]
    if acquired:
        if publication_root is not None:
            interrupted = connection.execute("""
                SELECT c.id, j.id FROM public.background_jobs j
                JOIN public.emergency_publication_confirmations c ON c.publication_job_id = j.id
                WHERE j.state = 'running' AND j.kind = %s
            """, (PUBLICATION_JOB,)).fetchall()
            for confirmation_id, job_id in interrupted:
                try:
                    recover_interrupted_publication(connection, confirmation_id, publication_root)
                except (PublicationError, OSError) as error:
                    connection.execute("""
                        UPDATE public.background_jobs SET state = 'failed', last_error = %s, finished_at = now()
                        WHERE id = %s
                    """, (getattr(error, "code", "PUBLICATION_POINTER_RECOVERY_FAILED"), job_id))
            qr_jobs = connection.execute("""
                SELECT (payload->>'qr_id')::uuid, id FROM public.background_jobs
                WHERE state = 'running' AND kind IN (%s, %s)
            """, (MODEL_QR_PUBLISH, MODEL_QR_WITHDRAW)).fetchall()
            for qr_id, job_id in qr_jobs:
                try:
                    recover_model_qr(connection, qr_id, publication_root)
                except (PublicationError, OSError) as error:
                    connection.execute("""
                        UPDATE public.background_jobs SET state = 'failed', last_error = %s, finished_at = now()
                        WHERE id = %s
                    """, (getattr(error, "code", "PUBLICATION_POINTER_RECOVERY_FAILED"), job_id))
        connection.execute("""
            UPDATE public.background_jobs
            SET state = CASE WHEN attempts >= max_attempts THEN 'failed' ELSE 'queued' END,
                finished_at = CASE WHEN attempts >= max_attempts THEN now() END,
                available_at = now(), last_error = 'worker_interrupted'
            WHERE state = 'running'
        """)
    return acquired


def audit_publication_failure(connection, job_id: UUID, kind: str, payload: dict, changes: dict, batch_action: str) -> None:
    if kind == PUBLICATION_JOB:
        publication_audit(connection, job_id, batch_action, "failure", changes)
    elif kind in {MODEL_QR_PUBLISH, MODEL_QR_WITHDRAW} and isinstance(payload, dict):
        try:
            qr_id = UUID(str(payload.get("qr_id")))
        except ValueError:
            return
        action = "model_qr_withdraw"
        if kind == MODEL_QR_PUBLISH:
            action = "model_qr_rollback" if payload.get("rollback") else "model_qr_publish"
        model_qr_audit(connection, job_id, qr_id, action, "failure", changes)


def run_one(connection: psycopg.Connection, handlers: dict[str, Handler]) -> bool:
    job = connection.execute("""
        UPDATE public.background_jobs
        SET state = 'running', attempts = attempts + 1
        WHERE id = (
            SELECT id FROM public.background_jobs
            WHERE state = 'queued' AND available_at <= now()
            ORDER BY (kind = ANY(%s)) DESC, available_at, created_at, id LIMIT 1 FOR UPDATE SKIP LOCKED
        )
        RETURNING id, kind, payload, attempts, max_attempts
    """, (list(handlers),)).fetchone()
    if job is None:
        return False
    job_id, kind, payload, attempts, max_attempts = job
    handler = handlers.get(kind)
    if handler is None:
        connection.execute("""
            UPDATE public.background_jobs SET state = 'failed', last_error = 'unsupported_kind', finished_at = now()
            WHERE id = %s
        """, (job_id,))
        return True
    try:
        with connection.transaction():
            result = handler(connection, job_id, payload)
            connection.execute("""
                UPDATE public.background_jobs SET state = 'succeeded', result = %s, finished_at = now(), last_error = NULL
                WHERE id = %s
            """, (Jsonb(result), job_id))
    except OnlineVerificationError as error:
        with connection.transaction():
            connection.execute("""
                UPDATE public.background_jobs SET state = 'failed', last_error = %s, result = %s, finished_at = now()
                WHERE id = %s
            """, (error.code, Jsonb({"verification": error.result}), job_id))
            changes = {**error.result, "code": error.code}
            audit_publication_failure(connection, job_id, kind, payload, changes, "batch_publication_verify")
    except QrExportFailure as error:
        with connection.transaction():
            connection.execute("""
                UPDATE public.background_jobs SET state = 'failed', last_error = %s, result = %s, finished_at = now()
                WHERE id = %s
            """, (error.code, Jsonb({"items": error.items}), job_id))
            audit_export(connection, job_id, payload, "failure", error.code)
    except Exception as error:
        if connection.closed:
            raise
        retry = attempts < max_attempts
        error_code = type(error).__name__
        if isinstance(error, PublicationError):
            error_code = error.code
        elif isinstance(error, TranslationJobRejected):
            error_code = error.code
            retry = False
        elif isinstance(error, AliyunMTError):
            error_code = error.code
            retry = retry and error.code in {
                "timeout", "rate_limited", "request_failed", "service_error", "provider_translation_failed",
            }
        with connection.transaction():
            connection.execute("""
                UPDATE public.background_jobs SET state = %s, last_error = %s,
                    available_at = now() + %s * interval '1 second',
                    finished_at = CASE WHEN %s THEN NULL ELSE now() END
                WHERE id = %s
            """, (
                "queued" if retry else "failed",
                error_code,
                min(60, 2 ** attempts), retry, job_id,
            ))
            if not retry:
                audit_publication_failure(connection, job_id, kind, payload, {"error": error_code},
                                          "batch_publication_activate")
    return True


def serve(
    dsn: str, stop: Event, *, file_root: Path | None = None, publication_root: Path | None = None,
    verify_port: int = 443, verify_ca_file: Path | None = None, cos: CosSettings | None = None,
    file_monitor: FileMonitorSettings = FileMonitorSettings(), file_capacity_bytes: int = DEFAULT_FILE_CAPACITY_BYTES,
    max_attachment_bytes: int = DEFAULT_MAX_ATTACHMENT_BYTES,
    aliyun_mt: AliyunMTSettings = AliyunMTSettings(),
    domain_verification_targets: DomainVerificationTargets | None = None,
    visit_collection: VisitCollectionSettings | None = None,
) -> None:
    handlers = dict(HANDLERS)
    handlers[DOMAIN_VERIFY_JOB] = partial(run_brand_domain_verification, targets=domain_verification_targets or {})
    handlers[EXCHANGE_JOB] = partial(run_exchange, dsn=dsn, max_bytes=max_attachment_bytes)
    handlers[TRANSLATION_JOB] = partial(run_translation, dsn=dsn, settings=aliyun_mt)
    if file_root is not None:
        handlers[UPLOAD_JOB] = partial(verify_file_upload, root=file_root)
        handlers[MODEL_QR_EXPORT_JOB] = partial(
            build_model_qr_export, root=file_root, test_only=verify_port != 443 or verify_ca_file is not None,
            publication_root=publication_root, verify_port=verify_port, verify_ca_file=verify_ca_file,
        )
        handlers[MODEL_QR_PRECOMPUTE_JOB] = partial(precompute_model_qr_images, root=file_root)
    if file_root is not None and publication_root is not None:
        handlers[PUBLICATION_JOB] = partial(build_publication, file_root=file_root, publication_root=publication_root,
                                            verify_port=verify_port, verify_ca_file=verify_ca_file, cos=cos)
        handlers[MODEL_QR_PUBLISH] = partial(publish_model_qr, file_root=file_root, publication_root=publication_root,
                                             verify_port=verify_port, verify_ca_file=verify_ca_file, cos=cos)
        handlers[MODEL_QR_WITHDRAW] = partial(withdraw_model_qr, publication_root=publication_root)
        handlers[QR_JOB] = partial(build_qr_export, root=file_root, publication_root=publication_root,
                                   verify_port=verify_port, verify_ca_file=verify_ca_file)
    if file_monitor.webhook:
        handlers[NOTIFICATION_JOB] = partial(deliver_file_health, webhook=file_monitor.webhook)
    next_cleanup = 0.0
    next_file_monitor = 0.0
    next_file_sample = 0
    next_visit_collection = 0.0
    countries = {}
    if visit_collection and visit_collection.country_csv:
        try:
            countries = read_country_prefixes(visit_collection.country_csv)
        except OSError:
            print("访问统计地区表暂时不可用，地区将记录为未知", file=sys.stderr, flush=True)
    while not stop.is_set():
        try:
            with psycopg.connect(dsn, connect_timeout=5, autocommit=True, application_name="pbdmps-worker") as connection:
                if acquire_worker(connection, publication_root):
                    connection.execute("LISTEN pbdmps_jobs")
                    print("后台任务进程已就绪", flush=True)
                    while not stop.is_set():
                        if monotonic() >= next_cleanup:
                            next_cleanup = monotonic() + 60
                            expire_visit_statistics(connection)
                            expire_login_events(connection)
                            if file_root is not None:
                                try:
                                    archive_visit_details(connection, file_root / ".visit-archive")
                                except (OSError, ValueError, psycopg.Error) as exc:
                                    print(f"访问明细归档失败，保留源数据：{type(exc).__name__}", file=sys.stderr, flush=True)
                            try:
                                expire_exchange_files(connection)
                                if file_root is not None:
                                    clean_staged_uploads(connection, file_root, cos=cos)
                                    expire_qr_exports(connection, file_root)
                            except OSError:
                                print("文件暂存目录暂时无法清理", file=sys.stderr, flush=True)
                        if (publication_root is not None and file_monitor.interval_seconds
                                and monotonic() >= next_file_monitor):
                            next_file_monitor = monotonic() + file_monitor.interval_seconds
                            try:
                                next_file_sample = check_file_health(
                                    connection, publication_root, file_capacity_bytes, file_monitor,
                                    port=verify_port, ca_file=verify_ca_file, enqueue=enqueue_job, next_sample=next_file_sample,
                                )
                            except OSError:
                                print("公开附件巡检暂时不可用", file=sys.stderr, flush=True)
                        if visit_collection and monotonic() >= next_visit_collection:
                            next_visit_collection = monotonic() + 2
                            try:
                                collect_visits(connection, visit_collection, publication_root, countries)
                            except OSError:
                                print("访问统计队列暂时不可用", file=sys.stderr, flush=True)
                        if not run_one(connection, handlers):
                            for _ in connection.notifies(timeout=2.0, stop_after=1):
                                break
                else:
                    stop.wait(3)
        except psycopg.OperationalError:
            print("任务数据库连接中断，等待重连", file=sys.stderr, flush=True)
            stop.wait(3)


def main() -> int:
    parser = argparse.ArgumentParser(description="运行后台任务或检查队列")
    commands = parser.add_subparsers(dest="command")
    commands.add_parser("enqueue-check")
    commands.add_parser("status").add_argument("id", type=UUID)
    args = parser.parse_args()
    try:
        settings = get_settings()
        dsn = settings.database_url
        if args.command is None:
            stop = Event()
            for sig in (signal.SIGINT, signal.SIGTERM):
                signal.signal(sig, lambda *_: stop.set())
            serve(dsn, stop, file_root=settings.file_root, publication_root=settings.publication_root,
                  verify_port=settings.publication_verify_port, verify_ca_file=settings.publication_verify_ca_file,
                  cos=settings.cos, file_monitor=settings.file_monitor, file_capacity_bytes=settings.file_capacity_bytes,
                  max_attachment_bytes=settings.max_attachment_bytes, aliyun_mt=settings.aliyun_mt,
                  domain_verification_targets=settings.domain_verification_targets,
                  visit_collection=settings.visit_collection)
        else:
            with psycopg.connect(dsn, connect_timeout=5, autocommit=True, application_name="pbdmps-worker-cli") as connection:
                if args.command == "enqueue-check":
                    print(enqueue_job(connection, "system.check", {}))
                else:
                    cursor = connection.execute("""
                        SELECT state, attempts, max_attempts, last_error, result
                        FROM public.background_jobs WHERE id = %s
                    """, (args.id,))
                    row = cursor.fetchone()
                    if row is None:
                        print("找不到该任务", file=sys.stderr)
                        return 1
                    print(json.dumps(dict(zip((column.name for column in cursor.description), row)), ensure_ascii=False))
    except psycopg.Error as error:
        print(f"后台任务数据库错误（{error.sqlstate or type(error).__name__}）", file=sys.stderr)
        return 1
    except (OSError, ValueError, RuntimeError) as error:
        print(f"后台任务启动失败（{type(error).__name__}）", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
