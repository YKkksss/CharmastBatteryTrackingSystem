from contextlib import AsyncExitStack
from dataclasses import replace
from functools import partial
from os import environ, name
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import httpx
import psycopg
import pytest

from app.modules.catalog import model_qr_publication, publication_verification
from app.modules.catalog.publication_store import ModelQrReleaseRoute, current_release
from app.modules.catalog.publication_verification import OnlineVerificationError
from app.worker import run_one
from test_batch_attachments import attachment, upload_file
from test_batch_links import brand_row, verify_existing_domain
from test_batch_reviews import other_admin
from test_brand_configuration import BRANDS, brand_client
from test_catalog_entries import create
from test_file_library import FILES, config, png_bytes, ready_upload
from scan_translation_fixtures import fill_qr_test_translations
from test_scan_translations import latest_audit
from test_staff_authentication import database_dsn, run


def test_brand_library_assets_are_visible_in_qr_preview(database_dsn, tmp_path):
    async def check():
        async with brand_client(database_dsn, settings=config(tmp_path)) as (client, _):
            brand = (await brand_row(client, "charmast"))["id"]
            verify_existing_domain(database_dsn, brand)
            base = f"{BRANDS}/{brand}"
            logo = await upload_file(client, database_dsn, tmp_path, brand, "logo.png", "image/png", png_bytes("navy"))
            favicon = await upload_file(client, database_dsn, tmp_path, brand, "icon.png", "image/png", png_bytes("red"))
            profile = f"{base}/profile-draft"
            original = await client.get(profile)
            updated = await client.patch(profile, headers={"If-Match": original.headers["ETag"]}, json={
                "library_logo": {"file_version_id": logo["version"]["id"], "grant_id": logo["grant_id"]},
                "library_favicon": {"file_version_id": favicon["version"]["id"], "grant_id": favicon["grant_id"]},
                "logo_width": 160, "logo_href": "https://example.com/logo",
            })
            assert updated.status_code == 200, updated.text
            updated = updated.json()["data"]
            model = await create(client, f"{base}/models", brand_model="素材测试")
            codes = f"{base}/models/{model['id']}/qr-codes"
            created = await client.post(codes, headers={"Idempotency-Key": uuid4().hex}, json={})
            assert created.status_code == 201, created.text
            preview = await client.get(f"{codes}/{created.json()['data']['id']}/preview")
            assert preview.status_code == 200, preview.text
            html = preview.json()["data"]["html"]
            assert f'<link rel="icon" href="{updated["library_favicon_preview_url"]}">' in html
            assert f'src="{updated["library_logo_preview_url"]}"' in html
            assert 'width="160"' in html and 'href="https://example.com/logo"' in html

    run(check())


