import asyncio
from datetime import datetime, timedelta, timezone
from urllib.parse import quote
from uuid import uuid4

import psycopg
import pytest
from psycopg.errors import CheckViolation, ForeignKeyViolation

from test_brand_configuration import BRANDS, brand_client
from test_catalog_entries import create, sample
from test_staff_authentication import database_dsn, run


ROUTE_FIELDS = {
    "brand_id", "model_id", "variant_id", "batch_id", "product_label", "color_label",
    "batch_code", "route_id", "canonical_url", "qr_url", "legacy_urls", "state",
    "publication_id", "issued_at", "verified_at", "verification_status", "version",
}


async def brand_row(client, code):
    response = await client.get(BRANDS)
    assert response.status_code == 200, response.text
    return next(item for item in response.json()["data"]["items"] if item["code"] == code)


async def batch_detail(client, brand_id, batch_id):
    response = await client.get(f"{BRANDS}/{brand_id}/batches/{batch_id}")
    assert response.status_code == 200, response.text
    return response.json()["data"], response.headers["etag"]


def route_path(brand_id, batch_id):
    return f"{BRANDS}/{brand_id}/batches/{batch_id}/route"


def canonical_url(database_dsn, host, batch_id):
    with psycopg.connect(database_dsn) as connection:
        brand_model, batch_code = connection.execute("""
            SELECT m.brand_model, b.batch_code FROM public.production_batches b
            JOIN public.product_models m ON m.brand_id = b.brand_id AND m.id = b.model_id
            WHERE b.id = %s
        """, (batch_id,)).fetchone()
    return f"https://{host}/battery-info/{quote(brand_model, safe='')}/{quote(batch_code, safe='')}"


def verify_existing_domain(database_dsn, brand_id):
    now = datetime.now(timezone.utc)
    with psycopg.connect(database_dsn) as connection:
        row = connection.execute("""
            UPDATE public.brand_domains
            SET state = 'verified', active_for_new_routes = true,
                dns_verified_at = %s, tls_verified_at = %s, tls_expires_at = %s
            WHERE brand_id = %s AND id = (
                SELECT id FROM public.brand_domains
                WHERE brand_id = %s
                ORDER BY created_at, id
                LIMIT 1
            )
            RETURNING id, host
        """, (now, now, now + timedelta(days=90), brand_id, brand_id)).fetchone()
    assert row is not None
    return row


def add_verified_domain(database_dsn, brand_id):
    now = datetime.now(timezone.utc)
    with psycopg.connect(database_dsn) as connection:
        connection.execute("""
            UPDATE public.brand_domains
            SET active_for_new_routes = false, tls_expires_at = %s
            WHERE brand_id = %s
        """, (now - timedelta(days=1), brand_id))
        row = connection.execute("""
            INSERT INTO public.brand_domains
                (brand_id, host, official_site_url, state, active_for_new_routes,
                 dns_verified_at, tls_verified_at, tls_expires_at)
            VALUES (%s, %s, 'https://example.test', 'verified', true, %s, %s, %s)
            RETURNING id, host
        """, (
            brand_id, f"routes-{uuid4().hex}.example.test", now, now, now + timedelta(days=90),
        )).fetchone()
    assert row is not None
    return row


def route_rows(database_dsn, brand_id, batch_id):
    with psycopg.connect(database_dsn) as connection:
        return connection.execute("""
            SELECT id, state, domain_id FROM public.batch_routes
            WHERE brand_id = %s AND batch_id = %s
        """, (brand_id, batch_id)).fetchall()


def audit_count(database_dsn, brand_id, action):
    with psycopg.connect(database_dsn) as connection:
        return connection.execute("""
            SELECT count(*) FROM public.audit_events
            WHERE brand_id = %s AND action = %s
        """, (brand_id, action)).fetchone()[0]


