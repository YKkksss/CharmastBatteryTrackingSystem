import csv
import json
from base64 import b64decode
from dataclasses import replace
from functools import partial
from hashlib import sha256
from io import BytesIO, StringIO
from uuid import uuid4
from zipfile import ZipFile

import psycopg
import pytest
import resvg_py
import segno
import zxingcpp
from openpyxl import load_workbook
from PIL import Image, ImageChops

from app.modules.catalog import qr_tasks
from app.modules.catalog.qr_images import QR_IMAGE_STANDARD, QrDecodeError, encode_qr, verify_qr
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


def assert_qr_artwork(images, url, version):
    rendered = resvg_py.svg_to_bytes(images["svg"].decode("utf-8"), skip_system_fonts=True)
    with Image.open(BytesIO(images["png"])) as png, Image.open(BytesIO(rendered)) as svg:
        pixels = png.convert("RGBA")
        assert pixels.tobytes() == svg.convert("RGBA").tobytes()
        size = (version * 4 + 17 + 8) * 10
        assert pixels.size == svg.size == (size, size)
        assert {color for _, color in pixels.getcolors()} == {(0, 0, 0, 255), (255, 255, 255, 255)}
        assert ImageChops.invert(pixels.convert("L")).getbbox() == (40, 40, size - 40, size - 40)
        for image in (png, svg):
            matches = zxingcpp.read_barcodes(image.convert("L"), formats=zxingcpp.BarcodeFormat.QRCode)
            assert len(matches) == 1
            decoded = matches[0]
            assert decoded.bytes == url.encode("utf-8")
            assert decoded.ec_level == "H" and int(decoded.extra["Version"]) == version


def assert_qr_workbook(archive, items):
    with BytesIO(archive.read("manifest.xlsx")) as source:
        workbook = load_workbook(source)
        assert workbook.sheetnames == ["二维码清单"]
        sheet = workbook.active
        assert sheet.max_row == len(items) + 1
        assert [cell.value for cell in sheet[1]] == [
            "品牌", "品牌型号", "颜色", "实际批号", "制造年月", "二维码",
            "完整 URL", "核验结果", "PNG 文件", "SVG 文件", "PDF 文件",
        ]
        images = {(img.anchor._from.row, img.anchor._from.col): img for img in sheet._images}
        assert len(images) == len(sheet._images) == len(items)
        assert set(images) == {(row_no - 1, 5) for row_no in range(2, len(items) + 2)}
        for row_no, item in enumerate(items, start=2):
            cells = sheet[row_no]
            assert [cell.value for cell in cells[:5]] == [
                item["brand"], item["model"], item["color"], item["batch_code"], item["manufacture_month"],
            ]
            assert cells[2].data_type == "s"
            assert cells[3].data_type == "s" and cells[3].number_format == "@"
            assert cells[6].value == item["url"] and cells[6].hyperlink.target == item["url"]
            expected_status = "测试包\n码图通过" if item["test_only"] else "码图通过"
            if item.get("purpose") == "preprint":
                expected_status += "\n线上待核验"
            assert cells[7].value == expected_status
            assert [cell.value for cell in cells[8:11]] == [item["png_file"], item["svg_file"], item["pdf_file"]]
            image = images[row_no - 1, 5]
            assert image.anchor.editAs == "twoCell"
            assert (image.anchor.to.row, image.anchor.to.col) == (row_no - 1, 5)
            assert image.anchor.to.rowOff - image.anchor._from.rowOff == image.anchor.to.colOff - image.anchor._from.colOff
            assert image._data() == archive.read(item["png_file"])
        workbook.close()


@pytest.mark.parametrize("domain", [
    "support.charmast.com", "service.vrurcpower.com", "support.vegerpower.com",
    "service.orfeika.com", "service.coowisty.com", "service.viyisilife.com",
])
def test_qr_image_standard_for_short_addresses(domain):
    url = f"https://{domain}/battery-info/k9x2m4q7d5tw/a8c3f6h2w9kp?source=qr"
    assert_qr_artwork(encode_qr(url), url, version=8)


def test_long_address_keeps_original_parameters_and_minimum_fitting_version():
    url = (
        "https://support.vegerpower.com/battery-info/utopia/m-" + "a" * 32
        + "/b-" + "b" * 32 + "?batch=0001&source=qr"
    )
    assert_qr_artwork(encode_qr(url), url, version=12)
    with pytest.raises(segno.DataOverflowError):
        segno.make_qr(url, version=10, error="H")


