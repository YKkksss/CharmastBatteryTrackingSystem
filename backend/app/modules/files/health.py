import json
import re
import ssl
from hashlib import sha256
from http.client import HTTPException, HTTPSConnection
from pathlib import Path
from time import monotonic
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.config import FileMonitorSettings
from app.modules.files.quota import CAPACITY_SQL
from app.modules.catalog.publication_store import (
    MEDIA_EXTENSIONS, ModelQrReleaseRoute, PublicationError, ReleaseRoute, current_release,
)
from app.modules.catalog.publication_verification import OnlineVerificationError, verify_response


NOTIFICATION_JOB = "files.health.notify"
PROBE_BUDGET_SECONDS = 6
SWEEP_BUDGET_SECONDS = 15
ATTACHMENT_NAME = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,200}")
ATTACHMENT_TYPES = {f".{extension}": mime for mime, extension in MEDIA_EXTENSIONS.items()}


def published_file_samples(connection, *, full=False) -> list[dict]:
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute("""
            WITH targets AS (
                SELECT q.brand_id, 'model_qr' AS kind, q.id AS object_id, q.host, q.path, q.token,
                       q.published_release_id AS release_id, NULL::text AS manifest_hash, q.published_at AS published_at,
                       jsonb_path_exists(j.payload->'approved'->'attachments', '$[*] ? (exists (@.sha256))') AS has_files
                FROM public.model_qr_codes q
                JOIN public.brand_domains d ON d.brand_id = q.brand_id AND d.id = q.domain_id AND d.host = q.host
                JOIN public.brand_workspaces w ON w.id = q.brand_id AND w.status = 'active' AND w.deleted_at IS NULL
                LEFT JOIN public.background_jobs j ON j.id = q.published_release_id
                WHERE d.state = 'verified' AND q.deleted_at IS NULL AND q.published_release_id IS NOT NULL
                UNION ALL
                SELECT h.brand_id, 'batch', h.batch_id, r.host, r.exact_path, NULL::text,
                       c.id, h.manifest_sha256, h.activated_at,
                       jsonb_path_exists(c.review_data->'attachments', '$[*] ? (exists (@.sha256))')
                FROM public.batch_publication_heads h
                JOIN public.emergency_publication_confirmations c ON c.id = h.confirmation_id AND c.brand_id = h.brand_id
                JOIN public.batch_routes r ON r.id = c.route_id AND r.brand_id = h.brand_id AND r.batch_id = h.batch_id
                JOIN public.brand_domains d ON d.brand_id = r.brand_id AND d.id = r.domain_id AND d.host = r.host
                JOIN public.brand_workspaces w ON w.id = h.brand_id AND w.status = 'active' AND w.deleted_at IS NULL
                WHERE d.state = 'verified' AND r.state = 'serving' AND h.verified_at IS NOT NULL
            )
            SELECT * FROM (
                SELECT targets.*,row_number() OVER (PARTITION BY brand_id,kind
                    ORDER BY has_files DESC NULLS LAST,published_at DESC,object_id) AS rn
                FROM targets
            ) ranked WHERE %s OR rn=1 ORDER BY brand_id,kind,rn
        """, (full,))
        return cursor.fetchall()


def check_sample(target: dict, root: Path, *, port: int, tls: ssl.SSLContext, deadline: float, full=False) -> dict:
    host, path = target["host"], target["path"]
    route = ModelQrReleaseRoute(host, path, target["token"]) if target["kind"] == "model_qr" else ReleaseRoute(host, path)
    checked = {"host": host, "publication_id": str(target["release_id"]), "sample_id": str(target["object_id"])}
    try:
        current = current_release(root, route)
        if current is None or current.name != target["release_id"].hex:
            raise PublicationError("PUBLICATION_RELEASE_MISMATCH")
        manifest_bytes = (current / "manifest.json").read_bytes()
        if target["manifest_hash"] and sha256(manifest_bytes).hexdigest() != target["manifest_hash"]:
            raise PublicationError("PUBLICATION_RELEASE_MISMATCH")
        manifest = json.loads(manifest_bytes)
        if manifest["host"] != host or manifest["path"] != path or manifest["confirmation_id"] != str(target["release_id"]):
            raise PublicationError("PUBLICATION_RELEASE_MISMATCH")
        verify_response(route, route.page_path(), {"kind": "page"}, "text/html", (current / "index.html").stat().st_size,
                        manifest["pages"]["index.html"], port=port, tls=tls, deadline=deadline)
        files = dict(manifest["files"])
        if not files and manifest.get("logo_sha256"):
            digest = manifest["logo_sha256"]
            files[f"logo-{digest}.png"] = digest
        for name in sorted(files)[:None if full else 1]:
            media_type = ATTACHMENT_TYPES.get(Path(name).suffix)
            if not media_type or not ATTACHMENT_NAME.fullmatch(name):
                raise PublicationError("PUBLICATION_RELEASE_MISMATCH")
            asset = (current / "files" / name).resolve(strict=True)
            if not asset.is_relative_to(root.resolve()):
                raise PublicationError("PUBLICATION_RELEASE_MISMATCH")
            verify_response(route, route.file_path(name), {"kind": "attachment"}, media_type, asset.stat().st_size,
                            files[name], port=port, tls=tls, deadline=deadline, headers_only=True)
            checked["checked_files"] = checked.get("checked_files", 0) + 1
    except OnlineVerificationError as error:
        return {**checked, "error": error.code, "resource_kind": error.result["resource"]["kind"],
                "http_status": error.result["http_status"]}
    except (PublicationError, OSError, ValueError, TypeError, KeyError) as error:
        code = error.code if isinstance(error, PublicationError) else "PUBLICATION_RELEASE_UNAVAILABLE"
        return {**checked, "error": code}
    return checked


