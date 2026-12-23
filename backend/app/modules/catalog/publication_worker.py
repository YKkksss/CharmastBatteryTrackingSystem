import json
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from uuid import UUID

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.config import PUBLICATION_LOCALES, CosSettings
from app.modules.auth.permissions import effective_pages
from app.modules.catalog.batch_review_lock import batch_review_lock_key
from app.modules.catalog.publication_store import (
    PublicationError, ReleaseRoute, activate_release, current_release, point_to_release, prepare_release,
    prepare_restored_release, publication_objects,
)
from app.modules.catalog.publication_verification import OnlineVerificationError, verify_release
from app.modules.files.storage import FORMATS


PUBLICATION_JOB = "publication.activate"


def read_candidate(connection, confirmation_id: UUID, *, locked: bool = False) -> dict:
    locks = "FOR UPDATE OF b FOR SHARE OF r, d, m, v, w, u" if locked else ""
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(f"""
            SELECT c.id, c.brand_id, c.batch_id, c.draft_revision_id, c.brand_revision_id, c.confirmed_by,
                   c.rollback_source_id, c.rollback_expected_generation, c.route_id,
                   c.review_data, c.publication_job_id, r.host, r.exact_path,
                   EXISTS (SELECT 1 FROM public.batch_reviews br
                           WHERE br.brand_id = c.brand_id AND br.batch_id = c.batch_id
                             AND br.confirmation_id = c.id) AS formal_review,
                   (b.status = 'active' AND b.usage_class = 'production' AND w.status = 'active'
                    AND m.status = 'active' AND v.status = 'active'
                    AND d.state = 'verified' AND d.tls_expires_at > CURRENT_TIMESTAMP
                    AND r.state IN ('reserved', 'serving')) AS route_allowed,
                   u.role AS actor_role, u.page_permissions AS actor_pages,
                   (u.role IN ('admin', 'super_admin') AND u.status = 'active') AS actor_allowed
            FROM public.emergency_publication_confirmations c
            JOIN public.production_batches b ON b.brand_id = c.brand_id AND b.id = c.batch_id
            JOIN public.brand_workspaces w ON w.id = c.brand_id
            JOIN public.model_variants v ON v.brand_id = c.brand_id AND v.id = b.variant_id
            JOIN public.product_models m ON m.brand_id = c.brand_id AND m.id = v.model_id
            JOIN public.batch_routes r ON r.brand_id = c.brand_id AND r.batch_id = c.batch_id
                AND r.id = c.route_id AND r.kind = 'primary'
            JOIN public.brand_domains d ON d.brand_id = r.brand_id AND d.id = r.domain_id
            JOIN public.app_users u ON u.id = c.confirmed_by
            WHERE c.id = %s
            {locks}
        """, (confirmation_id,))
        row = cursor.fetchone()
    if row is None:
        raise PublicationError("PUBLICATION_CONFIRMATION_MISSING")
    pages = effective_pages(row.pop("actor_role"), row.pop("actor_pages"))
    required = "page.reviews" if row["formal_review"] else "page.batches"
    row["actor_allowed"] = row["actor_allowed"] and required in pages
    return row


def validate_candidate(candidate: dict, route: ReleaseRoute) -> dict:
    if not candidate["actor_allowed"]:
        raise PublicationError("PUBLICATION_PERMISSION_CHANGED")
    if not candidate["route_allowed"]:
        raise PublicationError("PUBLICATION_ROUTE_INVALID")
    approved = candidate["review_data"]
    if approved["public_url"] != f"https://{route.host}{route.path}":
        raise PublicationError("PUBLICATION_ROUTE_INVALID")
    if approved["locale"] not in PUBLICATION_LOCALES or approved["required_languages"] != [approved["locale"]]:
        raise PublicationError("PUBLICATION_LANGUAGE_UNAVAILABLE")
    return approved