def test_qr_image_validation_reads_both_formats():
    url = "https://service.example.test/battery-info/m-" + "a" * 32 + "/b-" + "b" * 32 + "?source=qr"
    images = encode_qr(url)
    for kind, image in images.items():
        verify_qr(kind, image, url)
        with pytest.raises(QrDecodeError):
            verify_qr(kind, image, url + "x")
    with pytest.raises(QrDecodeError):
        verify_qr("svg", b"<svg", url)
    wrong_level = BytesIO()
    segno.make_qr(url, error="M", boost_error=False).save(wrong_level, kind="png", scale=10)
    with pytest.raises(QrDecodeError):
        verify_qr("png", wrong_level.getvalue(), url)


def test_batch_sampling_covers_same_model_different_colors_and_same_color_different_batches():
    rows = [
        {"batch_id": i, "brand_id": brand, "model_id": model, "variant_id": variant}
        for i, (brand, model, variant) in enumerate([
            (1, 1, 1), (1, 2, 6), (1, 1, 2), (1, 1, 2), (1, 1, 2), (1, 1, 3),
            (2, 3, 4), (2, 3, 4), (2, 3, 4), (2, 3, 5), (2, 3, 5), (2, 3, 5),
        ])
    ]
    assert qr_tasks.sample_batch_ids(rows) == {0, 2, 3, 6, 7, 9}
    assert qr_tasks.sample_batch_ids(rows[:10]) == set(range(10))
    assert qr_tasks.sample_batch_ids([{**rows[0], "batch_id": i} for i in range(11)]) == {0, 1}


