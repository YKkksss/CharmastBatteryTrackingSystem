import os
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID

from psycopg.types.json import Jsonb

from app.modules.catalog.qr_images import QR_OUTPUT_SIZES, QrDecodeError, encode_qr, qr_variant_key, verify_qr


MODEL_QR_PRECOMPUTE_JOB = "model_qr.precompute"


def precompute_model_qr_images(connection, job_id: UUID, payload: dict, *, root: Path) -> dict:
    qr_id = UUID(payload["qr_id"])
    row = connection.execute("""
        SELECT id, url, generation_verification, deleted_at
        FROM public.model_qr_codes WHERE id = %s
    """, (qr_id,)).fetchone()
    if row is None or row[3] is not None:
        return {"qr_id": str(qr_id), "status": "skipped"}
    if row[1] != payload["url"]:
        raise ValueError("QR_URL_CHANGED")
    variants = {}
    target = root / "qr-images" / qr_id.hex
    target.mkdir(mode=0o700, parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".qr-", dir=target) as temporary:
        temporary = Path(temporary)
        for size in QR_OUTPUT_SIZES:
            images = encode_qr(row[1], size)
            variants[size] = {}
            for file_format, data in images.items():
                verify_qr(file_format, data, row[1])
                name = f"{size}.{file_format}"
                staged = temporary / name
                staged.write_bytes(data)
                os.replace(staged, target / name)
                variants[size][file_format] = {
                    "key": qr_variant_key(qr_id, size, file_format),
                    "sha256": sha256(data).hexdigest(),
                    "bytes": len(data),
                }
    verification = dict(row[2] or {})
    verification["precomputed_variants"] = variants
    connection.execute("""
        UPDATE public.model_qr_codes
        SET generation_verification = %s
        WHERE id = %s AND url = %s
    """, (Jsonb(verification), qr_id, row[1]))
    return {"qr_id": str(qr_id), "status": "succeeded", "sizes": list(variants)}
