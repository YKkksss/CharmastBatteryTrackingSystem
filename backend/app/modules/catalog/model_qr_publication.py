from hashlib import sha256
from pathlib import Path
from uuid import UUID

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.config import PUBLICATION_LOCALES, CosSettings
from app.modules.catalog.publication_store import (
    ModelQrReleaseRoute, PublicationError, current_release, point_to_release, prepare_release,
    prepare_restored_release, publication_objects,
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
                   q.published_release_id, q.published_version,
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
        SELECT 'worker', '发布任务进程', q.brand_id, 'model_qr_codes', q.id::text, %s, %s,
            jsonb_strip_nulls(jsonb_build_object(
                'job_id', j.id,
                'review_id', COALESCE(j.payload->>'review_id', j.payload->>'withdrawal_review_id'),
                'submitted_by', j.payload->>'submitted_by',
                'requested_by', j.payload->>'confirmed_by',
                'source_release_id', j.payload #>> '{rollback,source_release_id}',
                'page_version', j.payload->'version'
            )) || %s, %s
        FROM public.model_qr_codes q LEFT JOIN public.background_jobs j ON j.id = %s
            AND j.payload->>'qr_id' = q.id::text
        WHERE q.id = %s
    """, (action, outcome, Jsonb(changes), job_id, job_id, qr_id))


def restore_model_qr_release(connection, root: Path, route: ModelQrReleaseRoute, row: dict, job_id: UUID,
                             rollback: dict, approved: dict, objects: dict[str, Path]) -> tuple[Path, str]:
    if row["published_release_id"] != UUID(rollback["expected_release_id"]):
        raise PublicationError("MODEL_QR_RELEASE_CONFLICT")
    source_id = UUID(rollback["source_release_id"])
    source = connection.execute("""
        SELECT result->>'manifest_hash' FROM public.background_jobs
        WHERE id = %s AND kind = 'model_qr.publish' AND payload->>'qr_id' = %s
            AND state = 'succeeded' AND result->>'status' = 'verified'
    """, (source_id, str(row["id"]))).fetchone()
    if source is None:
        raise PublicationError("MODEL_QR_RELEASE_NOT_FOUND")
    source_hash = source[0]
    if source_hash is None:
        try:
            source_hash = sha256((route.releases(root) / source_id.hex / "manifest.json").read_bytes()).hexdigest()
        except OSError as error:
            raise PublicationError("PUBLICATION_ROLLBACK_SOURCE_INVALID") from error
    return prepare_restored_release(root, route, job_id, source_id, source_hash, approved, objects)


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
    required = ["page.reviews"] if payload.get("review_id") and not payload.get("rollback") else ["page.models", "page.links"]
    actor = connection.execute("""
        SELECT id FROM public.app_users WHERE id = %s AND role IN ('admin', 'super_admin') AND status = 'active'
            AND (role = 'super_admin' OR page_permissions IS NULL OR page_permissions && %s::text[]) FOR SHARE
    """, (UUID(payload["confirmed_by"]), required)).fetchone()
    if actor is None:
        raise PublicationError("PUBLICATION_PERMISSION_CHANGED")
    route = ModelQrReleaseRoute(row["host"], row["path"], row["token"])
    approved = {**payload["approved"], "qr_token": row["token"]}
    if not row["route_allowed"] or approved["public_url"] != row["url"]:
        raise PublicationError("PUBLICATION_ROUTE_INVALID")
    source_locale = approved["locale"]
    languages = approved["required_languages"]
    translations = approved.get("translations") or {}
    expected = {source_locale, *translations}
    if (not expected <= PUBLICATION_LOCALES or set(languages) != expected or len(languages) != len(expected)
            or (translations and "en" not in expected)):
        raise PublicationError("PUBLICATION_LANGUAGE_UNAVAILABLE")
    sources = model_qr_files(connection, row["brand_id"], approved["attachments"], locked=True)
    objects = publication_objects(publication_root, file_root, sources, cos)
    previous = reconcile_model_qr(publication_root, route, row)
    rollback = payload.get("rollback")
    if rollback:
        release, manifest_hash = restore_model_qr_release(
            connection, publication_root, route, row, job_id, rollback, approved, objects,
        )
    else:
        logo = connection.execute("""
            SELECT l.data FROM public.content_revisions r
            JOIN public.brand_logo_files l ON l.brand_id = r.brand_id AND l.id = r.logo_file_id
            WHERE r.brand_id = %s AND r.id = %s
        """, (row["brand_id"], UUID(payload["brand_revision_id"]))).fetchone()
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
        action = "model_qr_rollback" if rollback else "model_qr_publish"
        changes = {
            **verification, "release_id": str(job_id),
            "before": {
                "published_release_id": str(row["published_release_id"]) if row["published_release_id"] else None,
                "published_version": row["published_version"],
            },
            "after": {"published_release_id": str(job_id), "published_version": payload["version"]},
        }
        model_qr_audit(connection, job_id, qr_id, action, "success", changes)
        return {"status": "verified", "verification": verification, "manifest_hash": manifest_hash}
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
    if row["job_id"] != job_id:
        return {"status": "superseded"}
    review_id = payload.get("withdrawal_review_id")
    if review_id:
        if row["deleted_at"] is not None:
            return {"status": "superseded"}
        review = connection.execute("""
            SELECT r.snapshot->>'base_release_id', r.snapshot->>'url' FROM public.model_qr_withdrawal_reviews r
            JOIN public.app_users u ON u.id = r.decided_by
            WHERE r.id = %s AND r.qr_id = %s AND r.status = 'approved'
                AND u.status = 'active' AND u.role IN ('admin', 'super_admin')
                AND (u.role = 'super_admin' OR u.page_permissions IS NULL OR 'page.reviews' = ANY(u.page_permissions))
            FOR SHARE OF u
        """, (UUID(review_id), qr_id)).fetchone()
        expected_release = str(row["published_release_id"]) if row["published_release_id"] else None
        if review is None or review != (expected_release, row["url"]):
            raise PublicationError("MODEL_QR_WITHDRAWAL_REVIEW_CONFLICT")
    elif row["deleted_at"] is None:
        return {"status": "superseded"}
    route = ModelQrReleaseRoute(row["host"], row["path"], row["token"])
    previous = reconcile_model_qr(publication_root, route, row)
    try:
        if previous is not None:
            point_to_release(publication_root, route, None)
        connection.execute("""
            UPDATE public.model_qr_codes
            SET deleted_at = COALESCE(deleted_at, CURRENT_TIMESTAMP),
                published_at = NULL, published_version = NULL, published_release_id = NULL WHERE id = %s
        """, (qr_id,))
        model_qr_audit(connection, job_id, qr_id, "model_qr_withdraw", "success", {
            "before": {
                "published_release_id": str(row["published_release_id"]) if row["published_release_id"] else None,
                "published_version": row["published_version"],
            },
            "after": {"published_release_id": None, "published_version": None},
        })
    except Exception:
        if previous is not None:
            point_to_release(publication_root, route, previous)
        raise
    return {"status": "withdrawn"}
