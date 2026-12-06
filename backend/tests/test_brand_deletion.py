import asyncio
from uuid import uuid4

import psycopg

from test_batch_links import brand_row, route_path, verify_existing_domain
from test_brand_configuration import BRANDS, brand_client
from test_catalog_entries import create, sample
from test_staff_authentication import database_dsn, run


async def list_data(client, path):
    response = await client.get(path)
    assert response.status_code == 200, response.text
    return response.json()["data"]


def test_brand_deletion_hides_catalog_entries_and_keeps_history(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (client, _):
            brand = await brand_row(client, "veger")
            archived = await brand_row(client, "charmast")
            brand_path = f"{BRANDS}/{brand['id']}"
            model_path, model, variant = await sample(client, brand_path)
            batch = await create(
                client, f"{brand_path}/batches", variant_id=variant["id"],
                batch_code="BRAND-DELETE", manufacture_month="2026-11", usage_class="test",
            )
            template_response = await client.post(f"{brand_path}/product-templates", json={
                "name": "测试资料模板", "locale": "en", "basic_info": {}, "content": {}, "attachments": [],
            }, headers={"Idempotency-Key": uuid4().hex})
            assert template_response.status_code == 201, template_response.text
            template = template_response.json()["data"]
            with psycopg.connect(database_dsn) as database:
                database.execute("UPDATE public.brand_workspaces SET status = 'archived' WHERE id = %s", (archived["id"],))

            assert (await client.delete(brand_path)).status_code == 428
            assert (await client.delete(brand_path, headers={"If-Match": '"99"'})).status_code == 412
            version = {"If-Match": f'"{brand["version"]}"'}
            first, retry = await asyncio.gather(
                client.delete(brand_path, headers=version), client.delete(brand_path, headers=version),
            )
            for response in (first, retry):
                assert response.status_code == 200, response.text
                assert response.json()["data"] == {"id": brand["id"], "deleted": True}
            assert (await client.get(brand_path)).status_code == 404
            assert (await client.get(f"{brand_path}/profile-draft")).status_code == 404
            assert (await client.get(model_path)).status_code == 404
            assert (await client.get(f"{brand_path}/batches/{batch['id']}")).status_code == 404
            assert (await client.get(f"{brand_path}/product-templates/{template['id']}")).status_code == 404
            assert (await client.get(route_path(brand["id"], batch["id"]))).status_code == 404
            assert {item["id"] for item in (await list_data(client, f"{BRANDS}?status=archived"))["items"]} == {archived["id"]}
            for path in ("/catalog/models", "/catalog/batches", "/catalog/product-templates", "/batch-links"):
                assert (await list_data(client, f"/api/v1{path}"))["total"] == 0
            dashboard = await list_data(client, "/api/v1/dashboard/summary")
            assert brand["id"] not in {item["id"] for item in dashboard["brands"]}
            reserved_code = await client.post(BRANDS, json={"code": brand["code"], "internal_name": "另一品牌"}, headers={
                "Idempotency-Key": uuid4().hex,
            })
            assert reserved_code.status_code == 409
            assert reserved_code.json()["code"] == "BRAND_CODE_CONFLICT"
            with psycopg.connect(database_dsn) as database:
                assert database.execute("""
                    SELECT status, deleted_at IS NOT NULL FROM public.brand_workspaces WHERE id = %s
                """, (brand["id"],)).fetchone() == ("archived", True)
                assert database.execute("SELECT brand_id::text FROM public.product_models WHERE id = %s", (
                    model["id"],
                )).fetchone() == (brand["id"],)
                assert database.execute("""
                    SELECT outcome FROM public.audit_events WHERE action = 'brand_delete' AND brand_id = %s
                """, (brand["id"],)).fetchall() == [("success",)]

    run(check())


def test_brand_deletion_preserves_verified_domain_and_reserved_or_issued_qr(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (client, _):
            brand = await brand_row(client, "veger")
            brand_path = f"{BRANDS}/{brand['id']}"
            _, _, variant = await sample(client, brand_path)
            batch = await create(
                client, f"{brand_path}/batches", variant_id=variant["id"],
                batch_code="BRAND-PROTECTED", manufacture_month="2026-11", usage_class="production",
            )
            verify_existing_domain(database_dsn, brand["id"])
            version = {"If-Match": f'"{brand["version"]}"'}

            async def blocked(reason):
                response = await client.delete(brand_path, headers=version)
                assert response.status_code == 409, response.text
                assert response.json()["code"] == "BRAND_DELETE_PROTECTED"
                assert response.json()["details"] == {"blocker": reason}

            await blocked("verified_domain")
            path = route_path(brand["id"], batch["id"])
            route = await client.put(path, json={})
            assert route.status_code == 201, route.text
            address = route.json()["data"]["canonical_url"]
            await blocked("reserved_address")
            with psycopg.connect(database_dsn) as database:
                database.execute("UPDATE public.batch_routes SET issued_at = CURRENT_TIMESTAMP WHERE batch_id = %s", (batch["id"],))
            await blocked("issued_qr")
            assert (await list_data(client, path))["canonical_url"] == address
            assert (await list_data(client, brand_path))["status"] == "active"
            with psycopg.connect(database_dsn) as database:
                assert database.execute("""
                    SELECT outcome, changes->>'blocker' FROM public.audit_events
                    WHERE action = 'brand_delete' AND brand_id = %s ORDER BY occurred_at
                """, (brand["id"],)).fetchall() == [
                    ("blocked", "verified_domain"), ("blocked", "reserved_address"), ("blocked", "issued_qr"),
                ]

    run(check())
