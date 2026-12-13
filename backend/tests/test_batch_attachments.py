from asyncio import gather
from uuid import uuid4

import psycopg
import pytest
from psycopg.errors import ForeignKeyViolation

from test_batch_links import audit_count, brand_row
from test_brand_configuration import BRANDS, brand_client
from test_catalog_entries import create, sample
from test_file_library import FILES, config, idempotency, pdf_bytes, png_bytes, ready_upload, register
from test_staff_authentication import database_dsn, run


async def put_attachments(client, path, version, items, *, expected=200):
    response = await client.put(path, json={"attachments": items}, headers={"If-Match": f'"{version}"'})
    assert response.status_code == expected, response.text
    payload = response.json()
    if expected == 200:
        assert response.headers["ETag"] == f'"{payload["data"]["version"]}"'
        return payload["data"]
    return payload


def attachment(record, label):
    return {
        "slot_key": str(uuid4()), "file_version_id": record["version"]["id"],
        "grant_id": record["grant_id"], "display_name": label, "description": "验收附件说明",
        "visible": True,
    }


async def create_batch(client, brand_id, code, variant_id=None):
    path = f"{BRANDS}/{brand_id}"
    if variant_id is None:
        _, _, variant = await sample(client, path)
        variant_id = variant["id"]
    batch = await create(
        client, f"{path}/batches", variant_id=variant_id,
        batch_code=code, manufacture_month="2026-11", usage_class="test",
    )
    return batch, f"{path}/batches/{batch['id']}"


async def upload_file(client, dsn, root, brand, filename, mime, content):
    categories = (await client.get("/api/v1/file-categories")).json()["data"]
    upload = await ready_upload(client, dsn, root, filename, mime, content)
    _, record = await register(client, upload, brand, categories["items"][0]["id"], label=filename)
    return record


def test_batch_attachment_updates_never_change_other_drafts_or_file_versions(database_dsn, tmp_path):
    async def check():
        async with brand_client(database_dsn, settings=config(tmp_path)) as (client, _):
            brand = (await brand_row(client, "charmast"))["id"]
            first, first_path = await create_batch(client, brand, "ATTACH-1")
            _, second_path = await create_batch(client, brand, "ATTACH-2", first["variant_id"])
            path_a, path_b = (f"{path}/draft/attachments" for path in (first_path, second_path))
            document = await upload_file(client, database_dsn, tmp_path, brand, "报告.pdf", "application/pdf", pdf_bytes())
            photo = await upload_file(client, database_dsn, tmp_path, brand, "外观.png", "image/png", png_bytes("navy"))
            pdf_ref = attachment(document, "批次一报告")
            photo_ref = attachment(photo, "电池外观")
            uploads = [pdf_ref, photo_ref]
            first_version = await put_attachments(client, path_a, 1, uploads)
            second_version = await put_attachments(client, path_b, 1, [
                {**pdf_ref, "display_name": "批次二报告"}, photo_ref,
            ])
            assert first_version["version"] == second_version["version"] == 2
            assert first_version["attachments"][0]["file_id"] == document["file"]["id"]
            assert first_version["attachments"][1]["media_type"] == "image/png"

            repeat = await put_attachments(client, path_a, 2, uploads)
            assert repeat == first_version
            before = await client.get(first_path)
            saved = await client.patch(first_path, headers={"If-Match": before.headers["ETag"]}, json={
                "basic_info": {"product_name": "已编辑的电池名称"},
            })
            assert saved.status_code == 200, saved.text
            still = (await client.get(path_a)).json()["data"]
            assert still["version"] == 3
            assert still["attachments"] == first_version["attachments"]
            assert (await put_attachments(client, path_a, 2, [], expected=412))["code"] == "VERSION_MISMATCH"

            left = client.put(path_a, json={"attachments": [{**photo_ref, "visible": False}]}, headers={"If-Match": '"3"'})
            right = client.put(path_a, json={"attachments": [{**photo_ref, "display_name": "另一名员工"}]}, headers={"If-Match": '"3"'})
            replies = await gather(left, right)
            assert sorted(reply.status_code for reply in replies) == [200, 412]
            assert (await client.get(path_b)).json()["data"] == second_version
            assert audit_count(database_dsn, brand, "batch_attachment_update") == 3
            with psycopg.connect(database_dsn) as connection:
                rows = connection.execute("""
                    SELECT slot_key, display_name FROM public.revision_file_refs WHERE revision_id = %s ORDER BY sort_order
                """, (first_version["revision_id"],)).fetchall()
                assert rows == [(pdf_ref["slot_key"], "批次一报告"), (photo_ref["slot_key"], "电池外观")]
            download = await client.get(f'{FILES}/{document["file"]["id"]}/versions/{document["version"]["id"]}/content')
            assert download.content == pdf_bytes()
            assert (await client.get(first_path)).json()["data"]["published_state"] == "unpublished"

    run(check())


