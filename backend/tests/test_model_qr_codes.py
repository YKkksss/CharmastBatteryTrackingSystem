from base64 import b64decode
from contextlib import AsyncExitStack
from dataclasses import replace
from urllib.parse import parse_qs, urlsplit
from uuid import UUID, uuid4

import psycopg
import pytest
from psycopg.errors import CheckViolation

from app.modules.catalog.qr_images import verify_qr
from test_batch_links import brand_row, verify_existing_domain
from test_brand_configuration import BRANDS, brand_client
from test_batch_reviews import other_admin
from test_file_library import config
from test_catalog_entries import create
from test_staff_authentication import database_dsn, run


def test_model_qrs_keep_their_urls_and_have_independent_drafts(database_dsn, tmp_path):
    async def check():
        async with brand_client(database_dsn, settings=replace(config(tmp_path), publication_review_required=False)) as (client, _):
            brand = await brand_row(client, "charmast")
            model = await create(client, f"{BRANDS}/{brand['id']}/models", brand_model="QR 原始型号")
            model_url = f"{BRANDS}/{brand['id']}/models/{model['id']}"
            base = f"{model_url}/qr-codes"

            async def generate(key):
                response = await client.post(base, headers={"Idempotency-Key": key}, json={})
                assert response.status_code in {200, 201}, response.text
                return response.json()["data"]

            key = uuid4().hex
            first = await generate(key)
            second = await generate(uuid4().hex)
            assert (await generate(key))["id"] == first["id"]
            assert first["url"] != second["url"]
            assert urlsplit(first["url"]).path == f"/battery-info/m-{UUID(model['id']).hex}"
            assert parse_qs(urlsplit(first["url"]).query) == {"qr": [first["token"]]}
            assert first["image_url"].startswith("data:image/png;base64,")
            assert verify_qr("png", b64decode(first["image_url"].partition(",")[2]), first["url"]) >= 8

            first_content = f"{base}/{first['id']}/content"
            second_content = f"{base}/{second['id']}/content"
            saved = await client.get(first_content)
            page = saved.json()["data"]
            changed = await client.put(first_content, headers={"If-Match": saved.headers["etag"]}, json={
                "basic_info": {**page["basic_info"], "rated_voltage": "73.1 V"},
                "content": page["content"], "locale": page["locale"], "attachments": [],
            })
            assert changed.status_code == 200, changed.text
            assert (await client.get(second_content)).json()["data"]["basic_info"] != changed.json()["data"]["basic_info"]
            rename = await client.patch(model_url, headers={"If-Match": f'"{model["version"]}"'},
                                        json={"brand_model": "QR 更新型号"})
            assert rename.status_code == 200, rename.text
            preview = await client.get(f"{base}/{first['id']}/preview")
            assert preview.status_code == 200, preview.text
            assert "QR 更新型号" in preview.json()["data"]["html"]
            listed = (await client.get(base)).json()["data"]
            assert {row["url"] for row in listed["items"]} == {first["url"], second["url"]}

            with pytest.raises(CheckViolation), psycopg.connect(database_dsn) as connection:
                connection.execute("UPDATE public.model_qr_codes SET token = %s WHERE id = %s", (uuid4().hex, first["id"]))

            verify_existing_domain(database_dsn, brand["id"])
            published = await client.post(f"{base}/{first['id']}/publish", headers={"If-Match": changed.headers["etag"]}, json={})
            assert published.status_code == 202, published.text
            assert published.json()["data"]["status"] == "publishing"
            deleted = await client.delete(f"{base}/{second['id']}", headers={"If-Match": '"1"'})
            assert deleted.status_code == 200, deleted.text
            replacement = await generate(uuid4().hex)
            assert replacement["url"] != second["url"]
            assert (await client.get(second_content)).status_code == 404

    run(check())



def test_model_qr_formal_review_freezes_page_and_requires_other_admin(database_dsn, tmp_path):
    async def check():
        settings = replace(config(tmp_path), publication_review_required=True)
        async with brand_client(database_dsn, settings=settings) as (owner, _), AsyncExitStack() as stack:
            reviewer = await other_admin(owner, owner._transport, stack, "qr-approver")
            brand = await brand_row(owner, "charmast")
            models = f"{BRANDS}/{brand['id']}/models"
            model = await create(owner, models, brand_model="待审核新码")
            base = f"{models}/{model['id']}/qr-codes"
            issued = await owner.post(base, headers={"Idempotency-Key": uuid4().hex}, json={})
            assert issued.status_code == 201, issued.text
            code = issued.json()["data"]
            path = f"{base}/{code['id']}"
            verify_existing_domain(database_dsn, brand["id"])
            draft = await owner.get(f"{path}/content")
            expected = {"If-Match": draft.headers["etag"]}

            assert (await owner.post(f"{path}/publish", headers=expected)).status_code == 409
            sent = await owner.post(f"{path}/reviews", headers=expected)
            assert sent.status_code == 201, sent.text
            assert sent.json()["data"]["review_status"] == "pending"
            page = draft.json()["data"]
            change = {key: page[key] for key in ("locale", "basic_info", "content", "attachments")}
            assert (await owner.put(f"{path}/content", json=change, headers=expected)).status_code == 409
            renamed = await owner.patch(f"{models}/{model['id']}", headers={"If-Match": f'"{model["version"]}"'},
                                        json={"brand_model": "审核期间更新型号"})
            assert renamed.status_code == 200, renamed.text
            frozen = (await reviewer.get(f"{path}/preview")).json()["data"]["html"]
            assert "待审核新码" in frozen and "审核期间更新型号" not in frozen
            decision = f"{path}/reviews/decision"
            assert (await owner.post(decision, headers=expected, json={"decision": "approve"})).status_code == 403
            returned = await reviewer.post(decision, headers=expected, json={"decision": "return", "reason": "补充电池资料"})
            assert returned.json()["data"]["review_status"] == "returned", returned.text
            assert (await owner.post(f"{path}/reviews", headers=expected)).status_code == 201
            approved = await reviewer.post(decision, headers=expected, json={"decision": "approve"})
            assert approved.status_code == 200, approved.text
            assert approved.json()["data"]["status"] == "publishing"
            assert approved.json()["data"]["url"] == code["url"]
            with psycopg.connect(database_dsn) as connection:
                queued = connection.execute("SELECT payload FROM background_jobs WHERE kind = 'model_qr.publish'").fetchone()[0]
                assert queued["formal_review"] and queued["approved"]["public_url"] == code["url"]

    run(check())
