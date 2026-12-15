import base64
import hashlib
from io import BytesIO
from types import SimpleNamespace

import psycopg
from qcloud_cos import CosServiceError

from app.config import CosSettings
from app.modules.files import storage
from app.modules.files.tasks import clean_retired_blobs
from test_batch_links import brand_row
from test_brand_configuration import brand_client
from test_file_library import FILES, config, pdf_bytes, ready_upload, register
from test_staff_authentication import database_dsn, run


class ObjectStore:
    def __init__(self):
        self.objects = {}
        self.writes = 0
        self.last_stream = None
        self.fail_delete = False

    def put_object(self, *, Bucket, Key, Body, ContentLength, ContentMD5, Metadata, ForbidOverwrite, **_):
        data = Body.read()
        assert str(len(data)) == ContentLength
        assert ContentMD5 == base64.b64encode(hashlib.md5(data, usedforsecurity=False).digest()).decode("ascii")
        assert Metadata["x-cos-meta-sha256"] == hashlib.sha256(data).hexdigest()
        assert ForbidOverwrite == "true"
        assert Key.startswith("acceptance/")
        self.objects[Bucket, Key] = data, Metadata
        self.writes += 1

    def head_object(self, *, Bucket, Key):
        if (Bucket, Key) not in self.objects:
            raise CosServiceError("HEAD", "", 404)
        data, metadata = self.objects[Bucket, Key]
        return {"Content-Length": str(len(data)), **metadata}

    def get_object(self, *, Bucket, Key, Range=None):
        headers = self.head_object(Bucket=Bucket, Key=Key)
        data, _ = self.objects[Bucket, Key]
        if Range:
            start, end = map(int, Range.removeprefix("bytes=").split("-"))
            headers["Content-Range"] = f"bytes {start}-{end}/{len(data)}"
            data = data[start:end + 1]
            headers["Content-Length"] = str(len(data))
        self.last_stream = BytesIO(data)
        return {**headers, "Body": SimpleNamespace(get_raw_stream=lambda: self.last_stream)}

    def delete_object(self, *, Bucket, Key):
        if self.fail_delete:
            raise CosServiceError("DELETE", "", 503)
        self.objects.pop((Bucket, Key), None)


def test_cos_object_is_reused_range_read_and_materialized(database_dsn, tmp_path, monkeypatch):
    cosmos = ObjectStore()
    monkeypatch.setattr(storage, "cos_client", lambda _: cosmos)
    cos = CosSettings("test-000001", "eu-frankfurt", "cos.example.test", "acceptance", None)
    settings = config(tmp_path, cos=cos)
    sample = pdf_bytes()
    digest = hashlib.sha256(sample).digest()
    key = storage.storage_key(digest)

    async def scenario():
        async with brand_client(database_dsn, settings=settings) as (client, _):
            brand = (await brand_row(client, "charmast"))["id"]
            category = (await client.get("/api/v1/file-categories")).json()["data"]["items"][0]["id"]
            first = await ready_upload(client, database_dsn, tmp_path, "first.pdf", "application/pdf", sample)
            _, result = await register(client, first, brand, category, label="共享测试报告")
            again = await ready_upload(client, database_dsn, tmp_path, "another.pdf", "application/pdf", sample)
            _, reused = await register(client, again, brand, category, label="共享测试报告")
            assert reused["file"]["id"] == result["file"]["id"]
            assert cosmos.writes == 1 and not (tmp_path / key).exists()
            content_url = f'{FILES}/{result["file"]["id"]}/versions/{result["version"]["id"]}/content'
            head = await client.head(content_url)
            assert head.status_code == 200 and head.headers["content-length"] == str(len(sample))
            part = await client.get(content_url, headers={"Range": "bytes=5-12"})
            assert part.status_code == 206 and part.content == sample[5:13]
            assert part.headers["content-range"] == f"bytes 5-12/{len(sample)}"
            assert cosmos.last_stream.closed
            failed = await client.get(content_url, headers={"Range": f"bytes={len(sample)}-"})
            assert failed.status_code == 416 and failed.headers["content-range"] == f"bytes */{len(sample)}"
            stored = cosmos.objects[cos.bucket, f"{cos.prefix}/{key}"]
            cosmos.objects[cos.bucket, f"{cos.prefix}/{key}"] = stored[0], {"x-cos-meta-sha256": "bad"}
            assert (await client.get(content_url)).status_code == 503
            assert cosmos.last_stream.closed
            cosmos.objects[cos.bucket, f"{cos.prefix}/{key}"] = stored

    run(scenario())
    with psycopg.connect(database_dsn) as connection:
        assert connection.execute("SELECT storage_backend FROM file_blobs WHERE sha256=%s", (digest,)).fetchone()[0] == "cos"
    with storage.materialize_blob(tmp_path, key, len(sample), backend="cos", cos=cos) as path:
        assert path.read_bytes() == sample
    assert not path.exists()


def test_cos_file_cleanup_retries_until_object_is_deleted(database_dsn, tmp_path, monkeypatch):
    cosmos = ObjectStore()
    monkeypatch.setattr(storage, "cos_client", lambda _: cosmos)
    cos = CosSettings("test-000001", "eu-frankfurt", "cos.example.test", "acceptance", None)
    sample = pdf_bytes()
    digest = hashlib.sha256(sample).digest()
    key = storage.storage_key(digest)
    cosmos.objects[cos.bucket, f"{cos.prefix}/{key}"] = sample, {"x-cos-meta-sha256": digest.hex()}
    with psycopg.connect(database_dsn, autocommit=True) as connection:
        connection.execute("""
            INSERT INTO file_blobs (sha256, byte_size, media_type, storage_key, state, storage_backend)
            VALUES (%s, %s, 'application/pdf', %s, 'deleting', 'cos')
        """, (digest, len(sample), key))
        cosmos.fail_delete = True
        clean_retired_blobs(connection, tmp_path, cos=cos)
        assert connection.execute("SELECT state FROM file_blobs WHERE sha256=%s", (digest,)).fetchone()[0] == "deleting"
        assert cosmos.objects
        cosmos.fail_delete = False
        clean_retired_blobs(connection, tmp_path, cos=cos)
        assert connection.execute("SELECT id FROM file_blobs WHERE sha256=%s", (digest,)).fetchone() is None
        assert not cosmos.objects
