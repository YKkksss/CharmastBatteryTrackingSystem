import csv
import json
import shutil
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID
from zipfile import ZIP_DEFLATED, ZipFile

from psycopg.rows import dict_row
from segno import DataOverflowError

from app.modules.catalog.qr_images import QR_IMAGE_STANDARD, QrDecodeError, encode_qr, verify_qr
from app.modules.catalog.qr_tasks import (
    QrExportFailure, actor_current, artifact_prefix, audit_export, collect_artifacts, csv_value, export_folder, export_root,
)
from app.modules.catalog.qr_workbook import MODEL_COLUMNS, write_qr_workbook


MODEL_EXPORT_ROWS = """
    SELECT q.id, q.url, q.brand_id, w.internal_name AS brand, m.brand_model AS model
    FROM public.model_qr_codes q
    JOIN public.product_models m ON m.brand_id = q.brand_id AND m.id = q.model_id
    JOIN public.brand_workspaces w ON w.id = q.brand_id
    WHERE q.id = ANY(%s::uuid[]) AND q.deleted_at IS NULL AND m.deleted_at IS NULL AND w.deleted_at IS NULL
    ORDER BY q.id
"""


def model_export_pin(row: dict) -> dict:
    return {"qr_id": str(row["id"]), "brand_id": str(row["brand_id"]), "url": row["url"]}


async def select_model_export_rows(connection, ids: list[UUID]) -> list[dict]:
    async with connection.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(MODEL_EXPORT_ROWS, (ids,))
        return await cursor.fetchall()


def current_model_export_rows(connection, payload: dict, *, lock: bool = False) -> list[dict]:
    locking = " FOR UPDATE OF q FOR SHARE OF m, w" if lock else ""
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(MODEL_EXPORT_ROWS + locking, (payload["qr_ids"],))
        rows = cursor.fetchall()
    if [model_export_pin(row) for row in rows] != payload["pins"]:
        raise QrExportFailure("QR_SELECTION_CHANGED")
    return rows


def write_model_export_files(directory: Path, rows: list[dict], payload: dict) -> list[dict]:
    items = []
    prefix = artifact_prefix(payload)
    csv_path = directory / "manifest.csv"
    workbook_path = directory / "manifest.xlsx"
    verification_path = directory / "verification.json"
    with ZipFile(directory / "qr-export.zip", "w", ZIP_DEFLATED) as archive:
        for row in rows:
            stem = f'{prefix}qr-{row["id"].hex}'
            item = {
                "qr_id": str(row["id"]), "brand": row["brand"], "model": row["model"], "url": row["url"],
                "sample_status": "pending_publication",
            }
            try:
                images = encode_qr(row["url"])
            except DataOverflowError:
                raise QrExportFailure("QR_CAPACITY_EXCEEDED", [*items, {**item, "error": "QR_CAPACITY_EXCEEDED"}]) from None

            for file_format, image in images.items():
                name = f"{stem}.{file_format}"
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
                archive.writestr(name, image)
            items.append(item)

        with csv_path.open("w", encoding="utf-8-sig", newline="") as output:
            writer = csv.writer(output)
            writer.writerow([title for title, _width in MODEL_COLUMNS])
            writer.writerows(
                [csv_value(item[key]) for key in ("brand", "model", "png_file", "url", "png_file", "svg_file")]
                for item in items
            )
        write_qr_workbook(workbook_path, items, archive, model_qrs=True)
        verification_path.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
        for path in (csv_path, workbook_path, verification_path):
            archive.write(path, path.name)
    return items


def build_model_qr_export(connection, job_id: UUID, payload: dict, *, root: Path, test_only: bool) -> dict:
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
        items = write_model_export_files(directory, rows, payload)
        if not actor_current(connection, payload, lock=True):
            raise QrExportFailure("QR_ACCESS_CHANGED")
        current_model_export_rows(connection, payload, lock=True)
        connection.execute("""
            UPDATE public.model_qr_codes SET last_verified_at = clock_timestamp()
            WHERE id = ANY(%s::uuid[])
        """, (payload["qr_ids"],))
        label = f"{artifact_prefix(payload)}qr-{job_id.hex}"
        artifacts = collect_artifacts(directory, ["qr-export.zip", "manifest.csv", "manifest.xlsx"], label)
        final = export_folder(root, job_id)
        if final.exists():
            shutil.rmtree(final)
        directory.rename(final)
        audit_export(connection, job_id, payload, "success")
    return {"items": items, "artifacts": artifacts, "image_standard": QR_IMAGE_STANDARD}
