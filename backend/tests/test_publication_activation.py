from dataclasses import replace
from functools import partial
from hashlib import sha256
from os import environ, name
from pathlib import Path
from re import search
from ssl import create_default_context
from time import monotonic
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
import psycopg
import pytest

from app.modules.catalog import publication_verification, publication_worker
from app.modules.catalog.publication_store import ReleaseRoute, current_release
from app.modules.files.storage import storage_key
from app.worker import acquire_worker, run_one
from test_batch_attachments import attachment, put_attachments, upload_file
from test_batch_delete_and_audit import reserve_address
from test_batch_links import audit_count, brand_row, verify_existing_domain
from test_batch_publication import publication_batch, read_preview, submit
from test_brand_configuration import BRANDS, brand_client
from test_catalog_entries import create, sample
from test_file_library import config, pdf_bytes, png_bytes
from test_staff_authentication import database_dsn, run


@pytest.mark.skipif(name != "posix", reason="发布进程使用 Linux Compose 发布卷")
def test_publication_switch_is_atomic_and_recovers_without_repeating(database_dsn, tmp_path, monkeypatch):
    root = Path(environ.get("PBDMPS_TEST_PUBLIC_ROOT", tmp_path / "published"))
    root.mkdir(exist_ok=True)
    assert not any(root.iterdir())
    source = tmp_path / "files"
    settings = replace(config(source), publication_review_required=False,
                       emergency_publication_languages={"charmast": ("en",), "veger": ("en",)})
    tls_port = environ.get("PBDMPS_TEST_PUBLIC_HTTPS_PORT")
    tls_ca = Path(environ["PBDMPS_TEST_PUBLIC_CA"]) if tls_port else None
    handler = partial(publication_worker.build_publication, file_root=source, publication_root=root,
                      verify_port=int(tls_port or 443), verify_ca_file=tls_ca)
    original_response = publication_verification.verify_response
    failure_mode = None

    def verify_response(route, path, resource, media_type, size, expected_hash, **options):
        fails = failure_mode == resource["kind"]
        if not tls_port:
            if fails:
                code = "PUBLICATION_ONLINE_HTTP_STATUS" if failure_mode == "attachment" else "PUBLICATION_ONLINE_CONTENT_MISMATCH"
                raise publication_verification.OnlineVerificationError(code, resource, 404 if failure_mode == "attachment" else None)
            return
        if not fails:
            return original_response(route, path, resource, media_type, size, expected_hash, **options)
        release = current_release(root, route)
        target = release / ("index.html" if failure_mode == "page" else f"files/{Path(path).name}")
        moved = target.with_name(".test-backup")
        target.rename(moved)
        try:
            if failure_mode == "page":
                target.write_bytes(b"x" * size)
            return original_response(route, path, resource, media_type, size, expected_hash, **options)
        finally:
            moved.replace(target)

    monkeypatch.setattr(publication_verification, "verify_response", verify_response)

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
        link = search(r'<a class="file-view" href="([^"]+)"', html)
        asset = link[1] if link else None
        if origin := environ.get("PBDMPS_TEST_PUBLIC_ORIGIN"):
            with httpx.Client(base_url=origin, trust_env=False) as public:
                page = public.get(route.path, headers={"Host": route.host})
                assert (page.status_code, page.text) == (200, html)
                assert public.head(route.path, headers={"Host": route.host}).headers["x-robots-tag"] == "noindex"
                assert page.headers["x-robots-tag"] == "noindex" and '<meta name="robots" content="noindex">' in html
                assert page.headers["cache-control"] == "no-store" and "etag" not in page.headers
                cached = public.get(route.path, headers={
                    "Host": route.host, "If-Modified-Since": page.headers["last-modified"],
                })
                assert (cached.status_code, cached.text) == (200, html)
                assert public.get(route.path + "?lang=en", headers={"Host": route.host}).text == html
                unsupported = public.get(route.path + "?lang=ja&source=qr", headers={"Host": route.host})
                assert (unsupported.status_code, unsupported.text) == (200, html)
                fallback = public.get(route.path + "?utm_source=box&lang=de&source=qr", headers={"Host": route.host})
                assert fallback.headers["location"] == f"{route.path}?lang=en&fallback=de&utm_source=box&source=qr"
                assert fallback.headers["cache-control"] == "no-store"
                assert fallback.headers["x-robots-tag"] == "noindex"
                for path in ("/", "/battery-info", route.path.rsplit("/", 1)[0], "/sitemap.xml"):
                    assert public.get(path, headers={"Host": route.host}).status_code == 404
                assert public.get(route.path, headers={"Host": "wrong.example.test"}).status_code == 404
                assert public.get(route.path + "/manifest.json", headers={"Host": route.host}).status_code == 404
        return asset

    def assert_asset(route, asset, expected):
        if origin := environ.get("PBDMPS_TEST_PUBLIC_ORIGIN"):
            with httpx.Client(base_url=origin, trust_env=False) as public:
                response = public.get(asset, headers={"Host": route.host})
                assert response.status_code == (200 if expected else 404)
                assert response.headers["cache-control"] == "no-store" and "etag" not in response.headers
                headers = {"Host": route.host, "Range": "bytes=0-4"}
                if expected:
                    assert response.headers["content-type"] == "application/pdf"
                    assert response.content == expected
                    headers["If-Modified-Since"] = response.headers["last-modified"]
                ranged = public.get(asset, headers=headers)
                assert ranged.headers["cache-control"] == "no-store"
                assert ranged.status_code == (206 if expected else 404)
                if expected:
                    assert ranged.content == expected[:5]
                assert public.get(asset, headers={"Host": "support.vegerpower.com"}).status_code == 404

    async def check():
        nonlocal failure_mode
        async with brand_client(database_dsn, settings=settings) as (client, _):
            routes = []
            for code, voltage in (("charmast", "111 V"), ("veger", "222 V")):
                brand = await brand_row(client, code)
                _, _, variant = await sample(client, f"{BRANDS}/{brand['id']}")
                batch, path = await publication_batch(client, brand, variant, "PUB-QA", basic={"rated_voltage": voltage})
                verify_existing_domain(database_dsn, brand["id"])
                fixed, _ = await reserve_address(client, brand, batch)
                url = urlsplit(fixed["canonical_url"])
                routes.append((brand, variant, path, ReleaseRoute(url.netloc, url.path)))
            (brand, variant, path, route), (other_brand, _, other_path, other_route) = routes
            async def assert_dashboard(expected):
                response = await client.get('/api/v1/dashboard/summary')
                assert response.status_code == 200
                assert response.headers['cache-control'] == 'no-store'
                items = {entry['id']: entry for entry in response.json()['data']['brands']}
                assert {state: items[brand['id']][state] for state in expected} == expected
                assert items[other_brand['id']]['failed'] == 0

            shared_batch, shared_path = await publication_batch(client, brand, variant, "PUB-QA-SHARED", basic={
                "rated_voltage": "112 V",
            })
            shared_fixed, _ = await reserve_address(client, brand, shared_batch)
            shared_url = urlsplit(shared_fixed["canonical_url"])
            shared_route = ReleaseRoute(shared_url.netloc, shared_url.path)
            assert shared_route.parts()[0] == route.parts()[0]
            assert shared_route.parts()[1] != route.parts()[1]
            first_pdf = pdf_bytes()
            next_pdf = first_pdf.replace(b"0 0 200 200", b"0 0 201 201")
            uploaded = await upload_file(client, database_dsn, source, brand["id"], "first.pdf", "application/pdf", first_pdf)
            first_ref = attachment(uploaded, "Approved first report")
            await put_attachments(client, f"{path}/draft/attachments", 1, [first_ref])
            first = await confirm(client, path)
            assert (await client.get(path)).json()["data"]["published_state"] == "publishing"
            await assert_dashboard({"effective": 0, "publishing": 1, "failed": 0})
            failure_mode = "page"
            work()
            progress = (await read_preview(client, path))["publication"]
            assert progress["job"]["state"] == "failed"
            assert progress["job"]["last_error"] == "PUBLICATION_ONLINE_CONTENT_MISMATCH"
            assert progress["job"]["verification"]["fallback"] == "unpublished"
            await assert_dashboard({"effective": 0, "publishing": 0, "failed": 1})
            assert progress["active"] is None and current_release(root, route) is None
            assert (await client.get(path)).json()["data"]["published_state"] == "failed"
            if origin := environ.get("PBDMPS_TEST_PUBLIC_ORIGIN"):
                assert httpx.get(origin + route.path, headers={"Host": route.host}, trust_env=False).status_code == 404
            failure_mode = None
            await retry(client, path, first)
            work()
            progress = (await read_preview(client, path))["publication"]
            assert progress["job"]["state"] == "verified"
            assert progress["job"]["verification"]["file_count"] == 1
            assert progress["active"]["verified_at"] is not None
            await put_attachments(client, f"{shared_path}/draft/attachments", 1, [first_ref])
            await confirm(client, shared_path)
            work()
            await confirm(client, other_path)
            work()
            old_asset = read_page(route, "111 V")
            shared_asset = read_page(shared_route, "112 V")
            assert old_asset != shared_asset and Path(old_asset).name == Path(shared_asset).name
            assert_asset(route, old_asset, first_pdf)
            assert_asset(shared_route, shared_asset, first_pdf)
            assert read_page(other_route, "222 V") is None
            if origin := environ.get("PBDMPS_TEST_PUBLIC_ORIGIN"):
                with httpx.Client(base_url=origin, trust_env=False) as public:
                    branded = public.get(route.path + "?brand=veger", headers={"Host": route.host})
                    assert "111 V" in branded.text and "222 V" not in branded.text
                    wrong = public.get(route.path + "?brand=charmast", headers={"Host": other_route.host})
                    assert wrong.status_code == 404 and wrong.headers["cache-control"] == "no-store"
                    assert public.get("/objects/" + sha256(first_pdf).hexdigest(), headers={"Host": route.host}).status_code == 404
                    reserved = f"/battery-info/{route.parts()[0]}/{uuid4().hex[:12]}"
                    reserved_static = root / "charmast" / reserved.lstrip("/")
                    reserved_static.mkdir(parents=True)
                    (reserved_static / "index.html").write_text("Inactive managed batch", encoding="utf-8")
                    legacy = "/battery-info/legacy-model/legacy-batch"
                    legacy_static = root / "charmast" / legacy.lstrip("/")
                    legacy_static.mkdir(parents=True)
                    (legacy_static / "index.html").write_text("Legacy batch", encoding="utf-8")
                    assert public.get(reserved, headers={"Host": route.host}).status_code == 404
                    previous = public.get(legacy, headers={"Host": route.host})
                    assert (previous.status_code, previous.text) == (200, "Legacy batch")
                    assert previous.headers["x-robots-tag"] == "noindex"
                    former_path = f"/battery-info/m-{uuid4().hex}/b-{uuid4().hex}"
                    former = ReleaseRoute(route.host, former_path).active(root)
                    former.mkdir(parents=True)
                    (former / "index.html").write_text("Previously published UUID batch", encoding="utf-8")
                    old_link = public.get(former_path + "?source=qr", headers={"Host": route.host})
                    assert (old_link.status_code, old_link.text) == (200, "Previously published UUID batch")
                    assert public.get(former_path, headers={"Host": other_route.host}).status_code == 404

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
            failure_mode = "attachment"
            work()
            progress = (await read_preview(client, path))["publication"]
            assert progress["job"]["state"] == "failed"
            assert progress["job"]["last_error"] == "PUBLICATION_ONLINE_HTTP_STATUS"
            assert progress["job"]["verification"]["http_status"] == 404
            assert progress["job"]["verification"]["resource"]["slot_key"] == first_ref["slot_key"]
            assert progress["job"]["verification"]["fallback"] == "previous"
            assert progress["active"]["generation"] == 1
            assert read_page(route, "Approved first report") == old_asset
            await assert_dashboard({"effective": 2, "publishing": 0, "failed": 1})
            filtered = await client.get(path.rsplit('/', 1)[0], params={"publication_job_state": "failed"})
            assert filtered.status_code == 200
            records = filtered.json()["data"]["items"]
            assert [entry["batch_code"] for entry in records] == ["PUB-QA"]
            assert records[0]["published_state"] == "effective"

            failure_mode = None
            await retry(client, path, second)

            def interrupted(*_args, **_kwargs):
                raise SystemExit("模拟公开指针切换后，数据库记录前中断")

            with monkeypatch.context() as scoped:
                scoped.setattr(publication_worker, "record_activation", interrupted)
                with pytest.raises(SystemExit):
                    work()
            progress = (await read_preview(client, path))["publication"]
            assert progress["active"]["generation"] == 1
            new_asset = read_page(route, "Approved second report")
            assert new_asset != old_asset
            assert_asset(route, new_asset, next_pdf)
            assert_asset(route, old_asset, None)
            with psycopg.connect(database_dsn, autocommit=True) as connection:
                assert acquire_worker(connection, root)
            assert read_page(route, "Approved first report") == old_asset

            await retry(client, path, second)
            work()
            progress = (await read_preview(client, path))["publication"]
            assert progress["active"]["generation"] == 2
            assert progress["job"]["state"] == "verified"
            await retry(client, path, second)
            activation_filter = {"brand_id": brand["id"], "action": "batch_publication_activate"}
            completed = await client.get("/api/v1/audit-events", params={**activation_filter, "outcome": "success"})
            failed = await client.get("/api/v1/audit-events", params={**activation_filter, "outcome": "failure"})
            assert len(completed.json()["data"]["items"]) == 3
            [failure] = failed.json()["data"]["items"]
            failure_detail = await client.get(f"/api/v1/audit-events/{failure['id']}")
            assert failure_detail.json()["data"]["metadata"]["job_id"] == second["job_id"]
            assert audit_count(database_dsn, brand["id"], "batch_publication_verify") == 5
            assert audit_count(database_dsn, brand["id"], "batch_publication_retry") == 4
            assert read_page(other_route, "222 V") is None
            assert (await client.get(path)).json()["data"]["published_state"] == "effective"

            with psycopg.connect(database_dsn, autocommit=True) as connection:
                connection.execute("UPDATE batch_publication_heads SET verified_at = NULL WHERE confirmation_id = %s",
                                   (second["confirmation_id"],))
                connection.execute("UPDATE background_jobs SET result = '{\"status\":\"activated\"}' WHERE id = %s",
                                   (second["job_id"],))
            progress = (await read_preview(client, path))["publication"]
            assert progress["job"]["state"] == "activated" and progress["active"]["verified_at"] is None
            assert (await client.get(path)).json()["data"]["published_state"] == "unpublished"
            await retry(client, path, second)
            work()
            progress = (await read_preview(client, path))["publication"]
            assert progress["job"]["state"] == "verified" and progress["active"]["generation"] == 2
            assert audit_count(database_dsn, brand["id"], "batch_publication_activate") == 4

            draft = await read_preview(client, path)
            await put_attachments(client, f"{path}/draft/attachments", draft["draft_version"], [
                {**replacement, "visible": False},
            ])
            assert read_page(route, "Approved second report") == new_asset
            assert_asset(route, new_asset, next_pdf)
            await confirm(client, path)
            work()
            assert read_page(route, "111 V") is None
            assert_asset(route, new_asset, None)
            assert_asset(route, old_asset, None)
            assert_asset(shared_route, shared_asset, first_pdf)

            model = await create(
                client, f"{BRANDS}/{other_brand['id']}/models", factory_model="QA-PB100", brand_model="PB100", model_key="pb100",
            )
            model_path = f"{BRANDS}/{other_brand['id']}/models/{model['id']}"
            colour_routes = []
            for label in ("Yellow", "Black"):
                variant = await create(client, f"{model_path}/variants", color_name=label, color_key=label.lower())
                batch, batch_path = await publication_batch(client, other_brand, variant, "0001", basic={
                    "product_name": "Rechargeable lithium-ion battery pack", "battery_category": "Portable battery",
                    "rated_capacity": "5.0 Ah", "rated_voltage": "7.4 V", "nominal_energy": "37 Wh",
                })
                fixed, _ = await reserve_address(client, other_brand, batch)
                url = urlsplit(fixed["canonical_url"])
                colour_route = ReleaseRoute(url.netloc, url.path)
                colour_routes.append(colour_route)
                image_bytes = png_bytes(label.lower())
                image = await upload_file(client, database_dsn, source, other_brand["id"], f"{label}.png", "image/png", image_bytes)
                await put_attachments(client, f"{batch_path}/draft/attachments", 1, [attachment(image, f"{label} product photo")])
                await confirm(client, batch_path)
                work()
                image_path = read_page(colour_route, f"<dt>Colour</dt><dd>{label}</dd>")
                html = (current_release(root, colour_route) / "index.html").read_text(encoding="utf-8")
                assert "<dt>Brand model</dt><dd>PB100</dd>" in html
                assert "<dt>Batch number</dt><dd>0001</dd>" in html
                assert f'download="{label} product photo.png"' in html
                if origin := environ.get("PBDMPS_TEST_PUBLIC_ORIGIN"):
                    with httpx.Client(base_url=origin, trust_env=False) as public:
                        photo = public.get(image_path, headers={"Host": colour_route.host})
                        assert photo.status_code == 200 and photo.content == image_bytes
                        assert photo.headers["content-type"] == "image/png"
                        changed_host = public.get(image_path, headers={"Host": route.host})
                        assert changed_host.status_code == 404
            yellow, black = colour_routes
            assert yellow.parts()[0] != black.parts()[0]
            assert yellow.parts()[1] != black.parts()[1]

    run(check())


def test_online_verification_refuses_untrusted_tls():
    port = environ.get("PBDMPS_TEST_PUBLIC_HTTPS_PORT")
    if not port:
        pytest.skip("需要隔离的 HTTPS 联调入口")
    route = ReleaseRoute("support.charmast.com", f"/battery-info/m-{uuid4().hex}/b-{uuid4().hex}")
    with pytest.raises(publication_verification.OnlineVerificationError, match="PUBLICATION_ONLINE_TLS"):
        publication_verification.verify_response(
            route, route.path, {"kind": "page"}, "text/html", 0, sha256(b"").hexdigest(),
            port=int(port), tls=create_default_context(), deadline=monotonic() + 10,
        )
