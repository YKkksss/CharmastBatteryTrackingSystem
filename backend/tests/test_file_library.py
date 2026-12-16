from asyncio import to_thread
from dataclasses import replace
from functools import partial
from hashlib import sha256
from io import BytesIO
from uuid import UUID, uuid4

import psycopg
from PIL import Image

from app.config import read_settings
from app.modules.files.storage import UPLOAD_JOB, staging_path
from app.modules.files.tasks import clean_staged_uploads, verify_file_upload
from app.worker import run_one
from test_batch_links import brand_row
from test_brand_configuration import brand_client
from test_staff_authentication import TEST_DATABASE, database_dsn, run


UPLOADS = "/api/v1/file-upload-sessions"
FILES = "/api/v1/files"


def pdf_bytes():
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] /Resources << >> >>",
    ]
    parts = [b"%PDF-1.4\n"]
    offsets = [0]
    for index, body in enumerate(objects, 1):
        offsets.append(sum(map(len, parts)))
        parts.append(f"{index} 0 obj\n".encode() + body + b"\nendobj\n")
    position = sum(map(len, parts))
    parts.extend([
        b"xref\n0 4\n0000000000 65535 f \n",
        *(f"{offset:010} 00000 n \n".encode() for offset in offsets[1:]),
        f"trailer\n<< /Root 1 0 R /Size 4 >>\nstartxref\n{position}\n%%EOF\n".encode(),
    ])
    return b"".join(parts)


def png_bytes(color):
    stream = BytesIO()
    Image.new("RGB", (24, 12), color).save(stream, "PNG")
    return stream.getvalue()


def config(root, **options):
    return replace(read_settings({"DATABASE_URL": TEST_DATABASE}), file_root=root, **options)


def idempotency(key=None):
    return {"Idempotency-Key": key or uuid4().hex}


async def ready_upload(client, dsn, root, name, media_type, sample):
    body = {
        "purpose": "library", "original_filename": name,
        "media_type": media_type, "byte_size": len(sample), "sha256": sha256(sample).hexdigest(),
    }
    key = uuid4().hex
    initial = await client.post(UPLOADS, json=body, headers=idempotency(key))
    assert initial.status_code == 201, initial.text
    session = initial.json()["data"]
    repeated = await client.post(UPLOADS, json=body, headers=idempotency(key))
    assert repeated.status_code == 200 and repeated.json()["data"]["id"] == session["id"]
    assert session["status"] == "pending" and session["sha256"] is None
    destination = session["upload_target"]
    for _ in range(2):
        transferred = await client.put(destination["url"], content=sample, headers=destination["headers"])
        assert transferred.status_code == 204, transferred.text
    path = f"{UPLOADS}/{session['id']}"
    complete_key = uuid4().hex
    completed = await client.post(path + "/complete", json={}, headers=idempotency(complete_key))
    assert completed.status_code == 202, completed.text
    repeated = await client.post(path + "/complete", json={}, headers=idempotency(complete_key))
    assert repeated.json()["data"]["job_id"] == completed.json()["data"]["job_id"]
    assert (await client.get(path)).json()["data"]["status"] == "verifying"
    await to_thread(run_file_worker, dsn, root)
    return (await client.get(path)).json()["data"]


def run_file_worker(dsn, root):
    with psycopg.connect(dsn, autocommit=True) as connection:
        assert run_one(connection, {UPLOAD_JOB: partial(verify_file_upload, root=root)})


async def register(client, upload, brand, category, *, label, distinct=False, existing=None):
    body = {
        "upload_id": upload["id"], "owner_brand_id": brand, "category_id": category,
        "display_name": label, "duplicate_action": "create_distinct" if distinct else "return_existing",
    }
    if existing:
        body["reuse_file_version_id"] = existing
    key = uuid4().hex
    response = await client.post(FILES, json=body, headers=idempotency(key))
    assert response.status_code in {200, 201}, response.text
    repeated = await client.post(FILES, json=body, headers=idempotency(key))
    assert repeated.status_code == 200 and repeated.json()["data"] == response.json()["data"], repeated.text
    return response.status_code, response.json()["data"]


