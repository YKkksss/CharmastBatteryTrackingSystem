from functools import partial
from hashlib import sha256
from io import BytesIO
from os import environ, name
from pathlib import Path
from re import fullmatch
from ssl import create_default_context
from urllib.parse import urlsplit
from uuid import UUID, uuid4
from zipfile import ZipFile

import httpx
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
from test_model_qr_release_acceptance import TLS_ENV, private_addresses
from test_qr_exports import EXPORTS, RUNS, assert_qr_artwork
from test_staff_authentication import database_dsn, run


@pytest.mark.skipif(name != "posix" or not all(environ.get(key) for key in TLS_ENV), reason="需隔离的本机 HTTPS 发布环境")
def test_export_checks_real_https_and_rejects_a_different_page_with_status_200(database_dsn, tmp_path):
    publication_root = Path(environ["PBDMPS_TEST_PUBLIC_ROOT"])
    port = int(environ["PBDMPS_TEST_PUBLIC_HTTPS_PORT"])
    ca = Path(environ["PBDMPS_TEST_PUBLIC_CA"])
    origin = urlsplit(environ["PBDMPS_TEST_PUBLIC_ORIGIN"])
    addresses = private_addresses(origin.hostname, origin.port or 8080)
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
        async with brand_client(database_dsn, settings=settings) as (client, _), httpx.AsyncClient(
            verify=create_default_context(cafile=str(ca)), trust_env=False,
        ) as public:
            brand = (await brand_row(client, "charmast"))["id"]
            _, host = verify_existing_domain(database_dsn, brand)
            models = f"{BRANDS}/{brand}/models"
            model = await create(client, models, brand_model="本机 HTTPS 核验型号")
            base = f"{models}/{model['id']}/qr-codes"
            other_brand = (await brand_row(client, "veger"))["id"]
            _, other_host = verify_existing_domain(database_dsn, other_brand)
            assert all(private_addresses(domain, port) == addresses for domain in (host, other_host))
            other_models = f"{BRANDS}/{other_brand}/models"
            other_model = await create(client, other_models, brand_model="另一品牌的 HTTPS 核验型号")
            other_base = f"{other_models}/{other_model['id']}/qr-codes"

            async def new_qr(collection, model_id, qr_host):
                response = await client.post(collection, headers={"Idempotency-Key": uuid4().hex}, json={})
                assert response.status_code == 201, response.text
                code = response.json()["data"]
                assert fullmatch(r"[a-f0-9]{32}", code["token"])
                assert code["url"] == f'https://{qr_host}/battery-info/utopia/m-{UUID(model_id).hex}?qr={code["token"]}'
                return code

            async def publish(collection, code, title):
                path = f"{collection}/{code['id']}"
                draft_page = await client.get(f"{path}/content")
                draft_data = draft_page.json()["data"]
                saved = await client.put(f"{path}/content", headers={"If-Match": draft_page.headers["etag"]}, json={
                    "basic_info": draft_data["basic_info"], "content": draft_data["content"],
                    "locale": "en", "title_overrides": {"h1": title}, "attachments": [],
                })
                assert saved.status_code == 200, saved.text
                approved = await client.post(f"{path}/publish", headers={"If-Match": saved.headers["etag"]})
                assert approved.status_code == 202, approved.text
                work()

            async def open_page(url, host_override=None):
                address = httpx.URL(url)
                current_host = host_override or address.host
                return await public.get(address.copy_with(host=current_host, port=port), headers={"Host": current_host})

            published = await new_qr(base, model["id"], host)
            sibling = await new_qr(base, model["id"], host)
            draft = await new_qr(base, model["id"], host)
            other = await new_qr(other_base, other_model["id"], other_host)
            assert len({code["token"] for code in (published, sibling, draft, other)}) == 4
            published_pages = (
                (base, published, "Different contents A", model["brand_model"], "charmast"),
                (base, sibling, "Different contents B", model["brand_model"], "charmast"),
                (other_base, other, "Different contents C", other_model["brand_model"], "veger"),
            )
            for collection, code, title, _, _ in published_pages:
                await publish(collection, code, title)
            assert (await open_page(draft["url"])).status_code == 404
            assert (await open_page(published["url"], host_override=other_host)).status_code == 404

            async def export():
                response = await client.post(
                    EXPORTS, headers={"Idempotency-Key": uuid4().hex},
                    json={"selection": {"qr_ids": [code["id"] for code in (published, sibling, other, draft)]}},
                )
                assert response.status_code == 202, response.text
                run_id = response.json()["data"]["resource_id"]
                work()
                return run_id, (await client.get(f"{EXPORTS}/{run_id}")).json()["data"]

            run_id, result = await export()
            assert result["state"] == "succeeded", result
            assert result["sample_summary"] == {"passed": 3, "pending_publication": 1}
            artifacts = f"{RUNS}/{run_id}/qr-artifacts"
            evidence = await client.get(f"{artifacts}/verification.json")
            assert evidence.status_code == 200, evidence.text
            records = {item["qr_id"]: item for item in evidence.json()}
            for _, code, title, model_name, brand_code in published_pages:
                item = records[code["id"]]
                page = await open_page(code["url"])
                assert page.status_code == item["sample_http_status"] == 200
                assert f"<h1>{title}</h1>" in page.text and f'data-brand="{brand_code}"' in page.text
                assert item["published_identity"]["model"] == model_name
                assert item["url"] == code["url"] and item["token"] == code["token"]
                assert item["page_sha256"] == sha256(page.content).hexdigest()
            assert records[draft["id"]]["sample_status"] == "pending_publication"
            archive = await client.get(f"{artifacts}/qr-export.zip")
            assert archive.status_code == 200, archive.text
            with ZipFile(BytesIO(archive.content)) as package:
                assert set(package.namelist()) == {
                    "manifest.xlsx", *(item[f"{kind}_file"] for item in records.values() for kind in ("png", "svg")),
                }
                for code in (published, sibling, other, draft):
                    item = records[code["id"]]
                    images = {kind: package.read(item[f"{kind}_file"]) for kind in ("png", "svg")}
                    for kind, data in images.items():
                        assert item[f"{kind}_sha256"] == sha256(data).hexdigest()
                    assert_qr_artwork(images, code["url"], item["qr_version"])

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
                assert failed["sample_summary"] == {"failed": 1, "passed": 2, "pending_publication": 1}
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

            await publish(base, draft, "Different contents D")
            old_run = (await client.get(f"{EXPORTS}/{run_id}")).json()["data"]
            assert old_run["requires_regeneration"] is True
            assert old_run["regeneration_reason"] == "QR_SELECTION_CHANGED"
            assert old_run["artifacts"] == []
            assert (await client.get(f"{artifacts}/verification.json")).status_code == 409
    run(check())
