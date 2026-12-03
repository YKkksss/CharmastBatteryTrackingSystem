import asyncio
from hashlib import sha256
from uuid import uuid4

import psycopg
from psycopg.types.json import Jsonb

from app.modules.catalog.entry_schemas import BatchCreate
from test_brand_configuration import BRANDS, brand_client
from test_catalog_entries import create, sample
from test_staff_authentication import database_dsn, run


async def workspaces(client):
    response = await client.get(BRANDS)
    assert response.status_code == 200, response.text
    return {item["code"]: item for item in response.json()["data"]["items"]}


async def read(client, path):
    response = await client.get(path)
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def save(client, path, info, version, next_version):
    response = await client.patch(path, json={"basic_info": info}, headers={"If-Match": f'"{version}"'})
    assert response.status_code == 200, response.text
    assert response.headers["etag"] == f'"{next_version}"'
    return response.json()["data"]


def batch_body(variant_id, code):
    return {
        "variant_id": variant_id,
        "batch_code": code,
        "manufacture_month": "2026-12",
        "usage_class": "test",
    }


def adopt_document(dsn, brand_id, subject_id, document):
    with psycopg.connect(dsn) as connection:
        result = connection.execute("""
            WITH revision AS (
                INSERT INTO public.content_revisions (
                    brand_id, subject_id, revision_no, revision_kind, parent_revision_id,
                    schema_version, source_locale, source_data, content_hash
                )
                SELECT brand_id, id, draft_version + 1, 'draft', draft_revision_id,
                       1, 'en', source.document, sha256(convert_to(source.document::text, 'UTF8'))
                FROM public.content_subjects, (VALUES (%s::jsonb)) AS source(document)
                WHERE brand_id = %s AND id = %s
                RETURNING id, revision_no
            )
            UPDATE public.content_subjects AS subject
            SET draft_revision_id = revision.id, draft_version = revision.revision_no,
                effective_revision_id = revision.id
            FROM revision
            WHERE subject.brand_id = %s AND subject.id = %s
            RETURNING revision.id, revision.revision_no
        """, (Jsonb(document), brand_id, subject_id, brand_id, subject_id))
        revision_id, version = result.fetchone()
        return str(revision_id), version


