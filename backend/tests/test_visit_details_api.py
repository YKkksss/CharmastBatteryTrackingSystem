from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx
import psycopg

from app.modules.catalog.visit_collection import SHANGHAI
from test_catalog_operation_permissions import catalog_users
from test_staff_authentication import ORIGIN, database_dsn, run
from test_visit_reports import OPTIONS, REPORT


DETAILS = "/api/v1/analytics/visit-details"
URL = "https://example.org/battery-info/model/batch"
DAY = timedelta(days=1)


def add_visit(connection, visited_at, brand, model, *, batch=None, qr=None, source="qr", ip="192.0.2.85", region="US"):
    row = connection.execute("""
        INSERT INTO public.public_visit_details (
            visit_date, visited_at, ip, url, brand_id, model_id, batch_id, model_qr_id,
            source, region, language, browser, device
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'en', 'chrome', 'mobile')
        RETURNING id
    """, (visited_at.date(), visited_at, ip, URL, brand, model, batch, qr, source, region)).fetchone()
    return str(row[0])


def test_visit_details_permissions_filters_and_paging(database_dsn):
    async def check():
        async with catalog_users(database_dsn) as (admin, editor, _):
            today = datetime.now(SHANGHAI).replace(hour=0, minute=0, second=0, microsecond=0)
            first = today - DAY
            params = {"from_date": first.date().isoformat(), "to_date": today.date().isoformat()}
            async with httpx.AsyncClient(transport=editor._transport, base_url=ORIGIN) as anonymous:
                assert (await anonymous.get(DETAILS, params=params)).status_code == 401
            assert (await editor.get(DETAILS, params=params)).json()["data"] == {
                "items": [], "total": 0, "started_at": None, "page": 1, "page_size": 20,
            }
            for invalid in ({"page": 0}, {"page_size": 101}, {"show_ip": "true"}, {"to_date": params["from_date"]}):
                assert (await editor.get(DETAILS, params={**params, **invalid})).status_code == 422
            assert (await editor.get(DETAILS, params={**params, "brand_id": str(uuid4())})).status_code == 404

            model, batch, qr = uuid4(), uuid4(), uuid4()
            with psycopg.connect(database_dsn) as connection:
                brand = connection.execute("SELECT id FROM public.brand_workspaces WHERE code = 'charmast'").fetchone()[0]
                connection.execute("""
                    UPDATE public.visit_statistics_settings SET
                        enabled_at = %s, coverage_start = %s, detail_started_at = %s, processed_through_at = %s
                """, (first, first.date(), first, today))
                direct = add_visit(connection, first, brand, model, batch=batch, source="direct")
                scanned = add_visit(connection, first, brand, model, batch=batch, region="DE")
                code = add_visit(connection, first, brand, model, qr=qr, ip="2001:db8:abcd::1234")
                add_visit(connection, today, brand, model, batch=batch)

            response = await editor.get(DETAILS, params={**params, "group_by": "qr"})
            assert response.status_code == 200, response.text
            assert response.headers["cache-control"] == "no-store"
            assert "192.0.2.85" not in response.text and "2001:db8:abcd::1234" not in response.text
            result = response.json()["data"]
            assert result["started_at"] == first.astimezone(UTC).isoformat()
            assert result["total"] == 3
            assert [(row["id"], row["ip"]) for row in result["items"]] == [
                (code, "2001:db8:*"), (scanned, "192.0.2.*"), (direct, "192.0.2.*"),
            ]
            full = (await admin.get(DETAILS, params=params)).json()["data"]
            assert full["items"][0] == {
                "id": code, "visited_at": first.astimezone(UTC).isoformat(), "url": URL, "brand": "charmast",
                "ip": "2001:db8:abcd::1234", "source": "qr", "region": "US",
                "language": "en", "browser": "chrome", "device": "mobile",
            }
            assert full["items"][1]["ip"] == "192.0.2.85"
            for page, ids in ((1, [code, scanned]), (2, [direct]), (3, [])):
                response = await editor.get(DETAILS, params={**params, "page_size": 2, "page": page})
                data = response.json()["data"]
                assert (data["total"], data["page"], data["page_size"]) == (3, page, 2)
                assert [row["id"] for row in data["items"]] == ids

            for filters, ids in (
                ({"brand_id": str(brand), "model_id": str(model), "qr_key": f"model:{qr}"}, [code]),
                ({"qr_key": f"batch:{batch}", "region": "DE", "language": "en", "browser": "chrome",
                  "device": "mobile"}, [scanned]),
                ({"batch_id": str(batch), "source": "direct"}, [direct]),
                ({"qr_key": f"batch:{batch}", "source": "direct"}, []),
                ({"model_id": str(uuid4())}, []),
                ({"device": "desktop"}, []),
            ):
                data = (await editor.get(DETAILS, params={**params, **filters})).json()["data"]
                assert [row["id"] for row in data["items"]] == ids

    run(check())


def test_visit_detail_retention_is_independent_of_daily_coverage(database_dsn):
    async def check():
        async with catalog_users(database_dsn) as (admin, _, _):
            today = datetime.now(SHANGHAI).replace(hour=0, minute=0, second=0, microsecond=0)
            first = today - 364 * DAY
            params = {"from_date": first.date().isoformat(), "to_date": (today + DAY).date().isoformat()}
            model, batch = uuid4(), uuid4()
            with psycopg.connect(database_dsn) as connection:
                brand = connection.execute("SELECT id FROM public.brand_workspaces WHERE code = 'charmast'").fetchone()[0]
                connection.execute("""
                    UPDATE public.visit_statistics_settings SET retention_days = 1,
                        enabled_at = %s, coverage_start = %s, detail_started_at = %s, processed_through_at = %s
                """, (first - DAY, today.date(), first - DAY, today))
                add_visit(connection, first - DAY, brand, model, batch=batch, region="DE")
                retained = add_visit(connection, first, brand, model, batch=batch)

            data = (await admin.get(DETAILS, params=params)).json()["data"]
            assert [row["id"] for row in data["items"]] == [retained]
            report = (await admin.get(REPORT, params=params)).json()["data"]
            assert len(report["trend"]) == 365
            assert report["trend"][0]["reason"] == "outside_retention"
            assert report["trend"][-1]["reason"] == "pending"
            assert report["coverage"] == "not_collected"
            assert report["trend"][0]["pv"] is None and report["totals"]["pv"] is None
            params["from_date"] = (first - DAY).date().isoformat()
            assert (await admin.get(DETAILS, params=params)).json()["data"]["total"] == 1
            options = await admin.get(OPTIONS, params={**params, "kind": "region", "brand_id": str(brand)})
            assert options.json()["data"] == [{"value": "US", "label": "US"}]

    run(check())
