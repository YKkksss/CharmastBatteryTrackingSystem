import asyncio
from uuid import uuid4

import psycopg
import pytest

from app.modules.catalog.legacy_links import resolve_batch_address
from test_batch_links import brand_row, route_path, verify_existing_domain
from test_brand_configuration import BRANDS, brand_client
from test_catalog_entries import create, sample
from test_staff_authentication import database_dsn, run


def test_batch_deletion_cannot_race_with_route_changes(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (client, _):
            brand = await brand_row(client, "charmast")
            brand_path = f"{BRANDS}/{brand['id']}"
            _, _, variant = await sample(client, brand_path)
            batch = await create(
                client, f"{brand_path}/batches", variant_id=variant["id"], batch_code="DELETE-RACE",
                manufacture_month="2026-12", usage_class="test",
            )
            _, host = verify_existing_domain(database_dsn, brand["id"])
            fixed_route = route_path(brand["id"], batch["id"])
            reserved = await client.put(fixed_route, json={})
            assert reserved.status_code == 201, reserved.text
            original = reserved.json()["data"]
            delete_path = f"{brand_path}/batches/{batch['id']}/delete-test"
            preview = await client.get(delete_path)
            assert preview.status_code == 200, preview.text

            async with await psycopg.AsyncConnection.connect(database_dsn) as locker:
                await locker.execute("SELECT id FROM public.production_batches WHERE id = %s FOR UPDATE", (batch["id"],))
                async with await psycopg.AsyncConnection.connect(database_dsn) as direct_writer:
                    with pytest.raises(psycopg.errors.LockNotAvailable):
                        await direct_writer.execute(
                            "UPDATE public.batch_routes SET state = 'serving' WHERE id = %s", (original["route_id"],),
                        )
                    await direct_writer.rollback()
                await locker.rollback()

            legacy = f"https://{host}/legacy/delete-race?batch=0001"
            deleted, registered = await asyncio.gather(
                client.post(delete_path, json={"confirm_delete": True, "reason": "并发保护回归"}, headers={
                    "If-Match": preview.headers["etag"], "Idempotency-Key": uuid4().hex,
                }),
                client.post(fixed_route + "/aliases", json={
                    "legacy_url": legacy, "evidence_ref": "试码-并发", "reason": "登记与删除并发",
                }, headers={"If-Match": reserved.headers["etag"], "Idempotency-Key": uuid4().hex}),
            )
            assert (deleted.status_code, registered.status_code) in {
                (204, 404), (409, 201),
            }, (deleted.text, registered.text)
            async with await psycopg.AsyncConnection.connect(database_dsn) as connection:
                target = original["canonical_url"].removeprefix(f"https://{host}")
                destination = await resolve_batch_address(connection, host, target)
                assert str(destination["batch_id"]) == batch["id"]
                alias = await resolve_batch_address(connection, host, "/legacy/delete-race?batch=0001")
                if deleted.status_code == 204:
                    assert destination["state"] == "tombstone"
                    assert alias is None
                    with pytest.raises(psycopg.errors.CheckViolation):
                        await connection.execute(
                            "UPDATE public.batch_routes SET state = 'serving' WHERE id = %s", (original["route_id"],),
                        )
                    await connection.rollback()
                else:
                    assert deleted.json()["details"]["blocker"] == "legacy_address"
                    assert destination["state"] == "reserved"
                    assert str(alias["batch_id"]) == batch["id"]

    run(check())
