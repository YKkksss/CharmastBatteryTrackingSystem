import csv
import json
import shutil
import ssl
from collections import Counter
from datetime import datetime, timezone
from hashlib import file_digest, sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, time
from uuid import UUID
from zipfile import ZIP_DEFLATED, ZipFile

from psycopg.types.json import Jsonb
from segno import DataOverflowError

from app.modules.auth.permissions import effective_permissions, is_admin
from app.modules.catalog.publication_store import PublicationError, ReleaseRoute, current_release
from app.modules.catalog.publication_verification import OnlineVerificationError, VERIFY_SECONDS, verify_response
from app.modules.catalog.publication_worker import read_receipt
from app.modules.catalog.qr_images import QR_ERROR_LEVEL, QR_IMAGE_STANDARD, QR_QUIET_ZONE, QrDecodeError, encode_qr, verify_qr
from app.modules.catalog.qr_links import (
    MODEL_QR_EXPORT_JOB, QR_JOB, RETENTION_DAYS, preprint_identity, qr_export_permission, safety_block, selection_pin, worker_links,
)
from app.modules.catalog.qr_workbook import write_qr_workbook


ARTIFACT_TYPES = {
    "batch.png": "image/png",
    "batch.svg": "image/svg+xml",
    "batch.pdf": "application/pdf",
    "qr-export.zip": "application/zip",
    "manifest.csv": "text/csv",
    "manifest.xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "verification.json": "application/json",
}
CSV_COLUMNS = (
    "brand", "model", "color", "manufacture_month", "batch_code", "batch_id", "url",
    "publication_id", "exported_at", "test_only", "png_file", "png_sha256", "png_status",
    "svg_file", "svg_sha256", "svg_status", "pdf_file", "pdf_sha256", "pdf_status", "sample_status",
    "qr_version", "qr_error_level", "qr_modules", "qr_quiet_zone", "purpose",
    "brand_id", "model_id", "variant_id", "publication_generation", "manifest_sha256",
    "sample_verified_at", "sample_http_status", "page_sha256",
)


class QrExportFailure(RuntimeError):
    def __init__(self, code: str, items: list[dict] | None = None):
        super().__init__(code)
        self.code = code
        self.items = items or []


def export_root(root: Path) -> Path:
    return root / "qr-exports"


def export_folder(root: Path, job_id: UUID) -> Path:
    return export_root(root) / job_id.hex


def artifact_prefix(payload: dict) -> str:
    return ("TEST-" if payload["test_only"] else "") + ("PREPRINT-" if payload.get("purpose") == "preprint" else "")


def actor_current(connection, payload: dict, *, lock: bool = False) -> bool:
    suffix = " FOR SHARE" if lock else ""
    account = connection.execute("""
        SELECT role, operation_permissions, page_permissions FROM public.app_users
        WHERE id = %s AND auth_version = %s AND status = 'active'
    """ + suffix, (payload["actor_id"], payload["auth_version"])).fetchone()
    if account is None:
        return False
    role, stored, stored_pages = account
    if "qr_ids" not in payload and not is_admin(role) and (payload.get("purpose") == "preprint" or not payload.get("issued_only")):
        return False
    return qr_export_permission(payload["delivery"]) in effective_permissions(role, stored, stored_pages)


def audit_export(connection, job_id: UUID, payload: dict, outcome: str, code: str | None = None) -> None:
    action = "model_qr_export" if "qr_ids" in payload else "batch_qr_export"
    brand_count = Counter(item["brand_id"] for item in payload["pins"])
    for brand_id, count in brand_count.items():
        connection.execute("""
            INSERT INTO public.audit_events
                (actor_id, actor_kind, actor_snapshot, brand_id, object_kind, object_id,
                 action, outcome, changes, correlation_id)
            VALUES (%s, 'employee', %s, %s, 'qr_export', %s, %s, %s, %s, %s)
        """, (
            payload["actor_id"], payload["actor_name"], brand_id, str(job_id), action, outcome,
            Jsonb({
                "count": count, "delivery": payload["delivery"], "test_only": payload["test_only"], "error": code,
                "purpose": payload.get("purpose", "publication"),
                **({"formats": payload["formats"]} if "formats" in payload else {}),
            }),
            payload["request_id"],
        ))


