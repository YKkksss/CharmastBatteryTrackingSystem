from dataclasses import replace
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import httpx
import psycopg
from psycopg.types.json import Jsonb

from app.config import read_settings
from app.main import create_app
from app.modules.auth.repository import StaffSession
from app.modules.auth.routes import require_staff
from test_batch_links import brand_row, route_path, verify_existing_domain
from test_brand_configuration import BRANDS, brand_client
from test_catalog_entries import create, sample
from test_staff_authentication import ORIGIN, TEST_DATABASE, database_dsn, run


AUDIT = "/api/v1/audit-events"


async def make_batch(client, brand_path, variant, code, usage="test"):
    return await create(
        client, f"{brand_path}/batches", variant_id=variant["id"],
        batch_code=code, manufacture_month="2026-12", usage_class=usage,
    )


async def reserve_address(client, brand, batch):
    response = await client.put(route_path(brand["id"], batch["id"]), json={})
    assert response.status_code == 201, response.text
    return response.json()["data"], response.headers["etag"]


async def delete_preview(client, batch_path):
    response = await client.get(f"{batch_path}/delete-test")
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert response.headers["etag"] == f'"{data["version"]}"'
    return data, response.headers["etag"]


async def remove_batch(client, batch_path, etag, *, key=None, reason="测试台账已核对", confirm=True):
    return await client.post(
        f"{batch_path}/delete-test", json={"confirm_delete": confirm, "reason": reason},
        headers={"Idempotency-Key": key or uuid4().hex, "If-Match": etag},
    )


async def audit_page(client, **params):
    response = await client.get(AUDIT, params=params)
    assert response.status_code == 200, response.text
    return response.json()["data"]


