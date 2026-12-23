from asyncio import gather
from contextlib import AsyncExitStack
from dataclasses import replace
from functools import partial
from os import name
from urllib.parse import urlsplit

import psycopg
import pytest

from app.modules.catalog import publication_verification
from app.modules.catalog.model_qr_publication import MODEL_QR_PUBLISH, publish_model_qr
from app.modules.catalog.publication_store import ModelQrReleaseRoute, current_release
from app.worker import run_one
from scan_translation_fixtures import fill_qr_test_translations
from test_batch_attachments import attachment, upload_file
from test_batch_links import brand_row, verify_existing_domain
from test_batch_reviews import other_admin
from test_brand_configuration import BRANDS
from test_brand_scan_templates import create_code, version
from test_catalog_entries import create
from test_catalog_operation_permissions import catalog_users, grant
from test_file_library import config, png_bytes
from test_staff_authentication import database_dsn, run


REVIEWS = "/api/v1/model-qr-reviews"


async def prepare(admin, dsn):
    brand = await brand_row(admin, "charmast")
    verify_existing_domain(dsn, brand["id"])
    models = f"{BRANDS}/{brand['id']}/models"
    model = await create(admin, models, brand_model="撤销送审测试型号")
    base = f"{models}/{model['id']}/qr-codes"
    code = await create_code(admin, base)
    path = f"{base}/{code['id']}"
    await fill_qr_test_translations(admin, dsn, path)
    draft = await admin.get(f"{path}/content")
    return path, code, version(draft), draft.json()["data"]


async def submit(client, path, headers):
    result = await client.post(f"{path}/reviews", headers=headers)
    assert result.status_code == 201, result.text
    data = result.json()["data"]
    assert data["review_status"] == "pending" and data["can_cancel_review"]
    return {"expected_review_id": data["review_id"]}


def test_cancel_requires_submitter_or_admin_and_current_review(database_dsn, tmp_path):
    async def check():
        settings = replace(config(tmp_path), publication_review_required=True)
        async with catalog_users(database_dsn, settings, super_admin=True) as (admin, editor, editor_id), AsyncExitStack() as stack:
            await grant(admin, editor_id, "model.qr.submit", "model.qr.edit")
            reviewer = await other_admin(admin, admin._transport, stack, "qr-cancel-admin")
            path, code, headers, draft = await prepare(admin, database_dsn)
            cancel = f"{path}/reviews/cancel"
            decision = f"{path}/reviews/decision"
            base = path.rsplit("/", 1)[0]
            first = await submit(admin, path, headers)
            assert not (await editor.get(base)).json()["data"]["items"][0]["can_cancel_review"]
            forbidden = await editor.post(cancel, headers=headers, json=first)
            assert forbidden.status_code == 403 and forbidden.json()["code"] == "MODEL_QR_CANCEL_FORBIDDEN"
            assert (await admin.post(cancel, headers=headers, json={})).status_code == 422
            assert (await admin.post(cancel, json=first)).status_code == 428
            assert (await admin.post(cancel, headers={"If-Match": '"999"'}, json=first)).status_code == 412
            assert (await admin.post(cancel, headers=headers, json=first)).status_code == 200
            second = await submit(editor, path, headers)
            assert first != second
            assert (await admin.post(cancel, headers=headers, json=first)).status_code == 409
            for payload in ({"decision": "approve", **first}, {"decision": "approve"}):
                assert (await reviewer.post(decision, headers=headers, json=payload)).status_code == 409
            assert (await reviewer.get(base)).json()["data"]["items"][0]["can_cancel_review"]
            assert (await reviewer.post(cancel, headers=headers, json=second)).status_code == 200
            assert (await reviewer.post(cancel, headers=headers, json=second)).status_code == 409
            detail = (await admin.get(f"{REVIEWS}/{second['expected_review_id']}")).json()["data"]
            assert detail["status"] == "cancelled" and not detail["can_decide"]
            assert detail["submitted_by"] == editor_id and detail["submitted_name"] != detail["decided_name"]
            assert detail["decided_name"] and detail["decided_at"] and not detail["publication_status"]
            third = await submit(editor, path, headers)
            response = await editor.post(cancel, headers=headers, json=third)
            assert response.status_code == 200, response.text
            restored = response.json()["data"]
            assert restored["status"] == "draft" and not restored["can_cancel_review"]
            assert (restored["url"], restored["token"]) == (code["url"], code["token"])
            assert (await reviewer.post(decision, headers=headers, json={"decision": "approve", **third})).status_code == 409
            assert (await admin.get(REVIEWS, params={"status": "pending"})).json()["data"]["total"] == 0
            history = await admin.get(REVIEWS, params={"status": "cancelled"})
            assert history.status_code == 200 and history.json()["data"]["total"] == 3
            with psycopg.connect(database_dsn) as conn:
                assert conn.execute("SELECT count(*) FROM background_jobs WHERE kind = 'model_qr.publish'").fetchone()[0] == 0
                assert conn.execute("""
                    SELECT count(*) FROM audit_events WHERE action = 'model_qr_cancelled' AND object_id = %s
                """, (code["id"],)).fetchone()[0] == 3
            fields = ("locale", "content", "basic_info", "attachments")
            page = (await editor.get(f"{path}/content")).json()["data"]
            assert all(page[key] == draft[key] for key in fields)
            change = {key: page[key] for key in fields}
            change["basic_info"]["rated_voltage"] = "7.34 V"
            saved = await editor.put(f"{path}/content", headers=headers, json=change)
            assert saved.status_code == 200, saved.text
            assert saved.json()["data"]["basic_info"]["rated_voltage"] == "7.34 V"

    run(check())