def check_current(connection, payload: dict) -> list[dict]:
    rows = worker_links(connection, payload["batch_ids"])
    pins = {pin["batch_id"]: pin for pin in payload["pins"]}
    if len(rows) != len(pins):
        raise QrExportFailure("QR_SELECTION_CHANGED")
    purpose = payload.get("purpose", "publication")
    for row in rows:
        pin = selection_pin(row, purpose=purpose)
        blocked = safety_block(row, isolation=payload["test_only"], purpose=purpose, issued_only=payload.get("issued_only", False))
        if not pin["url"] or blocked or pin != pins.get(pin["batch_id"]):
            raise QrExportFailure("QR_SELECTION_CHANGED", [{"batch_id": pin["batch_id"], "error": "QR_SELECTION_CHANGED"}])
    return rows


def lock_selected(connection, batch_ids: list[str], *, preprint: bool) -> None:
    connection.execute("""
        SELECT b.id FROM public.production_batches b
        JOIN public.model_variants v ON v.brand_id = b.brand_id AND v.id = b.variant_id
        JOIN public.product_models m ON m.brand_id = v.brand_id AND m.id = v.model_id
        JOIN public.brand_workspaces w ON w.id = b.brand_id
        WHERE b.id = ANY(%s::uuid[]) ORDER BY b.id FOR UPDATE OF b FOR SHARE OF v, m, w
    """, (batch_ids,)).fetchall()
    head_join = "" if preprint else (
        "JOIN public.batch_publication_heads h ON h.brand_id = r.brand_id AND h.batch_id = r.batch_id"
    )
    shared = "d" if preprint else "d, h"
    connection.execute(f"""
        SELECT r.id FROM public.batch_routes r
        JOIN public.brand_domains d ON d.brand_id = r.brand_id AND d.id = r.domain_id
        {head_join}
        WHERE r.batch_id = ANY(%s::uuid[]) AND r.kind = 'primary'
        ORDER BY r.batch_id FOR UPDATE OF r FOR SHARE OF {shared}
    """, (batch_ids,)).fetchall()


def sample_batch_ids(rows: list[dict]) -> set[UUID]:
    if len(rows) <= 10:
        return {row["batch_id"] for row in rows}
    groups: dict[UUID, dict[UUID, list[dict]]] = {}
    for row in rows:
        variants = groups.setdefault(row["brand_id"], {})
        variants.setdefault(row["variant_id"], []).append(row)
    samples = set()
    for variants in groups.values():
        model_colors = Counter(group[0]["model_id"] for group in variants.values())
        primary = max(variants.values(), key=lambda group: (len(group) > 1, model_colors[group[0]["model_id"]] > 1))
        samples.update(row["batch_id"] for row in primary[:2])
        alternatives = [group[0] for group in variants.values() if group is not primary]
        if alternatives:
            second_color = max(alternatives, key=lambda row: row["model_id"] == primary[0]["model_id"])
            samples.add(second_color["batch_id"])
    return samples


def verify_online(row: dict, pin: dict, *, publication_root: Path, port: int, tls: ssl.SSLContext, deadline: float) -> dict:
    route = ReleaseRoute(row["host"], row["exact_path"])
    resource = {"kind": "qr_page", "batch_id": pin["batch_id"]}
    try:
        release = current_release(publication_root, route)
        if release is None:
            raise PublicationError("QR_PUBLICATION_MISSING")
        receipt = read_receipt(release)
        manifest_bytes = (release / "manifest.json").read_bytes()
        if (
            receipt["confirmation_id"] != pin["publication_id"]
            or receipt["generation"] != pin["generation"]
            or sha256(manifest_bytes).hexdigest() != pin["manifest_sha256"]
        ):
            raise PublicationError("QR_SELECTION_CHANGED")
        manifest = json.loads(manifest_bytes)
        if (manifest["host"], manifest["path"], manifest["confirmation_id"]) != (
            route.host, route.path, pin["publication_id"],
        ):
            raise PublicationError("PUBLICATION_RELEASE_MISMATCH")
        index_hash = manifest["pages"]["index.html"]
        index_size = (release / "index.html").stat().st_size
    except (OSError, ValueError, TypeError, KeyError) as error:
        raise PublicationError("QR_PUBLICATION_MISSING") from error
    verify_response(
        route, pin["url"].removeprefix(f"https://{route.host}"), resource, "text/html",
        index_size, index_hash, port=port, tls=tls, deadline=deadline,
    )
    return {"sample_http_status": 200, "page_sha256": index_hash}


