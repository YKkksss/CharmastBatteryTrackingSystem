import asyncio
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import psycopg
import pytest

from app.modules.catalog.legacy_links import resolve_batch_address
from test_batch_links import batch_detail, brand_row, canonical_url, route_path, verify_existing_domain
from test_brand_configuration import BRANDS, brand_client
from test_catalog_entries import create, sample
from test_staff_authentication import database_dsn, run


ALIAS_FIELDS = {
    "id", "original_url", "identity_keys", "evidence_ref", "reason",
    "registered_at", "status", "version",
}
ALIAS_LIST_FIELDS = ALIAS_FIELDS - {"version"}
UNSET = object()


def alias_path(brand_id, batch_id):
    return f"{route_path(brand_id, batch_id)}/aliases"


def alias_body(url, identity_keys=UNSET, evidence_ref="legacy-qr-list", reason="已分发旧码迁移"):
    body = {"legacy_url": url, "evidence_ref": evidence_ref, "reason": reason}
    if identity_keys is not UNSET:
        body["identity_keys"] = identity_keys
    return body


async def add_batch(client, brand_path, variant_id, batch_code):
    return await create(
        client, f"{brand_path}/batches", variant_id=variant_id,
        batch_code=batch_code, manufacture_month="2026-11", usage_class="test",
    )


async def read_route(client, brand_id, batch_id):
    response = await client.get(route_path(brand_id, batch_id))
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert response.headers["etag"] == f'"{data["version"]}"'
    return data, response.headers["etag"]


async def reserve_primary(client, brand_id, batch_id):
    response = await client.put(route_path(brand_id, batch_id), json={})
    assert response.status_code == 201, response.text
    data = response.json()["data"]
    assert response.headers["etag"] == f'"{data["version"]}"'
    assert data["state"] == "reserved"
    return data, response.headers["etag"]


async def post_alias(client, brand_id, batch_id, etag, body, key=None):
    return await client.post(
        alias_path(brand_id, batch_id), json=body,
        headers={"If-Match": etag, "Idempotency-Key": key or uuid4().hex},
    )


def assert_error(response, status_code, code):
    assert response.status_code == status_code, response.text
    assert response.json()["code"] == code, response.text


def brand_audit_count(database_dsn, brand_id):
    with psycopg.connect(database_dsn) as connection:
        return connection.execute(
            "SELECT count(*) FROM public.audit_events WHERE brand_id = %s", (brand_id,),
        ).fetchone()[0]


def add_domain(database_dsn, brand_id, *, pending=False, tls_expires_at=None):
    now = datetime.now(timezone.utc)
    host = f"legacy-{uuid4().hex}.example.test"
    verified = not pending
    expiry = tls_expires_at
    if verified and expiry is None:
        expiry = now + timedelta(days=90)
    with psycopg.connect(database_dsn) as connection:
        row = connection.execute("""
            INSERT INTO public.brand_domains
                (brand_id, host, official_site_url, state, active_for_new_routes,
                 dns_verified_at, tls_verified_at, tls_expires_at)
            VALUES (%s, %s, 'https://example.test', %s, false, %s, %s, %s)
            RETURNING host
        """, (
            brand_id, host, "verified" if verified else "pending",
            now if verified else None, now if verified else None, expiry,
        )).fetchone()
    assert row is not None
    return row[0]


def verify_domain(database_dsn, brand_id, host):
    now = datetime.now(timezone.utc)
    with psycopg.connect(database_dsn) as connection:
        row = connection.execute("""
            UPDATE public.brand_domains
            SET state = 'verified', dns_verified_at = %s, tls_verified_at = %s, tls_expires_at = %s
            WHERE brand_id = %s AND host = %s
            RETURNING id
        """, (now, now, now + timedelta(days=90), brand_id, host)).fetchone()
    assert row is not None