@pytest.mark.skipif(name != "posix", reason="发布进程使用 Linux Compose 发布卷")
def test_shared_file_replacement_preserves_other_qr_and_history(database_dsn, tmp_path, monkeypatch):
    root = Path(environ.get("PBDMPS_TEST_PUBLIC_ROOT", tmp_path / "published"))
    root.mkdir(exist_ok=True)
    tls_port = environ.get("PBDMPS_TEST_PUBLIC_HTTPS_PORT")
    tls_ca = Path(environ["PBDMPS_TEST_PUBLIC_CA"]) if tls_port else None
    original_verify = publication_verification.verify_response

    def verify(*args, **kwargs):
        if tls_port:
            return original_verify(*args, **kwargs)

    monkeypatch.setattr(publication_verification, "verify_response", verify)

    async def check():
        settings = replace(config(tmp_path), publication_review_required=False)
        async with brand_client(database_dsn, settings=settings) as (client, _):
            brand_id = (await brand_row(client, "charmast"))["id"]
            verify_existing_domain(database_dsn, brand_id)
            models = f"{BRANDS}/{brand_id}/models"
            model = await create(client, models, brand_model="共享附件二维码")
            codes = f"{models}/{model['id']}/qr-codes"
            original_image, new_image = png_bytes("navy"), png_bytes("red")
            original = await upload_file(client, database_dsn, tmp_path, brand_id, "产品.png", "image/png", original_image)
            template = {**attachment(original, "产品图"), "role": "product_image"}
            file_path = f'{FILES}/{original["file"]["id"]}'
            pages = []
            for _ in range(2):
                response = await client.post(codes, headers={"Idempotency-Key": uuid4().hex}, json={})
                assert response.status_code == 201, response.text
                code = response.json()["data"]
                url = urlsplit(code["url"])
                pages.append((f"{codes}/{code['id']}", ModelQrReleaseRoute(url.netloc, url.path, code["token"])))

            async def replace_and_publish(qr_path, item):
                response = await client.get(f"{qr_path}/content")
                draft = response.json()["data"]
                saved = await client.put(f"{qr_path}/content", headers={"If-Match": response.headers["etag"]}, json={
                    "locale": draft["locale"], "basic_info": draft["basic_info"],
                    "content": draft["content"], "attachments": [item],
                })
                assert saved.status_code == 200, saved.text
                published = await client.post(f"{qr_path}/publish", headers={"If-Match": saved.headers["etag"]})
                assert published.status_code == 202, published.text
                with psycopg.connect(database_dsn, autocommit=True) as connection:
                    assert run_one(connection, {model_qr_publication.MODEL_QR_PUBLISH: partial(
                        model_qr_publication.publish_model_qr, file_root=tmp_path, publication_root=root,
                        verify_port=int(tls_port or 443), verify_ca_file=tls_ca,
                    )})

            for qr_path, _ in pages:
                await replace_and_publish(qr_path, template)
            first_release = current_release(root, pages[0][1])
            second_release = current_release(root, pages[1][1])
            assert first_release and second_release
            first_object = next((first_release / "files").glob("*.png"))
            second_object = next((second_release / "files").glob("*.png"))
            assert first_object.resolve() == second_object.resolve()
            assert first_object.read_bytes() == original_image

            upload = await ready_upload(client, database_dsn, tmp_path, "产品新版.png", "image/png", new_image)
            version = await client.post(f"{file_path}/versions", json={"upload_id": upload["id"]},
                                        headers={"Idempotency-Key": uuid4().hex})
            assert version.status_code == 201, version.text
            new_record = version.json()["data"]
            updated = {**template, "file_version_id": new_record["version"]["id"], "grant_id": new_record["grant_id"]}
            await replace_and_publish(pages[0][0], updated)
            replacement = current_release(root, pages[0][1])
            assert replacement and replacement != first_release
            assert current_release(root, pages[1][1]) == second_release
            assert next((replacement / "files").glob("*.png")).read_bytes() == new_image
            assert second_object.read_bytes() == original_image
            assert not (replacement / "files" / first_object.name).exists()
            refs = await client.get(f"{file_path}/references", params={"version_id": original["version"]["id"]})
            assert refs.status_code == 200, refs.text
            assert refs.json()["data"]["counts"] == {"draft": 1, "current": 1, "history": 1}

    run(check())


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
            for invalid in ("invalid", "0" * 64):
                rejected = httpx.get(origin + path, headers={**headers, "X-Pbdmps-Release-Verify": invalid}, trust_env=False)
                assert rejected.status_code == 404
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
        async with brand_client(database_dsn, settings=settings, super_admin=True) as (client, operator_id), AsyncExitStack() as stack:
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
                await fill_qr_test_translations(client, database_dsn, path)
                submitted = await client.post(f"{path}/reviews", headers=expected)
                assert submitted.status_code == 201, submitted.text
                comparison = await reviewer.get(f"{path}/reviews/comparison")
                assert comparison.status_code == 200, comparison.text
                decision = await reviewer.post(f"{path}/reviews/decision", headers=expected, json={"decision": "approve"})
                assert decision.status_code == 200, decision.text
                work()
                return comparison.json()["data"]

            comparison = await confirm(await change_voltage("7.31 V"))
            assert comparison["current_html"] is None and "7.31 V" in comparison["proposed_html"]
            assert any(change["before"] is None and change["after"] == "7.31 V" for change in comparison["changes"])
            first_release = current_release(root, route)
            assert first_release is not None
            assert (route.page_path(), True) in touched
            assert (route.page_path(), False) in touched
            page = (first_release / "index.html").read_text(encoding="utf-8")
            assert "7.31 V" in page and f"?qr={route.token}&amp;lang=" in page
            approval = await latest_audit(client, qr["id"], "model_qr_approved")
            publication = await latest_audit(client, qr["id"], "model_qr_publish")
            assert publication["metadata"]["review_id"] == approval["metadata"]["review_id"]
            assert publication["metadata"]["job_id"] == approval["metadata"]["job_id"]
            assert publication["metadata"]["submitted_by"] == str(operator_id)
            assert publication["metadata"]["requested_by"] == approval["actor"]["id"]

            replacement_version = await change_voltage("9.42 V")
            choices = (await client.get(f"{base}/copy-options")).json()["data"]
            option = choices[0]
            assert option["qr_name"] == "二维码 1" and option["release_id"]
            for live, voltage in [(True, "7.31 V"), (False, "9.42 V")]:
                source = {"qr_id": qr["id"], "version": option["published_version" if live else "draft_version"]}
                if live:
                    source["release_id"] = option["release_id"]
                request = {"qr_name": voltage, "source": source}
                copied = await client.post(base, headers={"Idempotency-Key": uuid4().hex}, json=request)
                assert copied.status_code == 201, copied.text
                item = copied.json()["data"]
                assert item["status"] == "draft" and item["url"] != qr["url"] and not item["review_id"]
                content = (await client.get(f"{base}/{item['id']}/content")).json()["data"]
                assert content["basic_info"]["rated_voltage"] == voltage
                if live:
                    languages = (await client.get(f"{base}/{item['id']}/translations")).json()["data"]["languages"]
                    assert any(x["status"] == "ready" for x in languages)
            assert (await client.get(f"{path}/content")).json()["data"]["basic_info"]["rated_voltage"] == "9.42 V"
            failures.add(True)
            touched.clear()
            comparison = await confirm(replacement_version)
            assert "7.31 V" in comparison["current_html"] and "9.42 V" in comparison["proposed_html"]
            assert any(change["before"] == "7.31 V" and change["after"] == "9.42 V"
                       for change in comparison["changes"])
            assert touched == [(route.page_path(), True)]
            assert current_release(root, route) == first_release
            failed = await latest_audit(client, qr["id"], "model_qr_publish")
            assert failed["outcome"] == "failure" and failed["metadata"]["review_id"]

            failures.clear()
            failures.add(False)
            await confirm(replacement_version)
            assert current_release(root, route) == first_release
            failures.clear()
            await confirm(replacement_version)
            updated_release = current_release(root, route)
            assert updated_release is not None and updated_release != first_release
            assert "9.42 V" in (updated_release / "index.html").read_text(encoding="utf-8")

            history = f"{path}/publication-history"
            versions = await client.get(history)
            assert versions.status_code == 200, versions.text
            history_data = versions.json()["data"]
            current_id, old_id = (str(UUID(release.name)) for release in (updated_release, first_release))
            assert history_data["active_release_id"] == current_id
            assert [item["id"] for item in history_data["items"]] == [current_id, old_id]
            old_version = await client.get(f"{history}/{old_id}")
            assert old_version.status_code == 200, old_version.text
            assert "7.31 V" in old_version.json()["data"]["html"]
            body = {"reason": "验证保留的发布版本", "expected_release_id": current_id}
            rollback_headers = {"Idempotency-Key": uuid4().hex}
            rolled_back = await reviewer.post(f"{history}/{old_id}/rollback", headers=rollback_headers, json=body)
            assert rolled_back.status_code == 202, rolled_back.text
            assert (await reviewer.post(f"{history}/{old_id}/rollback", headers=rollback_headers, json=body)).json()["data"] == rolled_back.json()["data"]
            work()
            restored = current_release(root, route)
            assert restored not in {None, updated_release, first_release}
            assert (restored / "index.html").read_bytes() == (first_release / "index.html").read_bytes()
            latest = (await client.get(history)).json()["data"]["items"][0]
            assert latest["active"] is True and latest["rollback_source_id"] == old_id
            rollback = await latest_audit(client, qr["id"], "model_qr_rollback")
            assert rollback["metadata"]["source_release_id"] == old_id
            assert rollback["metadata"]["job_id"] == rolled_back.json()["data"]["job_id"]
            assert {"path": ["published_release_id"], "before": {"present": True, "value": current_id},
                    "after": {"present": True, "value": latest["id"]}} in rollback["field_changes"]
            assert (await client.get(f"{path}/content")).json()["data"]["basic_info"]["rated_voltage"] == "9.42 V"

            expected = {"If-Match": replacement_version}
            blocked = await client.delete(path, headers=expected)
            assert blocked.status_code == 409, blocked.text
            removal = await client.post(f"{path}/withdrawal-reviews", headers=expected,
                                        json={"reason": "验证受控撤下"})
            assert removal.status_code == 201, removal.text
            assert current_release(root, route) == restored
            review_id = removal.json()["data"]["withdrawal_review_id"]
            deleted = await reviewer.post(f"{path}/withdrawal-reviews/decision", headers=expected,
                                          json={"decision": "approve", "expected_review_id": review_id})
            assert deleted.status_code == 200, deleted.text
            work()
            assert current_release(root, route) is None
            if origin:
                response = httpx.get(origin + route.page_path(), headers={"Host": route.host}, trust_env=False)
                assert response.status_code == 404

    run(check())
