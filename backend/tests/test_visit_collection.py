from datetime import UTC, datetime, timedelta
from ipaddress import ip_address
from json import dumps
from os import utime
from urllib.parse import urlsplit
from uuid import uuid4

import psycopg
import pytest

from app.config import VisitCollectionSettings
from app.modules.catalog import visit_collection
from test_batch_links import brand_row, verify_existing_domain
from test_brand_configuration import BRANDS, brand_client
from test_catalog_entries import create
from test_catalog_operation_permissions import catalog_users
from test_staff_authentication import database_dsn, run


def test_country_prefix_lookup_uses_longest_network_and_public_ips(tmp_path):
    source = tmp_path / "countries.csv"
    source.write_text(
        "network,country_code\n8.0.0.0/8,DE\n8.8.0.0/16,US\n2001:4860::/32,US\n10.0.0.0/8,CN\n",
        encoding="utf-8",
    )
    countries = visit_collection.read_country_prefixes(source)
    assert visit_collection.country_for(ip_address("8.8.8.8"), countries) == "US"
    assert visit_collection.country_for(ip_address("8.7.6.5"), countries) == "DE"
    assert visit_collection.country_for(ip_address("2001:4860::8888"), countries) == "US"
    assert visit_collection.country_for(ip_address("10.1.2.3"), countries) == "unknown"


def test_visit_checkpoint_retries_and_retention_preserves_unknown_history(database_dsn, tmp_path, monkeypatch):
    async def new_qr():
        async with brand_client(database_dsn) as (client, _):
            brand = await brand_row(client, "charmast")
            verify_existing_domain(database_dsn, brand["id"])
            models = f"{BRANDS}/{brand['id']}/models"
            model = await create(client, models, brand_model="统计断点验证")
            response = await client.post(f"{models}/{model['id']}/qr-codes", headers={"Idempotency-Key": uuid4().hex},
                                         json={})
            assert response.status_code == 201, response.text
            return response.json()["data"]

    qr = run(new_qr())
    route = urlsplit(qr["url"])
    minute = datetime.now(UTC).replace(second=0, microsecond=0) - timedelta(minutes=3)
    activation = minute + timedelta(seconds=10)
    done = minute + timedelta(minutes=2)
    config = VisitCollectionSettings(tmp_path, b"test-key")
    marker = tmp_path / f"ready-{minute:%Y%m%d%H%M}"
    marker.touch()
    utime(marker, (activation.timestamp(), activation.timestamp()))
    spool = tmp_path / f"visits-{minute:%Y%m%d%H%M}.jsonl"
    fixture_entry = {
        "host": route.hostname, "path": route.path, "token": qr["token"], "type": "model", "source": "other",
        "language": "en", "agent": "Mozilla/5.0 (Windows NT 10.0) Chrome/130.0.0", "ip": "8.8.8.8",
    }
    spool.write_text("\n".join(dumps({**fixture_entry, "time": (minute + timedelta(seconds=second)).isoformat(),
                                      **overrides}) for second, overrides in (
        (1, {}), (20, {}), (21, {"host": "service.vegerpower.com"}), (22, {}),
    )) + "\n", encoding="utf-8")
    monkeypatch.setattr(visit_collection, "BATCH_SIZE", 2)

    with psycopg.connect(database_dsn, autocommit=True) as connection:
        def read_totals():
            return connection.execute("SELECT sum(pv), bit_count(bit_or(visitor_bitmap)) FROM public.public_visit_daily"
                                      ).fetchone()

        write = visit_collection.write_visits

        def interruption(*args):
            write(*args)
            raise RuntimeError("验证事务恢复")

        with monkeypatch.context() as patch:
            patch.setattr(visit_collection, "write_visits", interruption)
            with pytest.raises(RuntimeError, match="验证事务恢复"):
                visit_collection.collect_visits(connection, config, None, {}, now=done)
        assert read_totals() == (None, None)
        assert connection.execute("SELECT count(*) FROM public.public_visit_details").fetchone() == (0,)
        assert connection.execute("SELECT count(*) FROM public.visit_statistics_spool_offsets").fetchone() == (0,)

        for pv in (1, 2, 2, 2):
            visit_collection.collect_visits(connection, config, None, {}, now=done)
            assert read_totals() == (pv, 1)
            assert connection.execute("SELECT count(*) FROM public.public_visit_details").fetchone() == (pv,)
        details = connection.execute("""
            SELECT host(ip), url, visited_at, browser, device
            FROM public.public_visit_details ORDER BY visited_at
        """).fetchall()
        assert details == [
            ("8.8.8.8", f"https://{route.hostname}{route.path}?qr={qr['token']}&lang=en",
             minute + timedelta(seconds=second), "chrome", "desktop")
            for second in (20, 22)
        ]
        assert not spool.exists()
        assert connection.execute("SELECT count(*) FROM public.visit_statistics_spool_offsets").fetchone() == (0,)
        assert connection.execute("SELECT enabled_at FROM public.visit_statistics_settings").fetchone() == (activation,)

        connection.execute("UPDATE public.public_visit_daily SET visit_date = visit_date - 4")
        connection.execute("UPDATE public.visit_statistics_settings SET retention_days = 1")
        visit_collection.expire_visit_statistics(connection)
        assert read_totals() == (None, None)
        assert connection.execute("SELECT count(*) FROM public.public_visit_details").fetchone() == (2,)
        connection.execute("UPDATE public.visit_statistics_settings SET retention_days = 90")
        visit_collection.expire_visit_statistics(connection)
        assert connection.execute("SELECT coverage_start FROM public.visit_statistics_settings").fetchone() == (
            visit_collection.local_date(datetime.now(UTC)),
        )


