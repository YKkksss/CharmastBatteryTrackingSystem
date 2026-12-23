from asyncio import gather
from contextlib import AsyncExitStack
from dataclasses import replace
from uuid import uuid4

import httpx
import psycopg

from test_batch_delete_and_audit import reserve_address
from test_batch_links import brand_row, verify_existing_domain
from test_batch_publication import publication_batch, read_preview, submit
from test_brand_configuration import BRANDS
from test_catalog_entries import sample
from test_catalog_operation_permissions import catalog_users, login
from test_file_library import config
from test_staff_authentication import ORIGIN, database_dsn, run


REVIEWS = "/api/v1/batch-reviews"


async def other_admin(client, transport, stack, username):
    password = f"test-{uuid4().hex[:24]}"
    response = await client.post("/api/v1/team/users", json={"username": username, "password": password, "role": "admin"})
    assert response.status_code == 201, response.text
    reviewer = await stack.enter_async_context(httpx.AsyncClient(transport=transport, base_url=ORIGIN))
    await login(reviewer, username, password)
    return reviewer


async def send_review(client, path, preview, key=None):
    return await client.post(f"{path}/reviews", headers={
        "Idempotency-Key": key or uuid4().hex, "If-Match": f'"{preview["draft_version"]}"',
    }, json={"preview_digest": preview["preview_digest"]})


async def decide(client, review_id, **payload):
    return await client.post(f"{REVIEWS}/{review_id}/decision", json=payload)


async def review_audit_records(client, object_id, *actions):
    records = []
    for action in actions:
        response = await client.get("/api/v1/audit-events", params={"object_id": object_id, "action": action})
        assert response.status_code == 200, response.text
        for event in response.json()["data"]["items"]:
            detail = await client.get(f"/api/v1/audit-events/{event['id']}")
            assert detail.status_code == 200, detail.text
            record = detail.json()["data"]
            assert record["review"] == event["review"]
            records.append(record)
    return records


async def initialize_batch(admin, database_dsn):
    brand = await brand_row(admin, "charmast")
    _, _, variant = await sample(admin, f"{BRANDS}/{brand['id']}")
    batch, path = await publication_batch(admin, brand, variant, "REVIEW-QA", basic={"rated_voltage": "3.7 V"})
    verify_existing_domain(database_dsn, brand["id"])
    _, _ = await reserve_address(admin, brand, batch)
    return brand, batch, path


def test_formal_review_freezes_material_blocks_self_review_and_decides_once(database_dsn, tmp_path):
    async def check():
        settings = replace(config(tmp_path), emergency_publication_languages={"charmast": ("en",)},
                           publication_review_required=True)
        async with catalog_users(database_dsn, settings, super_admin=True) as (creator, editor, editor_id), AsyncExitStack() as stack:
            approver = await other_admin(creator, creator._transport, stack, "review-approver")
            second = await other_admin(creator, creator._transport, stack, "review-second")
            brand, batch, path = await initialize_batch(creator, database_dsn)
            preview = await read_preview(editor, path)
            assert preview["blockers"] == []
            premature = await submit(creator, path, preview)
            assert premature.status_code == 409, premature.text
            key = uuid4().hex
            submitted = await send_review(editor, path, preview, key)
            assert submitted.status_code == 201, submitted.text
            review = submitted.json()["data"]
            identifier = review["id"]
            assert review["status"] == "pending" and review["current"] is None
            assert review["submitted"]["basic_info"] == [{"key": "rated_voltage", "value": "3.7 V"}]
            assert review["submitted"]["source_data"] and review["submitted"]["draft_version"] == preview["draft_version"]
            assert editor_id in {person["id"] for person in review["participants"]}
            assert (await send_review(editor, path, preview, key)).json()["data"]["id"] == identifier
            assert (await send_review(editor, path, preview)).json()["code"] == "BATCH_REVIEW_PENDING"
            assert (await editor.get(f"{path}/reviews/latest")).json()["data"]["id"] == identifier
            assert (await editor.get(path)).json()["data"]["draft_state"] == "pending_review"
            assert (await approver.get(REVIEWS, params={"q": "review-qa", "status": "pending"})).json()["data"]["total"] == 1
            assert (await approver.get(REVIEWS, params={"mine": True})).json()["data"]["items"] == []

            batch_row = await editor.get(path)
            blocked = await editor.patch(path, headers={"If-Match": batch_row.headers["ETag"]}, json={"batch_code": "CANNOT-CHANGE"})
            assert (blocked.status_code, blocked.json()["code"]) == (409, "BATCH_REVIEW_PENDING"), blocked.text
            blocked_colors = await editor.patch(
                path, headers={"If-Match": batch_row.headers["ETag"]}, json={"variant_ids": []},
            )
            assert (blocked_colors.status_code, blocked_colors.json()["code"]) == (409, "BATCH_REVIEW_PENDING")
            assert (await decide(editor, identifier, decision="approve")).status_code == 403
            assert (await creator.get(f"{REVIEWS}/{identifier}")).json()["data"]["decision_blocker"] == "self_review"
            assert (await decide(creator, identifier, decision="approve")).status_code == 403

            profile = f"{BRANDS}/{brand['id']}/profile-draft"
            profile_before = await creator.get(profile)
            changed = await creator.patch(profile, headers={"If-Match": profile_before.headers["ETag"]},
                                          json={"primary_color": "#2466AA"})
            assert changed.status_code == 200, changed.text
            frozen = (await approver.get(f"{REVIEWS}/{identifier}")).json()["data"]
            assert frozen["submitted"] == review["submitted"] and frozen["can_decide"]
            conflict = await decide(approver, identifier, decision="approve", current_confirmation_id=str(uuid4()))
            assert (conflict.status_code, conflict.json()["code"]) == (409, "BATCH_REVIEW_CURRENT_CHANGED")

            responses = await gather(decide(approver, identifier, decision="approve", current_confirmation_id=None),
                                     decide(second, identifier, decision="approve", current_confirmation_id=None))
            assert sorted(response.status_code for response in responses) == [200, 409], [item.text for item in responses]
            approved = next(response.json()["data"] for response in responses if response.status_code == 200)
            assert approved["status"] == "approved" and approved["publication"]["job"]["state"] == "queued"
            sent, accepted = await review_audit_records(
                approver, batch["id"], "batch_review_submit", "batch_review_approve",
            )
            assert sent["review"]["stage"] == "submitted" and accepted["review"]["stage"] == "approved"
            for event in (sent, accepted):
                assert event["metadata"]["review_id"] == identifier
                assert event["metadata"]["submitted_by"] == editor_id
                assert event["review"]["submitted_name"] == sent["actor"]["name"]
                assert event["review"]["model_name"] == preview["identity"]["model"]
                assert event["review"]["batch_code"] == "REVIEW-QA"
            assert accepted["metadata"]["decided_by"] == approved["decided_by"] == accepted["actor"]["id"]
            assert accepted["metadata"]["decided_name"] == approved["decided_name"]
            with psycopg.connect(database_dsn) as database:
                record = database.execute("""
                    SELECT c.review_data, c.publication_job_id FROM public.emergency_publication_confirmations c
                    WHERE c.id = %s AND c.batch_id = %s
                """, (approved["confirmation_id"], batch["id"])).fetchone()
                assert record[0]["brand_theme"]["primary_color"] == preview["brand_theme"]["primary_color"]
                assert record[0]["public_url"] == preview["public_url"]
                assert str(record[1]) == approved["publication"]["job"]["job_id"]
                assert database.execute("SELECT count(*) FROM public.background_jobs").fetchone()[0] == 1

    run(check())