def approved_files(connection, candidate: dict, approved: dict, *, locked: bool = False) -> dict:
    stored = [item for item in approved["attachments"] if not item.get("external_url")]
    revision_ids = [candidate["draft_revision_id"]]
    if brand_revision := candidate.get("brand_revision_id", approved.get("brand_revision_id")):
        revision_ids.append(brand_revision)
    lock = "FOR SHARE OF g, v, f, b" if locked else ""
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(f"""
            SELECT r.slot_key, r.file_version_id::text, r.grant_id::text, b.media_type, b.byte_size,
                   encode(b.sha256, 'hex') AS sha256, b.storage_key, b.storage_backend
            FROM public.revision_file_refs r
            JOIN public.file_brand_grants g ON g.brand_id = r.brand_id AND g.file_version_id = r.file_version_id
                AND g.id = r.grant_id AND g.revoked_at IS NULL AND g.revocation_requested_at IS NULL
            JOIN public.file_versions v ON v.id = r.file_version_id AND v.trashed_at IS NULL
            JOIN public.library_files f ON f.id = v.file_id AND f.trashed_at IS NULL
            JOIN public.file_blobs b ON b.id = v.blob_id AND b.state = 'ready'
            WHERE r.brand_id = %s AND r.revision_id = ANY(%s::uuid[]) AND r.visible AND r.slot_key = ANY(%s)
            ORDER BY v.id, g.id
            {lock}
        """, (candidate["brand_id"], revision_ids, [item["slot_key"] for item in stored]))
        files = {row["slot_key"]: row for row in cursor.fetchall()}
    if len(files) != len(stored):
        raise PublicationError("PUBLICATION_FILE_UNAVAILABLE")
    for item in stored:
        source = files.get(item["slot_key"])
        if source is None or item["media_type"] not in FORMATS or any(
            item[key] != source[key] for key in ("file_version_id", "grant_id", "media_type", "byte_size", "sha256")
        ):
            raise PublicationError("PUBLICATION_FILE_UNAVAILABLE")
    return files


def current_head(connection, candidate: dict) -> dict | None:
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute("""
            SELECT confirmation_id, generation, manifest_sha256, verified_at
            FROM public.batch_publication_heads WHERE brand_id = %s AND batch_id = %s FOR UPDATE
        """, (candidate["brand_id"], candidate["batch_id"]))
        return cursor.fetchone()


def read_receipt(directory: Path) -> dict:
    try:
        receipt = json.loads((directory / "activation.json").read_bytes())
        manifest = (directory / "manifest.json").read_bytes()
        if UUID(receipt["confirmation_id"]).hex != directory.name or receipt["manifest_sha256"] != sha256(manifest).hexdigest():
            raise ValueError
        return receipt
    except (OSError, ValueError, TypeError, KeyError) as error:
        raise PublicationError("PUBLICATION_RECEIPT_INVALID") from error


def record_activation(connection, candidate: dict, receipt: dict, verification: dict, *, already_active: bool) -> dict:
    current_id = UUID(receipt["confirmation_id"])
    scope = candidate["brand_id"], candidate["batch_id"]
    row = connection.execute("""
        SELECT c.route_id, c.publication_job_id FROM public.emergency_publication_confirmations c
        JOIN public.background_jobs j ON j.id = c.publication_job_id
        WHERE c.brand_id = %s AND c.batch_id = %s AND c.id = %s AND j.kind = %s
    """, (*scope, current_id, PUBLICATION_JOB)).fetchone()
    if row is None:
        raise PublicationError("PUBLICATION_RECEIPT_INVALID")
    connection.execute("""
        INSERT INTO public.batch_publication_heads
            (brand_id, batch_id, confirmation_id, generation, manifest_sha256, activated_at, verified_at)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (brand_id, batch_id) DO UPDATE SET confirmation_id = EXCLUDED.confirmation_id,
            generation = EXCLUDED.generation, manifest_sha256 = EXCLUDED.manifest_sha256,
            activated_at = EXCLUDED.activated_at, verified_at = EXCLUDED.verified_at
    """, (*scope, current_id, receipt["generation"], receipt["manifest_sha256"],
          receipt["activated_at"], verification["checked_at"]))
    connection.execute("""
        UPDATE public.batch_routes SET ever_served = true WHERE brand_id = %s AND batch_id = %s AND id = %s
    """, (*scope, row[0]))
    connection.execute("""
        INSERT INTO public.batch_publication_versions
            (brand_id, batch_id, confirmation_id, generation, manifest_sha256, activated_at, verified_at)
        VALUES (%s, %s, %s, %s, %s, %s, %s) ON CONFLICT (brand_id, batch_id, confirmation_id) DO NOTHING
    """, (*scope, current_id, receipt["generation"], receipt["manifest_sha256"],
          receipt["activated_at"], verification["checked_at"]))
    if not already_active:
        audit = {
            **receipt,
            "before": {"confirmation_id": receipt["previous_confirmation_id"], "generation": receipt["generation"] - 1},
            "after": {"confirmation_id": receipt["confirmation_id"], "generation": receipt["generation"]},
        }
        if source := candidate["rollback_source_id"]:
            audit["rollback_source_id"] = str(source)
        publication_audit(connection, row[1], "batch_publication_activate", "success", audit)
    publication_audit(connection, row[1], "batch_publication_verify", "success", {**receipt, **verification})
    return {"status": "verified", "confirmation_id": str(current_id), "generation": receipt["generation"],
            "verification": verification}


