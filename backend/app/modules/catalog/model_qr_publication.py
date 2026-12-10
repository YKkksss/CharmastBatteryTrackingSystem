from pathlib import Path
from uuid import UUID

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.config import PUBLICATION_LOCALES, CosSettings
from app.modules.catalog.publication_store import (
    ModelQrReleaseRoute, PublicationError, current_release, point_to_release, prepare_release, publication_objects,
)
from app.modules.catalog.publication_verification import OnlineVerificationError, verify_candidate_release, verify_release
from app.modules.files.storage import FORMATS


MODEL_QR_PUBLISH = "model_qr.publish"
MODEL_QR_WITHDRAW = "model_qr.withdraw"


def read_model_qr(connection, qr_id: UUID, *, locked: bool = False) -> dict:
    locking = "FOR UPDATE OF q FOR SHARE OF m, w, d" if locked else ""
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(f"""
            SELECT q.id, q.brand_id, q.host, q.path, q.token, q.url, q.job_id, q.deleted_at,
                   q.published_release_id,
                   (m.status = 'active' AND m.deleted_at IS NULL AND w.status = 'active' AND w.deleted_at IS NULL
                    AND d.state = 'verified' AND d.tls_expires_at > CURRENT_TIMESTAMP) AS route_allowed
            FROM public.model_qr_codes q
            JOIN public.product_models m ON m.brand_id = q.brand_id AND m.id = q.model_id
            JOIN public.brand_workspaces w ON w.id = q.brand_id
            JOIN public.brand_domains d ON d.brand_id = q.brand_id AND d.id = q.domain_id AND d.host = q.host
            WHERE q.id = %s
            {locking}
        """, (qr_id,))
        row = cursor.fetchone()
    if row is None:
        raise PublicationError("MODEL_QR_NOT_FOUND")
    return row


def model_qr_files(connection, brand_id: UUID, attachments: list[dict], *, locked: bool = False) -> dict:
    attachments = [item for item in attachments if not item.get("external_url")]
    if not attachments:
        return {}
    locking = "FOR SHARE OF g, v, f, b" if locked else ""
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(f"""
            SELECT g.id::text AS grant_id, v.id::text AS file_version_id, b.media_type, b.byte_size,
                   encode(b.sha256, 'hex') AS sha256, b.storage_key, b.storage_backend
            FROM public.file_brand_grants g
            JOIN public.file_versions v ON v.id = g.file_version_id AND v.trashed_at IS NULL
            JOIN public.library_files f ON f.id = v.file_id AND f.trashed_at IS NULL
            JOIN public.file_blobs b ON b.id = v.blob_id AND b.state = 'ready'
            WHERE g.brand_id = %s AND g.id = ANY(%s)
                AND g.revoked_at IS NULL AND g.revocation_requested_at IS NULL
            ORDER BY g.id
            {locking}
        """, (brand_id, [UUID(item["grant_id"]) for item in attachments]))
        sources = {row["grant_id"]: row for row in cursor.fetchall()}
    files = {}
    for item in attachments:
        source = sources.get(item["grant_id"])
        if source is None or item["media_type"] not in FORMATS or any(
            source[key] != item[key] for key in ("file_version_id", "media_type", "byte_size", "sha256")
        ):
            raise PublicationError("PUBLICATION_FILE_UNAVAILABLE")
        files[item["slot_key"]] = source
    return files


def reconcile_model_qr(root: Path, route: ModelQrReleaseRoute, row: dict) -> Path | None:
    pointer = current_release(root, route)
    if row["deleted_at"] is not None or row["published_release_id"] is None:
        if pointer is not None:
            point_to_release(root, route, None)
        return None
    previous = (route.releases(root) / row["published_release_id"].hex).resolve()
    if not (previous / "manifest.json").is_file():
        raise PublicationError("PUBLICATION_POINTER_MISSING")
    if pointer != previous:
        point_to_release(root, route, previous)
    return previous


def recover_model_qr(connection, qr_id: UUID, root: Path) -> None:
    with connection.transaction():
        row = read_model_qr(connection, qr_id, locked=True)
        route = ModelQrReleaseRoute(row["host"], row["path"], row["token"])
        reconcile_model_qr(root, route, row)