def test_return_reopens_draft_and_retains_participants_on_resubmission(database_dsn, tmp_path):
    async def check():
        settings = replace(config(tmp_path), emergency_publication_languages={"charmast": ("en",)},
                           publication_review_required=True)
        async with catalog_users(database_dsn, settings, super_admin=True) as (creator, editor, editor_id), AsyncExitStack() as stack:
            approver = await other_admin(creator, creator._transport, stack, "review-returner")
            _, original_batch, path = await initialize_batch(creator, database_dsn)
            original = await read_preview(editor, path)
            created = await send_review(editor, path, original)
            assert created.status_code == 201, created.text
            review_id = created.json()["data"]["id"]
            assert (await decide(approver, review_id, decision="return")).status_code == 422
            returned = await decide(approver, review_id, decision="return", reason="请复核额定电压")
            assert returned.status_code == 200, returned.text
            assert returned.json()["data"]["decision_reason"] == "请复核额定电压"
            event, = await review_audit_records(approver, original_batch["id"], "batch_review_return")
            assert event["review"]["stage"] == "returned"
            assert event["metadata"]["review_id"] == review_id and event["metadata"]["submitted_by"] == editor_id
            assert event["metadata"]["decided_by"] == event["actor"]["id"] and event["reason"] == "请复核额定电压"
            batch = await creator.get(path)
            assert batch.json()["data"]["draft_state"] == "returned"
            changed = await creator.patch(path, headers={"If-Match": batch.headers["ETag"]}, json={
                "basic_info": {"rated_voltage": "3.8 V"},
            })
            assert changed.status_code == 200, changed.text
            resubmitted = await send_review(creator, path, await read_preview(creator, path))
            assert resubmitted.status_code == 201, resubmitted.text
            reopened = resubmitted.json()["data"]
            assert reopened["id"] != review_id and editor_id in {person["id"] for person in reopened["participants"]}
            historical = (await creator.get(f"{REVIEWS}/{review_id}")).json()["data"]
            assert historical["submitted"]["basic_info"] == [{"key": "rated_voltage", "value": "3.7 V"}]
            assert reopened["submitted"]["basic_info"] == [{"key": "rated_voltage", "value": "3.8 V"}]

            member = f"/api/v1/team/users/{editor_id}"
            version = (await creator.get(f"{member}/permissions")).json()["data"]["version"]
            promoted = await creator.patch(f"{member}/access", json={"version": version, "role": "admin", "status": "active"})
            assert promoted.status_code == 200, promoted.text
            password = f"test-{uuid4().hex[:24]}"
            assert (await creator.post(f"{member}/reset-password", json={"password": password})).status_code == 204
            await login(editor, "catalog-editor", password)
            assert (await editor.get(f"{REVIEWS}/{reopened['id']}")).json()["data"]["decision_blocker"] == "self_review"
            assert (await decide(editor, reopened["id"], decision="approve")).status_code == 403

    run(check())
