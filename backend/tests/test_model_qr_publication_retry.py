import asyncio
from contextlib import AsyncExitStack
from dataclasses import replace
from uuid import uuid4

import psycopg
import pytest

from app.modules.catalog.model_qr_publication import MODEL_QR_PUBLISH
from app.modules.catalog.publication_verification import OnlineVerificationError
from app.worker import run_one
from test_batch_links import brand_row, verify_existing_domain
from test_batch_reviews import other_admin
from test_brand_configuration import BRANDS
from test_brand_scan_templates import create_code, version
from test_catalog_entries import create
from test_catalog_operation_permissions import catalog_users
from test_file_library import config
from scan_translation_fixtures import fill_qr_test_translations
from test_staff_authentication import database_dsn, run


@pytest.mark.parametrize("legacy_job", [False, True])
def test_retry_requeues_only_the_failed_approved_snapshot(database_dsn, tmp_path, legacy_job):
    def fail(_connection, _job_id, _payload):
        raise OnlineVerificationError("PUBLICATION_ONLINE_HTTP_STATUS", {"kind": "page"}, 404)

    async def check():
        settings = replace(config(tmp_path), publication_review_required=True)
        async with catalog_users(database_dsn, settings, super_admin=True) as (owner, employee, _), AsyncExitStack() as stack:
            reviewer = await other_admin(owner, owner._transport, stack, "qr-retry-approver")
            brand = await brand_row(owner, "charmast")
            verify_existing_domain(database_dsn, brand["id"])
            models = f"{BRANDS}/{brand['id']}/models"
            model = await create(owner, models, brand_model="扫码页重新发布测试型号")
            base = f"{models}/{model['id']}/qr-codes"
            code = await create_code(owner, base)
            path = f"{base}/{code['id']}"

            async def save_voltage(voltage):
                draft = await owner.get(f"{path}/content")
                page = draft.json()["data"]
                saved = await owner.put(f"{path}/content", headers=version(draft), json={
                    "basic_info": {**page["basic_info"], "rated_voltage": voltage},
                    "content": page["content"], "locale": page["locale"], "attachments": [],
                })
                assert saved.status_code == 200, saved.text
                return saved

            async def qr_view(client):
                result = await client.get(base)
                assert result.status_code == 200, result.text
                return next(item for item in result.json()["data"]["items"] if item["id"] == code["id"])

            first = await save_voltage("7.31 V")
            await fill_qr_test_translations(owner, database_dsn, path)
            submitted = await owner.post(f"{path}/reviews", headers=version(first))
            assert submitted.status_code == 201, submitted.text
            approved = await reviewer.post(
                f"{path}/reviews/decision", headers=version(first), json={"decision": "approve"},
            )
            assert approved.status_code == 200, approved.text
            with psycopg.connect(database_dsn, autocommit=True) as connection:
                failed_id = connection.execute(
                    "SELECT job_id FROM public.model_qr_codes WHERE id = %s", (code["id"],),
                ).fetchone()[0]
                if legacy_job:
                    connection.execute(
                        "UPDATE public.background_jobs SET payload = payload - 'review_id' WHERE id = %s", (failed_id,),
                    )
                assert run_one(connection, {MODEL_QR_PUBLISH: fail})

            retry_path = f"{path}/publication-jobs/{failed_id}/retry"
            assert (await owner.post(f"{path}/publication-jobs/{uuid4()}/retry")).status_code == 409
            unrelated = await create_code(owner, base)
            wrong_qr_path = f"{base}/{unrelated['id']}/publication-jobs/{failed_id}/retry"
            assert (await owner.post(wrong_qr_path)).status_code == 409
            assert (await employee.post(retry_path)).status_code == 403
            assert (await qr_view(employee))["retry_publication_job_id"] is None
            assert (await qr_view(owner))["retry_publication_job_id"] == str(failed_id)
            draft = await save_voltage("9.42 V")

            responses = await asyncio.gather(owner.post(retry_path), reviewer.post(retry_path))
            for response in responses:
                assert response.status_code == 202, response.text
            retry_data = responses[0].json()["data"]
            assert retry_data == responses[1].json()["data"]
            assert retry_data["failed_job_id"] == str(failed_id)
            retry_id = retry_data["job_id"]
            assert retry_id != str(failed_id)
            active = await qr_view(owner)
            assert active["status"] == "publishing" and active["retry_publication_job_id"] is None

            with psycopg.connect(database_dsn, autocommit=True) as connection:
                failed = connection.execute(
                    "SELECT payload, state, last_error FROM public.background_jobs WHERE id = %s", (failed_id,),
                ).fetchone()
                retry = connection.execute(
                    "SELECT payload, state, attempts FROM public.background_jobs WHERE id = %s", (retry_id,),
                ).fetchone()
                assert failed[1:] == ("failed", "PUBLICATION_ONLINE_HTTP_STATUS")
                assert retry == (failed[0], "queued", 0)
                assert {"key": "rated_voltage", "value": "7.31 V"} in retry[0]["approved"]["basic_info"]
                assert retry[0]["approved"]["public_url"] == code["url"]
                events = connection.execute("""
                    SELECT changes FROM public.audit_events
                    WHERE action = 'model_qr_publication_retry' AND object_id = %s
                """, (code["id"],)).fetchall()
                assert len(events) == 1
                assert events[0][0]["job_id"] == retry_id and events[0][0]["failed_job_id"] == str(failed_id)
                assert run_one(connection, {MODEL_QR_PUBLISH: fail})

            assert (await owner.post(retry_path)).json()["data"] == retry_data
            assert (await qr_view(owner))["retry_publication_job_id"] == retry_id
            new_review = await owner.post(f"{path}/reviews", headers=version(draft))
            assert new_review.status_code == 201, new_review.text
            assert (await qr_view(owner))["retry_publication_job_id"] is None
            assert (await owner.post(f"{path}/publication-jobs/{retry_id}/retry")).status_code == 409

    run(check())
