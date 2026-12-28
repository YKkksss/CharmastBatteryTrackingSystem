from pathlib import Path
from uuid import uuid4

from app.modules.catalog.model_qr_precompute import precompute_model_qr_images
from app.modules.catalog.qr_images import QR_OUTPUT_SIZES, read_qr_variant


class Result:
    def __init__(self, row):
        self.row = row

    def fetchone(self):
        return self.row


class Connection:
    def __init__(self, row):
        self.row = row
        self.updated = None

    def execute(self, statement, params):
        if statement.lstrip().startswith("SELECT"):
            return Result(self.row)
        self.updated = params[0]
        return Result(None)


def test_precompute_writes_all_sizes_and_records_hashes(tmp_path: Path):
    qr_id = uuid4()
    url = "https://service.example.com/battery-info/m-" + qr_id.hex + "?qr=" + uuid4().hex
    connection = Connection((qr_id, url, {"qr_version": 8}, None))

    result = precompute_model_qr_images(
        connection, uuid4(), {"qr_id": str(qr_id), "url": url}, root=tmp_path,
    )

    assert result == {"qr_id": str(qr_id), "status": "succeeded", "sizes": list(QR_OUTPUT_SIZES)}
    assert connection.updated is not None
    verification = connection.updated.obj
    for size in QR_OUTPUT_SIZES:
        for file_format in ("png", "svg", "pdf"):
            data = read_qr_variant(tmp_path, qr_id, verification, size, file_format)
            assert data
            assert verification["precomputed_variants"][size][file_format]["bytes"] == len(data)