def test_delete_confirmation_refresh_and_address_retention(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (client, user_id):
            brand = await brand_row(client, "charmast")
            brand_path = f"{BRANDS}/{brand['id']}"
            model_path, _, variant = await sample(client, brand_path)
            verify_existing_domain(database_dsn, brand["id"])
            batch = await make_batch(client, brand_path, variant, "DELETE-ME")
            batch_path = f"{brand_path}/batches/{batch['id']}"
            route, _ = await reserve_address(client, brand, batch)
            initial, etag = await delete_preview(client, batch_path)
            assert initial["eligible"] and initial["has_reserved_address"]
            assert initial["batch"]["canonical_url"] == route["canonical_url"]

            invalid = await remove_batch(client, batch_path, etag, confirm=1)
            assert invalid.status_code == 422
            unchanged, _ = await delete_preview(client, batch_path)
            assert unchanged == initial

            model = await client.get(model_path)
            changed = await client.patch(
                model_path, json={"brand_model": "最新型号"},
                headers={"If-Match": model.headers["etag"]},
            )
            assert changed.status_code == 200, changed.text
            stale = await remove_batch(client, batch_path, etag)
            assert stale.status_code == 412
            latest, latest_etag = await delete_preview(client, batch_path)
            assert latest["version"] == initial["version"] + 1
            assert latest["batch"]["brand_model"] == "最新型号"

            key = uuid4().hex
            removed = await remove_batch(client, batch_path, latest_etag, key=key)
            assert removed.status_code == 204 and not removed.content
            assert (await remove_batch(client, batch_path, latest_etag, key=key)).status_code == 204
            changed_key_input = await remove_batch(client, batch_path, latest_etag, key=key, reason="不同的原因")
            assert changed_key_input.status_code == 409
            assert changed_key_input.json()["code"] == "IDEMPOTENCY_CONFLICT"
            assert (await client.get(batch_path)).status_code == 404
            assert (await remove_batch(client, batch_path, latest_etag)).status_code == 404

            with psycopg.connect(database_dsn) as connection:
                kept = connection.execute("""
                    SELECT b.status, r.id, r.state, s.draft_revision_id
                    FROM public.production_batches b
                    JOIN public.batch_routes r ON r.brand_id = b.brand_id AND r.batch_id = b.id
                    JOIN public.content_subjects s ON s.brand_id = b.brand_id AND s.batch_id = b.id
                    WHERE b.id = %s
                """, (batch["id"],)).fetchone()
            assert (kept[0], str(kept[1]), kept[2]) == ("deleted_test", route["route_id"], "tombstone")
            assert kept[3] is not None
            fresh_batch = await make_batch(client, brand_path, variant, "DELETE-ME")
            all_batches = await client.get("/api/v1/catalog/batches", params={"q": "delete-me"})
            assert all_batches.status_code == 200, all_batches.text
            data = all_batches.json()["data"]
            assert data["total"] == 1 and data["items"][0]["id"] == fresh_batch["id"]
            fresh_route, _ = await reserve_address(client, brand, fresh_batch)
            assert fresh_route["canonical_url"] != route["canonical_url"]

            events = await audit_page(client, object_id=batch["id"], action="batch_delete_test", outcome="success")
            assert events["total"] == 1
            event = events["items"][0]
            assert event["actor"]["id"] == str(user_id)
            result = await client.get(f"{AUDIT}/{event['id']}")
            assert result.status_code == 200
            detail = result.json()["data"]
            assert detail["reason"] == "测试台账已核对"
            assert set(detail) == set(event) | {"reason", "correlation_id", "field_changes", "metadata"}
            assert detail["field_changes"] == [{
                "path": ["status"], "before": {"present": True, "value": "active"},
                "after": {"present": True, "value": "deleted_test"},
            }]

    run(check())


def test_delete_refuses_protected_batches_and_records_blocked_outcomes(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (client, _):
            brand = await brand_row(client, "charmast")
            brand_path = f"{BRANDS}/{brand['id']}"
            _, _, variant = await sample(client, brand_path)
            _, host = verify_existing_domain(database_dsn, brand["id"])
            for rule in ("production_batch", "published_batch", "issued_qr", "legacy_address"):
                batch = await make_batch(
                    client, brand_path, variant, rule,
                    usage="production" if rule == "production_batch" else "test",
                )
                if rule != "production_batch":
                    route, route_etag = await reserve_address(client, brand, batch)
                    if rule == "legacy_address":
                        response = await client.post(
                            route_path(brand["id"], batch["id"]) + "/aliases",
                            headers={"If-Match": route_etag, "Idempotency-Key": uuid4().hex},
                            json={"legacy_url": f"https://{host}/old/001", "evidence_ref": "码样", "reason": "维护旧码"},
                        )
                        assert response.status_code == 201, response.text
                    else:
                        with psycopg.connect(database_dsn) as connection:
                            if rule == "published_batch":
                                connection.execute("UPDATE public.batch_routes SET state = 'serving' WHERE id = %s",
                                                   (route["route_id"],))
                                connection.execute("""
                                    UPDATE public.batch_routes SET state = 'reserved', ever_served = false WHERE id = %s
                                """, (route["route_id"],))
                            else:
                                connection.execute("""
                                    UPDATE public.batch_routes SET issued_at = CURRENT_TIMESTAMP WHERE id = %s
                                """, (route["route_id"],))
                path = f"{brand_path}/batches/{batch['id']}"
                preview, etag = await delete_preview(client, path)
                assert not preview["eligible"] and preview["blocker"] == rule
                rejected = await remove_batch(client, path, etag)
                assert rejected.status_code == 409
                assert rejected.json()["details"]["blocker"] == rule
                assert (await client.get(path)).status_code == 200
            blocked = await audit_page(client, action="batch_delete_test", outcome="blocked")
            assert blocked["total"] == 4

    run(check())


def test_staff_audit_reads_across_brands_excluding_security_events(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (client, user_id):
            batches = []
            for code in ("charmast", "veger"):
                brand = await brand_row(client, code)
                brand_path = f"{BRANDS}/{brand['id']}"
                _, _, variant = await sample(client, brand_path)
                batch = await make_batch(client, brand_path, variant, "SHARED-01")
                batches.append((brand, batch))
            first_brand, first_batch = batches[0]
            first_path = f"{BRANDS}/{first_brand['id']}/batches/{first_batch['id']}"
            _, etag = await delete_preview(client, first_path)
            pending = await audit_page(client, action="batch_create")
            expected = {brand["id"] for brand, _ in batches}
            assert {item["brand_id"] for item in pending["items"]} == expected
            event = next(item for item in pending["items"] if item["brand_id"] == first_brand["id"])
            start = datetime.fromisoformat(event["occurred_at"])
            lower = start.astimezone(timezone(timedelta(hours=8)))
            upper = start + timedelta(seconds=1)
            filtered = await audit_page(
                client, brand_id=first_brand["id"], actor_id=user_id, object_id=first_batch["id"],
                object_kind="production_batches", outcome="success", action="batch_create",
                **{"from": lower.isoformat(), "to": upper.isoformat(), "page_size": 10},
            )
            assert filtered["items"] == [event]
            partial = await audit_page(
                client, actor_id_contains=str(user_id)[:12].upper(), object_id_contains=first_batch["id"][8:18],
                action="batch_create",
            )
            assert partial["items"] == [event]
            assert (await audit_page(client, actor_id_contains="no-matching-id"))["total"] == 0
            assert (await audit_page(client, object_id=first_batch["id"], to=start.isoformat()))["total"] == 0
            assert (await client.get(AUDIT, params={"action": "batch_create\x00"})).status_code == 422
            assert (await client.get(AUDIT, params={"from": "2026-12-03T08:00:00"})).status_code == 422

            with psycopg.connect(database_dsn) as connection:
                security_id = connection.execute("""
                    SELECT id FROM public.audit_events WHERE object_kind = 'user_session' LIMIT 1
                """).fetchone()[0]
                permissions_id = connection.execute("""
                    INSERT INTO public.audit_events
                        (actor_id, actor_kind, actor_snapshot, object_kind, object_id, action, outcome, changes, correlation_id)
                    VALUES (%s, 'employee', '品牌管理员', 'app_user', %s, 'member_permissions_update', 'success', %s, %s)
                    RETURNING id
                """, (user_id, str(uuid4()), Jsonb({
                    "before": {"permissions": [], "password_hash": "sensitive"},
                    "after": {"permissions": ["model.create"], "password_hash": "hidden"},
                    "secret": "hidden",
                }), uuid4())).fetchone()[0]
            assert (await client.get(f"{AUDIT}/{security_id}")).status_code == 404
            assert (await client.get(f"{AUDIT}/{permissions_id}")).status_code == 404
            assert (await client.get(f"{AUDIT}/{event['id']}", params={"scope": "security"})).status_code == 404
            by_name = await audit_page(client, scope="security", action="member_permissions_update", actor_name_contains="管理员")
            assert [item["id"] for item in by_name["items"]] == [str(permissions_id)]
            security_detail = await client.get(f"{AUDIT}/{permissions_id}", params={"scope": "security"})
            assert security_detail.status_code == 200
            assert security_detail.json()["data"]["field_changes"] == [{
                "path": ["permissions"], "before": {"present": True, "value": []},
                "after": {"present": True, "value": ["新建型号"]},
            }]
            assert "password_hash" not in security_detail.text and "hidden" not in security_detail.text

            now = datetime.now(timezone.utc)
            editor = StaffSession(
                id=uuid4(), user_id=uuid4(), username="editor", display_name="维护专员",
                role="editor", status="active", auth_version=1, created_at=now,
                last_seen_at=now, expires_at=now + timedelta(hours=1), mfa_verified_at=None,
            )
            app = create_app(replace(read_settings({"DATABASE_URL": TEST_DATABASE}), database_url=database_dsn))
            async with app.router.lifespan_context(app):
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as staff:
                    assert (await staff.get(AUDIT)).status_code == 401
                    app.dependency_overrides[require_staff] = lambda: editor
                    report = await audit_page(staff, action="batch_create")
                    assert {item["brand_id"] for item in report["items"]} == expected
                    assert (await staff.get(AUDIT, params={"scope": "security"})).status_code == 403
                    assert (await staff.get(f"{AUDIT}/{permissions_id}", params={"scope": "security"})).status_code == 403
                    assert (await remove_batch(staff, first_path, etag)).status_code == 403

    run(check())


def test_audit_displays_values_of_recorded_content_versions(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (client, _):
            brand = await brand_row(client, "charmast")
            brand_path = f"{BRANDS}/{brand['id']}"
            model_path, _, variant = await sample(client, brand_path)
            batch = await make_batch(client, brand_path, variant, "DIFF-01")
            batch_path = f"{brand_path}/batches/{batch['id']}"
            section = {"title": "警告", "groups": {"warnings": [
                {"id": str(uuid4()), "values": {"text": "保持干燥"}, "visible": True},
            ]}}
            for object_path, action in ((model_path, "model_content_update"), (batch_path, "batch_content_update")):
                path = f"{object_path}/draft/content"
                draft = await client.get(path)
                assert draft.status_code == 200, draft.text
                values = []
                for capacity in ("3 Ah", "4 Ah", "5 Ah"):
                    draft = await client.put(path, headers={"If-Match": draft.headers["etag"]}, json={
                        "locale": "zh-CN", "basic_info": {"rated_capacity": capacity},
                        "content": {"sections": {"safety": section}}, "attachments": [],
                    })
                    assert draft.status_code == 200, draft.text
                    if capacity == "4 Ah":
                        audit = await audit_page(client, object_id=object_path.rsplit("/", 1)[-1], action=action)
                        values = audit["items"]
                detail = await client.get(f"{AUDIT}/{values[0]['id']}")
                assert detail.status_code == 200, detail.text
                assert detail.json()["data"]["field_changes"] == [{
                    "path": ["basic_info", "rated_capacity"],
                    "before": {"present": True, "value": "3 Ah"},
                    "after": {"present": True, "value": "4 Ah"},
                }]

    run(check())
