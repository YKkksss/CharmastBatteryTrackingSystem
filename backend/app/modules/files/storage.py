import base64
import hashlib
import os
import re
import shutil
from contextlib import closing, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID, uuid4

from PIL import Image
from PIL.Image import DecompressionBombError
from qcloud_cos import CosServiceError

from app.config import CosSettings, Settings
from app.modules.files.cos import cos_client, cos_errors


FILE_LIBRARY_LOCK = 708213003
UPLOAD_JOB = "files.verify"
FORMATS = {
    "application/pdf": "pdf",
    "image/jpeg": "jpeg",
    "image/png": "png",
    "image/webp": "webp",
    "image/gif": "gif",
}
PDF_HEADER = re.compile(rb"%PDF-(?:1\.[0-7]|2\.0)(?:\r|\n)")
MAX_IMAGE_PIXELS = 25_000_000
FILE_BUFFER = 1024 * 1024


def staging_path(root: Path, upload_id: UUID) -> Path:
    return root / "staging" / f"{upload_id.hex}.upload"


def transfer_path(root: Path, upload_id: UUID, transfer_id: UUID) -> Path:
    return root / "staging" / f"{upload_id.hex}.{transfer_id.hex}.part"


def storage_key(digest: bytes) -> str:
    name = digest.hex()
    return f"blobs/{name[:2]}/{name}"


def file_digest(path: Path) -> bytes:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").digest()


def matches_media(path: Path, media_type: str) -> bool:
    if media_type == "application/pdf":
        with path.open("rb") as stream:
            if not PDF_HEADER.match(stream.read(16)):
                return False
            stream.seek(max(0, path.stat().st_size - 2048))
            tail = stream.read().rstrip(b" \r\n\t\x00")
            return tail.endswith(b"%%EOF") and re.search(rb"startxref\s+[0-9]+\s+%%EOF$", tail) is not None
    try:
        with Image.open(path, formats=[FORMATS[media_type].upper()]) as image:
            if image.width * image.height > MAX_IMAGE_PIXELS:
                return False
            image.verify()
            return True
    except (OSError, SyntaxError, ValueError, DecompressionBombError):
        return False


def record_local_blob(
    root: Path, upload_id: UUID, digest: bytes, byte_size: int, has_catalog_record: bool,
) -> None:
    source = staging_path(root, upload_id)
    destination = root / storage_key(digest)
    if destination.is_file():
        if destination.stat().st_size != byte_size or (not has_catalog_record and file_digest(destination) != digest):
            raise OSError("已有文件本体完整性异常")
        return
    if has_catalog_record:
        raise OSError("目录所指文件本体已丢失")
    if source.stat().st_size != byte_size:
        raise OSError("已校验的暂存大小发生变化")
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.link(source, destination)
    except OSError:
        temporary = transfer_path(root, upload_id, uuid4())
        try:
            with source.open("rb") as incoming, temporary.open("xb") as outgoing:
                shutil.copyfileobj(incoming, outgoing, FILE_BUFFER)
                outgoing.flush()
                os.fsync(outgoing.fileno())
            os.replace(temporary, destination)
        finally:
            temporary.unlink(missing_ok=True)


def blob_digest(key: str) -> str:
    match = re.fullmatch(r"blobs/([0-9a-f]{2})/([0-9a-f]{64})", key)
    if not match or not match[2].startswith(match[1]):
        raise OSError("无效的文件存储键。")
    return match[2]


def remote_blob(cos: CosSettings | None, key: str):
    blob_digest(key)
    if cos is None:
        raise OSError("COS 文件存储尚未配置。")
    return cos_client(cos), {"Bucket": cos.bucket, "Key": f"{cos.prefix}/{key}"}


def remote_metadata(client, location: dict) -> dict | None:
    with cos_errors():
        try:
            return client.head_object(**location)
        except CosServiceError as error:
            if error.get_status_code() != 404:
                raise
            return None


def verify_remote_headers(headers: dict, key: str, size: int, byte_range: tuple[int, int] | None = None) -> None:
    values = {name.lower(): value for name, value in headers.items()}
    start, end = byte_range or (0, size - 1)
    if (str(values.get("content-length")) != str(end - start + 1)
            or values.get("x-cos-meta-sha256") != blob_digest(key)
            or (byte_range and values.get("content-range") != f"bytes {start}-{end}/{size}")):
        raise OSError("COS 文件大小、摘要或读取范围不匹配。")


