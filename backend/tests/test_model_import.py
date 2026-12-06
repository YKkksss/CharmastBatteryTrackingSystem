import asyncio
from tempfile import SpooledTemporaryFile
from uuid import uuid4

import psycopg
from starlette import formparsers

from app.errors import ApiError
from app.modules.catalog import model_import_routes
from test_batch_links import brand_row
from test_brand_configuration import BRANDS, brand_client
from test_staff_authentication import database_dsn, run


def item(filename, row, factory_model, brand_model):
    return {
        "filename": filename, "sheet": "识别与制造", "row": row,
        "factory_model": factory_model, "brand_model": brand_model, "locale": "en",
        "basic_info": {"rated_capacity": "5000 mAh", "product_name": "Reference battery"},
        "content": {"sections": {"manufacturer": {"fields": {"name": {"value": "Example factory"}}}}},
    }


def confirmed(row):
    return {key: value for key, value in row.items() if key not in {"warnings", "errors", "brand_hint"}}


def test_import_preview_is_read_only_and_confirm_saves_models_with_scan_drafts(database_dsn, monkeypatch):
    def parse(data, filename):
        if data == b"bad":
            raise ValueError("工作簿格式不正确。")
        factory, name = ("", "PB-100") if data == b"first" else ("F-200", "PB-200")
        return [{**item(filename, 10, factory, name), "warnings": [], "brand_hint": "charmast"}]

    monkeypatch.setattr(model_import_routes, "parse_model_workbook", parse)

    async def check():
        async with brand_client(database_dsn) as (client, _):
            brand = await brand_row(client, "charmast")
            models = f"{BRANDS}/{brand['id']}/models"
            preview = await client.post(f"{models}/import-preview", files=[
                ("files", ("first.xlsx", b"first")), ("files", ("second.xlsx", b"second")),
                ("files", ("broken.xlsx", b"bad")),
            ])
            assert preview.status_code == 200, preview.text
            preview = preview.json()["data"]
            assert preview["files"] == [{"filename": "broken.xlsx", "error": "工作簿格式不正确。"}]
            first, second = preview["items"]
            assert (first["factory_model"], first["brand_hint"], first["errors"]) == ("", "charmast", ["请填写工厂型号。"])
            assert second["errors"] == []
            assert (await client.get(models)).json()["data"]["total"] == 0

            rows = [confirmed(first), confirmed(second)]
            missing = await client.post(f"{models}/import", json={"items": rows}, headers={"Idempotency-Key": uuid4().hex})
            assert missing.status_code == 409
            assert missing.json()["details"]["items"] == [{
                "filename": "first.xlsx", "sheet": "识别与制造", "row": 10, "errors": ["请填写工厂型号。"],
            }]
            assert (await client.get(models)).json()["data"]["total"] == 0

            rows[0]["factory_model"] = "F-100"
            validation = (await client.post(f"{models}/import-validate", json={"items": rows})).json()["data"]["items"]
            assert all(not issue["errors"] for issue in validation)
            key = {"Idempotency-Key": uuid4().hex}
            response = await client.post(f"{models}/import", json={"items": rows}, headers=key)
            assert response.status_code == 201, response.text
            imported = response.json()["data"]
            assert imported["total"] == 2
            repeated = await client.post(f"{models}/import", json={"items": rows}, headers=key)
            assert repeated.status_code == 201 and repeated.json()["data"] == imported
            assert (await client.get(models)).json()["data"]["total"] == 2
            for created in imported["items"]:
                path = f"{models}/{created['model_id']}"
                assert (await client.get(f"{path}/variants")).json()["data"]["total"] == 0
                draft = (await client.get(f"{path}/draft/content")).json()["data"]
                assert draft["has_saved_content"] is True and draft["source"] == "model"
                assert draft["basic_info"]["rated_capacity"] == "5000 mAh"
                assert draft["content"]["sections"]["manufacturer"]["fields"]["name"]["value"] == "Example factory"
            with psycopg.connect(database_dsn) as connection:
                assert connection.execute("SELECT count(*) FROM public.production_batches").fetchone() == (0,)
                assert connection.execute("SELECT count(*) FROM public.audit_events WHERE action = 'model_create'").fetchone() == (2,)

            temporary_files = []

            def track_temporary_file(*args, **kwargs):
                stream = SpooledTemporaryFile(*args, **kwargs)
                temporary_files.append(stream)
                return stream

            monkeypatch.setattr(formparsers, "SpooledTemporaryFile", track_temporary_file)
            monkeypatch.setattr(model_import_routes, "MAX_UPLOAD_BYTES", 1024)
            large = await client.post(f"{models}/import-preview", files={"files": ("large.xlsx", b"x" * 70_000)})
            assert large.status_code == 413
            assert len(temporary_files) == 1 and temporary_files[0].closed
            assert (await client.get(models)).json()["data"]["total"] == 2

    run(check())


def test_import_detects_cross_file_duplicates_and_serializes_confirmations(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (client, _):
            brand = await brand_row(client, "charmast")
            models = f"{BRANDS}/{brand['id']}/models"
            candidates = [item("first.xlsx", 4, "A", "PB-100"), item("second.xlsx", 22, "B", "pb-100")]
            validation = await client.post(f"{models}/import-validate", json={"items": candidates})
            assert validation.status_code == 200
            assert [row["row"] for row in validation.json()["data"]["items"] if row["errors"]] == [4, 22]
            path = f"{models}/import"
            requests = [client.post(path, json={"items": [row]}, headers={"Idempotency-Key": uuid4().hex}) for row in candidates]
            first, second = await asyncio.gather(*requests)
            assert sorted([first.status_code, second.status_code]) == [201, 409]

            result = await client.post(path, json={"items": [
                item("third.xlsx", 4, "C", "PB-200"), candidates[0],
            ]}, headers={"Idempotency-Key": uuid4().hex})
            assert result.status_code == 409
            assert (await client.get(models)).json()["data"]["total"] == 1

    run(check())


def test_import_rolls_back_after_partial_write_and_allows_retry(database_dsn, monkeypatch):
    append_content = model_import_routes.append_content
    attempts = 0

    async def append_then_fail(*args, **kwargs):
        nonlocal attempts
        attempts += 1
        if attempts == 2:
            raise ApiError(409, "STATE_CONFLICT", "型号资料暂时无法保存。")
        return await append_content(*args, **kwargs)

    monkeypatch.setattr(model_import_routes, "append_content", append_then_fail)

    async def check():
        async with brand_client(database_dsn) as (client, _):
            brand = await brand_row(client, "charmast")
            models = f"{BRANDS}/{brand['id']}/models"
            rows = [item("products.xlsx", 4, "A", "PB-100"), item("products.xlsx", 22, "B", "PB-200")]
            key = {"Idempotency-Key": uuid4().hex}
            failed = await client.post(f"{models}/import", json={"items": rows}, headers=key)
            assert failed.status_code == 409
            assert attempts == 2
            assert (await client.get(models)).json()["data"]["total"] == 0
            with psycopg.connect(database_dsn) as connection:
                assert connection.execute("SELECT count(*) FROM public.audit_events WHERE action = 'model_create'").fetchone() == (0,)

            retry = await client.post(f"{models}/import", json={"items": rows}, headers=key)
            assert retry.status_code == 201, retry.text
            assert retry.json()["data"]["total"] == 2

    run(check())
