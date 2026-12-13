import asyncio
from functools import partial
from uuid import uuid4

import httpx
import psycopg
import pytest

from app.modules.catalog.bulk_exchange_codec import read_exchange, write_exchange
from app.modules.catalog.bulk_exchange_runs import EXCHANGE_JOB
from app.modules.catalog.bulk_exchange_worker import run_exchange
from app.worker import run_one
from test_brand_configuration import brand_client
from test_staff_authentication import database_dsn, run


ROOT = "/api/v1/bulk-exchange"


def idempotency():
    return {"Idempotency-Key": uuid4().hex}


async def run_job(dsn):
    def execute():
        with psycopg.connect(dsn, autocommit=True) as connection:
            assert run_one(connection, {EXCHANGE_JOB: partial(run_exchange, dsn=dsn)})
            row = connection.execute("SELECT state, last_error FROM public.background_jobs ORDER BY created_at DESC LIMIT 1").fetchone()
            assert row[0] == "succeeded", row
    await asyncio.to_thread(execute)


async def upload(client, dataset, file_format, tables, mode="create_drafts", headers=None):
    response = await client.post(f"{ROOT}/imports", params={"dataset": dataset, "format": file_format, "mode": mode},
                                 content=write_exchange(tables, dataset, file_format), headers=headers or idempotency())
    assert response.status_code == 202, response.text
    return response.json()["data"]["id"]


async def detail(client, identifier):
    response = await client.get(f"{ROOT}/runs/{identifier}")
    assert response.status_code == 200, response.text
    return response, response.json()["data"]


async def confirm(client, identifier, response, state, key=None):
    headers = {**(key or idempotency()), "If-Match": response.headers["etag"]}
    return await client.post(f"{ROOT}/runs/{identifier}/confirm", headers=headers,
                             json={"validation_digest": state["validation_digest"]})


def model_rows(count):
    return [{"brand": "charmast", "brand_model": f"EX-{i:05}", "model_key": f"exchange-{i:05}"}
            for i in range(count)]


@pytest.mark.parametrize("file_format", ["csv", "xlsx"])
def test_bulk_exchange_file_jobs_report_rows_then_commit_and_download(database_dsn, file_format):
    async def check():
        async with brand_client(database_dsn) as (client, _):
            template = await client.get(f"{ROOT}/templates/products", params={"format": file_format, "example": "true"})
            assert template.status_code == 200
            assert read_exchange(template.content, "products", file_format)["models"]

            rows = model_rows(2)
            bad_id = await upload(client, "products", file_format, {"models": [*rows, rows[0], {**rows[1], "brand": "missing"}]})
            await run_job(database_dsn)
            bad_response, bad = await detail(client, bad_id)
            assert bad["status"] == "invalid", bad
            findings = (await client.get(f"{ROOT}/runs/{bad_id}/rows")).json()["data"]
            bad_lines = {item["source_row"] for item in findings["items"]}
            assert {4, 5}.issubset(bad_lines)
            report = await client.get(f"{ROOT}/runs/{bad_id}/artifacts/errors")
            assert report.status_code == 200 and "行号" in report.content.decode("utf-8-sig")
            assert (await confirm(client, bad_id, bad_response, bad)).status_code == 409

            key = idempotency()
            good_id = await upload(client, "products", file_format, {"models": rows}, headers=key)
            assert (await upload(client, "products", file_format, {"models": rows}, headers=key)) == good_id
            await run_job(database_dsn)
            precheck_response, checked = await detail(client, good_id)
            assert checked["status"] == "ready", checked
            confirm_key = idempotency()
            assert (await confirm(client, good_id, precheck_response, checked, confirm_key)).status_code == 202
            assert (await confirm(client, good_id, precheck_response, checked, confirm_key)).status_code == 202
            await run_job(database_dsn)
            saved = (await detail(client, good_id))[1]
            assert saved["status"] == "succeeded" and saved["summary"]["valid"] == 2, saved

            exported = await client.post(f"{ROOT}/exports", json={"dataset": "products", "format": file_format},
                                         headers=idempotency())
            assert exported.status_code == 202, exported.text
            export_id = exported.json()["data"]["id"]
            await run_job(database_dsn)
            outcome = (await detail(client, export_id))[1]
            assert outcome["status"] == "succeeded", outcome
            route = f"{ROOT}/runs/{export_id}/artifacts/data"
            artifact = await client.get(route)
            assert artifact.status_code == 200, artifact.text
            extracted = read_exchange(artifact.content, "products", file_format)["models"]
            assert {item["model_key"] for item in extracted} == {row["model_key"] for row in rows}
            async with httpx.AsyncClient(transport=client._transport, base_url=client.base_url) as unauthenticated:
                assert (await unauthenticated.get(route)).status_code == 401
    run(check())


def test_bulk_exchange_processes_five_thousand_rows_atomically(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (client, _):
            rows = model_rows(5_000)
            run_id = await upload(client, "products", "csv", {"models": rows})
            await run_job(database_dsn)
            precheck_response, checked = await detail(client, run_id)
            assert checked["status"] == "ready", checked
            assert checked["summary"]["total"] == 5_000
            assert (await confirm(client, run_id, precheck_response, checked)).status_code == 202
            await run_job(database_dsn)
            saved = (await detail(client, run_id))[1]
            assert saved["status"] == "succeeded" and saved["summary"]["processed"] == 5_000, saved
            with psycopg.connect(database_dsn, autocommit=True) as connection:
                assert connection.execute("SELECT count(*) FROM public.product_models WHERE model_key LIKE 'exchange-%'").fetchone()[0] == 5_000
    run(check())


def test_full_template_can_be_prechecked_without_system_specific_ids(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (client, _):
            template = await client.get(f"{ROOT}/templates/full", params={"format": "csv", "example": "true"})
            assert template.status_code == 200
            started = await client.post(f"{ROOT}/imports", params={"dataset": "full", "format": "csv"},
                                        content=template.content, headers=idempotency())
            assert started.status_code == 202, started.text
            await run_job(database_dsn)
            run_id = started.json()["data"]["id"]
            response, checked = await detail(client, run_id)
            assert checked["status"] == "ready", (await client.get(f"{ROOT}/runs/{run_id}/rows")).text
            assert (await confirm(client, run_id, response, checked)).status_code == 202
            await run_job(database_dsn)
            assert (await detail(client, run_id))[1]["status"] == "succeeded"
    run(check())
