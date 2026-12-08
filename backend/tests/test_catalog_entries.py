import asyncio
from uuid import uuid4

import psycopg
import pytest
from psycopg.errors import ForeignKeyViolation

from app.modules.catalog.entry_content import with_basic_info
from test_brand_configuration import BRANDS, brand_client
from test_staff_authentication import database_dsn, run


async def create(client, path, **body):
    response = await client.post(path, json=body, headers={"Idempotency-Key": uuid4().hex})
    assert response.status_code == 201, response.text
    result = response.json()["data"]
    assert response.headers["etag"] == '"1"'
    assert response.headers["location"] == f"{path}/{result['id']}"
    return result


async def sample(client, brand_path, color="深灰"):
    model = await create(
        client, f"{brand_path}/models", factory_model="000X-A", brand_model="X 系列", model_key="X-series",
    )
    model_path = f"{brand_path}/models/{model['id']}"
    variant = await create(client, f"{model_path}/variants", color_name=color, color_key="dark")
    return model_path, model, variant


def test_basic_document_revisions_keep_field_identifiers():
    defaults = {"summary": {}, "theme": {}, "blocks": [], "fields": [], "attachments": []}
    original = with_basic_info(defaults, {"rated_voltage": "3.7 V", "product_name": "样品电池"})
    edited = with_basic_info(original, {"rated_voltage": "3.8 V"})
    assert defaults["fields"] == []
    assert original["fields"][0]["value"] == "样品电池"
    assert edited["fields"][0]["value"] is None
    assert edited["fields"][1]["value"] == "3.8 V"
    assert edited["fields"][1]["field_id"] == original["fields"][1]["field_id"]
    assert edited["blocks"][0]["block_id"] == original["blocks"][0]["block_id"]
    inherited = with_basic_info(original, {"rated_voltage": "3.9 V"}, replace=False)
    assert inherited["fields"][0]["value"] == original["fields"][0]["value"]
    assert inherited["fields"][1]["value"] == "3.9 V"