def test_only_administrators_configure_retention(database_dsn):
    async def check():
        async with catalog_users(database_dsn) as (admin, editor, _):
            url = "/api/v1/analytics/settings"
            response = await editor.get(url)
            assert response.status_code == 200
            assert response.json()["data"] == {
                "enabled_at": None, "coverage_start": None, "processed_through_at": None,
                "retention_days": 365, "can_edit": False,
                "enabled": True, "ready": False, "collecting": False, "geo_ready": False,
            }
            assert (await editor.patch(url, json={"retention_days": 30})).status_code == 403
            for invalid in (0, 366, "30"):
                assert (await admin.patch(url, json={"retention_days": invalid})).status_code == 422
            edited = await admin.patch(url, json={"retention_days": 30})
            assert edited.status_code == 200, edited.text
            assert edited.json()["data"]["can_edit"]
            assert (await editor.get(url)).json()["data"]["retention_days"] == 30

    run(check())
    with psycopg.connect(database_dsn) as connection:
        assert connection.execute("""
            SELECT changes FROM public.audit_events WHERE action = 'update_visit_retention'
        """).fetchone() == ({"retention_days": {"before": 365, "after": 30}},)


def test_collection_switch(database_dsn, tmp_path):
    config = VisitCollectionSettings(tmp_path, b"test-key")
    now = datetime.now(UTC)
    (tmp_path / f"ready-{now:%Y%m%d%H%M}").touch()

    def synchronize():
        with psycopg.connect(database_dsn, autocommit=True) as conn:
            visit_collection.collect_visits(conn, config, None, {4: {}}, now=now)

    async def check():
        url = "/api/v1/analytics/settings"
        async with catalog_users(database_dsn) as (admin, editor, _):
            assert (await editor.patch(url, json={"enabled": False})).status_code == 403
            assert (await admin.patch(url, json={"enabled": "false"})).status_code == 422
            assert (await admin.patch(url, json={"enabled": True})).status_code == 409
            synchronize()
            for enabled in (False, False, True):
                assert (await admin.patch(url, json={"enabled": enabled})).status_code == 200
                synchronize()
                result = (await admin.get(url)).json()["data"]
                assert result["ready"] and result["geo_ready"]
                assert result["collecting"] == result["enabled"] == enabled
                assert (tmp_path / "paused").exists() != enabled
    run(check())
    with psycopg.connect(database_dsn) as conn:
        assert conn.execute("SELECT count(*) FROM visit_statistics_pauses WHERE resumed_at IS NOT NULL").fetchone() == (1,)
        assert conn.execute("SELECT count(*) FROM audit_events WHERE action='update_visit_collection'").fetchone() == (2,)


def test_reenable_never_replays_paused_visits(database_dsn, tmp_path, monkeypatch):
    start = datetime.now(UTC).replace(second=0, microsecond=0) - timedelta(minutes=5)
    marker = tmp_path / f"ready-{start:%Y%m%d%H%M}"
    marker.touch()
    utime(marker, (start.timestamp(), start.timestamp()))
    rows = [visit_collection.Visit(start + timedelta(seconds=s), "example.org", "/", "", "qr", "en",
                                   "Chrome", ip_address("1.0.1.1"), "") for s in (5, 10, 16, 20, 25)]
    (tmp_path / f"visits-{start:%Y%m%d%H%M}.jsonl").touch()
    monkeypatch.setattr(visit_collection, "read_segment", lambda *_: (0, rows, True))
    accepted = []
    monkeypatch.setattr(visit_collection, "write_visits", lambda conn, items, *_: accepted.extend(items))
    with psycopg.connect(database_dsn, autocommit=True) as conn:
        conn.execute("INSERT INTO visit_statistics_pauses VALUES (%s, %s)",
                     (rows[1].time, rows[3].time))
        visit_collection.collect_visits(conn, VisitCollectionSettings(tmp_path, b"key"), None, {},
                                        now=start + timedelta(minutes=3))
        assert accepted == [rows[0], rows[3], rows[4]]
        assert conn.execute("SELECT count(*) FROM visit_statistics_partial_days").fetchone() == (1,)
