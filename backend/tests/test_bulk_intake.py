import asyncio
import csv
import json
from io import StringIO
from uuid import uuid4

import psycopg

from test_brand_configuration import BRANDS, brand_client
from test_catalog_entries import create, sample
from test_staff_authentication import database_dsn, run


BULK = "/api/v1/bulk-runs"
IMPORTS = f"{BULK}/imports"


async def data_at(client, path):
    response = await client.get(path)
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def brand_paths(client):
    brands = (await data_at(client, BRANDS))["items"]
    return {brand["code"]: (brand["id"], f"{BRANDS}/{brand['id']}") for brand in brands}


def intake_row(number, code, **identity):
    return {
        "row_no": number,
        "manufacture_month": "2026-12",
        "batch_code": code,
        "usage_class": "test",
        **identity,
    }


def intake_body(brand, rows):
    return {
        "format": "form",
        "dataset": "batches",
        "mode": "create_drafts",
        "schema_version": "v1",
        "brand_id": brand,
        "rows": rows,
    }


async def precheck(client, body, key=None):
    response = await client.post(IMPORTS, json=body, headers={"Idempotency-Key": key or uuid4().hex})
    assert response.status_code == 201, response.text
    result = response.json()["data"]
    assert response.headers["etag"] == f'"{result["version"]}"'
    assert result["brand_id"] == body["brand_id"]
    return result


async def checked_rows(client, intake):
    result = await data_at(client, f"{BULK}/{intake['id']}/rows?page=1&page_size=20")
    assert result["total"] == len(result["items"])
    return {row["source_row"]: row for row in result["items"]}


async def confirm(client, intake, key=None):
    return await client.post(
        f"{BULK}/{intake['id']}/confirm",
        headers={"If-Match": f'"{intake["version"]}"', "Idempotency-Key": key or uuid4().hex},
        json={"validation_digest": intake["validation_digest"]},
    )


async def set_model_defaults(client, model_path, name):
    defaults = f"{model_path}/default-basics"
    previous = await data_at(client, defaults)
    response = await client.patch(
        defaults,
        headers={"If-Match": f'"{previous["version"]}"'},
        json={"basic_info": {"product_name": name}},
    )
    assert response.status_code == 200, response.text
    result = response.json()["data"]
    assert result["adopted_revision_id"]
    return result


def drafts_and_audited_ids(dsn, brand):
    with psycopg.connect(dsn) as connection:
        drafts = connection.execute(
            "SELECT id::text, batch_code FROM public.production_batches WHERE brand_id = %s",
            (brand,),
        ).fetchall()
        events = connection.execute(
            "SELECT object_id FROM public.audit_events WHERE brand_id = %s AND action = 'batch_create'",
            (brand,),
        ).fetchall()
    return dict(drafts), [item[0] for item in events]