def test_cancellation_racing_approval_has_one_outcome(database_dsn, tmp_path):
    async def check():
        settings = replace(config(tmp_path), publication_review_required=True)
        async with catalog_users(database_dsn, settings, super_admin=True) as (admin, editor, editor_id), AsyncExitStack() as stack:
            await grant(admin, editor_id, "model.qr.submit")
            reviewer = await other_admin(admin, admin._transport, stack, "qr-race-admin")
            path, _, headers, _ = await prepare(admin, database_dsn)
            body = await submit(editor, path, headers)
            cancelled, approved = await gather(
                editor.post(f"{path}/reviews/cancel", headers=headers, json=body),
                reviewer.post(f"{path}/reviews/decision", headers=headers, json={"decision": "approve", **body}),
            )
            assert sorted([cancelled.status_code, approved.status_code]) == [200, 409]
            detail = (await admin.get(f"{REVIEWS}/{body['expected_review_id']}")).json()["data"]
            assert detail["status"] == ("approved" if approved.is_success else "cancelled")
            with psycopg.connect(database_dsn) as conn:
                count = conn.execute("""
                    SELECT count(*) FROM background_jobs WHERE kind = 'model_qr.publish' AND payload->>'review_id' = %s
                """, (body["expected_review_id"],)).fetchone()[0]
                assert count == int(approved.is_success)

    run(check())


@pytest.mark.skipif(name != "posix", reason="发布进程使用 Linux Compose 发布卷")
def test_cancel_preserves_published_page_and_edited_draft(database_dsn, tmp_path, monkeypatch):
    root = tmp_path / "published"
    root.mkdir()
    monkeypatch.setattr(publication_verification, "verify_response", lambda *args, **kwargs: None)

    async def check():
        settings = replace(config(tmp_path), publication_review_required=True)
        async with catalog_users(database_dsn, settings, super_admin=True) as (admin, _, _), AsyncExitStack() as stack:
            reviewer = await other_admin(admin, admin._transport, stack, "qr-live-admin")
            path, code, headers, draft = await prepare(admin, database_dsn)
            first = await submit(admin, path, headers)
            approved = await reviewer.post(f"{path}/reviews/decision", headers=headers, json={"decision": "approve", **first})
            assert approved.status_code == 200, approved.text
            with psycopg.connect(database_dsn, autocommit=True) as conn:
                job = partial(publish_model_qr, file_root=tmp_path, publication_root=root)
                assert run_one(conn, {MODEL_QR_PUBLISH: job})
            address = urlsplit(code["url"])
            route = ModelQrReleaseRoute(address.netloc, address.path, code["token"])
            live = current_release(root, route)
            assert live is not None
            before = (live / "index.html").read_bytes()
            picture = await upload_file(admin, database_dsn, tmp_path, code["brand_id"],
                                        "new.png", "image/png", png_bytes("navy"))
            change = {key: draft[key] for key in ("locale", "content", "basic_info", "attachments")}
            change["attachments"] = [{**attachment(picture, "修改后的产品图"), "role": "product_image"}]
            change["basic_info"]["rated_voltage"] = "8.57 V"
            saved = await admin.put(f"{path}/content", headers=headers, json=change)
            assert saved.status_code == 200, saved.text
            await fill_qr_test_translations(admin, database_dsn, path)
            second = await submit(admin, path, version(saved))
            translations = (await admin.get(f"{path}/translations")).json()["data"]
            cancelled = await admin.post(f"{path}/reviews/cancel", headers=version(saved), json=second)
            assert cancelled.status_code == 200, cancelled.text
            row = cancelled.json()["data"]
            assert row["status"] == "published" and row["unpublished_changes"] and row["url"] == code["url"]
            assert current_release(root, route) == live
            assert (live / "index.html").read_bytes() == before
            restored = (await admin.get(f"{path}/content")).json()["data"]
            assert restored["basic_info"]["rated_voltage"] == "8.57 V"
            assert restored["attachments"][0]["file_version_id"] == picture["version"]["id"]
            assert (await admin.get(f"{path}/translations")).json()["data"] == translations
            assert (await admin.get(f"{path}/publication-history")).json()["data"]["total"] == 1

    run(check())
