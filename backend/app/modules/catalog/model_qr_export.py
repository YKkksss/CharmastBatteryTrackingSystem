import csv
import json
import shutil
import ssl
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from typing import Literal, get_args
from uuid import UUID
from zipfile import ZIP_DEFLATED, ZipFile

from psycopg.rows import dict_row
from segno import DataOverflowError

from app.modules.catalog.model_qr_sampling import has_publication, model_qr_sample_ids, model_qr_sample_result, publication_identity
from app.modules.catalog.publication_verification import VERIFY_SECONDS
from app.modules.catalog.qr_images import DEFAULT_QR_OUTPUT_SIZE, QR_IMAGE_STANDARD, QrDecodeError, encode_qr, qr_export_stem, verify_qr
from app.modules.catalog.qr_tasks import (
    QrExportFailure, actor_current, artifact_prefix, audit_export, collect_artifacts, csv_value, export_folder, export_root,
)
from app.modules.catalog.qr_workbook import write_qr_workbook


ModelExportFormat = Literal["png", "svg", "pdf", "xlsx"]
MODEL_EXPORT_FORMATS = get_args(ModelExportFormat)
BEIJING = timezone(timedelta(hours=8))


def model_qr_export_zip_filename(exported_at: str, count: int) -> str:
    timestamp = datetime.fromisoformat(exported_at)
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)
    local_time = timestamp.astimezone(BEIJING)
    return f"二维码批量导出-{local_time:%Y%m%d-%H%M%S}-数量{count}.zip"


MODEL_EXPORT_ROWS = """
    SELECT q.id, q.qr_name, q.url, q.brand_id, q.model_id, q.host, q.path, q.token,
           q.requested_quantity, q.po_number, q.sn_code, q.created_at,
           q.published_at, q.published_version, q.published_release_id AS publication_id,
           w.internal_name AS brand, w.code AS brand_code, m.brand_model AS model,
           (w.status = 'active' AND m.status = 'active'
                AND d.state = 'verified' AND d.tls_expires_at > CURRENT_TIMESTAMP) AS route_allowed,
           p.result->>'manifest_hash' AS manifest_sha256, p.payload->>'version' AS release_version,
           p.payload #>> '{approved,public_url}' AS release_url,
           p.payload #>> '{approved,qr_token}' AS release_token,
           p.payload #>> '{approved,brand_code}' AS release_brand_code,
           p.payload #> '{approved,identity}' AS published_identity
    FROM public.model_qr_codes q
    JOIN public.product_models m ON m.brand_id = q.brand_id AND m.id = q.model_id
    JOIN public.brand_workspaces w ON w.id = q.brand_id
    JOIN public.brand_domains d ON d.id = q.domain_id AND d.brand_id = q.brand_id AND d.host = q.host
    LEFT JOIN public.background_jobs p ON p.id = q.published_release_id AND p.kind = 'model_qr.publish'
        AND p.state = 'succeeded' AND p.result->>'status' = 'verified' AND p.payload->>'qr_id' = q.id::text
    WHERE q.id = ANY(%s::uuid[]) AND q.deleted_at IS NULL AND m.deleted_at IS NULL AND w.deleted_at IS NULL
        AND NOT EXISTS (
            SELECT 1 FROM public.model_qr_withdrawal_reviews r WHERE r.qr_id = q.id AND r.status = 'pending'
        )
        AND NOT EXISTS (
            SELECT 1 FROM public.background_jobs j WHERE j.id = q.job_id
                AND j.kind = 'model_qr.withdraw' AND j.state IN ('queued', 'running')
        )
    ORDER BY q.id
"""


def model_export_pin(row: dict) -> dict:
    return {
        "qr_id": str(row["id"]), "brand_id": str(row["brand_id"]), "url": row["url"],
        "model_id": str(row["model_id"]), "token": row["token"],
        "publication_id": str(row["publication_id"]) if row["publication_id"] else None,
        "published_version": row["published_version"], "manifest_sha256": row["manifest_sha256"],
        "route_allowed": row["route_allowed"] if has_publication(row) else None,
    }


