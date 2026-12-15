import asyncio
from functools import partial
from time import perf_counter
from uuid import uuid4

import httpx
import psycopg
import pytest

from app.errors import ApiError
from app.modules.catalog import bulk_exchange_data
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
    content = tables if isinstance(tables, bytes) else write_exchange(tables, dataset, file_format)
    response = await client.post(f"{ROOT}/imports", params={"dataset": dataset, "format": file_format, "mode": mode},
                                 content=content, headers=headers or idempotency())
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
            document = write_exchange({"models": rows}, "products", file_format)
            good_id = await upload(client, "products", file_format, document, headers=key)
            assert (await upload(client, "products", file_format, document, headers=key)) == good_id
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


@pytest.mark.parametrize("file_format", ["csv", "xlsx"])
def test_bulk_exchange_processes_five_thousand_rows_atomically(database_dsn, file_format):
    async def check():
        async with brand_client(database_dsn) as (client, _):
            rows = model_rows(5_000)
            invalid = [*rows[:-2], {**rows[-2], "model_key": rows[0]["model_key"]},
                       {**rows[-1], "brand_model": ""}]
            invalid_id = await upload(client, "products", file_format, {"models": invalid})
            await run_job(database_dsn)
            invalid_response, rejected = await detail(client, invalid_id)
            assert rejected["status"] == "invalid"
            assert rejected["summary"]["duplicates"] == 2 and rejected["summary"]["invalid"] == 1
            report = await client.get(f"{ROOT}/runs/{invalid_id}/artifacts/errors")
            lines = report.content.decode("utf-8-sig")
            assert report.status_code == 200 and all(f"models,{line}," in lines for line in (2, 5000, 5001))
            assert (await confirm(client, invalid_id, invalid_response, rejected)).status_code == 409

            start = perf_counter()
            run_id = await upload(client, "products", file_format, {"models": rows})
            await run_job(database_dsn)
            precheck_response, checked = await detail(client, run_id)
            checked_seconds = perf_counter() - start
            assert checked["status"] == "ready", checked
            assert checked["summary"]["total"] == 5_000
            assert (await confirm(client, run_id, precheck_response, checked)).status_code == 202
            await run_job(database_dsn)
            saved = (await detail(client, run_id))[1]
            print(f"{file_format}: checked={checked_seconds:.2f}s applied={perf_counter() - start - checked_seconds:.2f}s")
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


def test_bulk_exchange_failure_after_first_chunk_rolls_back_models_and_audit(database_dsn, monkeypatch):
    insert_models = bulk_exchange_data.insert_exchange_models

    async def fail_second_chunk(connection, rows, session, request_id, run_id):
        if rows[0].raw["source_row"] == 102:
            count = await connection.execute("SELECT count(*) FROM public.product_models")
            assert await count.fetchone() == (100,)
            async with await psycopg.AsyncConnection.connect(database_dsn) as observer:
                state = await observer.execute("""
                    SELECT j.result FROM public.background_jobs j
                    JOIN public.bulk_exchange_runs r ON r.job_id = j.id WHERE r.id = %s
                """, (run_id,))
                assert (await state.fetchone())[0] == {"phase": "writing", "progress": {"processed": 100, "total": 101}}
                visible = await observer.execute("SELECT count(*) FROM public.product_models")
                assert await visible.fetchone() == (0,)
            raise ApiError(409, "MODEL_KEY_CONFLICT", "型号标识冲突。", details={
                "sheet_name": "models", "source_row": 102,
            })
        return await insert_models(connection, rows, session, request_id, run_id)

    monkeypatch.setattr(bulk_exchange_data, "insert_exchange_models", fail_second_chunk)

    async def check():
        async with brand_client(database_dsn) as (client, _):
            run_id = await upload(client, "products", "csv", {"models": model_rows(101)})
            await run_job(database_dsn)
            response, ready = await detail(client, run_id)
            assert ready["status"] == "ready"
            assert (await confirm(client, run_id, response, ready)).status_code == 202
            await run_job(database_dsn)
            _, failed = await detail(client, run_id)
            assert failed["status"] == "failed"
            errors = await client.get(f"{ROOT}/runs/{run_id}/artifacts/errors")
            assert errors.status_code == 200 and "models,102," in errors.content.decode("utf-8-sig")

            with psycopg.connect(database_dsn) as connection:
                assert connection.execute("SELECT count(*) FROM public.product_models").fetchone() == (0,)
                assert connection.execute("SELECT count(*) FROM public.content_subjects WHERE model_id IS NOT NULL").fetchone() == (0,)
                assert connection.execute("SELECT count(*) FROM public.audit_events WHERE action = 'model_create'").fetchone() == (0,)
    run(check())
