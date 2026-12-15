from datetime import UTC, datetime, timedelta
from functools import partial
from ipaddress import ip_address
from json import loads
from os import environ, name, utime
from pathlib import Path
from socket import SOCK_STREAM, getaddrinfo
from ssl import create_default_context
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
import psycopg
import pytest

from app.config import VisitCollectionSettings
from app.modules.catalog.model_qr_publication import MODEL_QR_PUBLISH, publish_model_qr
from app.modules.catalog.visit_collection import collect_visits, local_date
from app.worker import run_one
from test_batch_links import brand_row, verify_existing_domain
from test_brand_configuration import BRANDS, brand_client
from test_catalog_entries import create
from test_file_library import config
from test_staff_authentication import database_dsn, run


VISITS_API = "/api/v1/analytics/visits"
TEST_ENVIRONMENT = (
    "PBDMPS_TEST_PUBLIC_CA", "PBDMPS_TEST_PUBLIC_ORIGIN", "PBDMPS_TEST_PUBLIC_HTTPS_PORT",
    "PBDMPS_TEST_PUBLIC_ROOT", "PBDMPS_TEST_VISIT_SPOOL",
)


@pytest.mark.skipif(name != "posix" or not all(environ.get(key) for key in TEST_ENVIRONMENT),
                    reason="需隔离的 Nginx HTTPS 和访问队列")
def test_published_qr_visits_flow_from_nginx_to_staff_report(database_dsn, tmp_path):
    spool = Path(environ["PBDMPS_TEST_VISIT_SPOOL"])
    publication_root = Path(environ["PBDMPS_TEST_PUBLIC_ROOT"])
    port = int(environ["PBDMPS_TEST_PUBLIC_HTTPS_PORT"])
    ca = Path(environ["PBDMPS_TEST_PUBLIC_CA"])
    public_settings = config(tmp_path, publication_review_required=False, publication_root=publication_root,
                             publication_verify_port=port, publication_verify_ca_file=ca)
    collector = VisitCollectionSettings(spool, b"isolated-integration-fixture")
    handler = partial(publish_model_qr, file_root=tmp_path, publication_root=publication_root,
                      verify_port=port, verify_ca_file=ca)
    agent = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0.0.0"

    async def check():
        async with brand_client(database_dsn, settings=public_settings) as (client, _):
            brand = (await brand_row(client, "charmast"))["id"]
            _, host = verify_existing_domain(database_dsn, brand)
            origin = urlsplit(environ["PBDMPS_TEST_PUBLIC_ORIGIN"]).hostname
            addresses = {ip_address(row[4][0]) for row in getaddrinfo(host, port, type=SOCK_STREAM)}
            assert addresses and all(address.is_private for address in addresses)
            assert addresses == {ip_address(row[4][0]) for row in getaddrinfo(origin, port, type=SOCK_STREAM)}
            models = f"{BRANDS}/{brand}/models"
            model = await create(client, models, brand_model="访问统计隔离核验")
            base = f"{models}/{model['id']}/qr-codes"

            async def new_qr(publish):
                response = await client.post(base, headers={"Idempotency-Key": uuid4().hex}, json={})
                assert response.status_code == 201
                qr = response.json()["data"]
                if publish:
                    response = await client.post(f"{base}/{qr['id']}/publish", headers={"If-Match": '"1"'})
                    assert response.status_code == 202
                    with psycopg.connect(database_dsn, autocommit=True) as connection:
                        assert run_one(connection, {MODEL_QR_PUBLISH: handler})
                return qr

            first, second, draft = [await new_qr(publish) for publish in (True, True, False)]
            start = datetime.now(UTC)
            date_range = {
                "from_date": local_date(start).isoformat(),
                "to_date": (local_date(start) + timedelta(days=1)).isoformat(),
                "group_by": "qr",
            }
            response = await client.get(VISITS_API, params=date_range)
            assert response.status_code == 200
            assert response.json()["data"]["totals"]["pv"] is None
            async with httpx.AsyncClient(verify=create_default_context(cafile=str(ca)), trust_env=False) as public:
                url = f"https://{host}:{port}"
                for qr in (first, first, second):
                    address = urlsplit(qr["url"])
                    response = await public.get(f"{url}{address.path}?{address.query}&utm_source=fixture",
                                                headers={"User-Agent": agent})
                    assert response.status_code == 200
                    assert "noindex" in response.headers["x-robots-tag"]
                address = urlsplit(first["url"])
                known_url = f"{url}{address.path}?{address.query}"
                assert (await public.get(known_url, headers={"User-Agent": "Googlebot"})).status_code == 200
                assert (await public.head(known_url, headers={"User-Agent": agent})).status_code == 200
                assert (await public.get(f"{url}{address.path}", headers={"User-Agent": agent})).status_code == 404
                address = urlsplit(draft["url"])
                assert (await public.get(f"{url}{address.path}?{address.query}",
                                         headers={"User-Agent": agent})).status_code == 404
            first_minute = start.replace(second=0, microsecond=0)
            last_minute = datetime.now(UTC).replace(second=0, microsecond=0)
            issued = {first["token"], second["token"]}
            entries = [loads(line) for path in spool.glob("visits-*.jsonl") for line in path.read_text("utf-8").splitlines()]
            assert sum(entry["token"] in issued and entry["agent"] == agent for entry in entries) == 3
            marker = first_minute
            while marker <= last_minute:
                path = spool / f"ready-{marker:%Y%m%d%H%M}"
                path.touch()
                utime(path, (marker.timestamp(), marker.timestamp()))
                marker += timedelta(minutes=1)
            with psycopg.connect(database_dsn, autocommit=True) as connection:
                for _ in range(61):
                    collect_visits(connection, collector, publication_root, {}, now=last_minute + timedelta(minutes=2))
                    processed = connection.execute(
                        "SELECT processed_through_at FROM public.visit_statistics_settings WHERE singleton"
                    ).fetchone()[0]
                    if processed and processed > last_minute:
                        break
                assert processed and processed > last_minute
                assert connection.execute("SELECT sum(pv) FROM public.public_visit_daily").fetchone()[0] == 3
            response = await client.get(VISITS_API, params=date_range)
            assert response.status_code == 200
            report = response.json()["data"]
            by_qr = {row["key"]: row["pv"] for row in report["items"]}
            assert by_qr == {f"model:{first['id']}": 2, f"model:{second['id']}": 1}
            assert report["totals"]["pv"] == 3
            assert report["totals"]["uv"] == 1
            exported = await client.post("/api/v1/analytics/exports", json={**date_range, "format": "csv"})
            assert exported.status_code == 200
            assert exported.headers["content-type"].startswith("text/csv")
            for qr in (first, second):
                assert f"model:{qr['id']}" in exported.text
                assert urlsplit(qr["url"]).query.removeprefix("qr=") not in response.text
                assert urlsplit(qr["url"]).query.removeprefix("qr=") not in exported.text

    run(check())