def model_export_selection_current(rows: list[dict], pins: list[dict]) -> bool:
    if len(rows) != len(pins):
        return False
    old_fields = {"qr_id", "brand_id", "url"}
    return all(
        pin == current or (pin.keys() == old_fields and pin == {field: current[field] for field in old_fields})
        for current, pin in zip(map(model_export_pin, rows), pins, strict=True)
    )


async def select_model_export_rows(connection, ids: list[UUID]) -> list[dict]:
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(MODEL_EXPORT_ROWS, (ids,))
        return await cursor.fetchall()


def current_model_export_rows(connection, payload: dict, *, lock: bool = False) -> list[dict]:
    locking = " FOR SHARE OF m, w, d" if lock else ""
    with connection.cursor(row_factory=dict_row) as cursor:
        if lock:
            cursor.execute("SELECT id FROM public.model_qr_codes WHERE id = ANY(%s::uuid[]) ORDER BY id FOR UPDATE",
                           (payload["qr_ids"],))
        cursor.execute(MODEL_EXPORT_ROWS + locking, (payload["qr_ids"],))
        rows = cursor.fetchall()
    if not model_export_selection_current(rows, payload["pins"]):
        raise QrExportFailure("QR_SELECTION_CHANGED")
    if not lock:
        samples = model_qr_sample_ids(rows)
        releases = {row["publication_id"]: row for row in rows if row["id"] in samples and row["publication_id"]}
        if releases:
            with connection.cursor(row_factory=dict_row) as cursor:
                cursor.execute("""
                    SELECT id, payload->'approved' AS approved FROM public.background_jobs
                    WHERE id = ANY(%s::uuid[]) AND kind = 'model_qr.publish' AND state = 'succeeded'
                        AND result->>'status' = 'verified'
                """, (list(releases),))
                for job in cursor:
                    releases[job["id"]]["approved_snapshot"] = job["approved"]
    return rows


def write_model_export_files(
    directory: Path, rows: list[dict], payload: dict, *,
    publication_root: Path | None, verify_port: int, verify_ca_file: Path | None,
) -> list[dict]:
    items = []
    samples = model_qr_sample_ids(rows)
    tls = None
    if samples:
        try:
            tls = ssl.create_default_context(cafile=str(verify_ca_file) if verify_ca_file else None)
        except OSError:
            pass
    exported_at = datetime.now(timezone.utc).isoformat()
    formats = payload.get("formats", MODEL_EXPORT_FORMATS)
    workbook_images = []
    workbook_items = []
    csv_path = directory / "manifest.csv"
    workbook_path = directory / "manifest.xlsx"
    verification_path = directory / "verification.json"
    with ZipFile(directory / "qr-export.zip", "w", ZIP_DEFLATED) as archive:
        for row in rows:
            stem = qr_export_stem(row["brand"], row["model"], row["qr_name"], row["po_number"])
            identity = publication_identity(row)
            published = has_publication(row)
            item = {
                "qr_id": str(row["id"]), "brand_id": str(row["brand_id"]), "model_id": str(row["model_id"]),
                "token": row["token"], "url": row["url"], "exported_at": exported_at,
                "purpose": payload.get("purpose", "preprint"), "test_only": payload["test_only"],
                "brand": identity["brand_name"] if identity else row["brand"],
                "model": identity["model"] if identity else row["model"],
                "publication_id": str(row["publication_id"]) if row["publication_id"] else None,
                "published_version": row["published_version"], "published_identity": identity,
                "manifest_sha256": row["manifest_sha256"],
                "sample_status": "not_sampled" if published else "pending_publication",
                "sample_note": "QR_PUBLICATION_NOT_SAMPLED" if published else "QR_PUBLICATION_PENDING",
                "output_size": payload.get("size", DEFAULT_QR_OUTPUT_SIZE),
            }
            try:
                images = encode_qr(row["url"], payload.get("size", DEFAULT_QR_OUTPUT_SIZE))
            except DataOverflowError:
                raise QrExportFailure("QR_CAPACITY_EXCEEDED", [*items, {**item, "error": "QR_CAPACITY_EXCEEDED"}]) from None

            for file_format, image in images.items():
                name = f"{file_format}/{stem}.{file_format}" if file_format in formats else None
                try:
                    version = verify_qr(file_format, image, row["url"])
                    if item.get("qr_version", version) != version:
                        raise QrDecodeError(file_format)
                except QrDecodeError:
                    item.update({f"{file_format}_status": "failed", "error": "QR_DECODE_FAILED"})
                    raise QrExportFailure("QR_DECODE_FAILED", [*items, item]) from None
                item.update({
                    "qr_version": version, f"{file_format}_file": name, f"{file_format}_status": "passed",
                    f"{file_format}_sha256": sha256(image).hexdigest(),
                })
                if name:
                    archive.writestr(name, image)
            if "xlsx" in formats:
                workbook_images.append(images["png"])
                workbook_items.append({
                    **item, "requested_quantity": row["requested_quantity"], "po_number": row["po_number"],
                    "sn_code": row["sn_code"], "created_at": row["created_at"],
                })
            items.append(item)

        deadline = monotonic() + VERIFY_SECONDS
        for row, item in zip(rows, items, strict=True):
            if row["id"] in samples:
                item.update(model_qr_sample_result(
                    row, publication_root=publication_root, port=verify_port, tls=tls, deadline=deadline,
                ))
        if failure := next((item["online_error"] for item in items if item["sample_status"] == "failed"), None):
            raise QrExportFailure(failure, items)

        with csv_path.open("w", encoding="utf-8-sig", newline="") as output:
            writer = csv.writer(output)
            writer.writerow(["品牌", "品牌型号", "二维码", "完整 URL", "PNG 文件", "SVG 文件", "PDF 文件"])
            writer.writerows(
                [csv_value(value) for value in (
                    item["brand"], item["model"], item["png_file"] or item["svg_file"], item["url"],
                    item["png_file"], item["svg_file"], item["pdf_file"],
                )]
                for item in items
            )
        if "xlsx" in formats:
            write_qr_workbook(workbook_path, workbook_items, workbook_images, model_qrs=True)
            archive.write(workbook_path, "二维码总览表格.xlsx")
        verification_path.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
    return items


