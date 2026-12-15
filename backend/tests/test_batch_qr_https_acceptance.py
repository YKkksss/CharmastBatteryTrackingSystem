import csv
import json
from collections import Counter
from datetime import datetime
from functools import partial
from hashlib import sha256
from html import escape
from io import BytesIO, StringIO
from os import environ, name
from pathlib import Path
from ssl import create_default_context
from time import perf_counter
from urllib.parse import urlsplit
from uuid import uuid4
from zipfile import ZipFile

import httpx
import psycopg
import pytest

from app.modules.catalog.publication_store import ReleaseRoute, current_release
from app.modules.catalog.publication_worker import PUBLICATION_JOB, build_publication
from app.modules.catalog.qr_links import QR_JOB
from app.modules.catalog.qr_tasks import build_qr_export
from app.worker import run_one
from test_batch_delete_and_audit import reserve_address
from test_batch_links import brand_row, verify_existing_domain
from test_batch_publication import publication_batch, read_preview, submit
from test_brand_configuration import BRANDS, brand_client
from test_catalog_entries import create, sample
from test_file_library import config
from test_model_qr_release_acceptance import TLS_ENV, private_addresses
from test_qr_exports import EXPORTS, RUNS, assert_qr_artwork, assert_qr_workbook
from test_staff_authentication import database_dsn, run


BRAND_CODES = ("charmast", "vrurc", "veger", "coowisty", "orfeika", "viyisi")
PACKAGE_FILES = ("qr-export.zip", "manifest.csv", "manifest.xlsx", "verification.json")


def verify_package(files, expected):
    with ZipFile(BytesIO(files["qr-export.zip"])) as package:
        for filename in PACKAGE_FILES[1:]:
            assert files[filename] == package.read(filename)
        records = json.loads(files["verification.json"])
        csv_rows = list(csv.DictReader(StringIO(files["manifest.csv"].decode("utf-8-sig"))))
        assert len(records) == len(csv_rows) == len(expected)
        assert {item["batch_id"] for item in records} == set(expected)
        assert len({item["url"] for item in records}) == len(expected)
        image_files = set()
        for item, row in zip(records, csv_rows, strict=True):
            target = expected[item["batch_id"]]
            assert item["url"] == target["url"]
            assert item["batch_code"] == target["batch_code"]
            assert item["brand"] == target["brand"]
            assert item["model"] == target["model"]
            assert item["color"] == target["color"]
            assert item["publication_id"] == target["publication_id"]
            assert item["publication_generation"] == 1
            assert datetime.fromisoformat(item["exported_at"]).utcoffset() is not None
            assert {key: "" if item[key] is None else str(item[key]) for key in row} == row
            images = {}
            for kind in ("png", "svg"):
                filename = item[f"{kind}_file"]
                assert filename not in image_files and "/" not in filename
                image_files.add(filename)
                images[kind] = package.read(filename)
                assert sha256(images[kind]).hexdigest() == item[f"{kind}_sha256"]
                assert item[f"{kind}_status"] == "passed"
            assert_qr_artwork(images, target["url"], version=8)
        assert len(package.namelist()) == len(expected) * 2 + 3
        assert set(package.namelist()) == image_files | set(PACKAGE_FILES[1:])
        assert_qr_workbook(package, records)
    return records