def csv_value(value):
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def write_manifests(directory: Path, items: list[dict]) -> None:
    with (directory / "manifest.csv").open("w", encoding="utf-8-sig", newline="") as output:
        writer = csv.writer(output)
        writer.writerow(CSV_COLUMNS)
        writer.writerows([csv_value(item[name]) for name in CSV_COLUMNS] for item in items)
    (directory / "verification.json").write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")


def artifact_sha256(path: Path) -> str:
    with path.open("rb") as source:
        return file_digest(source, "sha256").hexdigest()


def collect_artifacts(directory: Path, names: list[str], label: str) -> list[dict]:
    artifacts = []
    for name in names:
        path = directory / name
        download_name = f'{label}{path.suffix}' if name.startswith("batch.") else f"{label}-{name}"
        artifacts.append({
            "id": name, "filename": download_name, "byte_size": path.stat().st_size, "sha256": artifact_sha256(path),
        })
    return artifacts


def build_files(
    directory: Path, rows: list[dict], payload: dict, *,
    publication_root: Path, verify_port: int, verify_ca_file: Path | None,
) -> tuple[list[dict], list[str]]:
    purpose = payload.get("purpose", "publication")
    preprint = purpose == "preprint"
    samples = set() if preprint else sample_batch_ids(rows)
    tls = None
    if samples:
        try:
            tls = ssl.create_default_context(cafile=str(verify_ca_file) if verify_ca_file else None)
        except OSError as error:
            raise QrExportFailure("PUBLICATION_ONLINE_TLS") from error
    exported_at = datetime.now(timezone.utc).isoformat()
    items: list[dict] = []
    failure_code = None
    test_only = payload["test_only"]
    package = payload["delivery"] == "package"
    prefix = artifact_prefix(payload)
    with ZipFile(directory / "qr-export.zip", "w", ZIP_DEFLATED) as archive:
        for row in rows:
            pin = selection_pin(row, purpose=purpose)
            identity = preprint_identity(row) if preprint else row["published_identity"]
            stem = f'{prefix}b-{row["batch_id"].hex}'
            item = {
                "brand": identity["brand_name"], "model": identity["model"], "color": identity["color"],
                "manufacture_month": identity["manufacture_month"], "batch_code": identity["batch_code"],
                "batch_id": pin["batch_id"], "url": pin["url"], "publication_id": pin.get("publication_id"),
                "brand_id": pin["brand_id"], "model_id": str(row["model_id"]), "variant_id": str(row["variant_id"]),
                "publication_generation": pin.get("generation"), "manifest_sha256": pin.get("manifest_sha256"),
                "exported_at": exported_at, "test_only": test_only, "purpose": purpose,
                "sample_status": "pending_publication" if preprint else "not_sampled",
                "sample_verified_at": None, "sample_http_status": None, "page_sha256": None,
            }
            try:
                images = encode_qr(pin["url"])
            except DataOverflowError:
                failure_code = failure_code or "QR_CAPACITY_EXCEEDED"
                item.update({
                    "error": "QR_CAPACITY_EXCEEDED", "png_status": "failed", "svg_status": "failed",
                })
                items.append(item)
                continue
            for file_format, image in images.items():
                name = f"{stem}.{file_format}"
                try:
                    version = verify_qr(file_format, image, pin["url"])
                    if item.get("qr_version", version) != version:
                        raise QrDecodeError(file_format)
                    item.update({
                        "qr_version": version, "qr_error_level": QR_ERROR_LEVEL,
                        "qr_modules": version * 4 + 17, "qr_quiet_zone": QR_QUIET_ZONE,
                    })
                    result = "passed"
                except QrDecodeError:
                    result = "failed"
                    failure_code = failure_code or "QR_DECODE_FAILED"
                    item["error"] = "QR_DECODE_FAILED"
                item.update({
                    f"{file_format}_file": name,
                    f"{file_format}_sha256": sha256(image).hexdigest(),
                    f"{file_format}_status": result,
                })
                if package:
                    archive.writestr(name, image)
                else:
                    (directory / f"batch.{file_format}").write_bytes(image)
            items.append(item)
        if tls is not None:
            deadline = monotonic() + VERIFY_SECONDS
            for row, item in zip(rows, items, strict=True):
                if row["batch_id"] not in samples or "qr_version" not in item:
                    continue
                item["sample_verified_at"] = datetime.now(timezone.utc).isoformat()
                try:
                    evidence = verify_online(
                        row, selection_pin(row), publication_root=publication_root, port=verify_port, tls=tls, deadline=deadline,
                    )
                    item.update(evidence)
                    item["sample_status"] = "passed"
                except PublicationError as error:
                    details = error.result if isinstance(error, OnlineVerificationError) else {}
                    item.update({
                        "sample_status": "failed", "online_error": error.code,
                        "sample_http_status": details.get("http_status"),
                    })
                    failure_code = failure_code or error.code
        if failure_code:
            raise QrExportFailure(failure_code, items)
        write_manifests(directory, items)
        archive.write(directory / "manifest.csv", "manifest.csv")
        archive.write(directory / "verification.json", "verification.json")
        if package:
            workbook_path = directory / "manifest.xlsx"
            write_qr_workbook(workbook_path, items, (archive.read(item["png_file"]) for item in items))
            archive.write(workbook_path, workbook_path.name)
    return items, ["qr-export.zip", "manifest.csv", "manifest.xlsx", "verification.json"] if package else ["batch.png", "batch.svg", "batch.pdf"]