def test_file_attachment_requires_the_exact_active_brand_grant(database_dsn, tmp_path):
    async def check():
        async with brand_client(database_dsn, settings=config(tmp_path)) as (client, _):
            owner = (await brand_row(client, "charmast"))["id"]
            target = (await brand_row(client, "veger"))["id"]
            entry, target_path = await create_batch(client, target, "ATTACH-GRANT")
            path = f"{target_path}/draft/attachments"
            record = await upload_file(client, database_dsn, tmp_path, owner, "跨品牌.pdf", "application/pdf", pdf_bytes())
            item = attachment(record, "授权报告")
            version_path = f'{FILES}/{record["file"]["id"]}/versions'
            options = (await client.get(version_path, params={"use_brand_id": target})).json()["data"]["items"]
            assert [option["id"] for option in options] == [item["file_version_id"]]
            assert (await put_attachments(client, path, 1, [item], expected=409))["code"] == "FILE_GRANT_REQUIRED"
            wrong_path = f"{BRANDS}/{owner}/batches/{entry['id']}/draft/attachments"
            assert (await client.get(wrong_path)).status_code == 404
            grant_id = options[0]["grant_id"]
            item["grant_id"] = grant_id
            saved = await put_attachments(client, path, 1, [item])
            assert saved["attachments"][0]["available"] is True
            with pytest.raises(ForeignKeyViolation), psycopg.connect(database_dsn) as connection:
                connection.execute("""
                    UPDATE public.revision_file_refs SET grant_id = %s WHERE revision_id = %s
                """, (record["grant_id"], saved["revision_id"]))
            with psycopg.connect(database_dsn) as connection:
                connection.execute("""
                    UPDATE public.file_brand_grants SET revocation_requested_at = CURRENT_TIMESTAMP WHERE id = %s
                """, (grant_id,))
            assert (await client.get(path)).json()["data"]["attachments"][0]["available"] is False
            assert (await put_attachments(client, path, 2, [item], expected=409))["code"] == "FILE_GRANT_REQUIRED"
            removed = await put_attachments(client, path, 2, [])
            assert removed["attachments"] == []
            assert (await client.get(version_path)).json()["data"]["total"] == 1

    run(check())


def test_library_upload_without_labels_stays_available_after_tagging(database_dsn, tmp_path):
    async def check():
        async with brand_client(database_dsn, settings=config(tmp_path)) as (client, _):
            label_brand = (await brand_row(client, "charmast"))["id"]
            using_brand = (await brand_row(client, "veger"))["id"]
            _, label_model, label_variant = await sample(client, f"{BRANDS}/{label_brand}")
            upload = await ready_upload(client, database_dsn, tmp_path, "通用说明书.pdf", "application/pdf", pdf_bytes())
            response = await client.post(FILES, json={"upload_id": upload["id"]}, headers=idempotency())
            assert response.status_code == 201, response.text
            record = response.json()["data"]
            assert record["file"]["owner_brand_id"] is None
            assert record["file"]["models"] == []
            assert record["file"]["display_name"] == "通用说明书.pdf"
            file_id = record["file"]["id"]
            file_path = f"{FILES}/{file_id}"
            events = (await client.get("/api/v1/audit-events", params={"object_id": file_id})).json()["data"]["items"]
            assert [(event["action"], event["brand_id"]) for event in events] == [("file_create", None)]

            etag = (await client.get(file_path)).headers["ETag"]
            tagged = await client.patch(file_path, json={
                "owner_brand_id": using_brand, "model_ids": [label_model["id"]],
            }, headers={"If-Match": etag})
            assert tagged.status_code == 200, tagged.text
            assert tagged.json()["data"]["owner_brand_id"] == using_brand
            assert [model["id"] for model in tagged.json()["data"]["models"]] == [label_model["id"]]
            matches = await client.get(FILES, params={"owner_brand_id": using_brand, "model_id": label_model["id"]})
            assert [item["id"] for item in matches.json()["data"]["items"]] == [file_id]
            for brand, variant_id in ((label_brand, label_variant["id"]), (using_brand, None)):
                _, batch_path = await create_batch(client, brand, "SHARED-FILE", variant_id)
                version = (await client.get(f"{file_path}/versions", params={"use_brand_id": brand})).json()["data"]["items"][0]
                saved = await put_attachments(client, f"{batch_path}/draft/attachments", 1, [
                    {**attachment(record, "通用说明书"), "grant_id": version["grant_id"]},
                ])
                assert saved["attachments"][0]["file_id"] == file_id

    run(check())


def test_bulk_external_attachment_is_preserved_and_requires_https(database_dsn, tmp_path):
    async def check():
        async with brand_client(database_dsn, settings=config(tmp_path)) as (client, _):
            brand_id = (await brand_row(client, "charmast"))["id"]
            first, first_path = await create_batch(client, brand_id, "LINK-1")
            second, second_path = await create_batch(client, brand_id, "LINK-2", first["variant_id"])
            item = {
                "slot_key": str(uuid4()), "role": "report", "display_name": "测试报告",
                "external_url": "https://reports.example.com/battery.pdf",
            }
            bulk = f"{BRANDS}/{brand_id}/batches/attachments/bulk"
            payload = {"batch_ids": [second["id"], first["id"]], "attachments": [item]}
            response = await client.post(bulk, json=payload)
            assert response.status_code == 200, response.text
            assert {record["version"] for record in response.json()["data"]["items"]} == {2}
            repeated = await client.post(bulk, json=payload)
            assert repeated.status_code == 200 and repeated.json()["data"] == response.json()["data"]
            for path in (first_path, second_path):
                stored = (await client.get(f"{path}/draft/attachments")).json()["data"]["attachments"][0]
                assert stored["external_url"] == item["external_url"] and stored["available"]
                assert stored["file_version_id"] is None
            bad = {**item, "external_url": "https://user@reports.example.com/battery.pdf"}
            assert (await client.post(bulk, json={**payload, "attachments": [bad]})).status_code == 422

    run(check())
