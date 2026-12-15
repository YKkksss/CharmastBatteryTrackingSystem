import argparse
import gzip
import hashlib
import hmac
import json
import os
import re
import sys
import tempfile
import zlib
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from shutil import rmtree
from typing import BinaryIO
from uuid import uuid4

import psycopg

from app.migrate import MIGRATIONS


MANIFEST_NAME = "manifest.json"
ARCHIVE_NAME = "audit_events.csv.gz"
FORMAT_VERSION = 1
RECOVERY_DATABASE_PREFIX = "pbdmps_audit_restore_"
READER_DATABASE_ENV = "PBDMPS_AUDIT_READ_DATABASE_URL"
RECOVERY_DATABASE_ENV = "PBDMPS_AUDIT_RESTORE_DATABASE_URL"
BLOCK_SIZE = 1024 * 1024
RECOVERY_LOCK = 708213023

COLUMNS = """id, occurred_at, actor_id, actor_kind, actor_snapshot, brand_id,
    object_kind, object_id, action, outcome, changes, reason, correlation_id"""
COPY_OUT = f"""
    COPY (SELECT {COLUMNS} FROM public.audit_events ORDER BY occurred_at, id)
    TO STDOUT WITH (FORMAT csv, ENCODING 'UTF8')
"""
COPY_IN = f"""
    COPY public.audit_events ({COLUMNS}) FROM STDIN WITH (FORMAT csv, ENCODING 'UTF8')
"""
RECOVERY_SCHEMA = """
    CREATE TABLE public.audit_events (
        id uuid PRIMARY KEY,
        occurred_at timestamptz NOT NULL,
        actor_id uuid,
        actor_kind text NOT NULL CHECK (actor_kind IN ('employee', 'worker', 'system')),
        actor_snapshot text NOT NULL,
        brand_id uuid,
        object_kind text NOT NULL,
        object_id text NOT NULL,
        action text NOT NULL,
        outcome text NOT NULL,
        changes jsonb NOT NULL CHECK (jsonb_typeof(changes) = 'object'),
        reason text,
        correlation_id uuid NOT NULL
    )
"""
RECOVERY_TARGET_CHECK = """
    SELECT count(*) = 0 FROM pg_catalog.pg_namespace AS n
    WHERE n.nspname NOT IN ('pg_catalog', 'information_schema')
      AND n.nspname !~ '^pg_(temp|toast)'
      AND (
          n.nspname <> 'public'
          OR EXISTS (SELECT 1 FROM pg_catalog.pg_class WHERE relnamespace = n.oid)
          OR EXISTS (SELECT 1 FROM pg_catalog.pg_proc WHERE pronamespace = n.oid)
          OR EXISTS (SELECT 1 FROM pg_catalog.pg_type WHERE typnamespace = n.oid)
      )
"""


class ArchiveError(ValueError):
    pass


@dataclass(frozen=True)
class Manifest:
    version: int
    snapshot_at: str
    retain_until: str
    event_count: int
    csv_sha256: str


def configure_copy(connection: psycopg.Connection) -> None:
    connection.execute("SET LOCAL TIME ZONE 'UTC'")
    connection.execute("SET LOCAL DateStyle = 'ISO, YMD'")
    connection.execute("SET LOCAL search_path = pg_catalog, pg_temp")


def copy_digest(connection: psycopg.Connection, destination: BinaryIO | None = None) -> str:
    digest = hashlib.sha256()
    with connection.cursor() as cursor, cursor.copy(COPY_OUT) as copy:
        for block in copy:
            digest.update(block)
            if destination is not None:
                destination.write(block)
    return digest.hexdigest()


def create_archive(dsn: str, destination: Path, retention_days: int) -> tuple[Path, str]:
    if retention_days < 1:
        raise ArchiveError("保留天数须大于零")
    pending = Path(tempfile.mkdtemp(prefix=".audit-pending-", dir=destination))
    try:
        with psycopg.connect(dsn, connect_timeout=5, application_name="pbdmps-audit-archive") as connection:
            connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            configure_copy(connection)
            snapshot_at, event_count = connection.execute(
                "SELECT statement_timestamp(), count(*) FROM public.audit_events"
            ).fetchone()
            retain_until = snapshot_at + timedelta(days=retention_days)
            with gzip.open(pending / ARCHIVE_NAME, "wb") as target:
                digest = copy_digest(connection, target)
        manifest = Manifest(FORMAT_VERSION, snapshot_at.isoformat(), retain_until.isoformat(), event_count, digest)
        manifest_bytes = (json.dumps(asdict(manifest), indent=2) + "\n").encode("utf-8")
        (pending / MANIFEST_NAME).write_bytes(manifest_bytes)
        archive = destination / f"audit-{snapshot_at:%Y%m%dT%H%M%SZ}-{uuid4().hex}"
        pending.rename(archive)
        return archive, hashlib.sha256(manifest_bytes).hexdigest()
    finally:
        if pending.exists():
            rmtree(pending)


