import hashlib
import json
import os
from asyncio import timeout
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID, uuid4

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect, Request

from app.config import Settings
from app.errors import ApiError
from app.modules.files.quota import capacity
from app.modules.auth.repository import StaffSession
from app.modules.auth.permissions import lock_permissions
from app.modules.catalog.brand_support import brand_connection
from app.modules.files.schemas import StartUpload
from app.modules.files.storage import FILE_LIBRARY_LOCK, FORMATS, UPLOAD_JOB, staging_path, transfer_path


UPLOAD_DURATION = 8 * 60
UPLOAD_ERRORS = {
    "FILE_MEDIA_TYPE_UNSUPPORTED": "文件内容与声明的 PDF 或图片格式不符，或者文件已损坏。",
    "FILE_CHECKSUM_MISMATCH": "文件大小或校验值与上传声明不符，请重新上传。",
    "FILE_VERIFY_FAILED": "服务器暂时无法校验该文件，请重新上传。",
}


def request_digest(body) -> bytes:
    serialized = json.dumps(body.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(serialized.encode()).digest()


def storage_unavailable() -> ApiError:
    return ApiError(503, "FILE_STORAGE_UNAVAILABLE", "文件存储暂时不可用，请稍后重试。")


def upload_conflict() -> ApiError:
    return ApiError(409, "IDEMPOTENCY_CONFLICT", "该提交标识已用于不同的文件操作。")


def check_expiry(row: dict) -> None:
    if row["expired"]:
        raise ApiError(410, "UPLOAD_EXPIRED", "上传会话已过期，请重新选择文件。")


def upload_view(row: dict) -> dict:
    terminal_upload = row["status"] == "consumed"
    status = "expired" if row["expired"] and not terminal_upload else row["status"]
    error = row["error"]
    if status == "verifying" and row.get("job_state") == "failed":
        status, error = "failed", "FILE_VERIFY_FAILED"
    verified = status in {"ready", "consumed"}
    received = row["received_sha256"] is not None
    return {
        "id": row["id"], "purpose": row["purpose"], "status": status, "original_filename": row["original_filename"],
        "declared_media_type": row["declared_media_type"], "declared_byte_size": row["declared_byte_size"],
        "received_byte_size": row["declared_byte_size"] if received else 0,
        "media_type": row["media_type"] if verified else None,
        "byte_size": row["declared_byte_size"] if verified else None,
        "sha256": row["received_sha256"].hex() if verified else None,
        "expires_at": row["expires_at"],
        "error": {"code": error, "message": UPLOAD_ERRORS[error]} if error in UPLOAD_ERRORS else None,
        "upload_target": {
            "mode": "stream", "method": "PUT",
            "url": f'/api/v1/file-upload-sessions/{row["id"]}/content',
            "headers": {"Content-Type": row["declared_media_type"]}, "expires_at": row["expires_at"],
        } if status in {"pending", "uploaded"} else None,
    }


async def find_upload(connection, actor: UUID, upload_id: UUID, *, lock: bool = False) -> dict:
    lock_sql = "FOR UPDATE OF u" if lock else ""
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(f"""
            SELECT u.*, u.expires_at <= CURRENT_TIMESTAMP AS expired,
                   u.transfer_until > CURRENT_TIMESTAMP AS transfer_live, j.state AS job_state
            FROM public.file_upload_sessions u
            LEFT JOIN public.background_jobs j ON j.id = u.verify_job_id
            WHERE u.actor_id = %s AND u.id = %s {lock_sql}
        """, (actor, upload_id))
        row = await cursor.fetchone()
    if row is None:
        raise ApiError(404, "RESOURCE_NOT_FOUND", "找不到该上传会话。")
    return row


async def library_size(connection) -> int:
    cursor = await connection.execute("SELECT COALESCE(sum(byte_size), 0)::bigint FROM public.file_blobs")
    return (await cursor.fetchone())[0]


async def create_upload(
    connection, body: StartUpload, key: str, session: StaffSession, settings: Settings,
) -> tuple[dict, bool]:
    await lock_permissions(connection, session, "file.upload")
    await connection.execute("SELECT pg_advisory_xact_lock(%s)", (FILE_LIBRARY_LOCK,))
    digest = request_digest(body)
    existing = await connection.execute("""
        SELECT id, request_hash FROM public.file_upload_sessions WHERE actor_id = %s AND request_key = %s
    """, (session.user_id, key))
    previous = await existing.fetchone()
    if previous:
        if previous[1] != digest:
            raise upload_conflict()
        return upload_view(await find_upload(connection, session.user_id, previous[0])), False
    if body.media_type not in FORMATS:
        raise ApiError(415, "FILE_MEDIA_TYPE_UNSUPPORTED", "文件库支持 PDF、JPEG、PNG、WebP 和 GIF。")
    if body.byte_size > settings.max_file_bytes:
        raise ApiError(413, "FILE_SIZE_LIMIT_EXCEEDED", "文件超过配置的单文件大小上限。", details={
            "max_file_bytes": settings.max_file_bytes,
        })
    cursor = await connection.execute("""
        SELECT count(*) FILTER (WHERE actor_id = %s), count(*), COALESCE(sum(declared_byte_size), 0)
        FROM public.file_upload_sessions
        WHERE expires_at > CURRENT_TIMESTAMP AND status IN ('pending', 'uploaded', 'verifying', 'ready')
    """, (session.user_id,))
    owned, total, temporary = await cursor.fetchone()
    if owned >= 4 or total >= 24:
        raise ApiError(409, "FILE_UPLOAD_LIMIT", "待完成的上传会话较多，请继续已有上传或稍后重试。")
    limit = await capacity(connection, settings)
    if limit and await library_size(connection) + temporary + body.byte_size > limit:
        raise ApiError(409, "FILE_QUOTA_EXCEEDED", "文件库与正在上传的文件已达到存储额度。")
    result = await connection.execute("""
        INSERT INTO public.file_upload_sessions
            (actor_id, request_key, request_hash, purpose, original_filename, declared_media_type,
             declared_byte_size, declared_sha256, storage_backend, expires_at)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, CURRENT_TIMESTAMP + INTERVAL '2 hours')
        RETURNING id
    """, (
        session.user_id, key, digest, body.purpose, body.original_filename, body.media_type, body.byte_size,
        bytes.fromhex(body.sha256) if body.sha256 else None, "cos" if settings.cos else "local",
    ))
    return upload_view(await find_upload(connection, session.user_id, (await result.fetchone())[0])), True


@dataclass(frozen=True)
class Transfer:
    size: int
    token: UUID | None
    prior_digest: bytes | None
    declared_digest: bytes | None


async def claim_transfer(connection, request: Request, upload_id: UUID, session: StaffSession) -> Transfer:
    await lock_permissions(connection, session, "file.upload")
    row = await find_upload(connection, session.user_id, upload_id, lock=True)
    check_expiry(row)
    if row["status"] not in {"pending", "uploaded", "verifying", "ready"}:
        raise ApiError(409, "UPLOAD_STATE_CONFLICT", "该上传会话无法接收文件。")
    declared = row["declared_byte_size"]
    media_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if media_type != row["declared_media_type"]:
        raise ApiError(415, "FILE_MEDIA_TYPE_UNSUPPORTED", "请求的媒体类型与上传声明不一致。")
    length = request.headers.get("content-length")
    if length is not None and (not length.isascii() or not length.isdecimal() or int(length) != declared):
        raise ApiError(422, "FILE_LENGTH_MISMATCH", "请求的文件长度与上传声明不一致。")
    if row["received_sha256"] is not None:
        return Transfer(declared, None, row["received_sha256"], row["declared_sha256"])
    if row["transfer_live"]:
        raise ApiError(409, "FILE_UPLOAD_BUSY", "该文件正在传输，稍后可重试。")
    token = uuid4()
    await connection.execute("""
        UPDATE public.file_upload_sessions SET transfer_token = %s,
            transfer_until = CURRENT_TIMESTAMP + INTERVAL '10 minutes' WHERE id = %s
    """, (token, upload_id))
    return Transfer(declared, token, None, row["declared_sha256"])


async def stream_digest(request: Request, expected_size: int, target: Path | None) -> bytes:
    received = 0
    digest = hashlib.sha256()
    stream = None
    try:
        if target is not None:
            await run_in_threadpool(target.parent.mkdir, parents=True, exist_ok=True)
            stream = await run_in_threadpool(target.open, "xb")
        async with timeout(UPLOAD_DURATION):
            async for chunk in request.stream():
                received += len(chunk)
                if received > expected_size:
                    raise ApiError(422, "FILE_LENGTH_MISMATCH", "实收数据超过声明的文件长度。")
                digest.update(chunk)
                if stream is not None:
                    await run_in_threadpool(stream.write, chunk)
        if received != expected_size:
            raise ApiError(422, "FILE_LENGTH_MISMATCH", "文件未传完整，请重试。")
        if stream is not None:
            await run_in_threadpool(stream.flush)
            await run_in_threadpool(os.fsync, stream.fileno())
        return digest.digest()
    except (TimeoutError, ClientDisconnect):
        raise ApiError(408, "REQUEST_TIMEOUT", "文件未传完整，请重试。") from None
    except OSError:
        raise storage_unavailable() from None
    finally:
        if stream is not None:
            await run_in_threadpool(stream.close)


async def receive_upload(request: Request, upload_id: UUID, session: StaffSession, root: Path) -> None:
    async with brand_connection(request) as connection, connection.transaction():
        transfer = await claim_transfer(connection, request, upload_id, session)
    token = transfer.token
    target = transfer_path(root, upload_id, token) if token else None
    try:
        digest = await stream_digest(request, transfer.size, target)
        if transfer.prior_digest is not None:
            if transfer.prior_digest != digest:
                raise ApiError(409, "UPLOAD_CONTENT_CONFLICT", "该会话已经接收了不同内容。")
            return
        if transfer.declared_digest is not None and digest != transfer.declared_digest:
            raise ApiError(422, "FILE_CHECKSUM_MISMATCH", "实收文件的 SHA-256 与声明不一致。")
        async with brand_connection(request) as connection, connection.transaction():
            await lock_permissions(connection, session, "file.upload")
            current = await find_upload(connection, session.user_id, upload_id, lock=True)
            check_expiry(current)
            if current["status"] != "pending" or current["transfer_token"] != token or not current["transfer_live"]:
                raise ApiError(409, "UPLOAD_STATE_CONFLICT", "上传已失效，请重新发起。")
            await run_in_threadpool(os.replace, target, staging_path(root, upload_id))
            await connection.execute("""
                UPDATE public.file_upload_sessions SET status = 'uploaded', received_sha256 = %s,
                    transfer_token = NULL, transfer_until = NULL WHERE id = %s
            """, (digest, upload_id))
    except OSError:
        raise storage_unavailable() from None
    finally:
        if target is not None:
            try:
                await run_in_threadpool(target.unlink, missing_ok=True)
                async with brand_connection(request) as connection:
                    await connection.execute("""
                        UPDATE public.file_upload_sessions SET transfer_token = NULL, transfer_until = NULL
                        WHERE id = %s AND transfer_token = %s
                    """, (upload_id, token))
            except (OSError, ApiError):
                pass


async def queue_verification(connection, upload_id: UUID, key: str, session: StaffSession) -> dict:
    await lock_permissions(connection, session, "file.upload")
    row = await find_upload(connection, session.user_id, upload_id, lock=True)
    check_expiry(row)
    if row["verify_job_id"] is not None:
        return {"job_id": row["verify_job_id"], "resource_id": upload_id, "status": row["status"]}
    if row["status"] != "uploaded":
        raise ApiError(409, "UPLOAD_STATE_CONFLICT", "文件完整传输后才可以校验。")
    created = await connection.execute("""
        INSERT INTO public.background_jobs (kind, payload, idempotency_key) VALUES (%s, %s, %s) RETURNING id
    """, (UPLOAD_JOB, Jsonb({"upload_id": str(upload_id), "auth_version": session.auth_version}), f"verify-upload:{upload_id}"))
    job_id = (await created.fetchone())[0]
    await connection.execute("""
        UPDATE public.file_upload_sessions SET status = 'verifying', verify_job_id = %s, complete_key = %s WHERE id = %s
    """, (job_id, key, upload_id))
    await connection.execute("NOTIFY pbdmps_jobs")
    return {"job_id": job_id, "resource_id": upload_id, "status": "verifying"}