def publication_audit(connection, job_id: UUID, action: str, outcome: str, changes: dict) -> None:
    connection.execute("""
        INSERT INTO public.audit_events
            (actor_kind, actor_snapshot, brand_id, object_kind, object_id, action, outcome, changes, correlation_id)
        SELECT 'worker', '发布任务进程', c.brand_id, 'production_batches', c.batch_id::text, %s, %s,
            jsonb_strip_nulls(jsonb_build_object(
                'confirmation_id', c.id, 'job_id', c.publication_job_id, 'requested_by', c.confirmed_by,
                'draft_version', c.draft_version, 'review_id', r.id, 'submitted_by', r.submitted_by,
                'rollback_source_id', c.rollback_source_id
            )) || %s, c.publication_job_id
        FROM public.emergency_publication_confirmations c
        LEFT JOIN public.batch_reviews r ON r.brand_id = c.brand_id AND r.batch_id = c.batch_id AND r.confirmation_id = c.id
        WHERE c.publication_job_id = %s
    """, (action, outcome, Jsonb(changes), job_id))


def reconcile(connection, candidate: dict, root: Path, route: ReleaseRoute) -> tuple[dict | None, Path | None]:
    head = current_head(connection, candidate)
    generation = head["generation"] if head else 0
    previous = str(head["confirmation_id"]) if head else None
    pointer = current_release(root, route)
    if pointer is None:
        if head is not None:
            raise PublicationError("PUBLICATION_POINTER_MISSING")
        return None, None
    receipt = read_receipt(pointer)
    if receipt["confirmation_id"] == previous:
        if receipt["generation"] != generation or receipt["manifest_sha256"] != head["manifest_sha256"]:
            raise PublicationError("PUBLICATION_GENERATION_CONFLICT")
        return head, pointer
    if receipt["generation"] != generation + 1 or receipt["previous_confirmation_id"] != previous:
        raise PublicationError("PUBLICATION_GENERATION_CONFLICT")
    previous_release = route.releases(root) / UUID(previous).hex if previous else None
    if previous_release is not None:
        old_receipt = read_receipt(previous_release)
        if old_receipt["generation"] != generation or old_receipt["manifest_sha256"] != head["manifest_sha256"]:
            raise PublicationError("PUBLICATION_GENERATION_CONFLICT")
    point_to_release(root, route, previous_release)
    return head, previous_release


def recover_interrupted_publication(connection, confirmation_id: UUID, root: Path) -> None:
    with connection.transaction():
        candidate = read_candidate(connection, confirmation_id)
        connection.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (
            batch_review_lock_key(candidate["brand_id"], candidate["batch_id"]),
        ))
        candidate = read_candidate(connection, confirmation_id, locked=True)
        reconcile(connection, candidate, root, ReleaseRoute(candidate["host"], candidate["exact_path"]))


