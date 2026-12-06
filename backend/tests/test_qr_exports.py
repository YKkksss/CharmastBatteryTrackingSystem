import csv
from dataclasses import replace
from functools import partial
from hashlib import sha256
from io import BytesIO, StringIO
from uuid import uuid4
from zipfile import ZipFile

import psycopg
import pytest

from app.modules.catalog import qr_tasks
from app.modules.catalog.qr_images import QrDecodeError, encode_qr, verify_qr
from app.modules.catalog.qr_links import QR_JOB
from app.worker import run_one
from test_batch_delete_and_audit import reserve_address
from test_batch_links import audit_count, brand_row, verify_existing_domain
from test_batch_publication import publication_batch, read_preview, submit
from test_brand_configuration import BRANDS, brand_client
from test_catalog_entries import create, sample
from test_file_library import config
from test_staff_authentication import database_dsn, run


EXPORTS = "/api/v1/bulk-runs/qr-exports"
RUNS = "/api/v1/bulk-runs"


def test_qr_image_validation_reads_both_formats():
    url = "https://service.example.test/battery-info/m-" + "a" * 32 + "/b-" + "b" * 32 + "?source=qr"
    images = encode_qr(url)
    for kind, image in images.items():
        verify_qr(kind, image, url)
        with pytest.raises(QrDecodeError):
            verify_qr(kind, image, url + "x")
    with pytest.raises(QrDecodeError):
        verify_qr("svg", b"<svg", url)