def test_bulk_precheck_reports_rows_and_leaves_batch_data_unchanged(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (client, _):
            brands = await brand_paths(client)
            brand, brand_path = brands["charmast"]
            _, model, variant = await sample(client, brand_path)
            other_color = await create(client, f"{brand_path}/models/{model['id']}/variants", color_name="另一颜色")
            _, _, other_variant = await sample(client, brands["veger"][1])
            different_model = await create(
                client, f"{brand_path}/models", factory_model="另一工厂型号", brand_model="另一型号",
            )
            batches = f"{brand_path}/batches"
            existing = await create(
                client, batches, variant_id=variant["id"], manufacture_month="2026-12",
                batch_code="0001-existing", usage_class="test",
            )
            payload = intake_body(brand, [
                intake_row(1, "0001-existing", model_id=model["id"], manufacture_month="2027-01"),
                intake_row(2, "0002-duplicate", variant_id=variant["id"]),
                intake_row(3, "0002-duplicate", model_key=model["model_key"], color_key=other_color["color_key"]),
                intake_row(4, "0003-month", variant_id=variant["id"], manufacture_month="2026-13"),
                intake_row(5, "0004-other", variant_id=other_variant["id"]),
                intake_row(6, "0005-model", model_id=different_model["id"], variant_id=variant["id"]),
                intake_row(7, 123, variant_id=variant["id"]),
                intake_row(8, "0006-valid", variant_id=variant["id"]),
                intake_row(9, "0007-owner", variant_id=variant["id"], owner_id=str(uuid4())),
            ])
            intake = await precheck(client, payload)
            assert intake["status"] == "invalid"
            summary = intake["summary"]
            assert summary == {"total": 9, "valid": 1, "duplicates": 3, "invalid": 5, "processed": 0}
            rows = await checked_rows(client, intake)
            assert set(rows) == set(range(1, 10))
            assert rows[1]["outcome"] == "duplicate"
            assert rows[1]["existing_batch_id"] == existing["id"]
            assert [rows[number]["outcome"] for number in (2, 3)] == ["duplicate", "duplicate"]
            invalid_fields = {4: "manufacture_month", 5: "variant_id", 6: "model_id", 7: "batch_code", 9: "owner_id"}
            for number, field in invalid_fields.items():
                row = rows[number]
                assert row["outcome"] == "invalid" and row["issues"]
                assert all(issue["field"] and issue["code"] and issue["message"] for issue in row["issues"])
                assert any(issue["field"] == field for issue in row["issues"])
            assert rows[8]["outcome"] == "valid"
            assert rows[8]["batch_code"] == "0006-valid"
            assert rows[8]["model_name"] == model["brand_model"]
            assert rows[8]["color_name"] == variant["color_name"]
            assert rows[8]["batch_id"] is None
            rejection = await confirm(client, intake)
            assert rejection.status_code == 409 and rejection.json()["code"] == "IMPORT_NOT_READY"
            assert drafts_and_audited_ids(database_dsn, brand) == ({existing["id"]: "0001-existing"}, [existing["id"]])

    run(check())


def test_bulk_intake_preserves_codes_and_replays_one_atomic_confirmation(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (client, user):
            brand, brand_path = (await brand_paths(client))["charmast"]
            model_path, model, variant = await sample(client, brand_path)
            defaults = await set_model_defaults(client, model_path, "批量录入样品")
            expected_codes = {"0001 Z-a", "0002 Z-B"}
            body = intake_body(brand, [
                intake_row(10, "0001 Z-a", model_id=model["id"], variant_id=variant["id"], owner_id=str(user)),
                intake_row(20, "0002 Z-B", model_key=model["model_key"]),
            ])
            key = uuid4().hex
            intake = await precheck(client, body, key)
            assert intake["status"] == "ready" and intake["summary"]["valid"] == 2
            assert await precheck(client, body, key) == intake
            changed = {**body, "rows": [{**body["rows"][0], "batch_code": "changed"}, body["rows"][1]]}
            conflict = await client.post(IMPORTS, json=changed, headers={"Idempotency-Key": key})
            assert conflict.status_code == 409 and conflict.json()["code"] == "IDEMPOTENCY_CONFLICT"
            assert drafts_and_audited_ids(database_dsn, brand) == ({}, [])

            confirmation_key = uuid4().hex
            first, second = await asyncio.gather(
                confirm(client, intake, confirmation_key),
                confirm(client, intake, confirmation_key),
            )
            assert (first.status_code, second.status_code) == (200, 200), (first.text, second.text)
            result = first.json()["data"]
            assert second.json()["data"] == result
            assert result["status"] == "succeeded" and result["summary"]["processed"] == 2
            assert result["id"] == intake["id"]
            assert result["version"] > intake["version"]
            assert result == await data_at(client, f"{BULK}/{intake['id']}")

            rows = await checked_rows(client, intake)
            assert set(rows) == {10, 20}
            assert {row["outcome"] for row in rows.values()} == {"applied"}
            draft_ids = {row["batch_id"] for row in rows.values()}
            assert None not in draft_ids and len(draft_ids) == 2
            records = (await data_at(client, f"{brand_path}/batches"))["items"]
            assert {batch["id"] for batch in records} == draft_ids
            assert {batch["batch_code"] for batch in records} == expected_codes
            assert len({batch["content_subject_id"] for batch in records}) == 2
            for batch in records:
                assert batch["draft_state"] == "draft" and batch["published_state"] == "unpublished"
                assert batch["route"] is None and batch["draft_version"] == 1
                assert batch["basic_info"] == {"product_name": "批量录入样品"}
                assert batch["source"]["revision_id"] == defaults["adopted_revision_id"]
            first_entry = next(batch for batch in records if batch["batch_code"] == "0001 Z-a")
            assert first_entry["owner_id"] == str(user)
            assert rows[20]["color_name"] is None
            assert next(batch for batch in records if batch["batch_code"] == "0002 Z-B")["variant_id"] is None
            drafts, events = drafts_and_audited_ids(database_dsn, brand)
            assert set(drafts) == draft_ids and set(drafts.values()) == expected_codes
            assert sorted(events) == sorted(draft_ids)

    run(check())


def test_bulk_intake_rejects_unsafe_metadata_without_losing_valid_text(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (client, _):
            brand, brand_path = (await brand_paths(client))["charmast"]
            _, _, variant = await sample(client, brand_path)
            identity = {"variant_id": variant["id"]}
            headers = {"Content-Type": "application/json", "Idempotency-Key": uuid4().hex}
            response = await client.post(IMPORTS, headers=headers, content=json.dumps(intake_body(brand, [
                intake_row(1, "A\x00B", **identity),
                intake_row(2, "A\ud800B", **identity),
                intake_row(3, float("nan"), **identity),
                intake_row(4, "0001", **identity, **{"\ud800": "ignored"}),
            ])))
            assert response.status_code == 201, response.text
            rows = await checked_rows(client, response.json()["data"])
            assert [rows[number]["issues"][0]["code"] for number in rows] == [
                "INVALID_FIELD", "INVALID_FIELD", "INVALID_FIELD", "UNEXPECTED_FIELD",
            ]

            oversized = await client.post(IMPORTS, headers={"Idempotency-Key": uuid4().hex}, json=intake_body(brand, [
                intake_row(1, "X" * 200_001, **identity),
            ]))
            assert oversized.status_code == 422

            code = r"0001\batch"
            accepted = await precheck(client, intake_body(brand, [intake_row(1, code, **identity)]))
            assert accepted["status"] == "ready"
            assert (await confirm(client, accepted)).status_code == 200
            assert list(drafts_and_audited_ids(database_dsn, brand)[0].values()) == [code]

    run(check())


def test_bulk_confirmation_requires_authentication_and_the_checked_source(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (client, _):
            brand, brand_path = (await brand_paths(client))["charmast"]
            model_path, _, variant = await sample(client, brand_path)
            template = await client.get("/api/v1/bulk-templates/batches?format=csv&schema_version=v1")
            assert template.status_code == 200
            assert "text/csv" in template.headers["content-type"]
            columns = next(csv.reader(StringIO(template.content.decode("utf-8-sig"))))
            assert columns == [
                "model_key", "color_key", "manufacture_month", "batch_code", "usage_class", "owner_id",
            ]
            body = intake_body(brand, [intake_row(1, "0001-source", variant_id=variant["id"])])
            preview = await precheck(client, body)
            assert preview["status"] == "ready"
            anonymous = {"Cookie": ""}
            for path in (f"{BULK}/{preview['id']}", f"{BULK}/{preview['id']}/rows"):
                assert (await client.get(path, headers=anonymous)).status_code == 401
            unsigned = await client.post(
                f"{BULK}/{preview['id']}/confirm",
                headers={**anonymous, "Idempotency-Key": uuid4().hex, "If-Match": f'"{preview["version"]}"'},
                json={"validation_digest": preview["validation_digest"]},
            )
            assert unsigned.status_code == 401
            assert drafts_and_audited_ids(database_dsn, brand) == ({}, [])

            await set_model_defaults(client, model_path, "预检查后才采用的默认版本")
            rejected = await confirm(client, preview)
            assert rejected.status_code == 409 and rejected.json()["code"] == "IMPORT_VALIDATION_STALE"
            assert drafts_and_audited_ids(database_dsn, brand) == ({}, [])
            fresh = await precheck(client, body)
            assert fresh["status"] == "ready" and fresh["validation_digest"] != preview["validation_digest"]
            created = await confirm(client, fresh)
            assert created.status_code == 200, created.text
            drafts, events = drafts_and_audited_ids(database_dsn, brand)
            assert list(drafts.values()) == ["0001-source"] and events == list(drafts)

    run(check())


def test_overlapping_bulk_confirmations_do_not_leave_partial_drafts(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (client, _):
            brand, brand_path = (await brand_paths(client))["charmast"]
            _, _, variant = await sample(client, brand_path)
            left = await precheck(client, intake_body(brand, [
                intake_row(1, "0001-left", variant_id=variant["id"]),
                intake_row(2, "0003-shared", variant_id=variant["id"]),
            ]))
            right = await precheck(client, intake_body(brand, [
                intake_row(1, "0002-right", variant_id=variant["id"]),
                intake_row(2, "0003-shared", variant_id=variant["id"]),
            ]))
            assert left["status"] == right["status"] == "ready"
            left_result, right_result = await asyncio.gather(confirm(client, left), confirm(client, right))
            assert sorted([left_result.status_code, right_result.status_code]) == [200, 409], (
                left_result.text, right_result.text,
            )
            if left_result.status_code == 200:
                private_code, success, failure = "0001-left", left_result, right_result
            else:
                private_code, success, failure = "0002-right", right_result, left_result
            assert success.json()["data"]["summary"]["processed"] == 2
            assert failure.json()["code"] == "IMPORT_VALIDATION_STALE"
            drafts, events = drafts_and_audited_ids(database_dsn, brand)
            assert set(drafts.values()) == {private_code, "0003-shared"}
            assert len(events) == 2 and set(events) == set(drafts)

    run(check())


def test_unique_key_conflict_after_first_write_rolls_back_all_drafts(database_dsn, monkeypatch):
    from app.modules.catalog import bulk_repository

    async def check():
        async with brand_client(database_dsn) as (client, _):
            brand, brand_path = (await brand_paths(client))["charmast"]
            _, _, variant = await sample(client, brand_path)
            preview = await precheck(client, intake_body(brand, [
                intake_row(1, "0001-first", variant_id=variant["id"]),
                intake_row(2, "0002-conflict", variant_id=variant["id"]),
            ]))
            assert preview["status"] == "ready"
            insert_entry = bulk_repository.insert_entry
            recorded_codes = []

            async def insert_with_conflict(connection, entry, brand_id, parent_id, body, actor):
                entry_id = await insert_entry(connection, entry, brand_id, parent_id, body, actor)
                recorded_codes.append(body.batch_code)
                if body.batch_code == "0002-conflict":
                    await insert_entry(connection, entry, brand_id, parent_id, body, actor)
                return entry_id

            with monkeypatch.context() as patch:
                patch.setattr(bulk_repository, "insert_entry", insert_with_conflict)
                rejected = await confirm(client, preview)
            assert rejected.status_code == 409 and rejected.json()["code"] == "IMPORT_VALIDATION_STALE"
            assert recorded_codes == ["0001-first", "0002-conflict"]
            assert drafts_and_audited_ids(database_dsn, brand) == ({}, [])
            rows = await checked_rows(client, preview)
            assert all(row["batch_id"] is None for row in rows.values())

    run(check())