def build_model_qr_export(
    connection, job_id: UUID, payload: dict, *, root: Path, test_only: bool,
    publication_root: Path | None = None, verify_port: int = 443, verify_ca_file: Path | None = None,
) -> dict:
    if payload["test_only"] != test_only:
        raise QrExportFailure("QR_ENVIRONMENT_MISMATCH")
    if not actor_current(connection, payload):
        raise QrExportFailure("QR_ACCESS_CHANGED")
    rows = current_model_export_rows(connection, payload)
    parent = export_root(root)
    parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".qr-", dir=parent) as working:
        directory = Path(working) / "delivery"
        directory.mkdir(mode=0o700)
        items = write_model_export_files(
            directory, rows, payload, publication_root=publication_root, verify_port=verify_port, verify_ca_file=verify_ca_file,
        )
        if not actor_current(connection, payload, lock=True):
            raise QrExportFailure("QR_ACCESS_CHANGED")
        latest_pin = {**payload, "pins": [model_export_pin(row) for row in rows]}
        try:
            current_model_export_rows(connection, latest_pin, lock=True)
        except QrExportFailure as error:
            raise QrExportFailure(error.code, items) from error
        connection.execute("""
            UPDATE public.model_qr_codes SET last_verified_at = clock_timestamp()
            WHERE id = ANY(%s::uuid[])
        """, (payload["qr_ids"],))
        label = f"{artifact_prefix(payload)}qr-{job_id.hex}"
        files = ["qr-export.zip", "manifest.csv"]
        if "xlsx" in payload.get("formats", MODEL_EXPORT_FORMATS):
            files.append("manifest.xlsx")
        artifacts = collect_artifacts(directory, [*files, "verification.json"], label)
        next(item for item in artifacts if item["id"] == "qr-export.zip")["filename"] = model_qr_export_zip_filename(
            items[0]["exported_at"], len(rows),
        )
        final = export_folder(root, job_id)
        if final.exists():
            shutil.rmtree(final)
        directory.rename(final)
        audit_export(connection, job_id, payload, "success")
    return {"items": items, "artifacts": artifacts, "image_standard": QR_IMAGE_STANDARD}
