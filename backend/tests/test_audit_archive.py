import gzip
import hashlib
import json
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo
from psycopg.types.json import Jsonb

from app.audit_archive import (
    ARCHIVE_NAME,
    MANIFEST_NAME,
    READER_DATABASE_ENV,
    RECOVERY_DATABASE_PREFIX,
    RECOVERY_DATABASE_ENV,
    ArchiveError,
    create_archive,
    restore_archive,
    verify_archive,
)
from app.migrate import migrate
from app.modules.auth.bootstrap import bootstrap_administrator


@pytest.fixture
def audit_databases():
    control_dsn = os.environ.get("TEST_DATABASE_URL")
    if not control_dsn:
        pytest.skip("需要隔离的 TEST_DATABASE_URL")
    suffix = uuid4().hex
    source = "pbdmps_audit_source_" + suffix
    recovery = RECOVERY_DATABASE_PREFIX + suffix
    reader = "pbdmps_audit_reader_" + suffix
    password = uuid4().hex
    with psycopg.connect(control_dsn, autocommit=True) as control:
        control.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(sql.Identifier(reader), sql.Literal(password)))
        try:
            for database in (source, recovery):
                control.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database)))
            source_dsn = make_conninfo(control_dsn, dbname=source)
            migrate(source_dsn)
            yield (
                source_dsn,
                make_conninfo(control_dsn, dbname=recovery),
                make_conninfo(source_dsn, user=reader, password=password),
                sql.Identifier(reader),
            )
        finally:
            for database in (source, recovery):
                control.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(database)))
            control.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(reader)))


def assert_append_only(dsn, reader):
    with psycopg.connect(dsn) as connection:
        connection.execute(sql.SQL("SET ROLE {}").format(reader))
        for mutation in (
            "UPDATE public.audit_events SET action = 'changed'",
            "DELETE FROM public.audit_events",
            "TRUNCATE public.audit_events",
        ):
            with pytest.raises(psycopg.errors.InsufficientPrivilege, match="审计记录只能追加"), connection.transaction():
                connection.execute(mutation)


def seed_audit_events(dsn, reader):
    bootstrap_administrator(dsn, "audit.admin", "审计管理员", "synthetic-test-password")
    with psycopg.connect(dsn) as connection:
        connection.execute(sql.SQL("GRANT SELECT ON public.audit_events TO {}").format(reader))
        actor_id = connection.execute("SELECT id FROM public.app_users WHERE username = 'audit.admin'").fetchone()[0]
        brand_id = connection.execute("SELECT id FROM public.brand_workspaces WHERE code = 'charmast'").fetchone()[0]
        occurred_at = datetime(2026, 12, 14, 1, 30, 22, 460135, tzinfo=UTC)
        for event_id, action, reason in (
            (UUID(int=2), "approve", None),
            (UUID(int=1), "submit", ""),
            (UUID(int=3), "publish", '引号 "，回车\r\n和 emoji 🔋'),
        ):
            connection.execute(
                """INSERT INTO public.audit_events (
                    id, occurred_at, actor_id, actor_kind, actor_snapshot, brand_id,
                    object_kind, object_id, action, outcome, changes, reason, correlation_id
                ) VALUES (%s, %s, %s, 'employee', %s, %s, 'page', %s, %s, 'success', %s, %s, %s)""",
                (
                    event_id, occurred_at, actor_id, "运维, 员工", brand_id, "合成页-001", action,
                    Jsonb({"before": {"text": "旧"}, "after": {"text": "新版🔋", "values": [1, None, True]}}),
                    reason, uuid4(),
                ),
            )


def audit_rows(dsn):
    with psycopg.connect(dsn) as connection:
        return connection.execute("SELECT * FROM public.audit_events ORDER BY occurred_at, id").fetchall()