@pytest.mark.parametrize("test_only", [False, True])
def test_batch_qr_export_pins_verified_publication_and_controls_download(database_dsn, tmp_path, monkeypatch, test_only):
    samples = []
    verify_port = 4443 if test_only else 443
    settings = replace(config(tmp_path), publication_verify_port=verify_port, publication_review_required=False,
                       emergency_publication_languages={"charmast": ("en",)})

    def verify_online(row, pin, **options):
        assert row["host"] == "support.charmast.com"
        assert pin["url"].endswith("?source=qr")
        samples.append(pin["batch_id"])
        return {"sample_http_status": 200, "page_sha256": "a" * 64}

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
            other_color = await create(client, f"{prefix}/models/{model['id']}/variants", color_name="=1+2")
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
            assert all("preview_png" not in item for item in listed.json()["data"]["items"])
            preview_filters = {"brand_id": brand["id"], "include_preview": True}
            before_export = await client.get("/api/v1/batch-links", params=preview_filters)
            assert before_export.status_code == 200
            assert all(item["preview_png"] is None for item in before_export.json()["data"]["items"])
            ids = [batch["id"] for batch, _, _ in targets]
            body = {"delivery": "package", "selection": {"batch_ids": ids}}
            key = {"Idempotency-Key": uuid4().hex}
            response = await client.post(EXPORTS, headers=key, json=body)
            assert response.status_code == 202, response.text
            job = response.json()["data"]["resource_id"]
            assert (await client.post(EXPORTS, headers=key, json=body)).json()["data"]["resource_id"] == job
            assert audit_count(database_dsn, brand["id"], "batch_qr_export_request") == 1
            assert audit_count(database_dsn, brand["id"], "batch_qr_export") == 0
            assert (await client.get(f"{RUNS}/{job}/qr-artifacts/qr-export.zip")).status_code == 404
            yield_worker()
            progress = (await client.get(f"{EXPORTS}/{job}")).json()["data"]
            assert progress["state"] == "succeeded", progress
            assert progress["processed"] == 2 and sorted(samples) == sorted(ids)
            after_export = await client.get("/api/v1/batch-links", params=preview_filters)
            assert after_export.status_code == 200
            for item in after_export.json()["data"]["items"]:
                if test_only:
                    assert item["preview_png"] is None
                else:
                    prefix, image = item["preview_png"].split(",", 1)
                    assert prefix == "data:image/png;base64"
                    verify_qr("png", b64decode(image, validate=True), item["qr_url"])
            items = await client.get(f"{RUNS}/{job}/qr-items", params={"decode_status": "passed", "sample_status": "passed"})
            assert items.status_code == 200 and items.json()["data"]["total"] == 2
            export = await client.get(f"{RUNS}/{job}/qr-artifacts/qr-export.zip")
            assert export.status_code == 200 and export.headers["cache-control"] == "private, no-store"
            assert ("TEST-" in export.headers["content-disposition"]) is test_only
            with ZipFile(BytesIO(export.content)) as archive:
                csv_bytes = archive.read("manifest.csv")
                assert csv_bytes.startswith(b"\xef\xbb\xbf")
                manifest = list(csv.DictReader(StringIO(csv_bytes.decode("utf-8-sig"))))
                exact_items = json.loads(archive.read("verification.json"))
                assert len(manifest) == 2
                assert {item["color"] for item in exact_items} == {"深灰", "=1+2"}
                files = {item[field] for item in manifest for field in ("png_file", "svg_file", "pdf_file")}
                assert len(files) == 6 and all("/" not in file for file in files)
                assert sorted(archive.namelist()) == sorted(files | {"manifest.csv", "verification.json", "manifest.xlsx"})
                for item, exact in zip(manifest, exact_items, strict=True):
                    assert item["batch_id"] == exact["batch_id"] and item["url"] == exact["url"]
                    assert item["color"] == ("'=1+2" if exact["color"] == "=1+2" else exact["color"])
                    assert item["batch_code"] == "0001" and item["sample_status"] == "passed"
                    assert item["qr_error_level"] == "H" and item["qr_quiet_zone"] == "4"
                    assert int(item["qr_modules"]) == int(item["qr_version"]) * 4 + 17
                    for kind in ("png", "svg", "pdf"):
                        data = archive.read(item[f"{kind}_file"])
                        assert sha256(data).hexdigest() == item[f"{kind}_sha256"]
                        assert verify_qr(kind, data, item["url"]) == int(item["qr_version"])
                assert len({item["url"] for item in manifest}) == 2
                assert_qr_workbook(archive, exact_items)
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
            single_status = (await client.get(f"{EXPORTS}/{single}")).json()["data"]
            assert single_status["image_standard"] == QR_IMAGE_STANDARD and not single_status["requires_regeneration"]
            assert {artifact["id"] for artifact in single_status["artifacts"]} == {"batch.png", "batch.svg", "batch.pdf"}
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
                connection.execute("UPDATE public.background_jobs SET result = result - 'image_standard' WHERE id = %s", (single,))
            assert (await client.get(row_link_url)).json()["data"]["single_run_id"] is None
            with psycopg.connect(database_dsn) as connection:
                connection.execute("""
                    UPDATE public.background_jobs
                    SET payload = payload - 'image_standard', result = result - 'image_standard'
                    WHERE id = ANY(%s::uuid[])
                """, ([single, job],))
            old_run = (await client.get(f"{EXPORTS}/{single}")).json()["data"]
            assert old_run["requires_regeneration"] and old_run["image_standard"] is None
            assert old_run["artifacts"] == []
            assert (await client.get(preview_url)).json()["code"] == "QR_IMAGE_STANDARD_CHANGED"
            old_package = await client.get(f"{RUNS}/{job}/qr-artifacts/qr-export.zip")
            assert old_package.status_code == (409 if test_only else 200)
            if not test_only:
                assert old_package.content == export.content
            with psycopg.connect(database_dsn) as connection:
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

            monkeypatch.setattr(qr_tasks, "encode_qr", lambda url: encode_qr(url + "&legacy=" + "a" * 4096))
            oversized_response = await client.post(EXPORTS, headers={"Idempotency-Key": uuid4().hex}, json=body)
            oversized_job = oversized_response.json()["data"]["resource_id"]
            yield_worker()
            oversized = (await client.get(f"{EXPORTS}/{oversized_job}")).json()["data"]
            assert (oversized["state"], oversized["last_error"], oversized["attempts"], oversized["artifacts"]) == (
                "failed", "QR_CAPACITY_EXCEEDED", 1, [],
            )
            oversized_items = (await client.get(
                f"{RUNS}/{oversized_job}/qr-items", params={"decode_status": "failed"},
            )).json()["data"]["items"]
            assert sorted(item["batch_id"] for item in oversized_items) == sorted(ids)
            assert all(item["error"] == "QR_CAPACITY_EXCEEDED" for item in oversized_items)
            with psycopg.connect(database_dsn) as connection:
                assert connection.execute("""
                    SELECT outcome, changes->>'error' FROM public.audit_events
                    WHERE action = 'batch_qr_export' AND object_id = %s
                """, (oversized_job,)).fetchall() == [("failure", "QR_CAPACITY_EXCEEDED")]
                connection.execute("UPDATE public.app_users SET auth_version = auth_version + 1 WHERE id = %s", (user_id,))
            assert (await client.get(f"{RUNS}/{job}/qr-artifacts/qr-export.zip")).status_code == 401

    run(check())