def prepare_candidate_release(connection, root: Path, route: ReleaseRoute, candidate: dict, approved: dict,
                              objects: dict) -> tuple[Path, str]:
    scope = (candidate["brand_id"], candidate["batch_id"])
    if source := candidate["rollback_source_id"]:
        version = connection.execute("""
            SELECT v.manifest_sha256 FROM public.batch_publication_versions v
            JOIN public.emergency_publication_confirmations c
                ON c.brand_id = v.brand_id AND c.batch_id = v.batch_id AND c.id = v.confirmation_id
            WHERE v.brand_id = %s AND v.batch_id = %s AND v.confirmation_id = %s AND c.route_id = %s
        """, (*scope, source, candidate["route_id"])).fetchone()
        if version is None:
            raise PublicationError("PUBLICATION_ROLLBACK_SOURCE_INVALID")
        return prepare_restored_release(root, route, candidate["id"], source, version[0], approved, objects)

    logo = connection.execute("""
        SELECT l.data FROM public.content_revisions r
        JOIN public.brand_logo_files l ON l.brand_id = r.brand_id AND l.id = r.logo_file_id
        WHERE r.brand_id = %s AND r.id = %s
    """, (candidate["brand_id"], candidate["brand_revision_id"])).fetchone()
    return prepare_release(root, route, candidate["id"], approved, objects, logo[0] if logo else None)


def build_publication(
    connection, job_id: UUID, payload: dict, *, file_root: Path, publication_root: Path,
    verify_port: int = 443, verify_ca_file: Path | None = None, cos: CosSettings | None = None,
) -> dict:
    if not publication_root.is_dir():
        raise PublicationError("PUBLICATION_STORAGE_UNAVAILABLE")
    confirmation_id = UUID(payload["confirmation_id"])
    candidate = read_candidate(connection, confirmation_id)
    if candidate["publication_job_id"] != job_id:
        raise PublicationError("PUBLICATION_CONFIRMATION_MISSING")
    route = ReleaseRoute(candidate["host"], candidate["exact_path"])
    approved = validate_candidate(candidate, route)
    sources = approved_files(connection, candidate, approved)
    objects = publication_objects(publication_root, file_root, sources, cos)
    release, manifest_sha256 = prepare_candidate_release(connection, publication_root, route, candidate, approved, objects)
    if candidate["formal_review"] or candidate["rollback_source_id"]:
        from app.modules.catalog.publication_verification import verify_candidate_release

        try:
            verify_candidate_release(publication_root, route, release, approved, manifest_sha256,
                                     port=verify_port, ca_file=verify_ca_file)
        except OnlineVerificationError as error:
            error.result["fallback"] = "previous" if current_release(publication_root, route) else "unpublished"
            raise

    connection.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (
        batch_review_lock_key(candidate["brand_id"], candidate["batch_id"]),
    ))
    locked = read_candidate(connection, confirmation_id, locked=True)
    head, previous_release = reconcile(connection, locked, publication_root, route)
    latest = connection.execute("""
        SELECT id FROM public.emergency_publication_confirmations
        WHERE brand_id = %s AND batch_id = %s ORDER BY confirmed_at DESC, id DESC LIMIT 1
    """, (locked["brand_id"], locked["batch_id"])).fetchone()[0]
    if latest != confirmation_id:
        return {"status": "superseded", "confirmation_id": str(confirmation_id)}
    validate_candidate(locked, route)
    approved_files(connection, locked, approved, locked=True)
    already_active = head is not None and head["confirmation_id"] == confirmation_id
    if already_active and head["verified_at"] is not None:
        return {"status": "verified", "confirmation_id": str(confirmation_id), "generation": head["generation"]}
    expected = locked["rollback_expected_generation"]
    if expected is not None and not already_active and (head is None or head["generation"] != expected):
        raise PublicationError("PUBLICATION_GENERATION_CONFLICT")
    receipt = read_receipt(release) if already_active else {
        "confirmation_id": str(confirmation_id),
        "previous_confirmation_id": str(head["confirmation_id"]) if head else None,
        "generation": (head["generation"] if head else 0) + 1,
        "manifest_sha256": manifest_sha256, "activated_at": datetime.now(timezone.utc).isoformat(),
    }
    try:
        if not already_active:
            activate_release(publication_root, route, release, receipt)
        verification = verify_release(route, release, approved, manifest_sha256, port=verify_port, ca_file=verify_ca_file)
        return record_activation(connection, locked, receipt, verification, already_active=already_active)
    except Exception as error:
        if not already_active and current_release(publication_root, route) == release.resolve():
            point_to_release(publication_root, route, previous_release)
        if isinstance(error, OnlineVerificationError):
            error.result["fallback"] = "previous" if previous_release is not None else "unpublished"
        raise