@pytest.mark.parametrize("test_only", [False, True])
def test_batch_qr_export_pins_verified_publication_and_controls_download(database_dsn, tmp_path, monkeypatch, test_only):
    samples = []
    verify_port = 4443 if test_only else 443
    settings = replace(config(tmp_path), publication_verify_port=verify_port,
                       emergency_publication_languages={"charmast": ("en",)})

    def verify_online(row, pin, **options):
        assert row["host"] == "service.charmast.com"
        assert pin["url"].endswith("?source=qr")
        samples.append(pin["batch_id"])

    monkeypatch.setattr(qr_tasks, "verify_online", verify_online)

    def yield_worker():
        handler = partial(qr_tasks.build_qr_export, root=tmp_path, publication_root=tmp_path,
                          verify_port=verify_port, verify_ca_file=None)
        with psycopg.connect(database_dsn, autocommit=True) as connection:
            assert run_one(connection, {QR_JOB: handler})

    async def check():
        async with brand_client(database_dsn, settings=settings) as (client, user_id):
            brand = await brand_row(client, "charmast")
            prefix = f"{BRANDS}/{brand['id']}"
            _, model, color = await sample(client, prefix)
            other_color = await create(client, f"{prefix}/models/{model['id']}/variants", color_name="黑色")
            verify_existing_domain(database_dsn, brand["id"])
            targets = []
            for variant in (color, other_color):
                batch, path = await publication_batch(client, brand, variant, "0001", basic={"rated_voltage": "3.7 V"})
                fixed, _ = await reserve_address(client, brand, batch)
                blocked = await client.post(EXPORTS, headers={"Idempotency-Key": uuid4().hex}, json={
                    "delivery": "single", "selection": {"batch_ids": [batch["id"]]},
                })
                assert (blocked.status_code, blocked.json()["code"]) == (409, "QR_NOT_READY")
                row_link = (await client.get(f"/api/v1/batch-links/{batch['id']}")).json()["data"]
                assert row_link["link"]["blocked_reason"] == "publication_unverified"
                assert row_link["single_run_id"] is None
                confirmation = await submit(client, path, await read_preview(client, path))
                assert confirmation.status_code == 201, confirmation.text
                head = confirmation.json()["data"]["id"]
                with psycopg.connect(database_dsn) as connection:
                    connection.execute("""
                        INSERT INTO public.batch_publication_heads
                            (brand_id, batch_id, confirmation_id, generation, manifest_sha256, activated_at, verified_at)
                        VALUES (%s, %s, %s, 1, %s, now(), now())
                    """, (brand["id"], batch["id"], head, "a" * 64))
                    connection.execute("UPDATE public.batch_routes SET ever_served = true WHERE batch_id = %s", (batch["id"],))
                    connection.execute("""
                        UPDATE public.background_jobs SET state = 'succeeded', finished_at = now()
                        WHERE id = (SELECT publication_job_id FROM public.emergency_publication_confirmations WHERE id = %s)
                    """, (head,))
                targets.append((batch, path, fixed))

            listed = await client.get("/api/v1/batch-links", params={"brand_id": brand["id"], "q": "0001"})
            assert listed.status_code == 200 and listed.json()["data"]["total"] == 2
            assert listed.json()["data"]["test_only"] is test_only
            assert all(item["blocked_reason"] is None for item in listed.json()["data"]["items"])
            ids = [batch["id"] for batch, _, _ in targets]
            body = {"delivery": "package", "selection": {"batch_ids": ids}}
            key = {"Idempotency-Key": uuid4().hex}
            response = await client.post(EXPORTS, headers=key, json=body)
            assert response.status_code == 202, response.text
            job = response.json()["data"]["resource_id"]
            assert (await client.post(EXPORTS, headers=key, json=body)).json()["data"]["resource_id"] == job
            assert (await client.get(f"{RUNS}/{job}/qr-artifacts/qr-export.zip")).status_code == 404
            yield_worker()
            progress = (await client.get(f"{EXPORTS}/{job}")).json()["data"]
            assert progress["state"] == "succeeded", progress
            assert progress["processed"] == 2 and sorted(samples) == sorted(ids)
            items = await client.get(f"{RUNS}/{job}/qr-items", params={"decode_status": "passed", "sample_status": "passed"})
            assert items.status_code == 200 and items.json()["data"]["total"] == 2
            export = await client.get(f"{RUNS}/{job}/qr-artifacts/qr-export.zip")
            assert export.status_code == 200 and export.headers["cache-control"] == "private, no-store"
            assert ("TEST-" in export.headers["content-disposition"]) is test_only
            with ZipFile(BytesIO(export.content)) as archive:
                manifest = list(csv.DictReader(StringIO(archive.read("manifest.csv").decode("utf-8-sig"))))
                assert len(manifest) == 2 and len(archive.namelist()) == 6
                for item in manifest:
                    assert item["batch_code"] == "0001" and item["sample_status"] == "passed"
                    for kind in ("png", "svg"):
                        data = archive.read(item[f"{kind}_file"])
                        assert sha256(data).hexdigest() == item[f"{kind}_sha256"]
                        verify_qr(kind, data, item["url"])
                assert len({item["url"] for item in manifest}) == 2
            anonymous = await client.get(f"{RUNS}/{job}/qr-artifacts/qr-export.zip", headers={"Cookie": ""})
            assert anonymous.status_code == 401
            for _, path, fixed in targets:
                route = (await client.get(f"{path}/route")).json()["data"]
                assert route["qr_url"] == fixed["qr_url"]
                assert (route["issued_at"] is None) is test_only
            assert audit_count(database_dsn, brand["id"], "batch_qr_export") == 1
            assert audit_count(database_dsn, brand["id"], "batch_qr_download") == 1

            single_response = await client.post(EXPORTS, headers={"Idempotency-Key": uuid4().hex}, json={
                "delivery": "single", "selection": {"batch_ids": ids[:1]},
            })
            assert single_response.status_code == 202
            single = single_response.json()["data"]["resource_id"]
            row_link_url = f"/api/v1/batch-links/{ids[0]}"
            row_link = (await client.get(row_link_url)).json()["data"]
            assert row_link["single_run_id"] == single
            assert row_link["link"]["qr_url"] == targets[0][2]["qr_url"]
            assert row_link["test_only"] is test_only
            sibling_link = (await client.get(f"/api/v1/batch-links/{ids[1]}")).json()["data"]
            assert sibling_link["single_run_id"] is None
            yield_worker()
            assert (await client.get(row_link_url)).json()["data"]["single_run_id"] == single
            preview_url = f"{RUNS}/{single}/qr-artifacts/batch.png?preview=true"
            preview = await client.get(preview_url)
            assert preview.status_code == 200 and preview.headers["content-disposition"].startswith("inline")
            assert audit_count(database_dsn, brand["id"], "batch_qr_download") == 1
            assert (await client.get(preview_url, headers={"Cookie": ""})).status_code == 401
            assert (await client.get(f"{RUNS}/{single}/qr-artifacts/batch.svg?preview=true")).status_code == 422
            for suffix in ("png", "svg"):
                image = await client.get(f"{RUNS}/{single}/qr-artifacts/batch.{suffix}")
                assert image.status_code == 200
                verify_qr(suffix, image.content, targets[0][2]["qr_url"])
                if suffix == "png":
                    assert image.content == preview.content
            with psycopg.connect(database_dsn) as connection:
                connection.execute("UPDATE public.batch_publication_heads SET generation = 2 WHERE batch_id = %s", (ids[0],))
            assert (await client.get(row_link_url)).json()["data"]["single_run_id"] is None
            assert (await client.get(preview_url)).status_code == 409
            with psycopg.connect(database_dsn) as connection:
                connection.execute("UPDATE public.batch_publication_heads SET generation = 1 WHERE batch_id = %s", (ids[0],))
                connection.execute("UPDATE public.background_jobs SET finished_at = now() - interval '8 days' WHERE id = %s", (single,))
            expired = await client.get(f"{RUNS}/{single}/qr-artifacts/batch.png")
            assert expired.status_code == 410
            assert (await client.get(row_link_url)).json()["data"]["single_run_id"] is None
            assert (await client.get(f"{EXPORTS}/{single}")).json()["data"]["artifacts"] == []

            def corrupt(url):
                return {**encode_qr(url), "svg": b"<svg"}

            monkeypatch.setattr(qr_tasks, "encode_qr", corrupt)
            failure_response = await client.post(EXPORTS, headers={"Idempotency-Key": uuid4().hex}, json=body)
            failed_job = failure_response.json()["data"]["resource_id"]
            yield_worker()
            failed = (await client.get(f"{EXPORTS}/{failed_job}")).json()["data"]
            assert failed["state"] == "failed" and failed["last_error"] == "QR_DECODE_FAILED" and failed["artifacts"] == []
            assert (await client.get(f"{RUNS}/{failed_job}/qr-artifacts/qr-export.zip")).status_code == 404
            assert (await client.get(f"{RUNS}/{failed_job}/qr-items", params={"decode_status": "failed"})).json()["data"]["total"] == 2
            with psycopg.connect(database_dsn) as connection:
                connection.execute("UPDATE public.app_users SET auth_version = auth_version + 1 WHERE id = %s", (user_id,))
            assert (await client.get(f"{RUNS}/{job}/qr-artifacts/qr-export.zip")).status_code == 401

    run(check())