def test_model_create_with_initial_colors_is_atomic_and_idempotent(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (client, _):
            brand = (await client.get(BRANDS)).json()["data"]["items"][0]
            path = f"{BRANDS}/{brand['id']}/models"
            body = {"factory_model": "初始工厂型号", "brand_model": "初始颜色型号", "model_key": "initial-colors"}
            headers = {"Idempotency-Key": uuid4().hex}
            invalid = await client.post(path, json={**body, "color_names": ["蓝黑", "蓝黑"]}, headers=headers)
            assert invalid.status_code == 422
            assert (await client.get(path)).json()["data"]["total"] == 0

            colors = ["蓝黑", "银灰", "珍珠白"]
            payload = {**body, "color_names": colors}
            response, replay = await asyncio.gather(
                client.post(path, json=payload, headers=headers),
                client.post(path, json=payload, headers=headers),
            )
            assert response.status_code == 201 and replay.status_code == 201
            model = response.json()["data"]
            assert model == replay.json()["data"]
            assert model["variant_count"] == len(colors) and set(model["color_names"]) == set(colors)
            variants = (await client.get(f"{path}/{model['id']}/variants")).json()["data"]["items"]
            assert {item["color_name"] for item in variants} == set(colors)
            assert all(item["model_id"] == model["id"] and item["default_subject_id"] for item in variants)
            assert len({item["color_key"] for item in variants}) == len(colors)
            changed = await client.post(path, json={**body, "color_names": ["橙色"]}, headers=headers)
            assert changed.status_code == 409 and changed.json()["code"] == "IDEMPOTENCY_CONFLICT"

            no_colors = {"factory_model": "常规工厂型号", "brand_model": "待补颜色型号"}
            empty_headers = {"Idempotency-Key": uuid4().hex}
            old = await client.post(path, json=no_colors, headers=empty_headers)
            empty = await client.post(path, json={**no_colors, "color_names": []}, headers=empty_headers)
            assert old.status_code == 201 and empty.status_code == 201
            assert old.json()["data"] == empty.json()["data"]
            assert old.json()["data"]["variant_count"] == 0

    run(check())


def test_catalog_brand_scope_filters_and_batch_draft_isolation(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (client, user_id):
            first, second = (await client.get(BRANDS)).json()["data"]["items"][:2]
            brand_path, other_path = (f"{BRANDS}/{brand['id']}" for brand in (first, second))
            model_path, model, variant = await sample(client, brand_path)
            _, other_model, other_variant = await sample(client, other_path)
            color_path = f"{model_path}/variants/{variant['id']}"
            pale = await create(client, f"{model_path}/variants", color_name="银灰")
            extra_colors = ("墨蓝", "珍珠白", "樱花粉", "香槟金")
            for color_name in extra_colors:
                await create(client, f"{model_path}/variants", color_name=color_name)
            expected_colors = {"深灰", "银灰", *extra_colors}
            assert model["default_subject_id"] and variant["default_subject_id"]
            assert model["model_key"] == other_model["model_key"] and model["id"] != other_model["id"]
            read_model = (await client.get(f"{brand_path}/models", params={"q": "银灰", "sort": "name"})).json()["data"]
            assert read_model["total"] == 1 and read_model["items"][0]["variant_count"] == len(expected_colors)
            assert set(read_model["items"][0]["color_names"]) == expected_colors
            all_models = "/api/v1/catalog/models"
            result = await client.get(all_models, params={"page_size": 10})
            assert result.status_code == 200, result.text
            data = result.json()["data"]
            assert data["total"] == 2
            assert {(row["id"], row["brand_code"], row["brand_name"]) for row in data["items"]} == {
                (model["id"], first["code"], first["internal_name"]),
                (other_model["id"], second["code"], second["internal_name"]),
            }
            filtered = (await client.get(all_models, params={"q": "银灰", "status": "active"})).json()["data"]
            assert filtered["total"] == 1 and filtered["items"][0]["id"] == model["id"]
            assert set(filtered["items"][0]["color_names"]) == expected_colors
            next_page = (await client.get(all_models, params={"page": 2, "page_size": 10})).json()["data"]
            assert next_page["total"] == 2 and next_page["items"] == []
            other_models = (await client.get(f"{other_path}/models")).json()["data"]
            assert [row["id"] for row in other_models["items"]] == [other_model["id"]]
            assert other_models["items"][0]["color_names"] == ["深灰"]

            batches = f"{brand_path}/batches"
            initial = {"product_name": "测试型号", "rated_capacity": "2.6 Ah"}
            body = {
                "variant_id": variant["id"], "batch_code": "0001-R a", "manufacture_month": "2026-11",
                "usage_class": "production", "owner_id": str(user_id), "basic_info": initial,
            }
            item = await create(client, batches, **body)
            same_month = await create(client, batches, **{**body, "batch_code": "0002-R a", "owner_id": None})
            model_defaults = await client.get(f"{model_path}/batch-defaults")
            assert model_defaults.status_code == 200, model_defaults.text
            other_color = await create(client, batches, **{**body, "batch_code": "0001-R white", "variant_id": pale["id"]})
            across_month = await create(client, batches, **{
                **body, "batch_code": "0001-R dec", "manufacture_month": "2026-12",
                "model_id": model["id"], "variant_id": None,
                "expected_source_revision_id": (model_defaults.json()["data"]["source"] or {}).get("revision_id"),
            })
            assert across_month["model_id"] == model["id"]
            assert across_month["variant_id"] is None and across_month["color_name"] is None
            assert across_month["legacy_model_duplicate"] is False
            for competing in ({"variant_id": pale["id"]}, {"manufacture_month": "2026-12"},
                              {"model_id": model["id"], "variant_id": None}):
                duplicate = await client.post(
                    batches, json={**body, **competing}, headers={"Idempotency-Key": uuid4().hex},
                )
                assert duplicate.status_code == 409 and duplicate.json()["code"] == "BATCH_DUPLICATE"
            other = await create(client, f"{other_path}/batches", **{**body, "variant_id": other_variant["id"]})
            assert len({entry["content_subject_id"] for entry in (item, same_month, other_color, across_month, other)}) == 5
            assert item["batch_code"] == "0001-R a"
            assert item["basic_info"] == initial and item["draft_version"] == 1
            assert item["route"] is None and item["published_state"] == "unpublished" and item["draft_state"] == "draft"
            assert item["owner"]["id"] == str(user_id) and item["owner"]["display_name"] == "品牌管理员"
            assert item["factory_model"] == "000X-A" and item["color_name"] == "深灰"
            assert item["updated_by"] == str(user_id) and item["updated_by_name"] == "品牌管理员"
            assert (await client.get(f"{batches}/{other['id']}")).status_code == 404
            rejects = await client.post(
                batches, json={**body, "variant_id": other_variant["id"]}, headers={"Idempotency-Key": uuid4().hex},
            )
            assert rejects.status_code == 404
            params = {"q": "X 系列", "variant_id": variant["id"], "month_from": "2026-11", "month_to": "2026-11"}
            result = await client.get(batches, params={**params, "sort": "-manufacture_month", "page_size": 10})
            assert result.status_code == 200, result.text
            assert result.json()["data"]["total"] == 2
            assert (await client.get(batches, params={"unassigned": True})).json()["data"]["total"] == 1
            assert (await client.get(batches, params={"owner_id": str(user_id)})).json()["data"]["total"] == 3
            assert (await client.get(batches, params={"model_id": model["id"], "variant_id": other_variant["id"]})).status_code == 404
            assert (await client.get(batches, params={"page_size": 17})).status_code == 422
            assert (await client.get(batches, params={"month_from": "2026-13"})).status_code == 422

            all_batches = "/api/v1/catalog/batches"
            response = await client.get(all_batches, params={"sort": "-manufacture_month", "page_size": 10})
            assert response.status_code == 200, response.text
            data = response.json()["data"]
            assert data["total"] == 5 and data["items"][0]["id"] == across_month["id"]
            assert {(row["id"], row["brand_id"]) for row in data["items"]} == {
                (row["id"], first["id"]) for row in (item, same_month, other_color, across_month)
            } | {(other["id"], second["id"])}
            next_page = (await client.get(all_batches, params={"page": 2, "page_size": 10})).json()["data"]
            assert next_page == {"items": [], "total": 5, "page": 2, "page_size": 10}
            filtered = (await client.get(all_batches, params={
                "q": "0001-r", "owner_id": str(user_id), "month_to": "2026-11", "published_state": "unpublished",
            })).json()["data"]
            assert {row["id"] for row in filtered["items"]} == {item["id"], other_color["id"], other["id"]}
            model_color = (await client.get(all_batches, params={"model_id": model["id"], "variant_id": pale["id"]})).json()["data"]
            assert [row["id"] for row in model_color["items"]] == [other_color["id"]]
            model_batches = (await client.get(all_batches, params={"model_id": model["id"]})).json()["data"]
            assert {row["id"] for row in model_batches["items"]} == {
                row["id"] for row in (item, same_month, other_color, across_month)
            }
            assert (await client.get(all_batches, params={"model_id": model["id"], "variant_id": other_variant["id"]})).status_code == 422

            owners = (await client.get("/api/v1/catalog/owners", params={"q": "管理员"})).json()["data"]
            assert owners["items"] == [{"id": str(user_id), "display_name": "品牌管理员"}]

            version = await client.patch(
                f"{batches}/{item['id']}", headers={"If-Match": '"1"'},
                json={"basic_info": {**initial, "rated_capacity": "2.8 Ah"}},
            )
            assert version.status_code == 200 and version.headers["etag"] == '"2"'
            assert version.json()["data"]["draft_version"] == 2
            assert (await client.get(f"{batches}/{same_month['id']}")).json()["data"]["basic_info"] == initial
            renamed = await client.patch(color_path, headers={"If-Match": '"1"'}, json={"color_name": "石墨灰"})
            assert renamed.status_code == 200 and renamed.json()["data"]["color_key"] == "dark"
            item_detail = (await client.get(f"{batches}/{item['id']}")).json()["data"]
            assert item_detail["color_name"] == "石墨灰" and item_detail["id"] == item["id"]
            with psycopg.connect(database_dsn) as connection, pytest.raises(ForeignKeyViolation):
                connection.execute(
                    "UPDATE public.production_batches SET variant_id = %s WHERE id = %s",
                    (other_variant["id"], item["id"]),
                )

    run(check())


def test_model_batches_allow_blank_details_and_save_multicolor_rows_atomically(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (client, _):
            first, second = (await client.get(BRANDS)).json()["data"]["items"][:2]
            brand_path = f"{BRANDS}/{first['id']}"
            model_path, model, existing_color = await sample(client, brand_path)
            _, _, foreign_color = await sample(client, f"{BRANDS}/{second['id']}")
            batch_path = f"{model_path}/batches"
            payload = {"batches": [
                {"usage_class": "test", "variant_ids": [existing_color["id"]], "new_color_names": ["白色"]},
                {"usage_class": "test"},
                {"usage_class": "test", "batch_code": "0007", "manufacture_month": "2026-02",
                 "new_color_names": ["白色"]},
            ]}
            headers = {"Idempotency-Key": uuid4().hex}
            result = await client.post(batch_path, json=payload, headers=headers)
            assert result.status_code == 201, result.text
            items = result.json()["data"]["items"]
            assert len({row["id"] for row in items}) == 3
            first_batch, blank_batch, recorded_batch = items
            assert first_batch["batch_code"] is None and first_batch["manufacture_month"] is None
            assert set(first_batch["color_names"]) == {"深灰", "白色"}
            assert blank_batch["batch_code"] is None and blank_batch["variant_ids"] == []
            assert recorded_batch["batch_code"] == "0007" and recorded_batch["manufacture_month"] == "2026-02"
            assert (await client.post(batch_path, json=payload, headers=headers)).json()["data"]["items"] == items

            model_colors = (await client.get(f"{model_path}/variants")).json()["data"]["items"]
            white, = [row for row in model_colors if row["color_name"] == "白色"]
            assert white["batch_count"] == 2
            by_white = await client.get(f"{brand_path}/batches", params={"variant_id": white["id"]})
            assert {row["id"] for row in by_white.json()["data"]["items"]} == {first_batch["id"], recorded_batch["id"]}
            same_model = await client.get(f"{brand_path}/batches", params={"model_id": model["id"]})
            assert same_model.json()["data"]["total"] == 3

            rejected = await client.post(batch_path, headers={"Idempotency-Key": uuid4().hex}, json={"batches": [
                {"usage_class": "test", "batch_code": "0010", "new_color_names": ["本次不保存"]},
                {"usage_class": "test", "batch_code": "0007"},
            ]})
            assert rejected.status_code == 409 and rejected.json()["details"]["row"] == 2
            invalid_color = await client.post(batch_path, headers={"Idempotency-Key": uuid4().hex}, json={"batches": [
                {"usage_class": "test", "variant_ids": [foreign_color["id"]]},
            ]})
            assert invalid_color.status_code == 404 and invalid_color.json()["details"]["row"] == 1
            assert (await client.get(f"{brand_path}/batches")).json()["data"]["total"] == 3
            assert (await client.get(f"{model_path}/variants")).json()["data"]["total"] == 2

            update = await client.patch(f"{brand_path}/batches/{recorded_batch['id']}", headers={"If-Match": '"1"'},
                                        json={"batch_code": None, "manufacture_month": None, "variant_ids": []})
            assert update.status_code == 200, update.text
            updated = update.json()["data"]
            assert updated["batch_code"] is None and updated["manufacture_month"] is None
            assert updated["variant_ids"] == [] and updated["color_names"] == []

    run(check())


def test_catalog_create_idempotency_duplicate_and_version_conflict(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (client, user_id):
            brand = (await client.get(BRANDS)).json()["data"]["items"][0]
            base = f"{BRANDS}/{brand['id']}"
            model_path, _, color = await sample(client, base)
            renamed = await client.patch(model_path, headers={"If-Match": '"1"'}, json={"brand_model": "更新型号"})
            assert renamed.status_code == 200 and renamed.headers["etag"] == '"2"'
            assert renamed.json()["data"]["model_key"] == "X-series"
            batches = f"{base}/batches"
            request_body = {
                "variant_id": color["id"], "batch_code": "0001", "manufacture_month": "2026-01", "usage_class": "test",
            }
            assert (await client.post(batches, json=request_body)).json()["code"] == "IDEMPOTENCY_KEY_REQUIRED"
            wrong = await client.post(
                batches, json=request_body, headers={"Idempotency-Key": uuid4().hex, "X-CSRF-Token": "wrong"},
            )
            assert wrong.status_code == 403
            key = uuid4().hex
            request_headers = {"Idempotency-Key": key}
            posted = await asyncio.gather(
                client.post(batches, json=request_body, headers=request_headers),
                client.post(batches, json=request_body, headers=request_headers),
            )
            assert [response.status_code for response in posted] == [201, 201]
            first, replay = (response.json()["data"] for response in posted)
            assert first == replay
            duplicate = await client.post(batches, json=request_body, headers={"Idempotency-Key": uuid4().hex})
            assert duplicate.status_code == 409 and duplicate.json()["code"] == "BATCH_DUPLICATE"
            changed = await client.post(batches, json={**request_body, "batch_code": "0002"}, headers=request_headers)
            assert changed.status_code == 409 and changed.json()["code"] == "IDEMPOTENCY_CONFLICT"
            detail = f"{batches}/{first['id']}"
            stale_headers = {"If-Match": '"1"'}
            updates = await asyncio.gather(
                client.patch(detail, json={"batch_code": "0003"}, headers=stale_headers),
                client.patch(detail, json={"batch_code": "0004"}, headers=stale_headers),
            )
            assert sorted(response.status_code for response in updates) == [200, 412]
            assert (await client.patch(detail, json={"owner_id": None})).status_code == 428
            archived = await client.patch(detail, json={"status": "archived"}, headers={"If-Match": '"2"'})
            assert archived.status_code == 409
            leading = await client.post(
                batches, json={**request_body, "batch_code": " 0005"}, headers={"Idempotency-Key": uuid4().hex},
            )
            assert leading.status_code == 422
            with psycopg.connect(database_dsn) as connection:
                events = dict(connection.execute("""
                    SELECT action, count(*) FROM public.audit_events
                    WHERE actor_id = %s AND object_id = %s GROUP BY action
                """, (user_id, first["id"])).fetchall())
                assert events == {"batch_create": 1, "batch_update": 1}

    run(check())