def test_library_persists_private_pdf_and_images_with_stable_version_addresses(database_dsn, tmp_path):
    async def check():
        async with brand_client(database_dsn, settings=config(tmp_path)) as (client, user_id):
            first = await brand_row(client, "charmast")
            second = await brand_row(client, "veger")
            categories = (await client.get("/api/v1/file-categories?is_active=true&page_size=100")).json()["data"]["items"]
            category = next(item["id"] for item in categories if item["code"] == "un383_report")
            samples = [("报告.pdf", "application/pdf", pdf_bytes()), *[
                ("电池外观.png", "image/png", png_bytes(color)) for color in ("navy", "gold")
            ]]
            saved = []
            for ordinal, (name, media_type, sample) in enumerate(samples, 1):
                upload = await ready_upload(client, database_dsn, tmp_path, name, media_type, sample)
                assert upload["status"] == "ready" and upload["sha256"] == sha256(sample).hexdigest()
                status, record = await register(client, upload, first["id"], category, label=f"部件资料 {ordinal}")
                assert status == 201 and record["version"]["original_filename"] == name
                assert record["version"]["uploaded_by"] == str(user_id) and not record["reused_blob"]
                saved.append(record)

            assert saved[1]["version"]["id"] != saved[2]["version"]["id"]
            duplicate = await ready_upload(client, database_dsn, tmp_path, "报告副本.pdf", "application/pdf", pdf_bytes())
            label_choice = await client.post(FILES, json={
                "upload_id": duplicate["id"], "owner_brand_id": first["id"],
            }, headers=idempotency())
            assert label_choice.status_code == 409
            assert label_choice.json()["code"] == "FILE_DUPLICATE_AMBIGUOUS"
            assert [item["file_version_id"] for item in label_choice.json()["details"]["candidates"]] == [
                saved[0]["version"]["id"],
            ]
            status, reused = await register(client, duplicate, first["id"], category, label="同品牌报告")
            assert status == 200 and reused["reused_blob"] and reused["version"]["id"] == saved[0]["version"]["id"]
            another = await ready_upload(client, database_dsn, tmp_path, "报告独立条目.pdf", "application/pdf", pdf_bytes())
            status, distinct = await register(client, another, first["id"], category, label="独立报告", distinct=True)
            assert status == 201 and distinct["reused_blob"] and distinct["file"]["id"] != reused["file"]["id"]
            multiple = await ready_upload(client, database_dsn, tmp_path, "报告候选.pdf", "application/pdf", pdf_bytes())
            choice = {"upload_id": multiple["id"], "owner_brand_id": first["id"], "category_id": category, "display_name": "选现有报告"}
            ambiguous = await client.post(FILES, json=choice, headers=idempotency())
            assert ambiguous.status_code == 409
            assert {item["file_version_id"] for item in ambiguous.json()["details"]["candidates"]} == {
                distinct["version"]["id"], reused["version"]["id"],
            }
            wrong_version = await client.post(
                FILES, json={**choice, "reuse_file_version_id": saved[1]["version"]["id"]}, headers=idempotency(),
            )
            assert wrong_version.status_code == 409 and wrong_version.json()["code"] == "FILE_REUSE_CONFLICT"
            status, picked = await register(
                client, multiple, first["id"], category, label="选现有报告", existing=reused["version"]["id"],
            )
            assert status == 200 and picked["version"]["id"] == reused["version"]["id"]
            cross = await ready_upload(client, database_dsn, tmp_path, "报告.pdf", "application/pdf", pdf_bytes())
            status, separate = await register(client, cross, second["id"], category, label="另一个品牌的报告")
            assert status == 201 and separate["reused_blob"] and separate["grant_id"] != reused["grant_id"]
            assert separate["file"]["id"] != saved[0]["file"]["id"]

            by_scope = await client.get(FILES, params={"use_brand_id": second["id"], "format": "pdf"})
            scoped_items = {item["id"]: item for item in by_scope.json()["data"]["items"]}
            assert set(scoped_items) == {
                separate["file"]["id"], distinct["file"]["id"], reused["file"]["id"],
            }
            assert scoped_items[reused["file"]["id"]]["grant_id"] != reused["grant_id"]
            same_name = await client.get(FILES, params={"q": "电池外观.png", "owner_brand_id": first["id"]})
            assert same_name.json()["data"]["total"] == 2
            partial_id = await client.get(FILES, params={"q": saved[1]["file"]["id"][8:18].upper()})
            assert [item["id"] for item in partial_id.json()["data"]["items"]] == [saved[1]["file"]["id"]]
            events = await client.get("/api/v1/audit-events", params={"object_id": saved[0]["file"]["id"]})
            assert {event["action"] for event in events.json()["data"]["items"]} == {"file_create", "file_reuse"}
            with psycopg.connect(database_dsn, autocommit=True) as connection:
                clean_staged_uploads(connection, tmp_path)
                assert connection.execute("SELECT count(*) FROM public.file_blobs").fetchone()[0] == 3
            assert not list((tmp_path / "staging").glob("*.upload"))

            for record, (_, media_type, sample) in zip(saved, samples, strict=True):
                file_id = record["file"]["id"]
                version_id = record["version"]["id"]
                path = f"{FILES}/{file_id}/versions/{version_id}/content"
                contents = await client.get(path)
                assert contents.status_code == 200 and contents.content == sample
                assert contents.headers["content-type"] == media_type
                assert contents.headers["cache-control"] == "private, no-store"
                assert contents.headers["content-disposition"].startswith("inline;")
                downloaded = await client.get(path, params={"disposition": "attachment"}, headers={"Range": "bytes=0-9"})
                assert downloaded.status_code == 206 and downloaded.content == sample[:10]
                assert downloaded.headers["content-disposition"].startswith("attachment;")
            conflicting = await client.get(f"{FILES}/{saved[0]['file']['id']}/versions/{saved[1]['version']['id']}/content")
            assert conflicting.status_code == 404
            client.cookies.clear()
            assert (await client.get(path)).status_code == 401
            assert (await client.get(FILES)).status_code == 401

    run(check())


