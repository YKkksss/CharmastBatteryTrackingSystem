import gzip
import json
import os
import tempfile
from pathlib import Path
from secrets import token_bytes

import psycopg
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.modules.catalog.publication_store import sync_directory


BATCH_SIZE = 1000
KEY_NAME = ".visit-archive-key"
SUFFIX = ".jsonl.gz.aesgcm"


def _write_private(path: Path, content: bytes) -> None:
    with tempfile.NamedTemporaryFile(dir=path.parent, delete_on_close=False) as output:
        output.write(content)
        output.flush()
        os.fsync(output.fileno())
        output.close()
        os.link(output.name, path)
    sync_directory(path.parent)


def _cipher(root: Path) -> AESGCM:
    key = root / KEY_NAME
    if key.is_symlink() or not key.is_file() or key.stat().st_size != 32:
        raise ValueError("访问归档密钥缺失或损坏")
    if os.name == "posix" and key.stat().st_mode & 0o077:
        raise ValueError("访问归档密钥权限过宽")
    return AESGCM(key.read_bytes())


def read_visit_archive(path: Path) -> list[dict]:
    if path.is_symlink() or not path.is_file():
        raise ValueError("访问归档路径无效")
    data = path.read_bytes()
    cipher = _cipher(path.parent)
    try:
        compressed = cipher.decrypt(data[:12], data[12:], path.name.encode())
        return [json.loads(line) for line in gzip.decompress(compressed).splitlines()]
    except (InvalidTag, ValueError, EOFError, gzip.BadGzipFile) as error:
        raise ValueError("访问归档校验失败") from error


def _archive_batch(root: Path, rows: list[dict]) -> list[int]:
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if root.is_symlink() or root.is_junction():
        raise ValueError("访问归档目录不能使用链接")
    if os.name == "posix":
        root.chmod(0o700)
    sync_directory(root.parent)
    key = root / KEY_NAME
    if not key.exists() and not any(root.glob(f"*{SUFFIX}")):
        _write_private(key, token_bytes(32))
    path = root / f"visits-{rows[0]['visit_date']}-{rows[0]['id']}{SUFFIX}"
    existing = path.exists()
    if not existing:
        content = "".join(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n" for row in rows)
        nonce = token_bytes(12)
        encrypted = _cipher(root).encrypt(nonce, gzip.compress(content.encode(), compresslevel=6), path.name.encode())
        _write_private(path, nonce + encrypted)
    archived = read_visit_archive(path)
    if not archived or archived != (rows[:len(archived)] if existing else rows):
        raise ValueError("访问归档与数据库明细不一致")
    sync_directory(root)
    return [row["id"] for row in archived]


def archive_visit_details(connection: psycopg.Connection, root: Path) -> int:
    try:
        with connection.transaction():
            connection.execute("SET LOCAL TIME ZONE 'UTC'")
            batch = connection.execute("""
                SELECT to_jsonb(d) FROM public.public_visit_details AS d
                WHERE visit_date = (
                    SELECT min(visit_date) FROM public.public_visit_details
                    WHERE visit_date < (statement_timestamp() AT TIME ZONE 'Asia/Shanghai')::date - 364
                )
                ORDER BY id LIMIT %s FOR UPDATE NOWAIT
            """, (BATCH_SIZE,)).fetchall()
            if not batch:
                return 0
            ids = _archive_batch(root, [row for row, in batch])
            deleted = connection.execute(
                "DELETE FROM public.public_visit_details WHERE id = ANY(%s::bigint[])", (ids,),
            ).rowcount
            if deleted != len(ids):
                raise ValueError("访问归档清理行数不一致")
            return deleted
    except psycopg.errors.LockNotAvailable:
        return 0
