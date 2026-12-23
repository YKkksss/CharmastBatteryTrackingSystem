from contextlib import AsyncExitStack
from dataclasses import replace
from functools import partial
from uuid import uuid4

import psycopg

from app.modules.catalog.model_qr_publication import MODEL_QR_WITHDRAW, withdraw_model_qr
from app.worker import run_one
from test_batch_links import brand_row
from test_batch_reviews import other_admin
from test_brand_configuration import BRANDS, brand_client
from test_brand_scan_templates import create_code, version
from test_catalog_entries import create
from test_file_library import config
from test_staff_authentication import database_dsn, run


def test_downloaded_code_requires_independent_withdrawal_review(database_dsn, tmp_path):
    async def check():
        settings = replace(config(tmp_path), publication_review_required=True)
        async with brand_client(database_dsn, settings=settings, super_admin=True) as (owner, _), AsyncExitStack() as stack:
            reviewer = await other_admin(owner, owner._transport, stack, "withdrawal-reviewer")
            brand = await brand_row(owner, "charmast")
            brand_path = f"{BRANDS}/{brand['id']}"
            model = await create(owner, f"{brand_path}/models", brand_model="撤下演练型号")
            model_path = f"{brand_path}/models/{model['id']}"
            collection = f"{model_path}/qr-codes"
            qr = await create_code(owner, collection)
            qr_path = f"{collection}/{qr['id']}"
            withdrawal = f"{qr_path}/withdrawal-reviews"
            etag = {"If-Match": '"1"'}

            assert qr["withdrawal_required"] is False
            assert (await owner.get(f"{qr_path}/download/png")).status_code == 200
            blocked = await owner.delete(qr_path, headers=etag)
            assert (blocked.status_code, blocked.json()["code"]) == (409, "MODEL_QR_WITHDRAWAL_REVIEW_REQUIRED")
            for path in (model_path, brand_path):
                deleted = await owner.delete(path, headers=version(await owner.get(path)))
                assert deleted.status_code == 409, deleted.text
                assert deleted.json()["details"]["blocker"] == "model_qr"

            async def submit():
                response = await owner.post(withdrawal, headers=etag, json={"reason": "停止交付测试码"})
                assert response.status_code == 201, response.text
                data = response.json()["data"]
                assert data["url"] == qr["url"] and data["withdrawal_review_status"] == "pending"
                return data["withdrawal_review_id"]

            first = await submit()
            detail_url = f"/api/v1/model-qr-reviews/{first}"
            detail = await reviewer.get(detail_url)
            assert detail.status_code == 200, detail.text
            review = detail.json()["data"]
            assert review["review_kind"] == "withdrawal" and review["can_decide"] is True
            assert review["request_reason"] == "停止交付测试码" and review["protection_reasons"] == ["downloaded"]
            assert (await owner.get(f"{qr_path}/download/svg")).status_code == 409
            assert (await owner.post(f"{qr_path}/reviews", headers=etag)).status_code == 409
            approve = {"decision": "approve", "expected_review_id": first}
            decision = f"{withdrawal}/decision"
            assert (await owner.post(decision, headers=etag, json=approve)).status_code == 403
            returned = await reviewer.post(decision, headers=etag, json={
                **approve, "decision": "return", "reason": "核对已交付的样品后重提",
            })
            assert returned.status_code == 200, returned.text
            assert returned.json()["data"]["withdrawal_review_status"] == "returned"
            assert (await owner.get(f"{qr_path}/content")).status_code == 200

            second = await submit()
            assert (await reviewer.post(decision, headers=etag, json=approve)).status_code == 409
            approved = await reviewer.post(decision, headers=etag, json={**approve, "expected_review_id": second})
            assert approved.status_code == 200, approved.text
            assert approved.json()["data"]["withdrawal_job_status"] == "queued"
            second_detail = f"/api/v1/model-qr-reviews/{second}"
            assert (await reviewer.get(second_detail)).json()["data"]["publication_status"] == "withdrawing"
            with psycopg.connect(database_dsn, autocommit=True) as connection:
                connection.execute("UPDATE public.background_jobs SET max_attempts = 1 WHERE kind = %s", (MODEL_QR_WITHDRAW,))
                assert run_one(connection, {MODEL_QR_WITHDRAW: partial(withdraw_model_qr, publication_root=tmp_path / "missing")})
            current = (await owner.get(collection)).json()["data"]["items"][0]
            assert current["withdrawal_job_error"] == "PUBLICATION_STORAGE_UNAVAILABLE"
            assert current["url"] == qr["url"] and current["withdrawal_can_request"] is True

            third = await submit()
            approved = await reviewer.post(decision, headers=etag, json={**approve, "expected_review_id": third})
            assert approved.status_code == 200, approved.text
            with psycopg.connect(database_dsn, autocommit=True) as connection:
                assert run_one(connection, {MODEL_QR_WITHDRAW: partial(withdraw_model_qr, publication_root=tmp_path)})
                saved = connection.execute("SELECT url, deleted_at FROM public.model_qr_codes WHERE id = %s", (qr["id"],)).fetchone()
                assert saved[0] == qr["url"] and saved[1] is not None
            assert (await owner.get(f"{qr_path}/content")).status_code == 404
            third_detail = await reviewer.get(f"/api/v1/model-qr-reviews/{third}")
            assert third_detail.json()["data"]["publication_status"] == "withdrawn"
            replacement = await owner.post(collection, headers={"Idempotency-Key": uuid4().hex})
            assert replacement.status_code == 201 and replacement.json()["data"]["url"] != qr["url"]

    run(check())