def test_capacity_growth_and_reservations(database_dsn, tmp_path):
    from app.modules.files.quota import STEP, notify_growth

    async def check():
        async with brand_client(database_dsn, settings=config(tmp_path, file_capacity_bytes=4096)) as (client, _):
            pool = client._transport.app.state.database.pool
            async with pool.connection() as db:
                await db.execute("UPDATE platform_settings SET policy='{\"file_capacity_gb\":0}'")
                await notify_growth(db, 0, STEP - 1)
                assert not (await (await db.execute("SELECT count(*) FROM notifications")).fetchone())[0]
                await notify_growth(db, STEP - 1, STEP)
                await notify_growth(db, STEP - 1, STEP * 2)
                assert (await (await db.execute("SELECT count(*) FROM notifications")).fetchone())[0] == 2
            assert (await client.get(FILES+"/quota")).json()["data"]["capacity_bytes"] == 0
            body = {"purpose":"library", "original_filename":"test.pdf","media_type":"application/pdf","byte_size":4096}
            assert (await client.post(UPLOADS,json=body,headers=idempotency())).status_code == 201
            async with pool.connection() as db:
                await db.execute("UPDATE platform_settings SET policy='{}'")
            denied = await client.post(UPLOADS,json=body,headers=idempotency())
            assert denied.json()["code"] == "FILE_QUOTA_EXCEEDED"
    run(check())


def test_library_validates_size_content_and_upload_expiry(database_dsn, tmp_path):
    async def check():
        async with brand_client(database_dsn, settings=config(tmp_path, max_file_bytes=2048, file_capacity_bytes=4096)) as (client, _):
            basic = {"purpose": "library", "original_filename": "示例.pdf", "media_type": "application/pdf", "byte_size": 12}
            for change, expected in [
                ({"byte_size": 2049}, 413),
                ({"media_type": "text/html"}, 415),
                ({"original_filename": "../示例.pdf"}, 422),
            ]:
                response = await client.post(UPLOADS, json={**basic, **change}, headers=idempotency())
                assert response.status_code == expected, response.text

            rejected = await ready_upload(client, database_dsn, tmp_path, "伪装.pdf", "application/pdf", b"this is not a valid pdf")
            assert rejected["status"] == "failed" and rejected["error"]["code"] == "FILE_MEDIA_TYPE_UNSUPPORTED"
            reserved = await client.post(UPLOADS, json={**basic, "sha256": "0" * 64}, headers=idempotency())
            destination = reserved.json()["data"]["upload_target"]
            mismatch = await client.put(destination["url"], content=b"sample data!", headers=destination["headers"])
            assert mismatch.status_code == 422 and mismatch.json()["code"] == "FILE_CHECKSUM_MISMATCH"
            pending = await client.get(f"{UPLOADS}/{reserved.json()['data']['id']}")
            assert pending.json()["data"]["received_byte_size"] == 0
            assert not list((tmp_path / "staging").glob("*.part"))

            upload_id = UUID(reserved.json()["data"]["id"])
            with psycopg.connect(database_dsn, autocommit=True) as connection:
                connection.execute("""
                    UPDATE public.file_upload_sessions SET expires_at = CURRENT_TIMESTAMP - INTERVAL '1 day' WHERE id = %s
                """, (upload_id,))
                clean_staged_uploads(connection, tmp_path)
            assert not staging_path(tmp_path, UUID(rejected["id"])).exists()
            assert (await client.get(f"{UPLOADS}/{upload_id}")).json()["data"]["status"] == "expired"
            assert (await client.put(destination["url"], content=b"sample data!", headers=destination["headers"])).status_code == 410

    run(check())