def test_unverified_domain_keeps_route_unassigned_and_rejects_reserve(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (client, _):
            brand = await brand_row(client, "charmast")
            brand_path = f"{BRANDS}/{brand['id']}"
            _, model, variant = await sample(client, brand_path)
            batch = await create(
                client, f"{brand_path}/batches", variant_id=variant["id"],
                batch_code="0001-A", manufacture_month="2026-11", usage_class="test",
            )
            path = route_path(brand["id"], batch["id"])
            result = await client.get(path)
            assert result.status_code == 200, result.text
            data = result.json()["data"]
            assert set(data) == ROUTE_FIELDS
            assert (data["brand_id"], data["model_id"], data["variant_id"], data["batch_id"]) == (
                brand["id"], model["id"], variant["id"], batch["id"],
            )
            assert data["batch_code"] == "0001-A" and data["color_label"] == "深灰"
            assert data["state"] == "unassigned"
            assert all(data[key] is None for key in (
                "route_id", "canonical_url", "qr_url", "publication_id", "issued_at", "verified_at",
            ))
            assert data["legacy_urls"] == []
            assert data["verification_status"] == "not_checked"
            detail, _ = await batch_detail(client, brand["id"], batch["id"])
            assert detail["route"] is None and detail["published_state"] == "unpublished"

            rejected = await client.put(path, json={})
            assert rejected.status_code == 409
            assert rejected.json()["code"] == "PUBLIC_DOMAIN_NOT_VERIFIED"
            invalid = await client.put(path, json={"host": "service.example.test"})
            assert invalid.status_code == 422
            assert invalid.json()["code"] == "VALIDATION_FAILED"
            assert route_rows(database_dsn, brand["id"], batch["id"]) == []
            assert audit_count(database_dsn, brand["id"], "batch_route_reserve") == 0
            still, _ = await batch_detail(client, brand["id"], batch["id"])
            assert still["route"] is None

    run(check())


def test_concurrent_reserve_returns_one_route_and_single_audit(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (client, _):
            brand = await brand_row(client, "charmast")
            brand_path = f"{BRANDS}/{brand['id']}"
            _, model, variant = await sample(client, brand_path)
            batch = await create(
                client, f"{brand_path}/batches", variant_id=variant["id"],
                batch_code="0002-B", manufacture_month="2026-11", usage_class="test",
            )
            domain_id, host = verify_existing_domain(database_dsn, brand["id"])
            path = route_path(brand["id"], batch["id"])
            before, _ = await batch_detail(client, brand["id"], batch["id"])
            before_listing = await client.get(f"{brand_path}/batches", params={"q": "0002-B"})
            assert before_listing.status_code == 200, before_listing.text
            before_item = next(
                item for item in before_listing.json()["data"]["items"] if item["id"] == batch["id"]
            )
            assert before_item["route"] is None
            responses = await asyncio.gather(client.put(path, json={}), client.put(path, json={}))
            assert sorted(response.status_code for response in responses) == [200, 201]
            created = next(response for response in responses if response.status_code == 201)
            replay = next(response for response in responses if response.status_code == 200)
            assert created.headers["location"].endswith(path)
            assert created.headers["etag"]
            first, second = created.json()["data"], replay.json()["data"]
            assert first["route_id"] == second["route_id"]
            assert first["canonical_url"] == second["canonical_url"]
            url = canonical_url(database_dsn, host, batch["id"])
            for data in (first, second):
                assert set(data) == ROUTE_FIELDS
                assert data["canonical_url"] == url
                assert data["qr_url"] == f"{url}?source=qr"
                assert data["state"] == "reserved"
                assert data["batch_code"] == "0002-B"
                assert data["legacy_urls"] == []
                assert all(data[key] is None for key in (
                    "publication_id", "issued_at", "verified_at",
                ))
                assert data["verification_status"] == "not_checked"

            rows = route_rows(database_dsn, brand["id"], batch["id"])
            assert len(rows) == 1
            assert str(rows[0][0]) == first["route_id"] and rows[0][1] == "reserved"
            assert rows[0][2] == domain_id
            assert audit_count(database_dsn, brand["id"], "batch_route_reserve") == 1

            after, after_etag = await batch_detail(client, brand["id"], batch["id"])
            expected_route = {"id": first["route_id"], "url": url, "state": "reserved"}
            assert after["route"] == expected_route
            assert after["published_state"] == "unpublished"
            assert after["version"] == before["version"] + 1
            assert after_etag == f'"{after["version"]}"'

            listing = await client.get(f"{brand_path}/batches", params={"q": "0002-B"})
            assert listing.status_code == 200, listing.text
            listed = next(item for item in listing.json()["data"]["items"] if item["id"] == batch["id"])
            assert listed["route"] == expected_route
            assert listed["published_state"] == "unpublished"

            retried = await client.put(path, json={})
            assert retried.status_code == 200
            assert retried.json()["data"]["route_id"] == first["route_id"]
            assert len(route_rows(database_dsn, brand["id"], batch["id"])) == 1
            assert audit_count(database_dsn, brand["id"], "batch_route_reserve") == 1
            unchanged, _ = await batch_detail(client, brand["id"], batch["id"])
            assert unchanged["version"] == after["version"]

            fetched = await client.get(path)
            assert fetched.status_code == 200, fetched.text
            assert fetched.json()["data"]["canonical_url"] == url
            assert fetched.json()["data"]["route_id"] == first["route_id"]
            assert fetched.json()["data"]["state"] == "reserved"

    run(check())


def test_model_batch_routes_reuse_model_segment_and_stay_separated_by_brand(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (client, _):
            first_brand = await brand_row(client, "charmast")
            second_brand = await brand_row(client, "vrurc")
            first_path = f"{BRANDS}/{first_brand['id']}"
            second_path = f"{BRANDS}/{second_brand['id']}"
            _, first_domain_host = verify_existing_domain(database_dsn, first_brand["id"])
            second_domain_id, second_domain_host = verify_existing_domain(database_dsn, second_brand["id"])
            model_path, first_model, dark = await sample(client, first_path)
            light = await create(client, f"{model_path}/variants", color_name="银灰", color_key="light")
            _, second_model, second_variant = await sample(client, second_path)

            dark_batch = await create(
                client, f"{first_path}/batches", variant_id=dark["id"],
                batch_code="SAME-01", manufacture_month="2026-11", usage_class="test",
            )
            conflict = await client.post(f"{first_path}/batches", headers={"Idempotency-Key": uuid4().hex}, json={
                "model_id": first_model["id"], "variant_id": light["id"],
                "batch_code": "SAME-01", "manufacture_month": "2026-12", "usage_class": "test",
            })
            assert (conflict.status_code, conflict.json()["code"]) == (409, "BATCH_DUPLICATE")
            next_batch = await create(
                client, f"{first_path}/batches", model_id=first_model["id"],
                batch_code="NEXT-02", manufacture_month="2026-12", usage_class="test",
            )
            second_batch = await create(
                client, f"{second_path}/batches", variant_id=second_variant["id"],
                batch_code="SAME-01", manufacture_month="2026-11", usage_class="test",
            )

            dark_response = await client.put(route_path(first_brand["id"], dark_batch["id"]), json={})
            next_response = await client.put(route_path(first_brand["id"], next_batch["id"]), json={})
            second_response = await client.put(route_path(second_brand["id"], second_batch["id"]), json={})
            assert dark_response.status_code == 201 and next_response.status_code == 201
            assert second_response.status_code == 201
            dark_route, next_route, second_route = (
                response.json()["data"] for response in (dark_response, next_response, second_response)
            )
            assert dark_route["color_label"] == "深灰" and next_route["color_label"] is None
            assert dark_route["canonical_url"] == canonical_url(
                database_dsn, first_domain_host, dark_batch["id"],
            )
            assert next_route["canonical_url"] == canonical_url(
                database_dsn, first_domain_host, next_batch["id"],
            )
            assert dark_route["canonical_url"] != next_route["canonical_url"]
            assert dark_route["route_id"] != next_route["route_id"]
            assert dark_route["canonical_url"].split("/")[-2] == next_route["canonical_url"].split("/")[-2]
            assert first_model["model_key"] == second_model["model_key"] == "X-series"
            assert first_model["factory_model"] == second_model["factory_model"] == "000X-A"
            assert second_route["canonical_url"] == canonical_url(
                database_dsn, second_domain_host, second_batch["id"],
            )
            assert not second_route["canonical_url"].startswith(f"https://{first_domain_host}/")
            assert second_domain_host != first_domain_host

            cross = await client.get(route_path(first_brand["id"], second_batch["id"]))
            assert cross.status_code == 404
            assert cross.json()["code"] == "RESOURCE_NOT_FOUND"
            cross_put = await client.put(route_path(first_brand["id"], second_batch["id"]), json={})
            assert cross_put.status_code == 404
            assert cross_put.json()["code"] == "RESOURCE_NOT_FOUND"

            with pytest.raises(CheckViolation), psycopg.connect(database_dsn) as connection:
                connection.execute("""
                    UPDATE public.batch_routes SET domain_id = %s
                    WHERE id = %s
                """, (second_domain_id, dark_route["route_id"]))
            with pytest.raises(ForeignKeyViolation), psycopg.connect(database_dsn) as connection:
                connection.execute("""
                    INSERT INTO public.batch_routes
                        (brand_id, domain_id, host, batch_id, exact_path, kind)
                    VALUES (%s, %s, %s, %s, '/qa-cross-brand', 'alias')
                """, (
                    first_brand["id"], second_domain_id, second_domain_host, dark_batch["id"],
                ))

    run(check())


def test_rename_and_new_domain_preserve_reserved_address(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (client, _):
            brand = await brand_row(client, "charmast")
            brand_path = f"{BRANDS}/{brand['id']}"
            _, host = verify_existing_domain(database_dsn, brand["id"])
            _, model, variant = await sample(client, brand_path)
            batch = await create(
                client, f"{brand_path}/batches", variant_id=variant["id"],
                batch_code="OLD-01", manufacture_month="2026-11", usage_class="test",
            )
            path = route_path(brand["id"], batch["id"])
            reserved = await client.put(path, json={})
            assert reserved.status_code == 201
            original = reserved.json()["data"]
            original_url = canonical_url(database_dsn, host, batch["id"])
            assert original["canonical_url"] == original_url

            _, etag = await batch_detail(client, brand["id"], batch["id"])
            renamed = await client.patch(
                f"{brand_path}/batches/{batch['id']}", headers={"If-Match": etag},
                json={"batch_code": "RENAMED-02"},
            )
            assert renamed.status_code == 200, renamed.text
            assert renamed.json()["data"]["batch_code"] == "RENAMED-02"

            after_rename = await client.get(path)
            assert after_rename.status_code == 200, after_rename.text
            assert after_rename.json()["data"]["route_id"] == original["route_id"]
            assert after_rename.json()["data"]["canonical_url"] == original_url
            retried = await client.put(path, json={})
            assert retried.status_code == 200
            assert retried.json()["data"]["canonical_url"] == original_url

            _, new_host = add_verified_domain(database_dsn, brand["id"])
            after_switch = await client.put(path, json={})
            assert after_switch.status_code == 200
            assert after_switch.json()["data"]["route_id"] == original["route_id"]
            assert after_switch.json()["data"]["canonical_url"] == original_url
            old_detail, _ = await batch_detail(client, brand["id"], batch["id"])
            assert old_detail["route"] == {
                "id": original["route_id"], "url": original_url, "state": "reserved",
            }

            new_batch = await create(
                client, f"{brand_path}/batches", variant_id=variant["id"],
                batch_code="NEW-01", manufacture_month="2026-11", usage_class="test",
            )
            new_path = route_path(brand["id"], new_batch["id"])
            new_reserved = await client.put(new_path, json={})
            assert new_reserved.status_code == 201
            new_route = new_reserved.json()["data"]
            expected_new_url = canonical_url(database_dsn, new_host, new_batch["id"])
            assert new_route["canonical_url"] == expected_new_url
            assert new_route["canonical_url"].split("/")[-2] == original_url.split("/")[-2]
            assert new_route["canonical_url"].split("/")[-1] != original_url.split("/")[-1]
            assert new_route["canonical_url"] != original_url
            new_detail, _ = await batch_detail(client, brand["id"], new_batch["id"])
            assert new_detail["route"] == {
                "id": new_route["route_id"], "url": expected_new_url, "state": "reserved",
            }
            assert new_detail["published_state"] == "unpublished"

    run(check())
