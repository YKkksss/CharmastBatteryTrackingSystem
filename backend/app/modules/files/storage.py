import hashlib
import os
import re
import shutil
from pathlib import Path
from uuid import UUID, uuid4

from PIL import Image
from PIL.Image import DecompressionBombError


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


def record_blob(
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
