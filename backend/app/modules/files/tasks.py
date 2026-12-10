import logging
from pathlib import Path
from time import time
from uuid import UUID

from app.config import CosSettings
from app.modules.auth.permissions import effective_pages, effective_permissions, permitted_operations
from app.modules.files.storage import (
    FILE_LIBRARY_LOCK, file_digest, matches_media, remove_blob, remove_unregistered_cos_blob, staging_path, storage_key,
)


logger = logging.getLogger(__name__)


def verify_file_upload(connection, job_id: UUID, payload: dict, *, root: Path) -> dict:
    upload_id = UUID(payload["upload_id"])
    account = connection.execute("""
        SELECT u.role, u.operation_permissions, u.auth_version, u.page_permissions
        FROM public.file_upload_sessions f JOIN public.app_users u ON u.id = f.actor_id
        WHERE f.id = %s AND f.verify_job_id = %s AND u.status = 'active' FOR SHARE OF u
    """, (upload_id, job_id)).fetchone()
    row = connection.execute("""
        SELECT status, expires_at <= CURRENT_TIMESTAMP, declared_byte_size, declared_media_type, received_sha256
        FROM public.file_upload_sessions WHERE id = %s AND verify_job_id = %s FOR UPDATE
    """, (upload_id, job_id)).fetchone()
    if row is None or row[0] != "verifying":
        return {"status": "skipped"}
    _, expired, size, media_type, expected = row
    if expired:
        connection.execute("UPDATE public.file_upload_sessions SET status = 'expired' WHERE id = %s", (upload_id,))
        return {"status": "expired"}
    if (account is None or payload.get("auth_version", account[2]) != account[2] or "file.upload" not in permitted_operations(
        effective_permissions(account[0], account[1]), effective_pages(account[0], account[3]),
    )):
        connection.execute("""
            UPDATE public.file_upload_sessions SET status = 'failed', error = 'ACCESS_DENIED' WHERE id = %s
        """, (upload_id,))
        return {"status": "failed"}

    path = staging_path(root, upload_id)
    error = None
    if path.stat().st_size != size or file_digest(path) != expected:
        error = "FILE_CHECKSUM_MISMATCH"
    elif not matches_media(path, media_type):
        error = "FILE_MEDIA_TYPE_UNSUPPORTED"
    status = "failed" if error else "ready"
    connection.execute("""
        UPDATE public.file_upload_sessions SET status = %s, media_type = %s, error = %s WHERE id = %s
    """, (status, media_type if not error else None, error, upload_id))
    return {"status": status}


def clean_staged_uploads(connection, root: Path, *, cos: CosSettings | None = None) -> None:
    with connection.transaction():
        connection.execute("SELECT pg_advisory_xact_lock(%s)", (FILE_LIBRARY_LOCK,))
        connection.execute("""
            UPDATE public.file_upload_sessions u SET status = 'failed', error = 'FILE_VERIFY_FAILED'
            FROM public.background_jobs j WHERE u.verify_job_id = j.id AND u.status = 'verifying' AND j.state = 'failed'
        """)
        connection.execute("""
            UPDATE public.file_upload_sessions SET status = 'expired', transfer_token = NULL, transfer_until = NULL
            WHERE expires_at <= CURRENT_TIMESTAMP AND status IN ('pending', 'uploaded', 'verifying', 'ready')
        """)
        rows = connection.execute("""
            SELECT id, received_sha256, storage_backend FROM public.file_upload_sessions
            WHERE staging_cleaned_at IS NULL AND status IN ('failed', 'expired', 'consumed')
            ORDER BY expires_at, id LIMIT 24 FOR UPDATE SKIP LOCKED
        """).fetchall()
        for upload_id, digest, backend in rows:
            staging_path(root, upload_id).unlink(missing_ok=True)
            if digest and not connection.execute("""
                SELECT 1 FROM public.file_blobs WHERE sha256 = %s AND storage_backend = %s
            """, (digest, backend)).fetchone():
                key = storage_key(digest)
                if backend == "local":
                    remove_blob(root, key, backend=backend)
                elif cos is not None:
                    try:
                        remove_unregistered_cos_blob(cos, key)
                    except OSError:
                        logger.warning("COS 暂存对象清理失败，将重试。")
                        continue
                else:
                    continue
            connection.execute("""
                UPDATE public.file_upload_sessions SET staging_cleaned_at = CURRENT_TIMESTAMP WHERE id = %s
            """, (upload_id,))
    threshold = time() - 2 * 60 * 60
    for part in (root / "staging").glob("*.part"):
        try:
            if part.stat().st_mtime < threshold:
                part.unlink(missing_ok=True)
        except FileNotFoundError:
            continue
    clean_retired_blobs(connection, root, cos=cos)


def clean_retired_blobs(connection, root: Path, *, cos: CosSettings | None = None) -> None:
    with connection.transaction():
        connection.execute("SELECT pg_advisory_xact_lock(%s)", (FILE_LIBRARY_LOCK,))
        blobs = connection.execute("""
            SELECT id, storage_key, storage_backend FROM public.file_blobs b
            WHERE state = 'deleting' AND (%s OR storage_backend = 'local')
              AND NOT EXISTS (SELECT 1 FROM public.file_versions v WHERE v.blob_id = b.id)
            ORDER BY created_at, id LIMIT 8 FOR UPDATE SKIP LOCKED
        """, (cos is not None,)).fetchall()
        for blob_id, key, backend in blobs:
            try:
                remove_blob(root, key, backend=backend, cos=cos)
            except OSError:
                logger.warning("文件本体清理失败，将重试。")
                continue
            connection.execute("DELETE FROM public.file_blobs WHERE id = %s", (blob_id,))