def test_legacy_alias_requires_primary_route_and_verified_domain(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (client, _):
            brand = await brand_row(client, "charmast")
            brand_path = f"{BRANDS}/{brand['id']}"
            _, _, variant = await sample(client, brand_path)
            batch = await add_batch(client, brand_path, variant["id"], "LEG-REQ-01")
            verify_existing_domain(database_dsn, brand["id"])
            legacy_host = add_domain(database_dsn, brand["id"])
            url = (
                f"https://{legacy_host}/legacy/%62attery/"
                "?serial=LEG-REQ-01&lang=en&source=qr&fallback=1&utm_source=box&utm_medium=label"
            )
            before, before_etag = await read_route(client, brand["id"], batch["id"])
            assert before["state"] == "unassigned"
            assert before["legacy_urls"] == []
            rejected = await post_alias(
                client, brand["id"], batch["id"], before_etag, alias_body(url),
            )
            assert_error(rejected, 409, "BATCH_ROUTE_REQUIRED")

            primary, primary_etag = await reserve_primary(client, brand["id"], batch["id"])
            pending_host = add_domain(database_dsn, brand["id"], pending=True)
            pending_url = (
                f"https://{pending_host}/legacy/%62attery/"
                "?serial=LEG-REQ-01&lang=en&source=qr&fallback=1&utm_source=box&utm_medium=label"
            )
            rejected = await post_alias(
                client, brand["id"], batch["id"], primary_etag, alias_body(pending_url),
            )
            assert_error(rejected, 409, "LEGACY_DOMAIN_NOT_VERIFIED")

            expired_host = add_domain(
                database_dsn, brand["id"],
                tls_expires_at=datetime.now(timezone.utc) - timedelta(days=1),
            )
            rejected = await post_alias(
                client, brand["id"], batch["id"], primary_etag,
                alias_body(f"https://{expired_host}/legacy/item?serial=LEG-REQ-01"),
            )
            assert_error(rejected, 409, "LEGACY_DOMAIN_NOT_VERIFIED")

            unchanged, unchanged_etag = await read_route(client, brand["id"], batch["id"])
            assert unchanged_etag == primary_etag
            assert unchanged["version"] == primary["version"]
            assert unchanged["legacy_urls"] == []

            verify_domain(database_dsn, brand["id"], pending_host)
            created = await post_alias(
                client, brand["id"], batch["id"], primary_etag, alias_body(pending_url),
            )
            assert created.status_code == 201, created.text
            data = created.json()["data"]
            assert set(data) == ALIAS_FIELDS
            assert data["original_url"] == pending_url
            assert data["identity_keys"] == ["serial"]
            assert data["evidence_ref"] == "legacy-qr-list"
            assert data["reason"] == "已分发旧码迁移"
            assert data["status"] == "registered"
            assert isinstance(data["version"], int) and data["version"] > 0
            UUID(data["id"])

            after, after_etag = await read_route(client, brand["id"], batch["id"])
            assert after_etag != primary_etag
            assert after_etag == f'"{after["version"]}"'
            assert after["version"] == data["version"]
            assert after["version"] > primary["version"]
            assert after["legacy_urls"] == [pending_url]
            assert after["state"] == "reserved"
            assert after["canonical_url"] == primary["canonical_url"]
            assert after["qr_url"] == primary["qr_url"]
            assert after["publication_id"] is None
            assert after["verified_at"] is None
            assert after["verification_status"] == "not_checked"

    run(check())


def test_shared_legacy_path_selectors_block_other_batch_and_cross_brand(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (client, _):
            brand = await brand_row(client, "charmast")
            brand_path = f"{BRANDS}/{brand['id']}"
            _, _, variant = await sample(client, brand_path)
            first = await add_batch(client, brand_path, variant["id"], "LEG-SHARED-A")
            second = await add_batch(client, brand_path, variant["id"], "LEG-SHARED-B")
            intruder = await add_batch(client, brand_path, variant["id"], "LEG-SHARED-C")
            verify_existing_domain(database_dsn, brand["id"])
            legacy_host = add_domain(database_dsn, brand["id"])
            _, first_etag = await reserve_primary(client, brand["id"], first["id"])
            _, second_etag = await reserve_primary(client, brand["id"], second["id"])
            _, intruder_etag = await reserve_primary(client, brand["id"], intruder["id"])

            first_url = (
                f"https://{legacy_host}/products/%62attery-pack/"
                "?serial=SN-A&utm_source=box&lang=en"
            )
            second_url = (
                f"https://{legacy_host}/products/battery-pack?utm_medium=label&serial=SN-B"
            )
            first_created = await post_alias(
                client, brand["id"], first["id"], first_etag, alias_body(first_url, ["serial"]),
            )
            assert first_created.status_code == 201, first_created.text
            second_created = await post_alias(
                client, brand["id"], second["id"], second_etag, alias_body(second_url, ["serial"]),
            )
            assert second_created.status_code == 201, second_created.text
            first_data = first_created.json()["data"]
            second_data = second_created.json()["data"]
            assert first_data["original_url"] == first_url
            assert second_data["original_url"] == second_url
            assert first_data["identity_keys"] == ["serial"]
            assert second_data["identity_keys"] == ["serial"]

            first_view, _ = await read_route(client, brand["id"], first["id"])
            second_view, _ = await read_route(client, brand["id"], second["id"])
            assert first_view["legacy_urls"] == [first_url]
            assert second_view["legacy_urls"] == [second_url]
            assert first_view["canonical_url"] != second_view["canonical_url"]

            conflict_bodies = [
                alias_body(first_url, ["serial"]),
                alias_body(
                    f"https://{legacy_host}/products/battery-pack?serial=SN-A&utm_campaign=poster",
                ),
                alias_body(
                    f"https://{legacy_host}/products/battery-pack/?utm_source=poster&serial=SN-A",
                    ["serial"],
                ),
                alias_body(
                    f"https://{legacy_host}/products/battery-pack?serial=SN-A&batch=EXTRA",
                    ["serial"],
                ),
            ]
            for body in conflict_bodies:
                rejected = await post_alias(
                    client, brand["id"], intruder["id"], intruder_etag, body,
                )
                assert_error(rejected, 409, "LEGACY_ROUTE_CONFLICT")
            intruder_view, intruder_view_etag = await read_route(
                client, brand["id"], intruder["id"],
            )
            assert intruder_view_etag == intruder_etag
            assert intruder_view["legacy_urls"] == []

            other = await brand_row(client, "szutopia")
            other_path = f"{BRANDS}/{other['id']}"
            _, _, other_variant = await sample(client, other_path)
            other_batch = await add_batch(
                client, other_path, other_variant["id"], "LEG-OTHER-01",
            )
            cross = await client.get(route_path(brand["id"], other_batch["id"]))
            assert cross.status_code == 404, cross.text
            assert cross.json()["code"] == "RESOURCE_NOT_FOUND"
            cross_alias = await post_alias(
                client, brand["id"], other_batch["id"], intruder_etag,
                alias_body(first_url, ["serial"]),
            )
            assert_error(cross_alias, 404, "RESOURCE_NOT_FOUND")

            _, other_host = verify_existing_domain(database_dsn, other["id"])
            first_current, first_current_etag = await read_route(
                client, brand["id"], first["id"],
            )
            foreign = await post_alias(
                client, brand["id"], first["id"], first_current_etag,
                alias_body(
                    f"https://{other_host}/legacy/foreign?serial=SN-FOREIGN", ["serial"],
                ),
            )
            assert_error(foreign, 409, "LEGACY_DOMAIN_NOT_VERIFIED")

            path_only_url = f"https://{legacy_host}/legacy/path-only/{intruder['id']}"
            path_only = await post_alias(
                client, brand["id"], intruder["id"], intruder_etag,
                alias_body(path_only_url, []),
            )
            assert path_only.status_code == 201, path_only.text
            assert path_only.json()["data"]["identity_keys"] == []
            rejected = await post_alias(
                client, brand["id"], first["id"], first_current_etag,
                alias_body(f"{path_only_url}?serial=OTHER", []),
            )
            assert_error(rejected, 409, "LEGACY_ROUTE_CONFLICT")
            first_final, _ = await read_route(client, brand["id"], first["id"])
            assert first_final["legacy_urls"] == [first_url]
            assert first_final["version"] == first_current["version"]

    run(check())


def test_alias_registration_version_replay_audit_and_listing(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (client, _):
            brand = await brand_row(client, "charmast")
            brand_path = f"{BRANDS}/{brand['id']}"
            _, _, variant = await sample(client, brand_path)
            batch = await add_batch(client, brand_path, variant["id"], "LEG-VERSION-01")
            verify_existing_domain(database_dsn, brand["id"])
            legacy_host = add_domain(database_dsn, brand["id"])
            primary, primary_etag = await reserve_primary(client, brand["id"], batch["id"])
            stale = f'"{primary["version"] - 1}"'
            before_audit = brand_audit_count(database_dsn, brand["id"])
            first_url = f"https://{legacy_host}/legacy/versioned-one?serial=V-1"
            second_url = f"https://{legacy_host}/legacy/versioned-two?serial=V-2"
            first_body = alias_body(first_url, ["serial"])

            stale_attempt = await post_alias(
                client, brand["id"], batch["id"], stale, first_body,
            )
            assert_error(stale_attempt, 412, "VERSION_MISMATCH")
            assert brand_audit_count(database_dsn, brand["id"]) == before_audit

            first_key = uuid4().hex
            created = await post_alias(
                client, brand["id"], batch["id"], primary_etag, first_body, first_key,
            )
            assert created.status_code == 201, created.text
            first_data = created.json()["data"]
            assert set(first_data) == ALIAS_FIELDS
            assert first_data["original_url"] == first_url
            assert first_data["identity_keys"] == ["serial"]
            assert first_data["status"] == "registered"
            assert brand_audit_count(database_dsn, brand["id"]) == before_audit + 1

            first_view, first_view_etag = await read_route(
                client, brand["id"], batch["id"],
            )
            assert first_view_etag != primary_etag
            assert first_view_etag == f'"{first_view["version"]}"'
            assert first_data["version"] == first_view["version"]
            assert first_view["legacy_urls"] == [first_url]

            replay = await post_alias(
                client, brand["id"], batch["id"], primary_etag, first_body, first_key,
            )
            assert replay.status_code == 200, replay.text
            assert replay.json()["data"] == first_data
            assert brand_audit_count(database_dsn, brand["id"]) == before_audit + 1
            unchanged, unchanged_etag = await read_route(
                client, brand["id"], batch["id"],
            )
            assert unchanged_etag == first_view_etag
            assert unchanged["version"] == first_view["version"]

            conflict = await post_alias(
                client, brand["id"], batch["id"], first_view_etag,
                alias_body(second_url, ["serial"]), first_key,
            )
            assert_error(conflict, 409, "IDEMPOTENCY_CONFLICT")
            assert brand_audit_count(database_dsn, brand["id"]) == before_audit + 1

            stale_key = uuid4().hex
            stale_second = await post_alias(
                client, brand["id"], batch["id"], stale,
                alias_body(second_url, ["serial"]), stale_key,
            )
            assert_error(stale_second, 412, "VERSION_MISMATCH")
            second_key = uuid4().hex
            second_created = await post_alias(
                client, brand["id"], batch["id"], first_view_etag,
                alias_body(second_url, ["serial"]), second_key,
            )
            assert second_created.status_code == 201, second_created.text
            second_data = second_created.json()["data"]
            assert set(second_data) == ALIAS_FIELDS
            assert second_data["original_url"] == second_url
            assert second_data["identity_keys"] == ["serial"]
            assert brand_audit_count(database_dsn, brand["id"]) == before_audit + 2

            second_view, second_view_etag = await read_route(
                client, brand["id"], batch["id"],
            )
            assert second_view_etag != first_view_etag
            assert second_data["version"] == second_view["version"]
            assert second_view["version"] > first_view["version"]
            assert set(second_view["legacy_urls"]) == {first_url, second_url}

            second_replay = await post_alias(
                client, brand["id"], batch["id"], first_view_etag,
                alias_body(second_url, ["serial"]), second_key,
            )
            assert second_replay.status_code == 200, second_replay.text
            assert second_replay.json()["data"] == second_data
            assert brand_audit_count(database_dsn, brand["id"]) == before_audit + 2
            final, final_etag = await read_route(client, brand["id"], batch["id"])
            assert final_etag == second_view_etag
            assert final["version"] == second_view["version"]

            list_path = alias_path(brand["id"], batch["id"])
            listing = await client.get(
                list_path, params={"page": 1, "page_size": 20},
            )
            assert listing.status_code == 200, listing.text
            listing_data = listing.json()["data"]
            assert set(listing_data) == {"items", "total", "page", "page_size"}
            assert listing_data["page"] == 1
            assert listing_data["page_size"] == 20
            assert listing_data["total"] == 2
            assert len(listing_data["items"]) == 2
            by_url = {item["original_url"]: item for item in listing_data["items"]}
            assert set(by_url) == {first_url, second_url}
            for url, expected in ((first_url, first_data), (second_url, second_data)):
                item = by_url[url]
                assert set(item) == ALIAS_LIST_FIELDS
                assert item["id"] == expected["id"]
                assert item["identity_keys"] == expected["identity_keys"]
                assert item["evidence_ref"] == expected["evidence_ref"]
                assert item["reason"] == expected["reason"]
                assert item["status"] == "registered"
                assert isinstance(item["registered_at"], str) and item["registered_at"]

            second_page = await client.get(
                list_path, params={"page": 2, "page_size": 20},
            )
            assert second_page.status_code == 200, second_page.text
            assert second_page.json()["data"]["items"] == []
            assert second_page.json()["data"]["total"] == 2
            anonymous = await client.get(list_path, headers={"Cookie": ""})
            assert anonymous.status_code == 401

    run(check())


def test_alias_validation_rejects_invalid_url_keys_and_fields(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (client, _):
            brand = await brand_row(client, "charmast")
            brand_path = f"{BRANDS}/{brand['id']}"
            _, _, variant = await sample(client, brand_path)
            batch = await add_batch(client, brand_path, variant["id"], "LEG-VALIDATE-01")
            verify_existing_domain(database_dsn, brand["id"])
            legacy_host = add_domain(database_dsn, brand["id"])
            _, etag = await reserve_primary(client, brand["id"], batch["id"])
            before_audit = brand_audit_count(database_dsn, brand["id"])
            valid_url = f"https://{legacy_host}/legacy/validation?serial=V-1"
            cases = [
                alias_body(f"http://{legacy_host}/legacy/validation?serial=V-1"),
                alias_body(
                    f"https://{legacy_host}/legacy/validation?serial=&utm_source=x",
                    ["serial"],
                ),
                alias_body(
                    f"https://{legacy_host}/legacy/validation?serial=A&serial=B",
                    ["serial"],
                ),
                alias_body(valid_url, ["ser ial"]),
                {
                    **alias_body(valid_url, ["serial"]),
                    "unexpected": "value",
                },
                {
                    "legacy_url": valid_url,
                    "reason": "缺少证据编号",
                },
                {
                    **alias_body(valid_url),
                    "identity_keys": "serial",
                },
            ]
            for body in cases:
                rejected = await post_alias(
                    client, brand["id"], batch["id"], etag, body,
                )
                assert_error(rejected, 422, "VALIDATION_FAILED")
            after, after_etag = await read_route(client, brand["id"], batch["id"])
            assert after_etag == etag
            assert after["legacy_urls"] == []
            assert brand_audit_count(database_dsn, brand["id"]) == before_audit

    run(check())


def test_public_resolver_returns_unique_batch_and_none_for_unknown_or_ambiguous(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (client, _):
            brand = await brand_row(client, "charmast")
            brand_path = f"{BRANDS}/{brand['id']}"
            model_path, _, variant = await sample(client, brand_path)
            first = await add_batch(client, brand_path, variant["id"], "LEG-RESOLVE-A")
            second = await add_batch(client, brand_path, variant["id"], "LEG-RESOLVE-B")
            verify_existing_domain(database_dsn, brand["id"])
            legacy_host = add_domain(database_dsn, brand["id"])
            _, first_etag = await reserve_primary(client, brand["id"], first["id"])
            _, second_etag = await reserve_primary(client, brand["id"], second["id"])
            first_url = (
                f"https://{legacy_host}/products/%62attery-pack/"
                "?serial=R-A&utm_source=box"
            )
            second_url = (
                f"https://{legacy_host}/products/battery-pack?utm_medium=label&serial=R-B"
            )
            first_created = await post_alias(
                client, brand["id"], first["id"], first_etag, alias_body(first_url, ["serial"]),
            )
            assert first_created.status_code == 201, first_created.text
            second_created = await post_alias(
                client, brand["id"], second["id"], second_etag, alias_body(second_url, ["serial"]),
            )
            assert second_created.status_code == 201, second_created.text

            _, batch_etag = await batch_detail(client, brand["id"], first["id"])
            renamed = await client.patch(
                f"{brand_path}/batches/{first['id']}", headers={"If-Match": batch_etag},
                json={"batch_code": "LEG-RENAMED"},
            )
            assert renamed.status_code == 200, renamed.text
            for path, change in [
                (model_path, {"brand_model": "迁移后型号"}),
                (f"{model_path}/variants/{variant['id']}", {"color_name": "石墨灰"}),
            ]:
                entry = await client.get(path)
                changed = await client.patch(path, headers={"If-Match": entry.headers["etag"]}, json=change)
                assert changed.status_code == 200, changed.text
            recreated = await add_batch(client, brand_path, variant["id"], "LEG-RESOLVE-A")
            assert recreated["id"] != first["id"]
            original, _ = await read_route(client, brand["id"], first["id"])
            assert original["legacy_urls"] == [first_url]

            alias_id = first_created.json()["data"]["id"]
            with pytest.raises(psycopg.errors.CheckViolation), psycopg.connect(database_dsn) as connection:
                connection.execute("UPDATE public.legacy_qr_routes SET reason='改写凭据' WHERE id=%s", (alias_id,))
            with pytest.raises(psycopg.errors.CheckViolation), psycopg.connect(database_dsn) as connection:
                connection.execute("DELETE FROM public.legacy_qr_routes WHERE id=%s", (alias_id,))

            async def resolve_target(host, target):
                async with await psycopg.AsyncConnection.connect(database_dsn) as connection:
                    return await resolve_batch_address(connection, host, target)

            first_match = await resolve_target(
                legacy_host, "/products/battery-pack?serial=R-A&utm_source=poster",
            )
            assert isinstance(first_match, dict)
            assert first_match["batch_id"] == UUID(first["id"])
            equivalent = await resolve_target(
                legacy_host,
                "/products/%62attery-pack/?utm_campaign=poster&lang=en&serial=R-A&utm_medium",
            )
            assert isinstance(equivalent, dict)
            assert equivalent["batch_id"] == UUID(first["id"])
            second_match = await resolve_target(
                legacy_host, "/products/battery-pack?serial=R-B",
            )
            assert isinstance(second_match, dict)
            assert second_match["batch_id"] == UUID(second["id"])
            assert await resolve_target(
                legacy_host, "/products/battery-pack?serial=R-UNKNOWN",
            ) is None
            assert await resolve_target(legacy_host, "/products/battery-pack") is None
            assert await resolve_target(legacy_host, "/products/battery-pack?serial=R-A&serial=R-B") is None
            assert await resolve_target(
                f"unknown-{uuid4().hex}.example.test",
                "/products/battery-pack?serial=R-A",
            ) is None

    run(check())


def test_canonical_and_legacy_writers_share_guard(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (client, _):
            brand_id = (await brand_row(client, "charmast"))["id"]
            brand_path = f"{BRANDS}/{brand_id}"
            _, model, variant = await sample(client, brand_path)
            _, host = verify_existing_domain(database_dsn, brand_id)
            first = await add_batch(client, brand_path, variant["id"], "LEG-RACE-A")
            second = await add_batch(client, brand_path, variant["id"], "LEG-RACE-B")
            _, etag = await reserve_primary(client, brand_id, first["id"])
            target = urlsplit(canonical_url(database_dsn, host, second["id"])).path
            registration, primary = await asyncio.gather(
                post_alias(client, brand_id, first["id"], etag, alias_body(f"https://{host}{target}/")),
                client.put(route_path(brand_id, second["id"]), json={}),
            )
            assert {registration.status_code, primary.status_code} == {201, 409}, (registration.text, primary.text)
            alias_won = registration.status_code == 201
            expected = first if alias_won else second
            async with await psycopg.AsyncConnection.connect(database_dsn) as connection:
                matching = await resolve_batch_address(connection, host, target + "?lang=de")
                assert matching and matching["batch_id"] == UUID(expected["id"])
                assert matching["matched_by"] == ("legacy" if alias_won else "primary")

            collection = await client.get(alias_path(brand_id, first["id"]))
            assert collection.status_code == 200, collection.text
            assert collection.json()["data"]["total"] == int(alias_won)

    run(check())
