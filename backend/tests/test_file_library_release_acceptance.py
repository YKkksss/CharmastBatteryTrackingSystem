from contextlib import AsyncExitStack
from functools import partial
from hashlib import sha256
from os import environ, name
from pathlib import Path
from re import findall
from ssl import create_default_context
from urllib.parse import urlsplit

import httpx
import psycopg
import pytest

from app.config import CosSettings
from app.modules.catalog.publication_store import ReleaseRoute
from app.modules.catalog.publication_worker import PUBLICATION_JOB, build_publication
from app.modules.files import storage
from app.worker import run_one
from test_batch_attachments import attachment, put_attachments, upload_file
from test_batch_delete_and_audit import reserve_address
from test_batch_links import brand_row, verify_existing_domain
from test_batch_publication import publication_batch, read_preview
from test_batch_reviews import decide, other_admin, send_review
from test_brand_configuration import BRANDS, brand_client
from test_catalog_entries import sample
from test_cos_file_storage import ObjectStore
from test_file_library import FILES, config, idempotency, pdf_bytes, png_bytes, ready_upload
from test_file_library_management import current_etag
from test_model_qr_release_acceptance import TLS_ENV, private_addresses
from test_staff_authentication import ORIGIN, database_dsn, run


@pytest.mark.skipif(name != "posix" or not all(environ.get(key) for key in TLS_ENV), reason="需本机隔离的 Nginx HTTPS 发布环境")
def test_shared_pdf_and_product_image_remain_available_after_one_batch_changes(database_dsn, tmp_path, monkeypatch):
    root = Path(environ["PBDMPS_TEST_PUBLIC_ROOT"])
    port = int(environ["PBDMPS_TEST_PUBLIC_HTTPS_PORT"])
    ca = Path(environ["PBDMPS_TEST_PUBLIC_CA"])
    origin = urlsplit(environ["PBDMPS_TEST_PUBLIC_ORIGIN"])
    addresses = private_addresses(origin.hostname, origin.port or 8080)
    object_store = ObjectStore()
    monkeypatch.setattr(storage, "cos_client", lambda _: object_store)
    cos = CosSettings("test-000001", "eu-frankfurt", "cos.example.test", "acceptance", None)
    settings = config(
        tmp_path, cos=cos, publication_review_required=True, publication_root=root,
        publication_verify_port=port, publication_verify_ca_file=ca,
        emergency_publication_languages={"charmast": ("en",), "veger": ("en",)},
    )
    handler = partial(build_publication, file_root=tmp_path, publication_root=root,
                      verify_port=port, verify_ca_file=ca, cos=cos)
    original = {"pdf": pdf_bytes(), "png": png_bytes("navy")}
    replacement = {"pdf": original["pdf"].replace(b"0 0 200 200", b"0 0 201 201"), "png": png_bytes("gold")}
    media_types = {"pdf": "application/pdf", "png": "image/png"}
    roles = {"pdf": "report", "png": "product_image"}

    async def check():
        async with brand_client(database_dsn, settings=settings, super_admin=True) as (staff, _), AsyncExitStack() as stack:
            reviewer = await other_admin(staff, staff._transport, stack, "phase24-reviewer")
            anonymous = await stack.enter_async_context(httpx.AsyncClient(transport=staff._transport, base_url=ORIGIN))
            public = await stack.enter_async_context(httpx.AsyncClient(
                verify=create_default_context(cafile=str(ca)), trust_env=False, timeout=5,
            ))

            async def reserve(brand_code):
                brand = await brand_row(staff, brand_code)
                _, _, variant = await sample(staff, f"{BRANDS}/{brand['id']}")
                batch, path = await publication_batch(staff, brand, variant, "SHARED-LIBRARY", basic={
                    "rated_voltage": "3.7 V",
                })
                _, host = verify_existing_domain(database_dsn, brand["id"])
                assert host != origin.hostname and private_addresses(host, port) == addresses
                fixed, _ = await reserve_address(staff, brand, batch)
                url = urlsplit(fixed["canonical_url"])
                assert url.scheme == "https" and url.netloc == host
                return brand["id"], batch["id"], path, ReleaseRoute(host, url.path)

            async def fetch(route, path):
                return await public.get(f"https://{route.host}:{port}{path}")

            async def public_files(route, files):
                page = await fetch(route, route.page_path())
                assert page.status_code == 200
                links = findall(r'<a class="file-view" href="([^"]+)"', page.text)
                assets = {Path(link).suffix.removeprefix("."): link for link in links}
                assert len(links) == len(assets) and assets.keys() == files.keys()
                for kind, asset in assets.items():
                    assert asset == route.file_path(Path(asset).name)
                    response = await fetch(route, asset)
                    assert response.status_code == 200 and response.headers["content-type"] == media_types[kind]
                    assert sha256(response.content).digest() == sha256(files[kind]).digest()
                    assert response.headers["cache-control"] == "no-store"
                return assets

            async def publish(path, current_id=None):
                preview = await read_preview(staff, path)
                assert preview["blockers"] == [], preview["blockers"]
                sent = await send_review(staff, path, preview)
                assert sent.status_code == 201, sent.text
                approved = await decide(reviewer, sent.json()["data"]["id"], decision="approve", current_confirmation_id=current_id)
                assert approved.status_code == 200, approved.text
                with psycopg.connect(database_dsn, autocommit=True) as connection:
                    assert run_one(connection, {PUBLICATION_JOB: handler})
                progress = (await read_preview(staff, path))["publication"]
                assert progress["job"]["state"] == "verified", progress["job"]
                return approved.json()["data"]["confirmation_id"]

            first_brand, first_batch, first_path, first_route = await reserve("charmast")
            second_brand, second_batch, second_path, second_route = await reserve("veger")
            first_refs, second_refs, initial_versions, file_paths = {}, {}, {}, {}
            for kind, contents in original.items():
                record = await upload_file(staff, database_dsn, tmp_path, first_brand,
                                           f"shared.{kind}", media_types[kind], contents)
                initial_versions[kind] = record["version"]["id"]
                file_path = f'{FILES}/{record["file"]["id"]}'
                file_paths[kind] = file_path
                first_refs[kind] = {**attachment(record, f"Shared {kind}"), "role": roles[kind]}
                target_options = await staff.get(f"{file_path}/versions", params={"use_brand_id": second_brand})
                assert target_options.status_code == 200, target_options.text
                (target,) = target_options.json()["data"]["items"]
                assert target["id"] == initial_versions[kind] and target["grant_id"] != record["grant_id"]
                second_refs[kind] = {**attachment(record, f"Shared {kind}"), "role": roles[kind], "grant_id": target["grant_id"]}
                for denied_path in (file_path, f"{file_path}/references", f"{file_path}/versions/{initial_versions[kind]}/content"):
                    assert (await anonymous.get(denied_path)).status_code == 401
            assert (await anonymous.get(FILES)).status_code == 401

            first_attachments, second_attachments = (f"{path}/draft/attachments" for path in (first_path, second_path))
            await put_attachments(staff, first_attachments, 1, list(first_refs.values()))
            await put_attachments(staff, second_attachments, 1, list(second_refs.values()))
            for route in (first_route, second_route):
                assert (await fetch(route, route.page_path())).status_code == 404
            first_confirmation = await publish(first_path)
            await publish(second_path)
            first_assets = await public_files(first_route, original)
            second_assets = await public_files(second_route, original)
            assert set(first_assets.values()).isdisjoint(second_assets.values())
            assert object_store.writes == len(object_store.objects) == 2

            revised = {}
            for kind, contents in replacement.items():
                file_path = file_paths[kind]
                query = {"version_id": initial_versions[kind]}
                refs = (await staff.get(f"{file_path}/references", params=query)).json()["data"]
                current_batches = {item["object_id"] for item in refs["items"] if item["stage"] == "current"}
                assert current_batches == {first_batch, second_batch}
                upload = await ready_upload(staff, database_dsn, tmp_path, f"shared.{kind}", media_types[kind], contents)
                added = await staff.post(f"{file_path}/versions", json={"upload_id": upload["id"]}, headers=idempotency())
                assert added.status_code == 201, added.text
                record = added.json()["data"]
                assert record["version"]["version_no"] == 2
                revised[kind] = {**first_refs[kind], "file_version_id": record["version"]["id"], "grant_id": record["grant_id"]}
            draft = await read_preview(staff, first_path)
            await put_attachments(staff, first_attachments, draft["draft_version"], list(revised.values()))
            assert await public_files(first_route, original) == first_assets
            second_confirmation = await publish(first_path, first_confirmation)
            revised_assets = await public_files(first_route, replacement)
            assert await public_files(second_route, original) == second_assets
            for asset in first_assets.values():
                assert (await fetch(first_route, asset)).status_code == 404

            draft = await read_preview(staff, first_path)
            hidden = [{**item, "visible": False} for item in revised.values()]
            await put_attachments(staff, first_attachments, draft["draft_version"], hidden)
            await publish(first_path, second_confirmation)
            assert await public_files(first_route, {}) == {}
            assert await public_files(second_route, original) == second_assets
            for asset in revised_assets.values():
                assert (await fetch(first_route, asset)).status_code == 404

            draft = await read_preview(staff, first_path)
            await put_attachments(staff, first_attachments, draft["draft_version"], [])
            for kind, file_path in file_paths.items():
                rejected = await staff.delete(f"{file_path}/versions/{initial_versions[kind]}", headers=await current_etag(staff, file_path))
                assert rejected.status_code == 409 and rejected.json()["code"] == "FILE_IN_USE", rejected.text
                refs = rejected.json()["details"]["items"]
                assert {(item["object_id"], item["stage"]) for item in refs if item["stage"] != "draft"} == {
                    (first_batch, "history"), (second_batch, "current"),
                }
                new_version = revised[kind]["file_version_id"]
                rejected_history = await staff.delete(f"{file_path}/versions/{new_version}", headers=await current_etag(staff, file_path))
                assert rejected_history.status_code == 409 and rejected_history.json()["code"] == "FILE_IN_USE", rejected_history.text
                history = rejected_history.json()["details"]
                assert history["counts"] == {"draft": 0, "current": 0, "history": 1}
                assert history["items"][0]["object_id"] == first_batch
            assert object_store.writes == len(object_store.objects) == 4

    run(check())
