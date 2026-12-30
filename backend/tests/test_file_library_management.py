from hashlib import sha256
from io import BytesIO

import psycopg
from PIL import Image

from app.modules.files.tasks import clean_retired_blobs
from test_batch_attachments import attachment, create_batch, put_attachments, upload_file
from test_batch_links import brand_row
from test_brand_configuration import brand_client
from test_catalog_entries import sample
from test_file_library import FILES, config, idempotency, png_bytes, ready_upload
from test_staff_authentication import database_dsn, run


async def current_etag(client, path):
    response = await client.get(path)
    assert response.status_code == 200, response.text
    return {"If-Match": response.headers["ETag"]}


def test_library_metadata_versions_authorization_and_reference_protection(database_dsn, tmp_path):
    async def check():
        async with brand_client(database_dsn, settings=config(tmp_path)) as (client, _):
            owner = (await brand_row(client, "charmast"))["id"]
            target = (await brand_row(client, "veger"))["id"]
            _, model, _ = await sample(client, f"/api/v1/brands/{owner}")
            original = BytesIO()
            with Image.new("RGB", (320, 120), "white") as image:
                image.save(original, format="PNG")
            first = await upload_file(client, database_dsn, tmp_path, owner, "型号.png", "image/png", original.getvalue())
            path = f'{FILES}/{first["file"]["id"]}'
            category = await client.post("/api/v1/file-categories", json={"display_name": "内部验收", "sort_order": 230})
            assert category.status_code == 201, category.text
            category_id = category.json()["data"]["id"]
            previous = await current_etag(client, path)
            edited = await client.patch(path, headers=previous, json={"category_id": category_id, "model_ids": [model["id"]]})
            assert edited.status_code == 200, edited.text
            assert edited.json()["data"]["models"] == [
                {"id": model["id"], "brand_model": model["brand_model"], "factory_model": model["factory_model"]},
            ]
            assert (await client.patch(path, headers=previous, json={"display_name": "旧版本"})).status_code == 412
            assert (await client.get(FILES, params={"model_id": model["id"]})).json()["data"]["total"] == 1
            category_patch = await client.patch(f"/api/v1/file-categories/{category_id}", json={"is_active": False})
            assert category_patch.json()["data"]["is_active"] is False

            version_id = first["version"]["id"]
            thumbnail = await client.get(f"{path}/versions/{version_id}/thumbnail")
            assert thumbnail.status_code == 200 and thumbnail.headers["Content-Type"] == "image/png"
            with Image.open(BytesIO(thumbnail.content)) as image:
                assert image.size == (160, 60)
            assert (await client.get(f"{path}/versions/{version_id}/thumbnail", headers={
                "If-None-Match": thumbnail.headers["ETag"],
            })).status_code == 304
            grant_path = f"{path}/versions/{version_id}/grants"
            grants = await client.post(grant_path, json={"brand_id": target, "reason": "确认两品牌适用"})
            assert grants.status_code == 200, grants.text
            target_grant = next(item for item in grants.json()["data"]["items"] if item["brand_id"] == target)
            batch, batch_path = await create_batch(client, target, "UPLOAD-VERSION-TARGET")
            attached = {**attachment(first, "共享图"), "grant_id": target_grant["id"]}
            attachment_path = f"{batch_path}/draft/attachments"
            await put_attachments(client, attachment_path, 1, [attached])

            refs_response = await client.get(f"{path}/references")
            assert refs_response.status_code == 200, refs_response.text
            refs = refs_response.json()["data"]
            assert refs["counts"] == {"draft": 1, "current": 0, "history": 0}
            assert refs["items"][0]["object_id"] == batch["id"]
            denied = await client.delete(f"{grant_path}/{target_grant['id']}")
            assert denied.status_code == 409 and denied.json()["code"] == "FILE_IN_USE"

            upload = await ready_upload(client, database_dsn, tmp_path, "新版.png", "image/png", png_bytes("blue"))
            body = {"upload_id": upload["id"], "version_label": "第二版"}
            retry_key = idempotency()
            version = await client.post(f"{path}/versions", json=body, headers=retry_key)
            assert version.status_code == 201, version.text
            repeat = await client.post(f"{path}/versions", json=body, headers=retry_key)
            assert repeat.status_code == 200 and repeat.json()["data"] == version.json()["data"]
            new_record = version.json()["data"]
            assert new_record["version"]["version_no"] == 2
            assert (await client.get(attachment_path)).json()["data"]["attachments"][0]["file_version_id"] == version_id
            with_reference = await client.delete(f"{path}/versions/{version_id}", headers=await current_etag(client, path))
            assert with_reference.status_code == 409 and with_reference.json()["details"]["counts"]["draft"] == 1

            await put_attachments(client, attachment_path, 2, [])
            assert (await client.delete(f"{grant_path}/{target_grant['id']}")).status_code == 200
            trashed = await client.delete(f"{path}/versions/{version_id}", headers=await current_etag(client, path))
            assert trashed.status_code == 200, trashed.text
            versions_in_trash = (await client.get(f"{path}/versions?trashed=true")).json()["data"]["items"]
            assert len(versions_in_trash) == 1 and versions_in_trash[0]["purge_after"]
            version_restored = await client.post(f"{path}/versions/{version_id}/restore", headers=await current_etag(client, path))
            assert version_restored.status_code == 200, version_restored.text
            assert (await client.get(f"{path}/versions/{version_id}/content")).content == original.getvalue()

    run(check())


def test_trash_restoration_and_purge_protect_shared_blob(database_dsn, tmp_path):
    async def check():
        async with brand_client(database_dsn, settings=config(tmp_path, file_trash_retention_days=0)) as (client, _):
            owner = (await brand_row(client, "charmast"))["id"]
            target = (await brand_row(client, "veger"))["id"]
            contents = png_bytes("navy")
            digest = sha256(contents).hexdigest()
            physical = tmp_path / "blobs" / digest[:2] / digest
            documents = [await upload_file(client, database_dsn, tmp_path, brand, "文件.png", "image/png", contents)
                         for brand in (owner, target)]

            for item in documents:
                path = f'{FILES}/{item["file"]["id"]}'
                response = await client.delete(path, headers=await current_etag(client, path))
                assert response.status_code == 200 and response.json()["data"]["purge_after"]
                assert (await client.get(FILES, params={"trashed": True})).json()["data"]["total"] == 1
                restore = await client.post(f"{path}/restore", headers=await current_etag(client, path))
                assert restore.status_code == 200 and restore.json()["data"]["trashed_at"] is None
                assert (await client.delete(path, headers=await current_etag(client, path))).status_code == 200
                purge = await client.post(f"{path}/purge", headers=await current_etag(client, path))
                assert purge.status_code == 204, purge.text
                with psycopg.connect(database_dsn, autocommit=True) as connection:
                    clean_retired_blobs(connection, tmp_path)
                assert (await client.get(path)).status_code == 404
                assert physical.exists() == (item is documents[0])
            quota = (await client.get(f"{FILES}/quota")).json()["data"]
            assert quota["used_bytes"] == quota["reserved_bytes"] == 0

    run(check())