def record_health(connection, action: str, object_id: str, brand_id: UUID | None, failure: bool, changes: dict,
                  *, enqueue, webhook: str | None) -> None:
    outcome = "failure" if failure else "success"
    with connection.transaction():
        previous = connection.execute("""
            SELECT outcome FROM public.audit_events
            WHERE object_kind = 'file_health' AND object_id = %s AND action = %s
            ORDER BY occurred_at DESC, id DESC LIMIT 1
        """, (object_id, action)).fetchone()
        if outcome == (previous[0] if previous else "success"):
            return
        event_id = uuid4()
        connection.execute("""
            INSERT INTO public.audit_events
                (id, actor_kind, actor_snapshot, brand_id, object_kind, object_id, action, outcome, changes, correlation_id)
            VALUES (%s, 'worker', '文件巡检', %s, 'file_health', %s, %s, %s, %s, %s)
        """, (event_id, brand_id, object_id, action, outcome, Jsonb(changes), event_id))
        if webhook:
            enqueue(connection, NOTIFICATION_JOB, {
                "event_id": str(event_id), "action": action, "outcome": outcome,
                "host": changes.get("host"), "error": changes.get("error"),
                "used_bytes": changes.get("used_bytes"), "capacity_bytes": changes.get("capacity_bytes"),
            }, idempotency_key=f"file-health:{event_id}")


def check_file_health(connection, root: Path, capacity_bytes: int, settings: FileMonitorSettings, *,
                      port: int, ca_file: Path | None, enqueue, next_sample: int = 0) -> int:
    used_bytes = connection.execute("SELECT COALESCE(sum(byte_size), 0)::bigint FROM public.file_blobs").fetchone()[0]
    capacity_bytes = connection.execute(CAPACITY_SQL, (capacity_bytes,)).fetchone()[0]
    capacity_reached = bool(capacity_bytes) and used_bytes * 100 >= capacity_bytes * settings.capacity_percent
    record_health(connection, "file_capacity_alert", "capacity", None, capacity_reached, {
        "used_bytes": used_bytes, "capacity_bytes": capacity_bytes, "threshold_percent": settings.capacity_percent,
    }, enqueue=enqueue, webhook=settings.webhook)
    samples = published_file_samples(connection)
    if not samples:
        return 0
    tls = ssl.create_default_context(cafile=str(ca_file) if ca_file else None)
    deadline = monotonic() + SWEEP_BUDGET_SECONDS
    for index in range(next_sample, next_sample + len(samples)):
        if monotonic() >= deadline:
            return index % len(samples)
        target = samples[index % len(samples)]
        changes = check_sample(target, root, port=port, tls=tls, deadline=min(deadline, monotonic() + PROBE_BUDGET_SECONDS))
        record_health(connection, "file_public_availability", f"{target['brand_id']}:{target['kind']}",
                      target["brand_id"], "error" in changes, changes, enqueue=enqueue, webhook=settings.webhook)
    return 0


def deliver_file_health(_connection, _job_id: UUID, payload: dict, *, webhook: str) -> dict:
    endpoint = urlsplit(webhook)
    path = endpoint.path or "/"
    if endpoint.query:
        path = f"{path}?{endpoint.query}"
    connection = HTTPSConnection(endpoint.hostname, port=endpoint.port, timeout=5)
    try:
        connection.request("POST", path, json.dumps(payload, ensure_ascii=False).encode(), headers={
            "Content-Type": "application/json", "Idempotency-Key": payload["event_id"],
        })
        with connection.getresponse() as response:
            if not 200 <= response.status < 300:
                raise PublicationError("FILE_HEALTH_NOTIFICATION_REJECTED")
            return {"status": "sent"}
    except (OSError, HTTPException):
        raise PublicationError("FILE_HEALTH_NOTIFICATION_UNAVAILABLE") from None
    finally:
        connection.close()