def check_blob(root: Path, key: str, size: int, *, backend: str, cos: CosSettings | None = None) -> Path | None:
    if backend == "local":
        blob_digest(key)
        path = root / key
        if not path.is_file() or path.stat().st_size != size:
            raise OSError("本地文件本体不可用。")
        return path
    client, location = remote_blob(cos, key)
    metadata = remote_metadata(client, location)
    if metadata is None:
        raise OSError("COS 文件本体不可用。")
    verify_remote_headers(metadata, key, size)
    return None


def record_blob(
    settings: Settings, upload_id: UUID, digest: bytes, byte_size: int, has_catalog_record: bool,
    *, backend: str, media_type: str,
) -> None:
    if backend == "local":
        record_local_blob(settings.file_root, upload_id, digest, byte_size, has_catalog_record)
        return
    key = storage_key(digest)
    client, location = remote_blob(settings.cos, key)
    metadata = remote_metadata(client, location)
    if metadata is not None:
        verify_remote_headers(metadata, key, byte_size)
        return
    if has_catalog_record:
        raise OSError("目录所指 COS 文件本体已丢失。")
    path = staging_path(settings.file_root, upload_id)
    sha256 = hashlib.sha256()
    md5 = hashlib.md5(usedforsecurity=False)
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(FILE_BUFFER), b""):
            sha256.update(chunk)
            md5.update(chunk)
        if source.tell() != byte_size or sha256.digest() != digest:
            raise OSError("已校验的暂存文件发生变化。")
        source.seek(0)
        with cos_errors():
            try:
                client.put_object(
                    **location, Body=source, ContentType=media_type, ContentLength=str(byte_size),
                    ContentMD5=base64.b64encode(md5.digest()).decode("ascii"), ForbidOverwrite="true",
                    Metadata={"x-cos-meta-sha256": digest.hex()},
                )
            except CosServiceError as error:
                if error.get_status_code() not in {409, 412}:
                    raise
    check_blob(settings.file_root, key, byte_size, backend=backend, cos=settings.cos)


@contextmanager
def open_blob(
    root: Path, key: str, size: int, *, backend: str = "local", cos: CosSettings | None = None,
    byte_range: tuple[int, int] | None = None,
):
    if backend == "local":
        path = check_blob(root, key, size, backend=backend)
        with path.open("rb") as source:
            if byte_range is not None:
                source.seek(byte_range[0])
            yield source
        return
    client, location = remote_blob(cos, key)
    range_param = {} if byte_range is None else {"Range": f"bytes={byte_range[0]}-{byte_range[1]}"}
    with cos_errors():
        response = client.get_object(**location, **range_param)
        with closing(response["Body"].get_raw_stream()) as body:
            verify_remote_headers(response, key, size, byte_range)
            yield body


@contextmanager
def materialize_blob(root: Path, key: str, size: int, *, backend: str = "local", cos: CosSettings | None = None):
    if backend == "local":
        yield check_blob(root, key, size, backend=backend)
        return
    parent = root / "staging"
    parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="publication-", dir=parent) as directory:
        path = Path(directory) / "blob"
        with open_blob(root, key, size, backend=backend, cos=cos) as source, path.open("wb") as destination:
            shutil.copyfileobj(source, destination, FILE_BUFFER)
        if path.stat().st_size != size or file_digest(path).hex() != blob_digest(key):
            raise OSError("COS 文件下载校验失败。")
        yield path


def remove_blob(root: Path, key: str, *, backend: str, cos: CosSettings | None = None) -> None:
    if backend == "local":
        blob_digest(key)
        (root / key).unlink(missing_ok=True)
        return
    client, location = remote_blob(cos, key)
    with cos_errors():
        try:
            client.delete_object(**location)
        except CosServiceError as error:
            if error.get_status_code() != 404:
                raise


def remove_unregistered_cos_blob(cos: CosSettings, key: str) -> None:
    client, location = remote_blob(cos, key)
    metadata = remote_metadata(client, location)
    if metadata is not None:
        size = next((value for name, value in metadata.items() if name.lower() == "content-length"), "")
        if not str(size).isdigit():
            raise OSError("COS 文件大小无效。")
        verify_remote_headers(metadata, key, int(size))
        remove_blob(Path(), key, backend="cos", cos=cos)
