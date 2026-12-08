from functools import partial
from os import name
from urllib.parse import urlsplit
from uuid import uuid4

import psycopg
import pytest

from app.modules.catalog import model_qr_publication
from app.modules.catalog.publication_store import ModelQrReleaseRoute, current_release
from app.modules.catalog.publication_verification import OnlineVerificationError
from app.worker import run_one
from test_batch_links import brand_row, verify_existing_domain
from test_brand_configuration import BRANDS, brand_client
from test_catalog_entries import create
from test_staff_authentication import database_dsn, run


@pytest.mark.skipif(name != "posix", reason="发布进程使用 Linux Compose 发布卷")
def test_model_qr_worker_switches_rolls_back_and_withdraws_its_snapshot(database_dsn, tmp_path, monkeypatch):
    root = tmp_path / "published"
    root.mkdir()
    fail_verification = False

    def verify_release(route, release, approved, manifest_hash, **options):
        assert current_release(root, route) == release
        assert approved["qr_token"] == route.token
        if fail_verification:
            raise OnlineVerificationError("PUBLICATION_ONLINE_HTTP_STATUS", {"kind": "page"}, 404)
        return {"languages": ["en"], "file_count": 0}

    monkeypatch.setattr(model_qr_publication, "verify_release", verify_release)

    def work():
        with psycopg.connect(database_dsn, autocommit=True) as connection:
            assert run_one(connection, {
                model_qr_publication.MODEL_QR_PUBLISH: partial(
                    model_qr_publication.publish_model_qr, file_root=tmp_path, publication_root=root,
                ),
                model_qr_publication.MODEL_QR_WITHDRAW: partial(
                    model_qr_publication.withdraw_model_qr, publication_root=root,
                ),
            })

    async def check():
        nonlocal fail_verification
        async with brand_client(database_dsn) as (client, _):
            brand = await brand_row(client, "charmast")
            verify_existing_domain(database_dsn, brand["id"])
            model = await create(client, f"{BRANDS}/{brand['id']}/models", brand_model="出版测试型号")
            base = f"{BRANDS}/{brand['id']}/models/{model['id']}/qr-codes"
            generated = await client.post(base, headers={"Idempotency-Key": uuid4().hex}, json={})
            assert generated.status_code == 201, generated.text
            qr = generated.json()["data"]
            address = urlsplit(qr["url"])
            route = ModelQrReleaseRoute(address.netloc, address.path, qr["token"])
            path = f"{base}/{qr['id']}"
            assert current_release(root, route) is None

            async def change_voltage(voltage):
                response = await client.get(f"{path}/content")
                page = response.json()["data"]
                changed = await client.put(f"{path}/content", headers={"If-Match": response.headers["etag"]}, json={
                    "basic_info": {**page["basic_info"], "rated_voltage": voltage},
                    "content": page["content"], "locale": page["locale"], "attachments": [],
                })
                assert changed.status_code == 200, changed.text
                return changed.headers["etag"]

            async def confirm(etag):
                response = await client.post(f"{path}/publish", headers={"If-Match": etag}, json={})
                assert response.status_code == 202, response.text
                work()

            first_version = await change_voltage("7.31 V")
            await confirm(first_version)
            first_release = current_release(root, route)
            assert first_release is not None
            first_page = (first_release / "index.html").read_text(encoding="utf-8")
            assert "7.31 V" in first_page and f"?qr={route.token}&amp;lang=" in first_page

            replacement_version = await change_voltage("9.42 V")
            fail_verification = True
            await confirm(replacement_version)
            assert current_release(root, route) == first_release
            fail_verification = False
            await confirm(replacement_version)
            replacement_release = current_release(root, route)
            assert replacement_release is not None and replacement_release != first_release
            assert "9.42 V" in (replacement_release / "index.html").read_text(encoding="utf-8")

            deleted = await client.delete(path, headers={"If-Match": replacement_version})
            assert deleted.status_code == 200, deleted.text
            work()
            assert current_release(root, route) is None

    run(check())
