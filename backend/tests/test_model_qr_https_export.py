import json
from functools import partial
from io import BytesIO
from os import environ, name
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID, uuid4
from zipfile import ZipFile

import psycopg
import pytest

from app.modules.catalog.model_qr_export import build_model_qr_export
from app.modules.catalog.model_qr_publication import MODEL_QR_PUBLISH, publish_model_qr
from app.modules.catalog.publication_store import ModelQrReleaseRoute, current_release
from app.modules.catalog.qr_links import MODEL_QR_EXPORT_JOB
from app.worker import run_one
from test_batch_links import brand_row, verify_existing_domain
from test_brand_configuration import BRANDS, brand_client
from test_catalog_entries import create
from test_file_library import config
from test_qr_exports import EXPORTS, RUNS
from test_staff_authentication import database_dsn, run


@pytest.mark.skipif(name != "posix" or not environ.get("PBDMPS_TEST_PUBLIC_CA"), reason="需隔离的本机 HTTPS 发布环境")
def test_export_checks_real_https_and_rejects_a_different_page_with_status_200(database_dsn, tmp_path):
    publication_root = Path(environ["PBDMPS_TEST_PUBLIC_ROOT"])
    port = int(environ["PBDMPS_TEST_PUBLIC_HTTPS_PORT"])
    ca = Path(environ["PBDMPS_TEST_PUBLIC_CA"])
    settings = config(
        tmp_path, publication_review_required=False, publication_root=publication_root,
        publication_verify_port=port, publication_verify_ca_file=ca,
    )
    handlers = {
        MODEL_QR_PUBLISH: partial(
            publish_model_qr, file_root=tmp_path, publication_root=publication_root, verify_port=port, verify_ca_file=ca,
        ),
        MODEL_QR_EXPORT_JOB: partial(
            build_model_qr_export, root=tmp_path, publication_root=publication_root,
            test_only=True, verify_port=port, verify_ca_file=ca,
        ),
    }

    def work():
        with psycopg.connect(database_dsn, autocommit=True) as connection:
            assert run_one(connection, handlers)

    async def check():
        async with brand_client(database_dsn, settings=settings) as (client, _):
            brand = (await brand_row(client, "charmast"))["id"]
            verify_existing_domain(database_dsn, brand)
            models = f"{BRANDS}/{brand}/models"
            model = await create(client, models, brand_model="本机 HTTPS 核验型号")
            base = f"{models}/{model['id']}/qr-codes"

            async def new_qr():
                response = await client.post(base, headers={"Idempotency-Key": uuid4().hex}, json={})
                assert response.status_code == 201, response.text
                return response.json()["data"]

            published, draft = await new_qr(), await new_qr()
            approved = await client.post(f"{base}/{published['id']}/publish", headers={"If-Match": '"1"'})
            assert approved.status_code == 202, approved.text
            work()

            async def export():
                response = await client.post(
                    EXPORTS, headers={"Idempotency-Key": uuid4().hex},
                    json={"selection": {"qr_ids": [published["id"], draft["id"]]}},
                )
                assert response.status_code == 202, response.text
                run_id = response.json()["data"]["resource_id"]
                work()
                return run_id, (await client.get(f"{EXPORTS}/{run_id}")).json()["data"]

            run_id, result = await export()
            assert result["state"] == "succeeded", result
            assert result["sample_summary"] == {"passed": 1, "pending_publication": 1}
            artifacts = f"{RUNS}/{run_id}/qr-artifacts"
            evidence = await client.get(f"{artifacts}/verification.json")
            assert evidence.status_code == 200, evidence.text
            records = {item["qr_id"]: item for item in evidence.json()}
            assert records[published["id"]]["sample_http_status"] == 200
            assert records[published["id"]]["published_identity"]["model"] == model["brand_model"]
            assert records[published["id"]]["url"] == published["url"]
            assert records[draft["id"]]["sample_status"] == "pending_publication"
            archive = await client.get(f"{artifacts}/qr-export.zip")
            assert archive.status_code == 200, archive.text
            with ZipFile(BytesIO(archive.content)) as package:
                assert json.loads(package.read("verification.json")) == evidence.json()

            address = urlsplit(published["url"])
            route = ModelQrReleaseRoute(address.netloc, address.path, published["token"])
            release = current_release(publication_root, route)
            assert release is not None
            index = release / "index.html"
            original = index.read_bytes()
            try:
                replacement = b"<h1>Different product</h1>"
                index.write_bytes(replacement.ljust(len(original)))
                failed_id, failed = await export()
                assert failed["state"] == "failed", failed
                assert failed["sample_summary"] == {"failed": 1, "pending_publication": 1}
                assert failed["artifacts"] == []
                rows = await client.get(f"{RUNS}/{failed_id}/qr-items", params={"sample_status": "failed"})
                row = rows.json()["data"]["items"][0]
                assert row["qr_id"] == published["id"]
                assert row["sample_http_status"] == 200
                assert row["online_error"] == "PUBLICATION_ONLINE_CONTENT_MISMATCH"
                withheld = await client.get(f"{RUNS}/{failed_id}/qr-artifacts/qr-export.zip")
                assert withheld.status_code == 404
            finally:
                index.write_bytes(original)

            newly_published = await client.post(f"{base}/{draft['id']}/publish", headers={"If-Match": '"1"'})
            assert newly_published.status_code == 202, newly_published.text
            work()
            old_run = (await client.get(f"{EXPORTS}/{run_id}")).json()["data"]
            assert old_run["requires_regeneration"] is True
            assert old_run["regeneration_reason"] == "QR_SELECTION_CHANGED"
            assert old_run["artifacts"] == []
            assert (await client.get(f"{artifacts}/verification.json")).status_code == 409
    run(check())