def read_manifest(archive: Path, manifest_sha256: str) -> Manifest:
    content = (archive / MANIFEST_NAME).read_bytes()
    if not re.fullmatch(r"[a-fA-F0-9]{64}", manifest_sha256) or not hmac.compare_digest(
        hashlib.sha256(content).hexdigest(), manifest_sha256.lower()
    ):
        raise ArchiveError("归档清单摘要不匹配")
    try:
        manifest = Manifest(**json.loads(content))
        snapshot = datetime.fromisoformat(manifest.snapshot_at)
        retention = datetime.fromisoformat(manifest.retain_until)
        valid = (
            type(manifest.version) is int and manifest.version == FORMAT_VERSION
            and type(manifest.event_count) is int and manifest.event_count >= 0
            and snapshot.utcoffset() == timedelta(0) and retention.utcoffset() == timedelta(0)
            and retention > snapshot
            and re.fullmatch(r"[a-f0-9]{64}", manifest.csv_sha256)
        )
    except (TypeError, ValueError) as error:
        raise ArchiveError("归档清单格式不受支持") from error
    if not valid:
        raise ArchiveError("归档清单格式不受支持")
    return manifest


def verify_archive(archive: Path, manifest_sha256: str) -> Manifest:
    manifest = read_manifest(archive, manifest_sha256)
    with gzip.open(archive / ARCHIVE_NAME, "rb") as source:
        digest = hashlib.file_digest(source, "sha256").hexdigest()
    if not hmac.compare_digest(digest, manifest.csv_sha256):
        raise ArchiveError("审计归档内容摘要不匹配")
    return manifest


def restore_archive(dsn: str, archive: Path, manifest_sha256: str) -> Manifest:
    manifest = read_manifest(archive, manifest_sha256)
    with psycopg.connect(dsn, connect_timeout=5, application_name="pbdmps-audit-restore") as connection:
        if not connection.info.dbname.startswith(RECOVERY_DATABASE_PREFIX):
            raise ArchiveError("恢复目标须为专用审计恢复库")
        configure_copy(connection)
        connection.execute("SELECT pg_advisory_xact_lock(%s)", (RECOVERY_LOCK,))
        if not connection.execute(RECOVERY_TARGET_CHECK).fetchone()[0]:
            raise ArchiveError("恢复目标须为新建空库")
        connection.execute(RECOVERY_SCHEMA)
        source_digest = hashlib.sha256()
        with gzip.open(archive / ARCHIVE_NAME, "rb") as source:
            with connection.cursor() as cursor, cursor.copy(COPY_IN) as copy:
                while block := source.read(BLOCK_SIZE):
                    source_digest.update(block)
                    copy.write(block)
                if not hmac.compare_digest(source_digest.hexdigest(), manifest.csv_sha256):
                    raise ArchiveError("审计归档内容摘要不匹配")
        count = connection.execute("SELECT count(*) FROM public.audit_events").fetchone()[0]
        if count != manifest.event_count or not hmac.compare_digest(copy_digest(connection), manifest.csv_sha256):
            raise ArchiveError("恢复后的行数或数据摘要不匹配")
        connection.execute((MIGRATIONS / "0028_audit_append_only.sql").read_text(encoding="utf-8"))
    return manifest


def required_dsn(name: str) -> str:
    dsn = os.environ.get(name, "").strip()
    if not dsn:
        raise ArchiveError(f"须设置 {name}")
    return dsn


def main() -> int:
    parser = argparse.ArgumentParser(description="业务审计归档、校验与隔离恢复")
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create", help="从只读源数据库创建审计归档")
    create.add_argument("--destination", type=Path, required=True)
    create.add_argument("--retention-days", type=int, required=True)
    for command, help_text in (
        ("verify", "核对审计归档清单和数据摘要"),
        ("restore", "恢复到专用空库并复核行数和摘要"),
    ):
        reader = commands.add_parser(command, help=help_text)
        reader.add_argument("--archive", type=Path, required=True)
        reader.add_argument("--manifest-sha256", required=True)
    args = parser.parse_args()

    try:
        if args.command == "create":
            archive, manifest_sha256 = create_archive(
                required_dsn(READER_DATABASE_ENV), args.destination, args.retention_days
            )
            print(json.dumps({"archive": str(archive), "manifest_sha256": manifest_sha256}, ensure_ascii=False))
            return 0
        if args.command == "verify":
            manifest = verify_archive(args.archive, args.manifest_sha256)
        else:
            manifest = restore_archive(required_dsn(RECOVERY_DATABASE_ENV), args.archive, args.manifest_sha256)
        print(json.dumps(asdict(manifest), ensure_ascii=False))
        return 0
    except ArchiveError as error:
        print(f"审计归档操作失败，{error}", file=sys.stderr)
    except psycopg.Error as error:
        print(f"审计归档数据库操作失败，请核对权限、连接和数据格式（{error.sqlstate or type(error).__name__}）", file=sys.stderr)
    except (OSError, OverflowError, EOFError, zlib.error) as error:
        print(f"审计归档操作失败，请核对文件、目录和参数（{type(error).__name__}）", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