def audit_command(*arguments, credentials):
    result = subprocess.run(
        [sys.executable, "-m", "app.audit_archive", *map(str, arguments)],
        cwd=Path(__file__).resolve().parents[1],
        env={**os.environ, **credentials, "PYTHONUTF8": "1"},
        capture_output=True,
        encoding="utf-8",
        timeout=20,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_isolated_audit_archive_survives_runtime_rotation_and_restores_all_fields(audit_databases, tmp_path, monkeypatch):
    source_dsn, recovery_dsn, reader_dsn, reader = audit_databases
    seed_audit_events(source_dsn, reader)
    expected = audit_rows(reader_dsn)
    assert len(expected) == 4
    assert [row[8] for row in expected if row[6] == "page"] == ["submit", "approve", "publish"]
    with psycopg.connect(reader_dsn) as connection:
        with pytest.raises(psycopg.errors.InsufficientPrivilege), connection.transaction():
            connection.execute("DELETE FROM public.audit_events")

    created = audit_command(
        "create", "--destination", tmp_path, "--retention-days", "90",
        credentials={READER_DATABASE_ENV: reader_dsn},
    )
    archive = Path(created["archive"])
    manifest_sha256 = created["manifest_sha256"]
    archive_args = ("--archive", archive, "--manifest-sha256", manifest_sha256)
    verification = audit_command("verify", *archive_args, credentials={})
    manifest = verify_archive(archive, manifest_sha256)
    assert verification["csv_sha256"] == manifest.csv_sha256
    assert manifest.event_count == len(expected)
    assert datetime.fromisoformat(manifest.retain_until) - datetime.fromisoformat(manifest.snapshot_at) == timedelta(days=90)

    logging_directory = Path(__file__).resolve().parents[2] / "docker" / "logging"
    monkeypatch.syspath_prepend(str(logging_directory))
    from archive import LogArchive, encode_record

    old = {"message": "a" * 100}
    new = {"message": "b" * 100}
    budget = len(encode_record(old))
    with LogArchive(tmp_path, budget, budget) as runtime:
        runtime.append(old)
        runtime.append(new)
        assert runtime.usage_bytes == budget
    assert list(tmp_path.glob("*.ndjson"))[0].read_bytes() == encode_record(new)
    assert audit_rows(reader_dsn) == expected
    assert verify_archive(archive, manifest_sha256) == manifest

    assert audit_command("restore", *archive_args, credentials={RECOVERY_DATABASE_ENV: recovery_dsn}) == verification
    assert audit_rows(recovery_dsn) == expected
    for dsn in (source_dsn, recovery_dsn):
        with psycopg.connect(dsn) as connection:
            connection.execute(sql.SQL("GRANT UPDATE, DELETE, TRUNCATE ON public.audit_events TO {}").format(reader))
        assert_append_only(dsn, reader)
    assert audit_rows(recovery_dsn) == audit_rows(source_dsn) == expected


def test_audit_restore_rejects_tampering_and_nonempty_databases(audit_databases, tmp_path):
    source_dsn, recovery_dsn, reader_dsn, reader = audit_databases
    seed_audit_events(source_dsn, reader)
    archive, manifest_sha256 = create_archive(reader_dsn, tmp_path, 90)
    with pytest.raises(ArchiveError, match="清单摘要不匹配"):
        verify_archive(archive, "0" * 64)
    with pytest.raises(ArchiveError, match="专用审计恢复库"):
        restore_archive(source_dsn, archive, manifest_sha256)
    with psycopg.connect(recovery_dsn) as connection:
        connection.execute("CREATE TABLE public.other_business_object (id int)")
    with pytest.raises(ArchiveError, match="新建空库"):
        restore_archive(recovery_dsn, archive, manifest_sha256)
    with psycopg.connect(recovery_dsn) as connection:
        connection.execute("DROP TABLE public.other_business_object")

    archive_data = archive / ARCHIVE_NAME
    original = archive_data.read_bytes()
    archive_data.write_bytes(gzip.compress(gzip.decompress(original).replace(b",publish,", b",publish_tampered,")))
    with pytest.raises(ArchiveError, match="内容摘要不匹配"):
        verify_archive(archive, manifest_sha256)
    with pytest.raises(ArchiveError, match="内容摘要不匹配"):
        restore_archive(recovery_dsn, archive, manifest_sha256)
    archive_data.write_bytes(original)

    manifest_path = archive / MANIFEST_NAME
    original_manifest = manifest_path.read_bytes()
    incorrect_count = json.loads(original_manifest)
    incorrect_count["event_count"] += 1
    changed_manifest = json.dumps(incorrect_count).encode("utf-8")
    manifest_path.write_bytes(changed_manifest)
    with pytest.raises(ArchiveError, match="恢复后的行数或数据摘要不匹配"):
        restore_archive(recovery_dsn, archive, hashlib.sha256(changed_manifest).hexdigest())
    manifest_path.write_bytes(original_manifest)

    restore_archive(recovery_dsn, archive, manifest_sha256)
    with pytest.raises(ArchiveError, match="新建空库"):
        restore_archive(recovery_dsn, archive, manifest_sha256)
