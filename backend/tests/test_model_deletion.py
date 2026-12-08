import asyncio
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import httpx
import psycopg
import pytest

from app.main import create_app
from app.modules.auth.repository import StaffSession
from app.modules.auth.routes import require_staff
from test_batch_delete_and_audit import audit_page, delete_preview, make_batch, remove_batch, reserve_address
from test_batch_links import brand_row, verify_existing_domain
from test_brand_configuration import BRANDS, brand_client
from test_catalog_entries import create, sample
from test_file_library import config
from test_qr_exports import EXPORTS
from test_qr_preprint import accepted_export, preprint_request, process_export
from test_staff_authentication import ORIGIN, database_dsn, run


async def remove_model(client, path):
    current = await client.get(path)
    assert current.status_code == 200, current.text
    return await client.delete(path, headers={"If-Match": current.headers["etag"]})


async def assert_model_delete_blocked(client, path):
    response = await remove_model(client, path)
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "MODEL_DELETE_PROTECTED"


def test_colorless_batch_belongs_to_model_for_deletion(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (client, _):
            brand = await brand_row(client, "charmast")
            brand_path = f"{BRANDS}/{brand['id']}"
            model = await create(client, f"{brand_path}/models", brand_model="无颜色型号")
            model_path = f"{brand_path}/models/{model['id']}"
            batch = await create(
                client, f"{brand_path}/batches", model_id=model["id"], batch_code="0009",
                manufacture_month="2027-03", usage_class="test",
            )
            assert batch["variant_id"] is None and batch["color_name"] is None
            await assert_model_delete_blocked(client, model_path)
            batch_path = f"{brand_path}/batches/{batch['id']}"
            preview, etag = await delete_preview(client, batch_path)
            assert preview["eligible"] and preview["batch"]["color_name"] is None
            removed = await remove_batch(client, batch_path, etag)
            assert removed.status_code == 204, removed.text
            assert (await remove_model(client, model_path)).status_code == 204

    run(check())


def test_model_soft_deletion_filters_catalog_and_allows_recreation(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (client, user_id):
            brand = await brand_row(client, "charmast")
            brand_path = f"{BRANDS}/{brand['id']}"
            model_path, model, variant = await sample(client, brand_path)
            other_variant = await create(client, f"{model_path}/variants", color_name="银灰", color_key="silver")
            original = await client.get(model_path)
            assert original.status_code == 200
            assert (await client.delete(model_path)).status_code == 428
            changed = await client.patch(
                model_path, json={"factory_model": "更新工厂型号"}, headers={"If-Match": original.headers["etag"]},
            )
            assert changed.status_code == 200, changed.text
            stale = await client.delete(model_path, headers={"If-Match": original.headers["etag"]})
            assert stale.status_code == 412, stale.text
            assert (await client.get(f"{model_path}/variants/{variant['id']}")).status_code == 200
            assert stale.headers["etag"] == changed.headers["etag"]

            result = await client.delete(model_path, headers={"If-Match": changed.headers["etag"]})
            assert result.status_code == 204 and not result.content, result.text
            color_path = f"{model_path}/variants/{variant['id']}"
            for path in (
                model_path, f"{model_path}/default-basics", f"{model_path}/draft/content",
                f"{model_path}/scan-page-preview", f"{model_path}/variants?status=active",
                color_path, f"{color_path}/batch-defaults",
            ):
                hidden = await client.get(path)
                assert hidden.status_code == 404, (path, hidden.text)
            for path in (
                f"{brand_path}/models", f"{brand_path}/models?status=active",
                f"{brand_path}/models?status=archived", "/api/v1/catalog/models",
            ):
                listing = await client.get(path)
                assert listing.status_code == 200, listing.text
                assert listing.json()["data"]["total"] == 0

            stale_batch = await client.post(
                f"{brand_path}/batches", headers={"Idempotency-Key": uuid4().hex}, json={
                    "variant_id": variant["id"], "batch_code": "0001",
                    "manufacture_month": "2026-12", "usage_class": "production",
                },
            )
            assert stale_batch.status_code == 404, stale_batch.text
            events = await audit_page(client, action="model_delete", outcome="success", object_id=model["id"])
            assert events["total"] == 1 and events["items"][0]["actor"]["id"] == str(user_id)
            with psycopg.connect(database_dsn) as connection:
                assert connection.execute(
                    "SELECT id::text FROM public.product_models WHERE id = %s", (model["id"],),
                ).fetchone() == (model["id"],)
                preserved = connection.execute("""
                    SELECT id::text, status, route_slug, color_key FROM public.model_variants WHERE model_id = %s
                """, (model["id"],)).fetchall()
            assert set(preserved) == {
                (item["id"], "archived", item["route_slug"], item["color_key"]) for item in (variant, other_variant)
            }

            replacement = await create(
                client, f"{brand_path}/models", factory_model=changed.json()["data"]["factory_model"],
                brand_model=model["brand_model"], model_key=model["model_key"],
            )
            rebuilt = await create(
                client, f"{brand_path}/models/{replacement['id']}/variants",
                color_name=variant["color_name"], color_key=variant["color_key"],
            )
            assert replacement["id"] != model["id"]
            assert rebuilt["id"] != variant["id"] and rebuilt["route_slug"] != variant["route_slug"]

    run(check())


def test_test_batch_must_be_removed_before_model_deletion(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (client, _):
            brand = await brand_row(client, "charmast")
            brand_path = f"{BRANDS}/{brand['id']}"
            model_path, model, variant = await sample(client, brand_path)
            verify_existing_domain(database_dsn, brand["id"])
            batch = await make_batch(client, brand_path, variant, "TEST-0007")
            batch_path = f"{brand_path}/batches/{batch['id']}"
            route, _ = await reserve_address(client, brand, batch)
            await assert_model_delete_blocked(client, model_path)
            preview, etag = await delete_preview(client, batch_path)
            assert preview["eligible"] and preview["has_reserved_address"]
            removed = await remove_batch(client, batch_path, etag)
            assert removed.status_code == 204, removed.text
            deleted_model = await remove_model(client, model_path)
            assert deleted_model.status_code == 204, deleted_model.text

            with psycopg.connect(database_dsn) as connection:
                stored = connection.execute("""
                    SELECT b.status, b.variant_id::text, r.id::text, r.state, r.host || r.exact_path
                    FROM public.production_batches b JOIN public.batch_routes r ON r.batch_id = b.id
                    WHERE b.id = %s
                """, (batch["id"],)).fetchone()
            assert stored == (
                "deleted_test", variant["id"], route["route_id"], "tombstone", route["canonical_url"].removeprefix("https://"),
            )
            _, new_model, new_variant = await sample(client, brand_path)
            new_batch = await make_batch(client, brand_path, new_variant, batch["batch_code"])
            duplicate = await client.put(f"{brand_path}/batches/{new_batch['id']}/route", json={})
            assert new_model["id"] != model["id"]
            assert (duplicate.status_code, duplicate.json()["code"]) == (409, "BATCH_ROUTE_CONFLICT")

    run(check())


@pytest.mark.parametrize("preprint", [False, True])
def test_production_batch_blocks_model_deletion_with_or_without_preprint(database_dsn, tmp_path, preprint):
    async def check():
        settings = config(tmp_path, publication_verify_port=443)
        async with brand_client(database_dsn, settings=settings) as (client, _):
            brand = await brand_row(client, "charmast")
            brand_path = f"{BRANDS}/{brand['id']}"
            model_path, model, variant = await sample(client, brand_path)
            batch = await make_batch(client, brand_path, variant, "PROD-0007", usage="production")
            batch_path = f"{brand_path}/batches/{batch['id']}"
            if preprint:
                job = await accepted_export(client, preprint_request([batch["id"]], brand["planned_domain"], "single"))
                process_export(database_dsn, tmp_path)
                progress = (await client.get(f"{EXPORTS}/{job}")).json()["data"]
                assert progress["state"] == "succeeded", progress
            else:
                link = await client.get(f"{batch_path}/route")
                assert link.status_code == 200 and link.json()["data"]["route_id"] is None
            await assert_model_delete_blocked(client, model_path)
            if not preprint:
                with psycopg.connect(database_dsn) as connection:
                    connection.execute("UPDATE public.production_batches SET status = 'archived' WHERE id = %s", (batch["id"],))
                await assert_model_delete_blocked(client, model_path)
            assert (await client.get(model_path)).status_code == 200
            assert (await client.get(f"{model_path}/variants/{variant['id']}")).status_code == 200
            assert (await client.get(batch_path)).status_code == 200
            with psycopg.connect(database_dsn) as connection:
                if preprint:
                    assert connection.execute("""
                        SELECT state, preprinted_at IS NOT NULL, issued_at FROM public.batch_routes WHERE batch_id = %s
                    """, (batch["id"],)).fetchone() == ("reserved", True, None)
                assert connection.execute(
                    "SELECT status FROM public.product_models WHERE id = %s", (model["id"],),
                ).fetchone() == ("active",)

    run(check())


def test_editor_cannot_delete_model(database_dsn, tmp_path):
    async def check():
        settings = config(tmp_path)
        async with brand_client(database_dsn, settings=settings) as (client, user_id):
            brand = await brand_row(client, "charmast")
            model_path, model, _ = await sample(client, f"{BRANDS}/{brand['id']}")
            now = datetime.now(timezone.utc)
            editor = StaffSession(
                uuid4(), user_id, "editor", "普通员工", "editor", "active", 1,
                now, now, now + timedelta(hours=1), None,
            )
            app = create_app(replace(settings, database_url=database_dsn))
            app.dependency_overrides[require_staff] = lambda: editor
            async with app.router.lifespan_context(app):
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as staff:
                    denied = await remove_model(staff, model_path)
                    assert denied.status_code == 403, denied.text
            assert (await client.get(model_path)).status_code == 200
            events = await audit_page(client, action="model_delete", outcome="success", object_id=model["id"])
            assert events["total"] == 0

    run(check())


def test_model_deletion_and_batch_creation_cannot_both_succeed(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (client, _):
            brand = await brand_row(client, "charmast")
            brand_path = f"{BRANDS}/{brand['id']}"
            model_path, _, variant = await sample(client, brand_path)
            current = await client.get(model_path)
            assert current.status_code == 200
            removed, made = await asyncio.gather(
                client.delete(model_path, headers={"If-Match": current.headers["etag"]}),
                client.post(f"{brand_path}/batches", headers={"Idempotency-Key": uuid4().hex}, json={
                    "variant_id": variant["id"], "batch_code": "CONCURRENT",
                    "manufacture_month": "2026-12", "usage_class": "production",
                }),
            )
            if made.status_code == 201:
                assert removed.status_code == 409, removed.text
                assert removed.json()["code"] == "MODEL_DELETE_PROTECTED"
                assert (await client.get(model_path)).status_code == 200
            else:
                assert made.status_code == 404, made.text
                assert removed.status_code == 204, removed.text
                assert (await client.get(model_path)).status_code == 404
            with psycopg.connect(database_dsn) as connection:
                assert connection.execute("""
                    SELECT count(*) FROM public.production_batches WHERE variant_id = %s AND status <> 'deleted_test'
                """, (variant["id"],)).fetchone() == (int(made.status_code == 201),)

    run(check())