def build_qr_export(
    connection, job_id: UUID, payload: dict, *, root: Path, publication_root: Path,
    verify_port: int, verify_ca_file: Path | None,
) -> dict:
    if payload["test_only"] != (verify_port != 443 or verify_ca_file is not None):
        raise QrExportFailure("QR_ENVIRONMENT_MISMATCH")
    if not actor_current(connection, payload):
        raise QrExportFailure("QR_ACCESS_CHANGED")
    preprint = payload.get("purpose") == "preprint"
    rows = check_current(connection, payload)
    parent = export_root(root)
    parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".qr-", dir=parent) as working:
        directory = Path(working) / "delivery"
        directory.mkdir(mode=0o700)
        items, files = build_files(
            directory, rows, payload, publication_root=publication_root, verify_port=verify_port, verify_ca_file=verify_ca_file,
        )
        if not actor_current(connection, payload, lock=True):
            raise QrExportFailure("QR_ACCESS_CHANGED")
        lock_selected(connection, payload["batch_ids"], preprint=preprint)
        check_current(connection, payload)
        if not payload["test_only"]:
            if preprint:
                connection.execute("""
                    UPDATE public.batch_routes
                    SET preprinted_at = clock_timestamp(), version = version + 1
                    WHERE id = ANY(%s::uuid[]) AND preprinted_at IS NULL
                """, ([pin["route_id"] for pin in payload["pins"]],))
            else:
                connection.execute("""
                    UPDATE public.batch_routes r SET state = 'serving',
                        issued_at = COALESCE(issued_at, clock_timestamp()), qr_verified_at = clock_timestamp(),
                        qr_confirmation_id = p.publication_id, version = version + 1
                    FROM unnest(%s::uuid[], %s::uuid[]) AS p(route_id, publication_id)
                    WHERE r.id = p.route_id
                """, ([pin["route_id"] for pin in payload["pins"]], [pin["publication_id"] for pin in payload["pins"]]))
        label = artifact_prefix(payload) + (
            f'b-{rows[0]["batch_id"].hex}' if payload["delivery"] == "single" else f"qr-{job_id.hex}"
        )
        artifacts = collect_artifacts(directory, files, label)
        final = export_folder(root, job_id)
        if final.exists():
            shutil.rmtree(final)
        directory.rename(final)
        audit_export(connection, job_id, payload, "success")
    return {"items": items, "artifacts": artifacts, "image_standard": QR_IMAGE_STANDARD}


def expire_qr_exports(connection, root: Path) -> None:
    rows = connection.execute("""
        SELECT id FROM public.background_jobs
        WHERE kind IN (%s, %s) AND state IN ('succeeded', 'failed') AND result->>'artifacts_removed' IS NULL
          AND finished_at <= CURRENT_TIMESTAMP - %s * interval '1 day'
        ORDER BY finished_at, id LIMIT 24
    """, (QR_JOB, MODEL_QR_EXPORT_JOB, RETENTION_DAYS)).fetchall()
    for (job_id,) in rows:
        folder = export_folder(root, job_id)
        if folder.exists():
            shutil.rmtree(folder)
        connection.execute("""
            UPDATE public.background_jobs SET result = COALESCE(result, '{}'::jsonb) || '{"artifacts_removed":true}'
            WHERE id = %s AND kind IN (%s, %s)
        """, (job_id, QR_JOB, MODEL_QR_EXPORT_JOB))
    threshold = time() - 60 * 60
    for folder in export_root(root).glob(".qr-*"):
        if folder.is_dir() and folder.stat().st_mtime < threshold:
            shutil.rmtree(folder)