@pytest.mark.skipif(name != "posix" or not all(environ.get(key) for key in TLS_ENV), reason="需隔离的本机 HTTPS 发布环境")
@pytest.mark.parametrize(("batch_count", "brand_codes"), [
    (12, ("charmast", "veger")),
    pytest.param(1000, BRAND_CODES, marks=pytest.mark.skipif(
        environ.get("PBDMPS_TEST_QR_SCALE") != "1", reason="需开启千批二维码验收",
    )),
])
def test_batch_qr_delivery_acceptance(database_dsn, tmp_path, batch_count, brand_codes):
    publication_root = Path(environ["PBDMPS_TEST_PUBLIC_ROOT"])
    port = int(environ["PBDMPS_TEST_PUBLIC_HTTPS_PORT"])
    ca = Path(environ["PBDMPS_TEST_PUBLIC_CA"])
    origin = urlsplit(environ["PBDMPS_TEST_PUBLIC_ORIGIN"])
    addresses = private_addresses(origin.hostname, origin.port or 8080)
    settings = config(
        tmp_path, publication_review_required=False, publication_root=publication_root,
        publication_verify_port=port, publication_verify_ca_file=ca,
        emergency_publication_languages={code: ("en",) for code in brand_codes},
    )
    handlers = {
        PUBLICATION_JOB: partial(
            build_publication, file_root=tmp_path, publication_root=publication_root, verify_port=port, verify_ca_file=ca,
        ),
        QR_JOB: partial(build_qr_export, root=tmp_path, publication_root=publication_root, verify_port=port, verify_ca_file=ca),
    }

    async def check():
        started = perf_counter()
        expected = {}
        with psycopg.connect(database_dsn, autocommit=True) as worker, httpx.Client(
            verify=create_default_context(cafile=str(ca)), trust_env=False,
        ) as public:
            async with brand_client(database_dsn, settings=settings) as (client, _):
                def read_public(url):
                    address = httpx.URL(url)
                    return public.get(address.copy_with(port=port), headers={"Host": address.host})

                async def export(batch_ids):
                    response = await client.post(EXPORTS, headers={"Idempotency-Key": uuid4().hex}, json={
                        "delivery": "package", "selection": {"batch_ids": list(batch_ids)},
                    })
                    assert response.status_code == 202, response.text
                    run_id = response.json()["data"]["resource_id"]
                    assert run_one(worker, handlers)
                    result = (await client.get(f"{EXPORTS}/{run_id}")).json()["data"]
                    return run_id, result, f"{RUNS}/{run_id}/qr-artifacts"

                for brand_index, code in enumerate(brand_codes):
                    brand = await brand_row(client, code)
                    _, host = verify_existing_domain(database_dsn, brand["id"])
                    assert host != origin.hostname and private_addresses(host, port) == addresses
                    model_path, model, first = await sample(client, f"{BRANDS}/{brand['id']}")
                    second = await create(client, f"{model_path}/variants", color_name="浅蓝")
                    for i in range(brand_index, batch_count, len(brand_codes)):
                        variant = (first, second)[(i // len(brand_codes)) % 2]
                        batch_code = f"{i:06d}"
                        batch, path = await publication_batch(
                            client, brand, variant, batch_code, basic={"rated_voltage": "3.7 V"},
                        )
                        fixed, _ = await reserve_address(client, brand, batch)
                        preview = await read_preview(client, path)
                        confirmation = await submit(client, path, preview)
                        assert confirmation.status_code == 201, confirmation.text
                        assert run_one(worker, handlers)
                        expected[batch["id"]] = {
                            "url": fixed["qr_url"], "brand": preview["identity"]["brand_name"], "brand_code": code,
                            "model": model["brand_model"], "color": variant["color_name"], "batch_code": batch_code,
                            "publication_id": confirmation.json()["data"]["id"],
                        }

                prepared = perf_counter()
                run_id, result, artifacts = await export(expected)
                assert (result["state"], result["processed"], result["total"]) == ("succeeded", batch_count, batch_count), {
                    key: result[key] for key in ("state", "processed", "total", "last_error")
                }
                export_seconds = perf_counter() - prepared
                checksums = {item["id"]: item for item in result["artifacts"]}
                assert set(checksums) == set(PACKAGE_FILES)
                files = {}
                for filename in PACKAGE_FILES:
                    response = await client.get(f"{artifacts}/{filename}")
                    assert response.status_code == 200
                    files[filename] = response.content
                    assert len(response.content) == checksums[filename]["byte_size"]
                    assert sha256(response.content).hexdigest() == checksums[filename]["sha256"]

                checked = perf_counter()
                records = verify_package(files, expected)
                independent_seconds = perf_counter() - checked
                samples = [item for item in records if item["sample_status"] == "passed"]
                assert len(samples) == len(brand_codes) * 3
                assert all(item["sample_status"] in {"passed", "not_sampled"} for item in records)
                sampled_brands = Counter(expected[item["batch_id"]]["brand_code"] for item in samples)
                assert sampled_brands == {code: 3 for code in brand_codes}
                for code in brand_codes:
                    sampled_colors = Counter(item["color"] for item in samples if expected[item["batch_id"]]["brand_code"] == code)
                    assert sorted(sampled_colors.values()) == [1, 2]
                for item in samples:
                    target = expected[item["batch_id"]]
                    response = read_public(target["url"])
                    assert response.status_code == item["sample_http_status"] == 200
                    assert response.headers["cache-control"] == "no-store"
                    assert sha256(response.content).hexdigest() == item["page_sha256"]
                    assert datetime.fromisoformat(item["sample_verified_at"]).utcoffset() is not None
                    assert f'data-brand="{target["brand_code"]}"' in response.text
                    for key in ("model", "color", "batch_code"):
                        assert f"<dd>{escape(target[key])}</dd>" in response.text

                victim = samples[0]
                address = urlsplit(victim["url"])
                release = current_release(publication_root, ReleaseRoute(address.netloc, address.path))
                assert release is not None
                index = release / "index.html"
                original = index.read_bytes()
                try:
                    wrong_page = b"<h1>Incorrect batch identity</h1>".ljust(len(original))
                    index.write_bytes(wrong_page)
                    assert read_public(victim["url"]).status_code == 200
                    failed_id, failed, failed_artifacts = await export([victim["batch_id"]])
                    assert (failed["state"], failed["last_error"], failed["artifacts"]) == (
                        "failed", "PUBLICATION_ONLINE_CONTENT_MISMATCH", [],
                    )
                    response = await client.get(f"{RUNS}/{failed_id}/qr-items", params={"sample_status": "failed"})
                    failure, = response.json()["data"]["items"]
                    assert failure["batch_id"] == victim["batch_id"] and failure["sample_http_status"] == 200
                    assert failure["online_error"] == "PUBLICATION_ONLINE_CONTENT_MISMATCH"
                    for filename in PACKAGE_FILES:
                        assert (await client.get(f"{failed_artifacts}/{filename}")).status_code == 404
                finally:
                    index.write_bytes(original)

                if batch_count == 1000:
                    report = {
                        "run_id": run_id, "batches": batch_count, "decoded_png": batch_count, "decoded_svg": batch_count,
                        "sampled_brands": dict(sampled_brands), "wrong_http_200_blocked": True,
                        "preparation_seconds": round(prepared - started, 3), "export_seconds": round(export_seconds, 3),
                        "independent_checks_seconds": round(independent_seconds, 3), "artifacts": checksums,
                    }
                    print(json.dumps(report, ensure_ascii=False))
                    if path := environ.get("PBDMPS_TEST_QR_EVIDENCE"):
                        destination = Path(path)
                        destination.mkdir(parents=True, exist_ok=True)
                        for filename, data in files.items():
                            (destination / filename).write_bytes(data)
                        (destination / "acceptance-report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")

    run(check())
