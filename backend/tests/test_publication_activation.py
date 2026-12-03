from dataclasses import replace
from functools import partial
from hashlib import sha256
from os import environ, name
from pathlib import Path
from re import search
from urllib.parse import urlsplit

import httpx
import psycopg
import pytest

from app.modules.catalog import publication_worker
from app.modules.catalog.publication_store import ReleaseRoute, current_release
from app.modules.files.storage import storage_key
from app.worker import run_one
from test_batch_attachments import attachment, put_attachments, upload_file
from test_batch_delete_and_audit import reserve_address
from test_batch_links import audit_count, brand_row, verify_existing_domain
from test_batch_publication import publication_batch, read_preview, submit
from test_brand_configuration import BRANDS, brand_client
from test_catalog_entries import sample
from test_file_library import config, pdf_bytes
from test_staff_authentication import database_dsn, run


@pytest.mark.skipif(name != "posix", reason="发布进程使用 Linux Compose 发布卷")
def test_publication_switch_is_atomic_and_recovers_without_repeating(database_dsn, tmp_path, monkeypatch):
    root = Path(environ.get("PBDMPS_TEST_PUBLIC_ROOT", tmp_path / "published"))
    root.mkdir(exist_ok=True)
    assert not any(root.iterdir())
    source = tmp_path / "files"
    settings = replace(config(source), emergency_publication_languages={"charmast": ("en",), "veger": ("en",)})
    handler = partial(publication_worker.build_publication, file_root=source, publication_root=root)

    def work():
        with psycopg.connect(database_dsn, autocommit=True) as connection:
            assert run_one(connection, {publication_worker.PUBLICATION_JOB: handler})

    def single_attempt(job_id):
        with psycopg.connect(database_dsn, autocommit=True) as connection:
            connection.execute("UPDATE public.background_jobs SET max_attempts = 1 WHERE id = %s", (job_id,))

    async def confirm(client, path):
        preview = await read_preview(client, path)
        assert preview["blockers"] == []
        response = await submit(client, path, preview)
        assert response.status_code == 201, response.text
        progress = (await read_preview(client, path))["publication"]
        assert progress["job"]["confirmation_id"] == response.json()["data"]["id"]
        return progress["job"]

    async def retry(client, path, job):
        response = await client.post(f"{path}/publication-confirmations/{job['confirmation_id']}/retry")
        assert response.status_code == 202, response.text
        assert response.json()["data"]["job"]["job_id"] == job["job_id"]

    def read_page(route, expected):
        path = current_release(root, route)
        html = (path / "index.html").read_text(encoding="utf-8")
        assert expected in html
        link = search(r'<a href="([^"]+)">', html)
        asset = link[1] if link else None
        if origin := environ.get("PBDMPS_TEST_PUBLIC_ORIGIN"):
            with httpx.Client(base_url=origin, trust_env=False) as public:
                page = public.get(route.path, headers={"Host": route.host})
                assert (page.status_code, page.text) == (200, html)
                assert public.get(route.path + "?lang=de&source=qr", headers={"Host": route.host}).headers[
                    "location"
                ] == f"{route.path}?lang=en&fallback=de&source=qr"
                assert public.get(route.path, headers={"Host": "wrong.example.test"}).status_code == 404
                assert public.get(route.path + "/manifest.json", headers={"Host": route.host}).status_code == 404
        return asset

    def assert_asset(route, asset, expected):
        if origin := environ.get("PBDMPS_TEST_PUBLIC_ORIGIN"):
            with httpx.Client(base_url=origin, trust_env=False) as public:
                response = public.get(asset, headers={"Host": route.host})
                assert response.status_code == (200 if expected else 404)
                if expected:
                    assert response.headers["content-type"] == "application/pdf"
                    assert response.content == expected
                assert public.get(asset, headers={"Host": "service.vegerpower.com"}).status_code == 404

    async def check():
        async with brand_client(database_dsn, settings=settings) as (client, _):
            routes = []
            for code, voltage in (("charmast", "111 V"), ("veger", "222 V")):
                brand = await brand_row(client, code)
                _, _, variant = await sample(client, f"{BRANDS}/{brand['id']}")
                batch, path = await publication_batch(client, brand, variant, "PUB-QA", basic={"rated_voltage": voltage})
                verify_existing_domain(database_dsn, brand["id"])
                fixed, _ = await reserve_address(client, brand, batch)
                url = urlsplit(fixed["canonical_url"])
                routes.append((brand, path, ReleaseRoute(url.netloc, url.path)))
            (brand, path, route), (_, other_path, other_route) = routes
            first_pdf = pdf_bytes()
            next_pdf = first_pdf.replace(b"0 0 200 200", b"0 0 201 201")
            uploaded = await upload_file(client, database_dsn, source, brand["id"], "first.pdf", "application/pdf", first_pdf)
            first_ref = attachment(uploaded, "Approved first report")
            await put_attachments(client, f"{path}/draft/attachments", 1, [first_ref])
            await confirm(client, path)
            work()
            await confirm(client, other_path)
            work()
            old_asset = read_page(route, "111 V")
            assert_asset(route, old_asset, first_pdf)
            assert read_page(other_route, "222 V") is None

            uploaded = await upload_file(client, database_dsn, source, brand["id"], "second.pdf", "application/pdf", next_pdf)
            replacement = {**attachment(uploaded, "Approved second report"), "slot_key": first_ref["slot_key"]}
            await put_attachments(client, f"{path}/draft/attachments", 2, [replacement])
            second = await confirm(client, path)
            single_attempt(second["job_id"])
            private_file = source / storage_key(sha256(next_pdf).digest())
            private_file.write_bytes(next_pdf[:-1] + b"Q")
            work()
            progress = (await read_preview(client, path))["publication"]
            assert progress["job"]["state"] == "failed"
            assert progress["job"]["last_error"] == "PUBLICATION_FILE_MISMATCH"
            assert progress["active"]["generation"] == 1
            assert read_page(route, "Approved first report") == old_asset
            assert_asset(route, old_asset, first_pdf)
            assert read_page(other_route, "222 V") is None

            private_file.write_bytes(next_pdf)
            await retry(client, path, second)
            def interrupted(*_args):
                raise OSError("模拟公开指针切换后，数据库记录前中断")

            with monkeypatch.context() as scoped:
                scoped.setattr(publication_worker, "record_activation", interrupted)
                work()
            progress = (await read_preview(client, path))["publication"]
            assert progress["active"]["generation"] == 1
            new_asset = read_page(route, "Approved second report")
            assert new_asset != old_asset
            assert_asset(route, new_asset, next_pdf)
            assert_asset(route, old_asset, None)

            await retry(client, path, second)
            work()
            progress = (await read_preview(client, path))["publication"]
            assert progress["active"]["generation"] == 2
            assert progress["job"]["state"] == "activated"
            await retry(client, path, second)
            assert audit_count(database_dsn, brand["id"], "batch_publication_activate") == 2
            assert audit_count(database_dsn, brand["id"], "batch_publication_retry") == 2
            assert read_page(other_route, "222 V") is None
            assert (await client.get(path)).json()["data"]["published_state"] == "unpublished"

    run(check())
