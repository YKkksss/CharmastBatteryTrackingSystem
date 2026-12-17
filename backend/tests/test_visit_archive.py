import os

import psycopg
import pytest

from app.modules.catalog import visit_archive
from test_staff_authentication import database_dsn


def test_private_archive_round_trip_and_key_loss(tmp_path):
    root = tmp_path / "private"
    row = {"id": 21, "visit_date": "2024-01-01", "ip": "2001:db8::10", "browser": "示例\n浏览器"}
    assert visit_archive._archive_batch(root, [row]) == [21]
    path, = root.glob("*.jsonl.gz.aesgcm")
    key = root / visit_archive.KEY_NAME
    assert row["ip"].encode() not in path.read_bytes()
    assert visit_archive.read_visit_archive(path) == [row]
    if os.name == "posix":
        assert root.stat().st_mode & 0o777 == 0o700
        assert path.stat().st_mode & 0o777 == key.stat().st_mode & 0o777 == 0o600
    with pytest.raises(ValueError, match="不一致"):
        visit_archive._archive_batch(root, [{**row, "ip": "192.0.2.1"}])
    key.unlink()
    with pytest.raises(ValueError, match="密钥"):
        visit_archive._archive_batch(root, [{**row, "id": 22}])
    assert not key.exists()


def insert_details(connection, days):
    connection.execute("""
        INSERT INTO public.public_visit_details
            (visit_date, visited_at, ip, url, brand_id, model_id, batch_id, source, region, language, browser, device)
        SELECT day, day::timestamp AT TIME ZONE 'Asia/Shanghai', '192.0.2.1', 'https://example.com/qr',
            gen_random_uuid(), gen_random_uuid(), gen_random_uuid(), 'qr', 'CN', 'zh', '示例', 'desktop'
        FROM (
            SELECT (now() AT TIME ZONE 'Asia/Shanghai')::date - age_days AS day
            FROM unnest(%s::integer[]) AS age_days
        ) AS dates
    """, (days,))


def test_archive_preserves_365_shanghai_days_and_daily_totals(database_dsn, tmp_path, monkeypatch):
    monkeypatch.setattr(visit_archive, "BATCH_SIZE", 2)
    root = tmp_path / "private"
    with psycopg.connect(database_dsn, autocommit=True) as connection:
        connection.execute("SET TIME ZONE 'UTC'")
        insert_details(connection, [365, 365, 365, 364, 0])
        connection.execute("""
            INSERT INTO public.public_visit_daily
                (visit_date, brand_id, model_id, batch_id, source, region, language, browser, device, pv, visitor_bitmap)
            SELECT visit_date, brand_id, model_id, batch_id, source, region, language, browser, device, 1, B'1'::bit(16384)
            FROM public.public_visit_details
        """)
        expected = connection.execute("SELECT to_jsonb(d) FROM public.public_visit_details d ORDER BY id").fetchall()
        with psycopg.connect(database_dsn) as blocker:
            blocker.execute("SELECT id FROM public.public_visit_details ORDER BY id LIMIT 1 FOR UPDATE")
            assert visit_archive.archive_visit_details(connection, root) == 0
            assert not root.exists()
        assert [visit_archive.archive_visit_details(connection, root) for _ in range(3)] == [2, 1, 0]
        paths = sorted(root.glob("*.jsonl.gz.aesgcm"))
        assert len(paths) == 2
        assert [row for path in paths for row in visit_archive.read_visit_archive(path)] == [r[0] for r in expected[:3]]
        assert connection.execute(
            "SELECT to_jsonb(d) FROM public.public_visit_details d ORDER BY id"
        ).fetchall() == expected[3:]
        assert connection.execute("SELECT sum(pv) FROM public.public_visit_daily").fetchone() == (5,)


def test_archive_retries_rollback_and_refuses_corruption(database_dsn, tmp_path):
    with psycopg.connect(database_dsn, autocommit=True) as connection:
        insert_details(connection, [366])
        with connection.transaction(force_rollback=True):
            assert visit_archive.archive_visit_details(connection, tmp_path) == 1
        path, = tmp_path.glob("*.jsonl.gz.aesgcm")
        content = path.read_bytes()
        path.write_bytes(content[:-1])
        with pytest.raises(ValueError, match="校验失败"):
            visit_archive.archive_visit_details(connection, tmp_path)
        assert connection.execute("SELECT count(*) FROM public.public_visit_details").fetchone() == (1,)
        path.write_bytes(content)
        insert_details(connection, [366])
        assert visit_archive.archive_visit_details(connection, tmp_path) == 1
        assert list(tmp_path.glob("*.jsonl.gz.aesgcm")) == [path]
        assert path.read_bytes() == content
        assert connection.execute("SELECT count(*) FROM public.public_visit_details").fetchone() == (1,)
        assert visit_archive.archive_visit_details(connection, tmp_path) == 1
        assert visit_archive.archive_visit_details(connection, tmp_path) == 0
