from contextlib import AsyncExitStack
from dataclasses import replace
from functools import partial
from os import environ, name
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
import psycopg
import pytest

from app.modules.catalog import model_qr_publication, publication_verification
from app.modules.catalog.publication_store import ModelQrReleaseRoute, current_release
from app.modules.catalog.publication_verification import OnlineVerificationError
from app.worker import run_one
from test_batch_links import brand_row, verify_existing_domain
from test_batch_reviews import other_admin
from test_brand_configuration import BRANDS, brand_client
from test_catalog_entries import create
from test_file_library import config
from test_staff_authentication import database_dsn, run


@pytest.mark.skipif(name != "posix", reason="发布进程使用 Linux Compose 发布卷")
def test_model_qr_review_verifies_candidate_before_publication_and_withdraws(database_dsn, tmp_path, monkeypatch):
    root = Path(environ.get("PBDMPS_TEST_PUBLIC_ROOT", tmp_path / "published"))
    root.mkdir(exist_ok=True)
    tls_port = environ.get("PBDMPS_TEST_PUBLIC_HTTPS_PORT")
    tls_ca = Path(environ["PBDMPS_TEST_PUBLIC_CA"]) if tls_port else None
    origin = environ.get("PBDMPS_TEST_PUBLIC_ORIGIN")
    original_response = publication_verification.verify_response
    failures = set()
    touched = []

    def verify_response(route, path, resource, media_type, size, expected_hash, *, probe_token=None, **options):
        touched.append((path, bool(probe_token)))
        if probe_token and origin and resource["kind"] == "page":
            headers = {"Host": route.host}
            public = httpx.get(origin + path, headers=headers, trust_env=False)
            staged = httpx.get(origin + path, headers={**headers, "X-Pbdmps-Release-Verify": probe_token}, trust_env=False)
            assert staged.status_code == 200
            if current_release(root, route) is None:
                assert public.status_code == 404
            else:
                assert public.status_code == 200 and public.content != staged.content
        if tls_port:
            original_response(route, path, resource, media_type, size, expected_hash, probe_token=probe_token, **options)
        if bool(probe_token) in failures and resource["kind"] == "page":
            raise OnlineVerificationError("PUBLICATION_ONLINE_HTTP_STATUS", resource, 404)

    monkeypatch.setattr(publication_verification, "verify_response", verify_response)

    def work():
        with psycopg.connect(database_dsn, autocommit=True) as connection:
            assert run_one(connection, {
                model_qr_publication.MODEL_QR_PUBLISH: partial(
                    model_qr_publication.publish_model_qr, file_root=tmp_path, publication_root=root,
                    verify_port=int(tls_port or 443), verify_ca_file=tls_ca,
                ),
                model_qr_publication.MODEL_QR_WITHDRAW: partial(
                    model_qr_publication.withdraw_model_qr, publication_root=root,
                ),
            })

    async def check():
        settings = replace(config(tmp_path), publication_review_required=True)
        async with brand_client(database_dsn, settings=settings) as (client, _), AsyncExitStack() as stack:
            reviewer = await other_admin(client, client._transport, stack, "model-qr-verifier")
            brand = await brand_row(client, "charmast")
            verify_existing_domain(database_dsn, brand["id"])
            models = f"{BRANDS}/{brand['id']}/models"
            model = await create(client, models, brand_model="正式发布型号")
            base = f"{models}/{model['id']}/qr-codes"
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
                expected = {"If-Match": etag}
                submitted = await client.post(f"{path}/reviews", headers=expected)
                assert submitted.status_code == 201, submitted.text
                decision = await reviewer.post(f"{path}/reviews/decision", headers=expected, json={"decision": "approve"})
                assert decision.status_code == 200, decision.text
                work()

            await confirm(await change_voltage("7.31 V"))
            first_release = current_release(root, route)
            assert first_release is not None
            assert (route.page_path(), True) in touched
            assert (route.page_path(), False) in touched
            page = (first_release / "index.html").read_text(encoding="utf-8")
            assert "7.31 V" in page and f"?qr={route.token}&amp;lang=" in page

            replacement_version = await change_voltage("9.42 V")
            failures.add(True)
            touched.clear()
            await confirm(replacement_version)
            assert touched == [(route.page_path(), True)]
            assert current_release(root, route) == first_release

            failures.clear()
            failures.add(False)
            await confirm(replacement_version)
            assert current_release(root, route) == first_release
            failures.clear()
            await confirm(replacement_version)
            updated_release = current_release(root, route)
            assert updated_release is not None and updated_release != first_release
            assert "9.42 V" in (updated_release / "index.html").read_text(encoding="utf-8")

            deleted = await client.delete(path, headers={"If-Match": replacement_version})
            assert deleted.status_code == 200, deleted.text
            work()
            assert current_release(root, route) is None
            if origin:
                response = httpx.get(origin + route.page_path(), headers={"Host": route.host}, trust_env=False)
                assert response.status_code == 404

    run(check())