def model_qr_audit(connection, job_id: UUID, qr_id: UUID, action: str, outcome: str, changes: dict) -> None:
    connection.execute("""
        INSERT INTO public.audit_events
            (actor_kind, actor_snapshot, brand_id, object_kind, object_id, action, outcome, changes, correlation_id)
        SELECT 'worker', '发布任务进程', brand_id, 'model_qr_codes', id::text, %s, %s, %s, %s
        FROM public.model_qr_codes WHERE id = %s
    """, (action, outcome, Jsonb(changes), job_id, qr_id))


def publish_model_qr(
    connection, job_id: UUID, payload: dict, *, file_root: Path, publication_root: Path,
    verify_port: int = 443, verify_ca_file: Path | None = None, cos: CosSettings | None = None,
) -> dict:
    if not publication_root.is_dir():
        raise PublicationError("PUBLICATION_STORAGE_UNAVAILABLE")
    qr_id = UUID(payload["qr_id"])
    row = read_model_qr(connection, qr_id, locked=True)
    if row["job_id"] != job_id or row["deleted_at"] is not None:
        return {"status": "superseded"}
    actor = connection.execute("""
        SELECT id FROM public.app_users WHERE id = %s AND role = 'admin' AND status = 'active' FOR SHARE
    """, (UUID(payload["confirmed_by"]),)).fetchone()
    if actor is None:
        raise PublicationError("PUBLICATION_PERMISSION_CHANGED")
    route = ModelQrReleaseRoute(row["host"], row["path"], row["token"])
    approved = {**payload["approved"], "qr_token": row["token"]}
    if not row["route_allowed"] or approved["public_url"] != row["url"]:
        raise PublicationError("PUBLICATION_ROUTE_INVALID")
    if approved["locale"] not in PUBLICATION_LOCALES or approved["required_languages"] != [approved["locale"]]:
        raise PublicationError("PUBLICATION_LANGUAGE_UNAVAILABLE")
    sources = model_qr_files(connection, row["brand_id"], approved["attachments"], locked=True)
    objects = publication_objects(publication_root, file_root, sources, cos)
    logo = connection.execute("""
        SELECT l.data FROM public.content_revisions r
        JOIN public.brand_logo_files l ON l.brand_id = r.brand_id AND l.id = r.logo_file_id
        WHERE r.brand_id = %s AND r.id = %s
    """, (row["brand_id"], UUID(payload["brand_revision_id"]))).fetchone()
    previous = reconcile_model_qr(publication_root, route, row)
    release, manifest_hash = prepare_release(publication_root, route, job_id, approved, objects, logo[0] if logo else None)
    try:
        if payload.get("formal_review"):
            verify_candidate_release(publication_root, route, release, approved, manifest_hash,
                                     port=verify_port, ca_file=verify_ca_file)
        point_to_release(publication_root, route, release)
        verification = verify_release(route, release, approved, manifest_hash, port=verify_port, ca_file=verify_ca_file)
        connection.execute("""
            UPDATE public.model_qr_codes
            SET published_at = CURRENT_TIMESTAMP, published_version = %s, published_release_id = %s
            WHERE id = %s
        """, (payload["version"], job_id, qr_id))
        model_qr_audit(connection, job_id, qr_id, "model_qr_publish", "success", verification)
        return {"status": "verified", "verification": verification}
    except Exception as error:
        if current_release(publication_root, route) == release.resolve():
            point_to_release(publication_root, route, previous)
        if isinstance(error, OnlineVerificationError):
            error.result["fallback"] = "previous" if previous else "unpublished"
        raise


def withdraw_model_qr(connection, job_id: UUID, payload: dict, *, publication_root: Path) -> dict:
    if not publication_root.is_dir():
        raise PublicationError("PUBLICATION_STORAGE_UNAVAILABLE")
    qr_id = UUID(payload["qr_id"])
    row = read_model_qr(connection, qr_id, locked=True)
    if row["job_id"] != job_id or row["deleted_at"] is None:
        return {"status": "superseded"}
    route = ModelQrReleaseRoute(row["host"], row["path"], row["token"])
    reconcile_model_qr(publication_root, route, row)
    connection.execute("""
        UPDATE public.model_qr_codes
        SET published_at = NULL, published_version = NULL, published_release_id = NULL WHERE id = %s
    """, (qr_id,))
    model_qr_audit(connection, job_id, qr_id, "model_qr_withdraw", "success", {})
    return {"status": "withdrawn"}