def test_batch_defaults_are_frozen_and_edits_stay_with_the_selected_batch(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (client, user_id):
            brand = (await workspaces(client))["charmast"]
            brand_path = f"{BRANDS}/{brand['id']}"
            model_path, model, color = await sample(client, brand_path)
            settings_path = f"{model_path}/default-basics"
            preview_path = f"{model_path}/variants/{color['id']}/batch-defaults"
            batches_path = f"{brand_path}/batches"
            initial = await read(client, settings_path)
            assert initial == {
                "subject_id": model["default_subject_id"],
                "basic_info": {},
                "version": 1,
                "adopted_revision_id": None,
                "adopted_version": None,
            }
            assert await read(client, preview_path) == {"basic_info": {}, "source": None}

            first_values = {"product_name": "原型号电池", "rated_voltage": "3.7 V", "chemistry": "锂离子"}
            missing_tag = await client.patch(settings_path, json={"basic_info": first_values})
            assert missing_tag.status_code == 428
            first_default = await save(client, settings_path, first_values, 1, 2)
            first_source = {
                "kind": "model_default", "revision_id": first_default["adopted_revision_id"], "version": 2,
            }
            assert first_default["basic_info"] == first_values and first_default["adopted_version"] == 2
            assert first_source["revision_id"]
            assert await read(client, preview_path) == {"basic_info": first_values, "source": first_source}

            first_body = {
                **batch_body(color["id"], "0001-R"),
                "expected_source_revision_id": first_source["revision_id"],
            }
            first_headers = {"Idempotency-Key": uuid4().hex}
            response = await client.post(batches_path, json=first_body, headers=first_headers)
            assert response.status_code == 201, response.text
            first = response.json()["data"]
            second_body = {**batch_body(color["id"], "0002-R"), "basic_info": {}}
            second_headers = {"Idempotency-Key": uuid4().hex}
            response = await client.post(batches_path, json=second_body, headers=second_headers)
            assert response.status_code == 201, response.text
            second = response.json()["data"]
            changed = await client.post(
                batches_path, headers=second_headers, json={**second_body, "basic_info": {"product_name": None}},
            )
            assert changed.status_code == 409 and changed.json()["code"] == "IDEMPOTENCY_CONFLICT"
            for batch in (first, second):
                assert batch["basic_info"] == first_values and batch["source"] == first_source
                assert batch["draft_version"] == 1 and batch["published_state"] == "unpublished"
            assert first["content_subject_id"] != second["content_subject_id"]

            updated_values = {"product_name": "调整型号电池", "rated_voltage": "3.9 V", "chemistry": "磷酸铁锂"}
            second_default = await save(client, settings_path, updated_values, 2, 3)
            assert second_default["adopted_revision_id"] != first_source["revision_id"]
            second_source = {
                "kind": "model_default", "revision_id": second_default["adopted_revision_id"], "version": 3,
            }
            assert await read(client, preview_path) == {"basic_info": updated_values, "source": second_source}
            replay = await client.post(batches_path, json=first_body, headers=first_headers)
            assert replay.status_code == 201 and replay.json()["data"] == first

            for invalid_revision in (first_source["revision_id"], None):
                rejected = await client.post(
                    batches_path, headers={"Idempotency-Key": uuid4().hex},
                    json={**batch_body(color["id"], "0003-R"), "expected_source_revision_id": invalid_revision},
                )
                assert rejected.status_code == 409 and rejected.json()["code"] == "DEFAULT_SOURCE_CHANGED"
            assert (await read(client, batches_path))["total"] == 2

            third_body = {
                **batch_body(color["id"], "0003-R"),
                "expected_source_revision_id": second_source["revision_id"],
                "basic_info": {"rated_voltage": None, "chemistry": "", "rated_capacity": "2.6 Ah"},
            }
            third_headers = {"Idempotency-Key": uuid4().hex}
            created_third = await client.post(batches_path, json=third_body, headers=third_headers)
            assert created_third.status_code == 201, created_third.text
            third = created_third.json()["data"]
            assert third["basic_info"] == {"product_name": "调整型号电池", "rated_capacity": "2.6 Ah"}
            assert third["source"] == second_source
            changed = await client.post(
                batches_path, headers=third_headers,
                json={**third_body, "basic_info": {"chemistry": "", "rated_capacity": "2.6 Ah"}},
            )
            assert changed.status_code == 409 and changed.json()["code"] == "IDEMPOTENCY_CONFLICT"

            edited_values = {**first_values, "rated_voltage": "3.8 V"}
            edited = await save(client, f"{batches_path}/{first['id']}", edited_values, 1, 2)
            assert edited["basic_info"] == edited_values and edited["draft_version"] == 2
            assert edited["source"] == first_source and edited["route"] is None
            assert edited["published_state"] == first["published_state"]
            persisted_second = await read(client, f"{batches_path}/{second['id']}")
            assert persisted_second["basic_info"] == first_values and persisted_second["source"] == first_source
            assert persisted_second["draft_version"] == 1
            assert (await read(client, settings_path))["basic_info"] == updated_values
            with psycopg.connect(database_dsn) as connection:
                count = connection.execute("""
                    SELECT count(*) FROM public.audit_events
                    WHERE actor_id = %s AND brand_id = %s AND object_id = %s
                      AND action = 'model_default_basics_update' AND outcome = 'success'
                """, (user_id, brand["id"], model["default_subject_id"])).fetchone()[0]
                assert count == 2

    run(check())


def test_default_saves_are_versioned_and_require_the_correct_brand_and_model(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (client, user_id):
            brands = await workspaces(client)
            base = f"{BRANDS}/{brands['charmast']['id']}"
            other_base = f"{BRANDS}/{brands['veger']['id']}"
            model_path, model, color = await sample(client, base)
            other_path, _, other_color = await sample(client, other_base)
            second_model = await create(client, f"{base}/models", factory_model="另一个工厂型号", brand_model="另一个型号")
            settings_path = f"{model_path}/default-basics"
            version_headers = {"If-Match": '"1"'}
            first_values = {"product_name": "并发资料甲"}
            second_values = {"product_name": "并发资料乙"}
            writes = await asyncio.gather(
                client.patch(settings_path, headers=version_headers, json={"basic_info": first_values}),
                client.patch(settings_path, headers=version_headers, json={"basic_info": second_values}),
            )
            assert sorted(response.status_code for response in writes) == [200, 412]
            failed = next(response for response in writes if response.status_code == 412)
            assert failed.json()["code"] == "VERSION_MISMATCH" and failed.headers["etag"] == '"2"'
            saved = next(response.json()["data"] for response in writes if response.status_code == 200)
            assert await read(client, settings_path) == saved

            wrong_path = f"{other_base}/models/{model['id']}/default-basics"
            assert (await client.get(wrong_path)).status_code == 404
            wrong_brand_save = await client.patch(wrong_path, headers=version_headers, json={"basic_info": second_values})
            assert wrong_brand_save.status_code == 404
            for wrong in (
                f"{model_path}/variants/{other_color['id']}/batch-defaults",
                f"{other_path}/variants/{color['id']}/batch-defaults",
                f"{base}/models/{second_model['id']}/variants/{color['id']}/batch-defaults",
            ):
                assert (await client.get(wrong)).status_code == 404, wrong

            wrong_source = await client.post(
                f"{other_base}/batches", headers={"Idempotency-Key": uuid4().hex},
                json={
                    **batch_body(other_color["id"], "0001-X"),
                    "expected_source_revision_id": saved["adopted_revision_id"],
                },
            )
            assert wrong_source.status_code == 409 and wrong_source.json()["code"] == "DEFAULT_SOURCE_CHANGED"
            missing_source = await create(
                client, f"{other_base}/batches", **batch_body(other_color["id"], "0001-X"),
                expected_source_revision_id=None,
            )
            assert missing_source["source"] is None and missing_source["basic_info"] == {}

            legacy_body = {**batch_body(other_color["id"], "0002-X"), "basic_info": {"product_name": "既有批次"}}
            legacy_headers = {"Idempotency-Key": uuid4().hex}
            created_legacy = await client.post(f"{other_base}/batches", json=legacy_body, headers=legacy_headers)
            assert created_legacy.status_code == 201, created_legacy.text
            legacy = BatchCreate.model_validate(legacy_body).model_dump_json(exclude={"expected_source_revision_id"})
            legacy_hash = sha256(f"batch:None:{legacy}".encode("utf-8")).digest()
            with psycopg.connect(database_dsn) as connection:
                connection.execute("""
                    UPDATE public.catalog_create_requests
                    SET request_hash = %s, response_data = response_data - 'source'
                    WHERE actor_id = %s AND brand_id = %s AND request_key = %s
                """, (legacy_hash, user_id, brands["veger"]["id"], legacy_headers["Idempotency-Key"]))
            replay = await client.post(f"{other_base}/batches", json=legacy_body, headers=legacy_headers)
            assert replay.status_code == 201, replay.text
            assert replay.json()["data"]["id"] == created_legacy.json()["data"]["id"]

    run(check())


def test_copy_preserves_existing_structure_and_attachment_version_fields(database_dsn):
    async def check():
        async with brand_client(database_dsn) as (client, _):
            brand = (await workspaces(client))["charmast"]
            brand_path = f"{BRANDS}/{brand['id']}"
            model_path, model, color = await sample(client, brand_path)
            attachment = {
                "slot_key": "reports/lab",
                "role": "report",
                "file_version_id": str(uuid4()),
                "grant_id": str(uuid4()),
                "display_name": "测试报告",
                "visible": True,
                "sort_order": 10,
            }
            block_id = str(uuid4())
            extra_field = {
                "field_id": str(uuid4()), "block_id": block_id, "semantic_key": "manufacturer_name",
                "label": "Manufacturer", "type": "text", "value": "Test manufacturer", "sort_order": 10,
            }
            template_id = brand["default_template_subject_id"]
            document = {
                "summary": {"title": "测试模板"},
                "theme": {"public_brand_name": "charmast"},
                "blocks": [{
                    "block_id": block_id, "semantic_key": "manufacturer", "title": "Manufacturer", "sort_order": 20,
                }],
                "fields": [extra_field],
                "attachments": [attachment],
            }
            template_revision, template_version = adopt_document(database_dsn, brand["id"], template_id, document)
            preview_path = f"{model_path}/variants/{color['id']}/batch-defaults"
            assert (await read(client, preview_path))["source"] == {
                "kind": "brand_template", "revision_id": template_revision, "version": template_version,
            }

            defaults = {**document, "summary": {"title": "型号默认资料"}}
            model_revision, model_version = adopt_document(database_dsn, brand["id"], model["default_subject_id"], defaults)
            current_defaults = await save(client, f"{model_path}/default-basics", {"rated_voltage": "3.7 V"}, model_version, model_version + 1)
            assert current_defaults["adopted_revision_id"] != model_revision
            assert (await read(client, preview_path))["source"]["kind"] == "model_default"
            batches_path = f"{brand_path}/batches"
            first = await create(client, batches_path, **batch_body(color["id"], "0001-A"))
            second = await create(client, batches_path, **batch_body(color["id"], "0002-A"))
            assert first["source"] == second["source"] and first["basic_info"] == second["basic_info"]
            cleared = await save(client, f"{batches_path}/{first['id']}", {}, 1, 2)
            assert cleared["basic_info"] == {} and cleared["source"] == first["source"]

            with psycopg.connect(database_dsn) as connection:
                snapshots = connection.execute("""
                    SELECT subject.id, revision.source_data
                    FROM public.content_subjects AS subject
                    JOIN public.content_revisions AS revision
                      ON revision.brand_id = subject.brand_id AND revision.subject_id = subject.id
                      AND revision.id = subject.draft_revision_id
                    WHERE subject.brand_id = %s AND subject.id = ANY(%s::uuid[])
                """, (brand["id"], [
                    first["content_subject_id"], second["content_subject_id"], model["default_subject_id"],
                ])).fetchall()
                assert len(snapshots) == 3
                for _, snapshot in snapshots:
                    assert snapshot["attachments"] == [attachment]
                    assert extra_field in snapshot["fields"]
                first_snapshot = dict((str(subject), snapshot) for subject, snapshot in snapshots)[first["content_subject_id"]]
                assert first_snapshot["summary"] == defaults["summary"]
                template = connection.execute("""
                    SELECT revision.source_data
                    FROM public.content_subjects AS subject
                    JOIN public.content_revisions AS revision
                      ON revision.brand_id = subject.brand_id AND revision.subject_id = subject.id
                      AND revision.id = subject.effective_revision_id
                    WHERE subject.id = %s AND revision.id = %s
                """, (template_id, template_revision)).fetchone()
                assert template == (document,)

    run(check())
